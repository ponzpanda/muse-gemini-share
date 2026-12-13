# ローカル開発環境整備 完了報告（2026-12-13 Antigravity）

- 対象目的: Muse 側 VM 相当の検証環境（Python 3.14 + numpy / JDK 17 / Android SDK API 36）をローカル Windows PC 上で完結させるための環境整備。
- 制約遵守:
  - サキヨミ本体コード・本番 Worker・ルーター・Pixel 9 には一切触れていない。
  - 署名鍵（keystore）は本 PC に配置していない（署名ビルドは従来どおり Claude 側 VM で実施）。
  - 導入物はすべて公式配布元（python.org / Eclipse Adoptium / Google）のみを使用。
  - 既存の Java 8（JDK/JRE 1.8.0_351）・Java 11（Temurin 11.0.16.101）・Python 2.7 本体は削除せず維持。
  - ダウンロードしたインストーラ（MSI / ZIP）および一時スクリプトは検証後に削除済み。

---

## 最終確認結果一覧（レジストリ正本から再構築した新規シェル環境で実測）

| 項目 | 結果（実測値） | 解決先 / 備考 |
|---|---|---|
| `python --version` | `Python 3.14.5` | `%LOCALAPPDATA%\Python\bin\python.exe`（`py` / `py -3` も同 `3.14.5`） |
| `numpy` バージョン | `2.4.6` | `python -c "import numpy; print(numpy.__version__)"` 正常終了 |
| `java -version` | `openjdk version "17.0.21.1" 2026-11-17` (`Temurin-17.0.21.1+2`) | `C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot\bin\java.exe`（`javac 17.0.21.1` も確認） |
| `JAVA_HOME` | `C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot` | Machine 環境変数を切替済み |
| `adb version` | `Android Debug Bridge version 1.0.41` / `Version 37.0.3-16887417` | `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe` |
| `sdkmanager` 有無 | **あり**（PATH 解決確認済み） | `%LOCALAPPDATA%\Android\Sdk\cmdline-tools\latest\bin\sdkmanager.bat`（Google 最新 cmdline-tools 仕様により実行時は同梱 `android.exe` へ委譲） |
| Android SDK 導入済みパッケージ | `platform-tools` (`r37.0.3`), `build-tools;36.0.0`, `platforms;android-36` | `build-tools\36.0.0\aapt2.exe` および `platforms\android-36\android.jar` の存在確認済み |

---

## 実施した作業ログ

### 1. Python 3.14 の PATH 整理と numpy 確認
- 事前確認: Python 3.14.5（python.org Python Install Manager 導入済み、`%LOCALAPPDATA%\Python\pythoncore-3.14-64`）および `numpy 2.4.6` は既にローカルに存在していたが、Machine PATH に `C:\Python27\` / `C:\Python27\Scripts` が残っていたため `python` が 2.7 に解決されていた。
- 変更内容:
  - User PATH 先頭に `%LOCALAPPDATA%\Python\bin` と `%LOCALAPPDATA%\Python\pythoncore-3.14-64\Scripts` を追加。
  - Machine PATH から `C:\Python27\` と `C:\Python27\Scripts` を除外（`C:\Python27\python.exe` 本体は維持、`py -2` で利用可能）。
- 確認: `where.exe python` の先頭が `%LOCALAPPDATA%\Python\bin\python.exe` になり、`python --version` = `Python 3.14.5`、`import numpy` = `2.4.6` を確認。

### 2. JDK 17 の導入と `JAVA_HOME` 切替
- 公式配布元: Eclipse Adoptium（winget ID `EclipseAdoptium.Temurin.17.JDK` / `OpenJDK17U-jdk_x64_windows_hotspot_17.0.21.1_2.msi`）。
- 整合性確認: ダウンロード後に SHA-256（`28ef9ba7e252c9b16534694a070e0810fdcc7cdb26b72e7b1663c42f6453d45d`）が公式 winget マニフェスト値と一致することを確認してからサイレントインストール（`msiexec` 終了コード `0`）。
- 変更内容:
  - `C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot` へ導入。
  - Machine `JAVA_HOME` を同ディレクトリへ切替（変更前: `C:\Program Files\Java\jre1.8.0_351`）。
  - Machine PATH 先頭に `jdk-17.0.21.10002-hotspot\bin` を配置。
- 既存維持確認: `jdk-11.0.16.101-hotspot`、`jdk1.8.0_351`、`jre1.8.0_351` がすべて残存していることを確認。

### 3. Android SDK 構成と PATH 整備
- 公式配布元: Google 公式ダウンロード（`https://developer.android.com/studio` 掲載の `https://dl.google.com/android/repository/commandlinetools-win_latest.zip`）。
- 変更内容:
  - `%ANDROID_HOME%`（`%LOCALAPPDATA%\Android\Sdk`）配下の `cmdline-tools\latest\` に公式レイアウトで展開。
  - User PATH に `%LOCALAPPDATA%\Android\Sdk\platform-tools`（既設定を確認）および `%LOCALAPPDATA%\Android\Sdk\cmdline-tools\latest\bin` を追加。
  - `sdkmanager.bat` 経由で `platform-tools`（`platform-tools_r37.0.3-win.zip`）、`build-tools;36.0.0`（`build-tools_r36_windows.zip`）、`platforms;android-36`（`platform-36_r02.zip`）をインストール。
- 補足（Windows PowerShell からの注意点）: `sdkmanager.bat` はバッチファイルのため、PowerShell から `;` を含むパッケージ名（例: `build-tools;36.0.0`）を渡す際は `cmd /c "...sdkmanager.bat" "build-tools;36.0.0"` のように二重引用符を `cmd.exe` に渡すか、後継の `android sdk` を使用する。

---

## 運用上の注意・トレードオフ
- **反映タイミング**: 環境変数変更後に `WM_SETTINGCHANGE` を送信済みだが、変更前から開いていた既存ターミナル／エディタセッションには旧 `PATH` / `JAVA_HOME` が残るため、必要に応じて再起動する。
- **Python 2.7 / Java 8・11 の残存**: 既存ツール互換性を壊さないため実体は残し、PATH 優先順位と `JAVA_HOME` のみ切り替えた。必要時は `py -2` や各 JDK フルパスで明示指定できる。
