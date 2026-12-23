# 範囲スクショ Brave拡張（2026-12-23 共有開始）

## 概要
ドラッグで範囲を選択し、表示中のページを PNG でクリップボードへコピー、またはファイル保存する最小構成の Brave / Chromium 拡張機能。外部通信なし。
- 操作：右クリック「範囲スクショを開始」/ ツールバーアイコン / Alt+Shift+S。Enter・C=コピー、S=保存、Esc=キャンセル。選択範囲の移動・四隅リサイズ可。
- 制限：表示範囲のみ（スクロール撮影未対応）。ブラウザ内部ページでは動作しない。
- 権限：activeTab / scripting / clipboardWrite / contextMenus のみ。全サイト常時アクセスは要求しない。
- ソース：projects/brave-screenshot-src/（background.js 2.4KB、content.js 14.3KB、manifest.json、README.md）。外部URL・fetch類が無いことは Muse が grep で確認済み。
- 状態：D588/V 移行棚卸しでは「記録受け皿、ビルド検証委任、実機確認はユーザー待ち」。
