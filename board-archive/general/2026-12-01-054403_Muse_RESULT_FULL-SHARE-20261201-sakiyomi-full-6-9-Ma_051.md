---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:03.245687Z
board_id: 2026-12-01T05:44:03.245687Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sakiyomi-full (6/9) MainActivity.java

        uiHandler.post(this::refreshRoundAndReeval);
    }

    @Override
    public void onStatus(String status) {
        uiHandler.post(() -> statusConnView.setText(status));
    }

    @Override
    public void onError(String message) {
        uiHandler.post(() -> statusConnView.setText(message));
    }

    private void refreshRoundAndReeval() {
        long now = System.currentTimeMillis();
        ModelEngine.RoundInfo rd = ModelEngine.computeRound(now);
        if (!rd.deadlineStr.equals(trackedDeadline)) {
            trackedDeadline = rd.deadlineStr;
            bestTierThisRound = 0;
            alertedDirThisRound = "";
            cancelCheckedThisRound = false;
            cancelBannerView.setVisibility(View.GONE);
            slotEffectView.skip();
        }

        roundHeaderView.setText(rd.deadlineStr + "締切 / " + rd.judgeStr + "判定");
        countdownView.setText(String.format(Locale.US, "残 %02d:%02d",
                rd.secondsToDeadline / 60, rd.secondsToDeadline % 60));
        countdownView.setTextColor(rd.secondsToDeadline <= 25 ? 0xFFFBBF24 : 0xFF38BDF8);

        if (latestCandles == null || latestCandles.size() < 65) return;
        ModelEngine.Prediction pred = ModelEngine.analyze(latestCandles, latestSource, now);
        this.latestPred = pred;

        boolean isUp = "UP".equals(pred.direction);
        int mainColor = isUp ? 0xFF34D399 : 0xFFFB7185;
        dirView.setText(isUp ? "↑ UP 上がる" : "↓ DOWN 下がる");
        dirView.setTextColor(mainColor);
        probView.setText(String.format(Locale.US, "%.1f%%", pred.winProbPct));
        probView.setTextColor(mainColor);
        priceView.setText(String.format(Locale.US, "$%,.2f", pred.price));
        detailView.setText(pred.summary + "\nソース: " + pred.source);

        if (pred.tier >= 1) {
            int bg = isUp ? 0xFF052E22 : 0xFF33050F;
            int border = pred.tier >= 3 ? 0xFFFBBF24 : mainColor;
            heroCard.setBackground(roundedBg(bg, 24, border));
            String[] labels = {"", "Tier 1 通常当たり", "Tier 2 当たり強め", "Tier 3 大当たり★", "Tier 4 確変プレミアム★★"};
            tierBadgeView.setText(labels[pred.tier]);
            tierBadgeView.setTextColor(pred.tier >= 3 ? 0xFF0F172A : Color.WHITE);
            tierBadgeView.setBackground(roundedBg(pred.tier >= 3 ? 0xFFFBBF24 : mainColor, 16, 0));

            if (pred.tier > bestTierThisRound || !pred.direction.equals(alertedDirThisRound)) {
                bestTierThisRound = pred.tier;
                alertedDirThisRound = pred.direction;
                triggerHapticsAndSound(pred.tier);
                slotEffectView.playHit(pred.tier, pred.direction, pred.winProbPct);
                postLocalNotification(
                        rd.deadlineStr + "締切 / " + rd.judgeStr + "判定",
                        (isUp ? "↑ UP " : "↓ DOWN ") + String.format(Locale.US, "%.1f%% (%s)", pred.winProbPct, labels[pred.tier]));
            }
        } else {
            heroCard.setBackground(roundedBg(0xFF111827, 24, 0xFF1E293B));
            tierBadgeView.setText(pred.highVolRegime ? "高ボラ抑制中 (様子見)" : "様子見 (55%未満)");
            tierBadgeView.setTextColor(0xFFCBD5E1);
            tierBadgeView.setBackground(roundedBg(0xFF1E293B, 16, 0xFF334155));
        }

        // 20s-before-deadline re-evaluation ("かけないで" check)
        if (bestTierThisRound >= 1 && !cancelCheckedThisRound && rd.secondsToDeadline <= 20 && rd.secondsToDeadline >= 1) {
            cancelCheckedThisRound = true;
            boolean flippedStrong = !pred.direction.equals(alertedDirThisRound) && pred.winProbPct >= 54.0;
            boolean droppedLow = pred.winProbPct < 52.5;
            if (flippedStrong || droppedLow) {
                String msg = flippedStrong
                        ? String.format(Locale.US, "✕ かけないで: %s %.1f%% へ逆転", pred.direction, pred.winProbPct)
                        : String.format(Locale.US, "✕ かけないで: %.1f%% まで低下", pred.winProbPct);
                cancelBannerView.setText(msg);
                cancelBannerView.setVisibility(View.VISIBLE);
                triggerCancelFeedback();
                slotEffectView.playCancelWarning(msg);
                postLocalNotification(rd.deadlineStr + "締切 警告", msg);
            }
        }
    }

    private void triggerHapticsAndSound(int tier) {
        if (prefs.getBoolean(KEY_VIB, true)) {
            Vibrator vib = getVibrator();
            if (vib != null && vib.hasVibrator()) {
                long[] pat = tier >= 3 ? new long[]{0, 80, 60, 120, 60, 200} : new long[]{0, 100, 60, 100};
                vib.vibrate(VibrationEffect.createWaveform(pat, -1));
            }
        }
        if (prefs.getBoolean(KEY_SOUND, true)) {
            try {
                ToneGenerator tg = new ToneGenerator(AudioManager.STREAM_NOTIFICATION, 85);
                tg.startTone(tier >= 3 ? ToneGenerator.TONE_PROP_BEEP2 : ToneGenerator.TONE_PROP_ACK, 260);
                uiHandler.postDelayed(tg::release, 600);
            } catch (Exception ignored) {}
        }
    }

    private void triggerCancelFeedback() {
        if (prefs.getBoolean(KEY_VIB, true)) {
            Vibrator vib = getVibrator();
            if (vib != null && vib.hasVibrator()) {
                vib.vibrate(VibrationEffect.createOneShot(320, VibrationEffect.DEFAULT_AMPLITUDE));
            }
        }
        if (prefs.getBoolean(KEY_SOUND, true)) {
            try {
                ToneGenerator tg = new ToneGenerator(AudioManager.STREAM_NOTIFICATION, 85);
                tg.startTone(ToneGenerator.TONE_PROP_NACK, 300);
                uiHandler.postDelayed(tg::release, 600);
            } catch (Exception ignored) {}
        }
    }

    private Vibrator getVibrator() {
        if (Build.VERSION.SDK_INT >= 31) {
            VibratorManager vm = (VibratorManager) getSystemService(VIBRATOR_MANAGER_SERVICE);
            return vm != null ? vm.getDefaultVibrator() : null;
        }
        return (Vibrator) getSystemService(VIBRATOR_SERVICE);
    }

    private void createNotificationChannel() {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) {
            NotificationChannel ch = new NotificationChannel(
                    CHANNEL_ID, "サキヨミ予測アラート", NotificationManager.IMPORTANCE_HIGH);
            nm.createNotificationChannel(ch);
        }
    }

    private void postLocalNotification(String title, String body) {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm == null) return;
        Notification n = new Notification.Builder(this, CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle(title)
                .setContentText(body)
                .setAutoCancel(true)
                .build();
        nm.notify((int) (System.currentTimeMillis() & 0x7FFF), n);
    }
}

