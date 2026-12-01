---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:48.937731Z
board_id: 2026-12-01T05:44:48.937731Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (2/18) README.md


----- FILE: /home/hatch/workspace/sf6-coaching-video/README.md -----
# SF6 動画コーチング環境（2026-11-20 構築）

## 目的と分担
- Gemini = 「目」：動画を通しで見て、タイムスタンプ付きイベントログを作る（知識が古いので検出役に徹する）
- Muse = 「検証とコーチング」：要所フレームを自分の目で確認し、保管庫・最新情報で裏取りして、レベルマップ／配分・読みの観点で指導。チェックシートで習慣を追跡
- ffmpeg（VM）= 下処理：区切り検出、圧縮、フレーム抽出

## 録画（PC 側、OBS 32.2.1）
- プロファイル「SF6コーチング」を新規作成し、アクティブに設定済み（user.ini のバックアップ：user.ini.bak-20261120）。従来プロファイル「無題」は無傷で残置（プロファイルメニューで切替可能）
- シーンコレクションは従来の「無題」を共用（ゲームキャプチャ：StreetFighter6.exe、ウィンドウ指定、音声キャプチャあり）
- 設定：1080p60、NVENC HEVC、CQP 23、preset p6、multipass fullres、keyint 2s、MP4 単一ファイル、音声 AAC 192kbps
- 保存先：D:\スト6リプレイ保存場所\コーチング\（ファイル名は日時）
- 録画開始/停止ホットキー：F12 トグル（従来プロファイルから継承）
- 従来プロファイル（保存用）：CQP 15 / MKV+自動リミックスで約 110 Mbps（6 分半で 5.4 GB ×2 ファイル）。コーチング用はその約 1/5 のサイズ（3 分で約 300〜550 MB 想定）

## ユーザー側の手順
1. SF6 のリプレイ再生で「入力表示」を ON にする（読み取り精度の要）
2. OBS を起動（プロファイルは SF6コーチング が選択済みのはず）
3. F12 で録画開始 → リプレイ再生 → F12 で停止。1 試合 1 ファイル
4. できた MP4 を Google Drive の専用フォルダへ（受け渡し経路は X アーカイブと同じ）

## 解析パイプライン（VM 側）
- Gemini 動画対応（2026-11-20 完成）：~/workspace/custom-connectors/custom.gemini/bin/gemini_video.py
  - 使い方：`gemini_video.py [--model M] [--keep] FILE PROMPT`（既定モデル gemini-3-flash-preview。gemini-2.5-flash はこのキーで提供終了）
  - Files API（resumable upload、8MiB チャンク必須）→ ACTIVE 待ち → generateContent。アップロード後ファイルは自動削除
  - 実測：短いクリップで通し約 24 秒。3 分 1080p の実リプレイはアップロード 3〜6 分見込み
  - 注意：モデルの言う長さ・タイムスタンプは 1fps サンプリングのため約 1 秒短い（±1 秒の精度で扱う）
- プロンプトの観点はレベルマップ＋現在の練習焦点（画面端フーリガン 2 択、対空の幅、低いストライク、配分/読み）から組む
- 結果は保管庫ルールでノート化し、チェックシートで推移を追う

## 注意
- Gemini は無料枠：1 日数試合ペースまで
- 配信のリアルタイム視聴は不可。VOD（YouTube/Twitch アーカイブ）はダウンロードして解析可能

