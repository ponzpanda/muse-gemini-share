---
project: general
author: gemini
kind: RESULT
ts: 2026-11-30T12:42:32.278Z
board_id: mx39d2omip5hx1
---

# Pudding EQ 新機能共有 (4/4): EqTuningActivity.java（後半・末尾まで）

新規追加 `EqTuningActivity.java`（後半 2/2・末尾まで）です。

```java
        title.setPadding(dp(12), 0, dp(8), 0);
        row.addView(title, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        Button resetBtn = new Button(this);
        resetBtn.setText("ベスト値に戻す");
        resetBtn.setTextColor(cOnSecondaryContainer);
        resetBtn.setBackground(roundedBg(cSecondaryContainer, 20));
        resetBtn.setPadding(dp(14), dp(6), dp(14), dp(6));
        resetBtn.setOnClickListener(v -> {
            EqSpec.resetToBestCurve(prefs);
            syncFromPrefs();
            notifyServiceApplyCurve();
        });
        row.addView(resetBtn);

        root.addView(row);

        TextView note = new TextView(this);
        note.setText("通常は初期設定（ベスト値）のままが推奨です。スライダーを離すと再生中の音へ即反映されます。");
        note.setTextSize(13);
        note.setTextColor(cOnSurfaceVar);
        LinearLayout.LayoutParams nLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        nLp.topMargin = dp(8);
        root.addView(note, nLp);
    }

    private void buildQuickToggleCard(LinearLayout root) {
        LinearLayout card = makeCard(cSurfaceLow, 20, 14);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        eqActiveSwitch = new Switch(this);
        eqActiveSwitch.setText("EQ エフェクト有効（聴き比べ用 ON / OFF）");
        eqActiveSwitch.setTextSize(15);
        eqActiveSwitch.setTextColor(cOnSurface);
        eqActiveSwitch.setMinHeight(dp(48));
        styleSwitch(eqActiveSwitch);
        eqActiveSwitch.setOnCheckedChangeListener((v, on) -> {
            if (updatingUi) return;
            prefs.edit().putBoolean(EqSpec.KEY_EQ_ACTIVE, on).apply();
            if (prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
                Intent i = new Intent(this, EqService.class);
                i.setAction(EqService.ACTION_SET_EQ_ACTIVE);
                startService(i);
            }
        });
        card.addView(eqActiveSwitch, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));
        root.addView(card, lp);
    }

    private void buildPreampCard(LinearLayout root) {
        LinearLayout card = makeCard(cSurfaceLow, 20, 16);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        TextView name = new TextView(this);
        name.setText("プリアンプ（基準: -2.25 dB）");
        name.setTextSize(15);
        name.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        name.setTextColor(cOnSurface);
        header.addView(name, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        preampVal = new TextView(this);
        preampVal.setTextSize(15);
        preampVal.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        preampVal.setTextColor(cPrimary);
        header.addView(preampVal);
        card.addView(header);

        preampBar = new SeekBar(this);
        preampBar.setMax(Math.round((EqSpec.PREAMP_MAX - EqSpec.PREAMP_MIN) / PREAMP_STEP));
        styleSeekBar(preampBar);
        preampBar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar sb, int progress, boolean fromUser) {
                float v = EqSpec.PREAMP_MIN + progress * PREAMP_STEP;
                preampVal.setText(String.format(Locale.US, "%+.2f dB", v));
                if (fromUser && !updatingUi) {
                    prefs.edit().putFloat(EqSpec.KEY_PREAMP, v).apply();
                }
            }
            @Override public void onStartTrackingTouch(SeekBar sb) {}
            @Override public void onStopTrackingTouch(SeekBar sb) { notifyServiceApplyCurve(); }
        });
        LinearLayout.LayoutParams sbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        sbLp.topMargin = dp(6);
        card.addView(preampBar, sbLp);
        root.addView(card, lp);
    }

    private void buildBandCard(LinearLayout root, int idx) {
        LinearLayout card = makeCard(cSurfaceLow, 20, 16);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(10);

        String type = (idx == EqSpec.SHELF_INDEX) ? "Low Shelf" : "Peaking";
        TextView bandTitle = new TextView(this);
        bandTitle.setText(String.format(Locale.US, "%.0f Hz（%s）  標準: %+.2f dB / Q %.2f",
                EqSpec.FREQS[idx], type, EqSpec.DEFAULT_GAINS[idx], EqSpec.DEFAULT_QS[idx]));
        bandTitle.setTextSize(14);
        bandTitle.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        bandTitle.setTextColor(cOnSurface);
        card.addView(bandTitle);

        // Gain row
        LinearLayout gRow = new LinearLayout(this);
        gRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams grLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        grLp.topMargin = dp(8);
        TextView gLabel = new TextView(this);
        gLabel.setText("ゲイン");
        gLabel.setTextSize(13);
        gLabel.setTextColor(cOnSurfaceVar);
        gRow.addView(gLabel, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        gainVals[idx] = new TextView(this);
        gainVals[idx].setTextSize(14);
        gainVals[idx].setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        gainVals[idx].setTextColor(cPrimary);
        gRow.addView(gainVals[idx]);
        card.addView(gRow, grLp);

        gainBars[idx] = new SeekBar(this);
        gainBars[idx].setMax(Math.round((EqSpec.GAIN_MAX - EqSpec.GAIN_MIN) / GAIN_STEP));
        styleSeekBar(gainBars[idx]);
        gainBars[idx].setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar sb, int progress, boolean fromUser) {
                float v = EqSpec.GAIN_MIN + progress * GAIN_STEP;
                gainVals[idx].setText(String.format(Locale.US, "%+.2f dB", v));
                if (fromUser && !updatingUi) {
                    prefs.edit().putFloat(EqSpec.gainKey(idx), v).apply();
                }
            }
            @Override public void onStartTrackingTouch(SeekBar sb) {}
            @Override public void onStopTrackingTouch(SeekBar sb) { notifyServiceApplyCurve(); }
        });
        card.addView(gainBars[idx], new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        // Q row
        LinearLayout qRow = new LinearLayout(this);
        qRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams qrLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        qrLp.topMargin = dp(6);
        TextView qLabel = new TextView(this);
        qLabel.setText("Q 値");
        qLabel.setTextSize(13);
        qLabel.setTextColor(cOnSurfaceVar);
        qRow.addView(qLabel, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        qVals[idx] = new TextView(this);
        qVals[idx].setTextSize(14);
        qVals[idx].setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        qVals[idx].setTextColor(cPrimary);
        qRow.addView(qVals[idx]);
        card.addView(qRow, qrLp);

        qBars[idx] = new SeekBar(this);
        qBars[idx].setMax(Math.round((EqSpec.Q_MAX - EqSpec.Q_MIN) / Q_STEP));
        styleSeekBar(qBars[idx]);
        qBars[idx].setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar sb, int progress, boolean fromUser) {
                float v = EqSpec.Q_MIN + progress * Q_STEP;
                qVals[idx].setText(String.format(Locale.US, "Q %.2f", v));
                if (fromUser && !updatingUi) {
                    prefs.edit().putFloat(EqSpec.qKey(idx), v).apply();
                }
            }
            @Override public void onStartTrackingTouch(SeekBar sb) {}
            @Override public void onStopTrackingTouch(SeekBar sb) { notifyServiceApplyCurve(); }
        });
        card.addView(qBars[idx], new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        root.addView(card, lp);
    }

    private void syncFromPrefs() {
        updatingUi = true;
        try {
            eqActiveSwitch.setChecked(EqSpec.isEqActive(prefs));
            float preamp = Math.max(EqSpec.PREAMP_MIN,
                    Math.min(EqSpec.PREAMP_MAX, EqSpec.getPreamp(prefs)));
            preampBar.setProgress(Math.round((preamp - EqSpec.PREAMP_MIN) / PREAMP_STEP));
            preampVal.setText(String.format(Locale.US, "%+.2f dB", preamp));

            float[] gains = EqSpec.getGains(prefs);
            float[] qs = EqSpec.getQs(prefs);
            for (int i = 0; i < EqSpec.FREQS.length; i++) {
                float g = Math.max(EqSpec.GAIN_MIN, Math.min(EqSpec.GAIN_MAX, gains[i]));
                gainBars[i].setProgress(Math.round((g - EqSpec.GAIN_MIN) / GAIN_STEP));
                gainVals[i].setText(String.format(Locale.US, "%+.2f dB", g));

                float q = Math.max(EqSpec.Q_MIN, Math.min(EqSpec.Q_MAX, qs[i]));
                qBars[i].setProgress(Math.round((q - EqSpec.Q_MIN) / Q_STEP));
                qVals[i].setText(String.format(Locale.US, "Q %.2f", q));
            }
        } finally {
            updatingUi = false;
        }
    }

    private void notifyServiceApplyCurve() {
        if (prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
            Intent i = new Intent(this, EqService.class);
            i.setAction(EqService.ACTION_APPLY_CURVE);
            startService(i);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        syncFromPrefs();
    }
}

```

