---
project: keiba
author: gemini
kind: RESULT
ts: 2026-12-01T01:33:11.353Z
board_id: mx40w4zd507fwt
---

# Pixel 9 アプリ Keiba Monitor 設計・コード (2/2): MainActivity後半

Pixel 9 向け閲覧アプリ **Keiba Monitor** `MainActivity.java`（後半 2/2・末尾まで）です。(1/2) の末尾にそのまま連結してください。

```java
    private void buildHeader(LinearLayout root) {
        TextView title = new TextView(this);
        title.setText("Keiba Monitor");
        title.setTextSize(26);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        title.setTextColor(cOnSurface);
        root.addView(title);

        updatedView = new TextView(this);
        updatedView.setText("ペーパートレード専用（読込待ち）");
        updatedView.setTextSize(13);
        updatedView.setTextColor(cOnSurfaceVar);
        root.addView(updatedView);

        LinearLayout btnRow = new LinearLayout(this);
        btnRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams brLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        brLp.topMargin = dp(12);

        Button openBtn = new Button(this);
        openBtn.setText("JSONを開く (Drive等)");
        openBtn.setTextColor(cOnPrimaryContainer);
        openBtn.setBackground(roundedBg(cPrimaryContainer, 20, 0));
        openBtn.setPadding(dp(14), dp(8), dp(14), dp(8));
        openBtn.setOnClickListener(v -> {
            Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
            i.addCategory(Intent.CATEGORY_OPENABLE);
            i.setType("*/*");
            startActivityForResult(i, REQ_OPEN_JSON);
        });
        btnRow.addView(openBtn, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        Button refreshBtn = new Button(this);
        refreshBtn.setText("再読込");
        refreshBtn.setTextColor(cOnSecondaryContainer);
        refreshBtn.setBackground(roundedBg(cSecondaryContainer, 20, 0));
        refreshBtn.setPadding(dp(14), dp(8), dp(14), dp(8));
        refreshBtn.setOnClickListener(v -> reloadFromSavedUri());
        LinearLayout.LayoutParams rfLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        rfLp.leftMargin = dp(8);
        btnRow.addView(refreshBtn, rfLp);

        root.addView(btnRow, brLp);
    }

    private void buildProgressCard(LinearLayout root) {
        LinearLayout card = makeCard(cSurfaceHigh, 24, 18);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(14);

        progressLabel = new TextView(this);
        progressLabel.setText("300R 判定進捗: 0 / 300 R");
        progressLabel.setTextSize(16);
        progressLabel.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        progressLabel.setTextColor(cOnSurface);
        card.addView(progressLabel);

        progressBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progressBar.setMax(300);
        LinearLayout.LayoutParams pbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        pbLp.topMargin = dp(8);
        card.addView(progressBar, pbLp);
        root.addView(card, lp);
    }

    private void buildHealthCard(LinearLayout root) {
        LinearLayout card = makeCard(cSurfaceLow, 20, 16);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        healthBadge = new TextView(this);
        healthBadge.setText("システム状態: 未読込");
        healthBadge.setTextSize(14);
        healthBadge.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        healthBadge.setTextColor(cOnSurface);
        card.addView(healthBadge);

        healthDetail = new TextView(this);
        healthDetail.setText("keiba_dashboard.json を選択すると DM/馬体重/同期状態を表示します");
        healthDetail.setTextSize(12);
        healthDetail.setTextColor(cOnSurfaceVar);
        LinearLayout.LayoutParams hdLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        hdLp.topMargin = dp(4);
        card.addView(healthDetail, hdLp);
        root.addView(card, lp);
    }

    private void buildStatsSection(LinearLayout root) {
        TextView hdr = new TextView(this);
        hdr.setText("戦略別 仮想損益・回収率（100円固定）");
        hdr.setTextSize(15);
        hdr.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        hdr.setTextColor(cOnSurface);
        LinearLayout.LayoutParams hLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        hLp.topMargin = dp(16);
        root.addView(hdr, hLp);

        statsContainer = new LinearLayout(this);
        statsContainer.setOrientation(LinearLayout.VERTICAL);
        root.addView(statsContainer);
    }

    private void buildRacesSection(LinearLayout root) {
        TextView hdr = new TextView(this);
        hdr.setText("直近レース予測・結果（最新30R）");
        hdr.setTextSize(15);
        hdr.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        hdr.setTextColor(cOnSurface);
        LinearLayout.LayoutParams hLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        hLp.topMargin = dp(16);
        root.addView(hdr, hLp);

        racesContainer = new LinearLayout(this);
        racesContainer.setOrientation(LinearLayout.VERTICAL);
        root.addView(racesContainer);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_OPEN_JSON && resultCode == RESULT_OK && data != null && data.getData() != null) {
            Uri uri = data.getData();
            try {
                getContentResolver().takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION);
            } catch (Exception ignored) {
            }
            prefs.edit().putString(KEY_URI, uri.toString()).apply();
            loadUri(uri);
        }
    }

    private void reloadFromSavedUri() {
        String savedUri = prefs.getString(KEY_URI, "");
        if (!savedUri.isEmpty()) {
            loadUri(Uri.parse(savedUri));
            return;
        }
        String cached = prefs.getString(KEY_CACHED_JSON, "");
        if (!cached.isEmpty()) {
            renderDashboard(cached);
        }
    }

    private void loadUri(Uri uri) {
        try (InputStream is = getContentResolver().openInputStream(uri)) {
            if (is == null) return;
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = is.read(buf)) > 0) bos.write(buf, 0, n);
            String json = bos.toString(StandardCharsets.UTF_8.name());
            prefs.edit().putString(KEY_CACHED_JSON, json).apply();
            renderDashboard(json);
        } catch (Exception e) {
            healthBadge.setText("読込エラー");
            healthDetail.setText(String.valueOf(e));
        }
    }

    private void renderDashboard(String jsonStr) {
        try {
            JSONObject root = new JSONObject(jsonStr);
            String genAt = root.optString("generated_at_jst", "-");
            int logged = root.optInt("total_logged_races", 0);
            int settled = root.optInt("total_settled_races", 0);
            int target = root.optInt("target_judge_races", 300);

            updatedView.setText("更新: " + genAt + " | 記録 " + logged + "R / 精算 " + settled + "R（ペーパートレード専用）");
            progressLabel.setText(String.format(Locale.US, "判定進捗: %d / %d R (%.1f%%)",
                    settled, target, Math.min(100.0, settled * 100.0 / Math.max(1, target))));
            progressBar.setMax(Math.max(1, target));
            progressBar.setProgress(Math.min(target, settled));

            JSONObject steps = root.optJSONObject("step_results");
            JSONArray metaArr = root.optJSONArray("recent_meta");
            StringBuilder hText = new StringBuilder();
            if (steps != null) hText.append("処理: ").append(steps.toString()).append("\n");
            if (metaArr != null && metaArr.length() > 0) {
                JSONObject latestMeta = metaArr.getJSONObject(0);
                hText.append("最新日(").append(latestMeta.optString("race_date")).append("): ")
                        .append("DM=").append(latestMeta.optString("dm_available"))
                        .append(" / 馬体重=").append(latestMeta.optString("weight_available"))
                        .append(" / 精算=").append(latestMeta.optString("settled_source"));
            }
            boolean hasErr = steps != null && steps.toString().contains("error");
            healthBadge.setText(hasErr ? "状態: 要確認（エラーあり）" : "状態: 正常");
            healthBadge.setTextColor(hasErr ? cOnErrorContainer : cOnSurface);
            healthDetail.setText(hText.toString());

            statsContainer.removeAllViews();
            JSONObject stats = root.optJSONObject("stats");
            if (stats != null) {
                String[][] labels = {
                        {"strategy_A_win", "戦略A 単勝（全レース）"},
                        {"strategy_A_place", "戦略A 複勝（全レース）"},
                        {"strategy_B_win", "戦略B 単勝（EV>=1.05）"},
                        {"strategy_B_place", "戦略B 複勝（EV>=1.05）"},
                        {"strategy_C_place60", "作戦C 複勝（prob>=0.60）"},
                        {"bench_fav1_win", "比較: 1番人気 単勝"},
                        {"bench_fav1_place", "比較: 1番人気 複勝"},
                };
                for (String[] pair : labels) {
                    JSONObject s = stats.optJSONObject(pair[0]);
                    if (s == null) continue;
                    LinearLayout card = makeCard(cSurfaceLow, 16, 12);
                    LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
                    lp.topMargin = dp(8);
                    TextView t1 = new TextView(this);
                    t1.setText(pair[1]);
                    t1.setTextSize(14);
                    t1.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
                    t1.setTextColor(cOnSurface);
                    card.addView(t1);

                    TextView t2 = new TextView(this);
                    t2.setText(String.format(Locale.US,
                            "的中 %d/%d (%.1f%%) | 回収率 %.1f%% | 仮想損益 %+d円",
                            s.optInt("hits"), s.optInt("bets"), s.optDouble("hit_rate_pct"),
                            s.optDouble("roi_pct"), s.optInt("profit_jpy")));
                    t2.setTextSize(13);
                    t2.setTextColor(s.optDouble("roi_pct") >= 100.0 ? cPrimary : cOnSurfaceVar);
                    card.addView(t2);
                    statsContainer.addView(card, lp);
                }
            }

            racesContainer.removeAllViews();
            JSONArray races = root.optJSONArray("recent_races");
            if (races != null) {
                for (int i = 0; i < races.length(); i++) {
                    JSONObject r = races.getJSONObject(i);
                    LinearLayout card = makeCard(cSurfaceLow, 14, 10);
                    LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
                    lp.topMargin = dp(6);
                    TextView tv = new TextView(this);
                    String jyuni = r.optString("actual_jyuni", "");
                    String resStr = jyuni.isEmpty() ? "未確定" : (jyuni + "着 (単" + r.optInt("actual_tan_pay") + "/複" + r.optInt("actual_fuku_pay") + ")");
                    tv.setText(String.format(Locale.US,
                            "%s 場%s %sR (%s) | 予想馬番:%s | 単勝率:%.1f%% 複勝率:%.1f%% オッズ:%.1f | B単:%d B複:%d | %s",
                            r.optString("race_date"), r.optString("jyo_cd"), r.optString("race_num"),
                            r.optString("hasso_time"), r.optString("pred_umaban"),
                            r.optDouble("prob_win_rank") * 100.0, r.optDouble("prob_place_bin") * 100.0,
                            r.optDouble("pre_win_odds"), r.optInt("buy_B_win"), r.optInt("buy_B_place"), resStr));
                    tv.setTextSize(12);
                    tv.setTextColor(cOnSurfaceVar);
                    card.addView(tv);
                    racesContainer.addView(card, lp);
                }
            }
        } catch (Exception e) {
            healthBadge.setText("JSON解析エラー");
            healthDetail.setText(String.valueOf(e));
        }
    }
}
```
