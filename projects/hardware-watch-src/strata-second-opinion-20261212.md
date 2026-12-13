# ローカルLLM推論エンジン「Strata」セカンドオピニオン＆調査（2026-12-12）

- **対象環境（現行・つなぎ運用）**: Ryzen 5 5600 / RAM 16GB / RTX 3070 (VRAM 8GB) / SATA SSD / Windows 10
- **現行稼働ベースライン**: `llama.cpp b13171`（ポータブル・1フォルダ完結）で `Qwen3.5-9B Q4_K_M`（約 61 tok/s、4並列）、`Qwen4-35B-A3B UD-IQ3_XXS`（生成 23〜31 tok/s、プリフィル約 230〜258 tok/s）
- **将来計画**: Tesla P100 PCIe 16GB × 2 (VRAM 32GB) / X99-E WS + Xeon E5-1650 v4 / RAM 32GB / Linux

## 結論

**現在のつなぎPC（RAM 16GB + RTX 3070 8GB + SATA SSD + Windows 10）では「今は試さない（見送り）」が妥当。** すでに `llama.cpp` で `Qwen4-35B-A3B`（`UD-IQ3_XXS`）が **23〜31 tok/s** と実用十分な速度で安定しており、Strata を入れても RAM 16GB の壁と 1フォルダ完結の崩壊、さらに SF6 への孤児プロセス残存リスクの方が上回る。

一方で、**将来の P100×2（Linux）専用機のエンジン候補としては「最有力候補」として記録する価値が極めて高い**（コミュニティ製の P100 特化カーネル併用で **86〜111 tok/s** の実測例が確認されている）。

## 根拠（Muse 事前調査との差分を含む）

### 1. Strata の実体・成熟度と対応範囲
- **開発体制と更新頻度（確認済み）**: `Niko1221/Strata`（MITライセンス）は 2026年10月公開以降、Issue 7,000〜8,000番台・PR 900件超と極めて活発に更新されており、2026年12月時点の最新は **v0.2.29（Engine 0.1.77 付近）**。
- **量子化と手元の `UD-IQ3_XXS` の扱い（確認済み）**: ISTA-DASLab の GSQ-RCO（`IQ2_S` 13.4GB / `IQ3_XXS` 15.5GB / `IQ3_S` 16.6GB）や Unsloth GGUF（`UD-IQ3_XXS`〜`UD-Q4_K_XL`）に対応。CLI の `--model-path` やアプリの「Use model files I have」で手元の GGUF を指定できるが、完全な無変換読み込みではなく Strata 側の互換検証や補助パック生成を伴う場合がある。
- **DFlash2 / MTP の仕組みと注意点（確認済み・Muse調査への補足）**:
  - 既定の投機的デコードは **MTP**（2026-12-07 に Qwen が更新した新 MTP 層に対応済み）、**DFlash2** は RTX 20系以降（`sm_75+`）限定のオプトイン機能で 0.8〜1.2GB のドラフターを追加ロードする。
  - ただし Strata 公式 Issue でも **「DFlash2 が常に速いわけではなく、VRAM が狭い環境（11〜12GB級等）ではドラフターが Expert キャッシュ枠を圧迫して逆に 25〜40% 遅くなる」** と報告されている。8GB VRAM の RTX 3070 では DFlash2 は逆効果になる可能性が高い（推測）。
- **Expert オフロード方式（確認済み）**: 頻出 Expert を VRAM 上の LRU キャッシュに置き、外れた分を **RAM 常駐（mmap/ページロック）** から PCIe 経由で引き、PLE 表を SSD に逃がす設計。

### 2. なぜ「115 tok/s 級」が出ないのか（こちらの環境での期待速度推定）

RTX 3060 12GB + Ubuntu + RAM 32GB+ の報告（Decode 92〜148 tok/s、Prefill 約 2,000 tok/s）との差は、主に以下の3要因に分解できる。

| 要因 | 115 tok/s 級の報告環境 | こちらの環境（つなぎPC） | 速度・安定性への影響 |
|---|---|---|---|
| **VRAM 容量** | **12GB**（キャッシュに 7〜8GB 確保） | **8GB**（キャッシュ枠は **3〜4GB 程度**） | キャッシュヒット率が低下し、PCIe 転送待ちが激増 |
| **RAM 容量** | **32GB 以上**（Expert を全量 RAM 常駐可） | **16GB**（OS 等を除くと空き **11〜12GB**） | `UD-IQ3_XXS`（15GB超）が RAM に収まらずページング発生 |
| **ストレージ / OS** | NVMe SSD / Linux | **SATA SSD**（~550MB/s）/ Windows 10 | スワップ・PLE 読込時の I/O 遅延が大きく、WDDM で VRAM 約0.5〜1GB 減 |

- **期待速度の推定（推測）**:
  - Windows 10 + RAM 16GB + VRAM 8GB + SATA SSD で **`UD-IQ3_XXS` をそのまま動かすと、ページング発生により現行の `llama.cpp`（23〜31 tok/s）と大差ないか、むしろ不安定になるリスクが高い**。別事例でも RAM 16GB 環境の MoE オフロードは「ホスト RAM のページロック上限（物理 RAM の半分前後）」で詰まる現象が確認されている。
  - `IQ2_S`（13.4GB）クラスまで落として物理 RAM 内に収められれば **35〜55 tok/s 程度** まで伸びる余地はあるが、その場合は 2bit 化による品質（特に JSON 遵守・推論精度）の低下とトレードオフになる（推測）。
  - なお、`strata-slowhold` については今回一次出典が見つからなかったため**要確認**とするが、Windows と Linux のメモリ配置・WDDM 差による速度低下自体は一般的な傾向と整合する。

### 3. Windows 版の導入形態・API・停止の確実性（Muse調査の具体化）
- **1フォルダ完結は崩れる（確認済み）**: Windows 版は `setup.exe`（デスクトップ版）または PowerShell の `install.ps1`（Terminal 版）でユーザー領域に導入され、本体・エンジン・設定が **`%LOCALAPPDATA%\Programs\Strata`、`%LOCALAPPDATA%\Strata`、`%APPDATA%\Strata`、`%USERPROFILE%\.strata`、`%USERPROFILE%\Documents\Strata\Models`** 等に分散配置される。管理者権限は不要で、アンインストーラのチェックボックスで上記データも一括削除できるが、フォルダ1つ消して終わりにはならない。
- **常駐・API（確認済み）**: OS 起動時の常駐サービスは作らない。`strata launch --no-tui` でバックグラウンド起動し、OpenAI 互換（`/v1/chat/completions`）と Anthropic 互換（`/v1/messages`）API を既定 **`http://127.0.0.1:8080`（localhost 限定）** で公開する。
- **停止の難点**: Terminal 版は Python ランタイムの Control 層がネイティブの推論エンジン子プロセスを起動する構造。`strata launch --stop` が標準の停止手段だが、5秒ウォッチドッグ等で外部強制停止する場合は、親だけ殺してエンジン子プロセスが生き残らないよう **プロセスツリー強制終了（`taskkill /F /T`）と実行パス監視** が必須になる。

### 4. ゲーム保護（SF6）との両立
- 現行の `llama.cpp`（9B 起動 4〜8秒、1プロセス完結）と比べ、Strata は起動時の Expert キャッシュ展開・モデルロードに **30秒〜2分程度** かかる報告が多く、短時間の空き時間で起動・停止を繰り返すゲーム PC 運用では取り回しが重くなる。孤児サーバ残存による SF6 カクつき障害を踏まえると、プロセス構造が複雑な Strata の導入はリスクが高め。

### 5. P100×2（Linux, VRAM 32GB, CUDA 12.4）での可能性
- **記録・検討の価値あり（確認済み）**:
  - 公式 `Niko1221/Strata` 単体は Pascal（`sm_61` 等の例）で Expert 配置バグの報告があるが、コミュニティから P100（`sm_60`）特化カーネル **`zzzprojectpage/P100-Strata-Special-Kernels`** が公開されている。
  - 同リポジトリでは **P100 1枚（Ubuntu 24.04 / CUDA 12.9 / RAM 125 GiB）で `Qwen4-35B-A3B UD-Q4_K_XL` が Decode 86.5〜111.2 tok/s（平均 102.8 tok/s @256K）、Prefill 1,014〜1,087 tok/s** を記録している（別プロジェクト `engramsoftware/p100e-engine` でも 2×P100 で `Qwen4 Q6_K` 対応あり）。
  - ただし P100 機を RAM 32GB で組む場合、`Q4_K_XL` を丸ごと RAM に載せる構成は窮屈になりやすいため、P100×2（計 32GB VRAM）にどこまで乗せきれるか（あるいは RAM を 64GB に増やすか）は `llama.cpp` フォークとの比較項目として残しておくべき。

### 6. Strata 以外の代替選択肢（Windows + RAM 16GB + VRAM 8GB）
- **`FreeToken` / `KTransformers`**: 両者とも **Linux（または WSL2）前提** であり、特に `FreeToken` は RAM 16GB でホスト側のページロック上限に引っかかる事例が報告されているため、Windows ネイティブ＋16GB 環境では使えない。
- **`ik_llama.cpp`**: Windows で使うには自前ビルド（VS BuildTools + CUDA + clang-cl）が必要で、ポータブル運用に向かない。
- よって現在の条件では、**現行の `llama.cpp b13171`（`--lazy-mode on --load-mode none`）が事実上の最適解**。

## 試行手順案（今見送る理由と、判断が変わる条件）

### 見送り判断と、判断が変わるトリガー
現状は**見送り**とし、以下のいずれかを満たした時点で試すのが最も効率的。
1. **PC の RAM を 32GB 以上へ増設したとき**（DDR4-3200 16GB×2 等へ換装できれば、8GB VRAM でも Strata で 40〜60 tok/s 級が狙える土壌が整う）。
2. **P100×2 専用機（Linux）を構築したとき**（SF6 との競合が完全消滅し、`P100-Strata-Special-Kernels` で本領を発揮できる）。

### もし現行環境でどうしても検証する場合の最小手順と合格ライン
1. **導入**: インストーラ版ではなく **Terminal 版**（`irm -TimeoutSec 120 https://github.com/Niko1221/Strata/releases/latest/download/install.ps1 | iex`）を使用。
2. **起動計画の確認（ダウンロード防止）**: 既存の `UD-IQ3_XXS` を `--model-path` に指定し、`strata launch --model-path <path> --context 4096 --plan --output json` で追加ダウンロードや必要メモリを事前確認。
3. **計測**: DFlash2 はオフ（既定 MTP）のまま起動し、`http://127.0.0.1:8080/v1/chat/completions` でサキヨミの固定プロンプト（入力 2,500 / 出力 500）を測定。
4. **終了と後始末**: `strata launch --stop` 後に残存プロセスと VRAM 解放を `nvidia-smi` で確認（ウォッチドッグには `taskkill /F /T` を組み込む）。不要なら `%LOCALAPPDATA%\Strata` 等を削除。
5. **合格ライン（乗り換え/併用基準）**:
   - 生成速度 **45 tok/s 以上** かつ プリフィル **500 tok/s 以上**（現行 23〜31 / 230〜258 の約 1.8〜2倍）
   - Windows のページファイル急増（ハードフォールト多発）が起きないこと
   - 停止後 5秒以内に VRAM 使用量が 0MB 付近へ完全復帰すること

## リスク

- **RAM 16GB でのページング・フリーズ**: Strata 起動時に Expert 読み込みで物理 RAM 16GB を使い切ると、SSH やゲーム・OS 操作ごと数分間フリーズする恐れがある。
- **孤児プロセスによる SF6 のカクつき再発**: Control 層と推論エンジン層の二段起動のため、単純な PID 停止では VRAM 8GB を掴んだままの子プロセスが残るリスクが `llama-server.exe` 単体より高い。
- **SATA SSD の I/O ボトルネック**: テスト中にページングや PLE 読み込みが走ると、NVMe 前提のベンチマーク記事と異なり速度が急落する。

## 参考出典

- [Niko1221/Strata — docs/AI_SETUP.md (v0.2.29)](https://github.com/Niko1221/Strata/blob/main/docs/AI_SETUP.md)
- [Niko1221/Strata — Releases (DFlash2 仕様・RTX 20系以降要件・MTP更新)](https://github.com/Niko1221/Strata/releases)
- [Niko1221/Strata — docs/INSTALL.md](https://github.com/Niko1221/Strata/blob/main/docs/INSTALL.md)
- [Niko1221/Strata — docs/lang/README.ja.md](https://github.com/Niko1221/Strata/blob/main/docs/lang/README.ja.md)
- [Strata Issue #3183 — DFlash2 が 11〜12GB カードで逆効果になる報告](https://github.com/Niko1221/Strata/issues/3183)
- [Strata Issue #7054 — Windows 版アンインストーラとデータ配置パス一覧](https://github.com/Niko1221/Strata/issues/7054)
- [Strata Issue #3508 — Pascal (sm_61) での Expert 配置バグ](https://github.com/Niko1221/Strata/issues/3508)
- [zzzprojectpage/P100-Strata-Special-Kernels (Tesla P100 で Qwen4 86〜111 tok/s 実測)](https://github.com/zzzprojectpage/P100-Strata-Special-Kernels)
- [Reddit r/P100Users — Strata P100 カーネル解説](https://www.reddit.com/r/P100Users/comments/1ycjlei/qwen4_35b_a3b_at_100_tps_decode_and_1000_tps/)
- [PC Watch — Strata 概要と SSD 配置・UI (2026-10-06)](https://pc.watch.impress.co.jp/docs/column/nishikawa/2145673.html)
- [note — Strata 起動ログ・Expert VRAM キャッシュ挙動 (2026-10-09)](https://note.com/ai_0049/n/nb3d1ab82e731)
- [Zenn — MoE オフロードと物理 RAM 16GB ページロック上限 (2026-08-26)](https://zenn.dev/kimura0314/articles/freetoken-pinned-memory-limit)
- [KTransformers Downloads (Linux Only 要件)](https://ktransformers.net/downloads)
