package app.muse.sakiyomi;

import android.animation.Animator;
import android.animation.AnimatorListenerAdapter;
import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.view.MotionEvent;
import android.view.View;
import android.view.animation.DecelerateInterpolator;

import java.util.Random;

/**
 * Custom Canvas slot-machine hit animation view.
 * Tiers:
 *   1 (55%+): 通常当たり (Emerald/Rose glow)
 *   2 (56%+): 当たり強め (Cyan/Magenta flash)
 *   3 (57%+): 大当たり (Gold burst + particles)
 *   4 (58%+): 確変プレミアム (Rainbow/Gold aura + heavy particles)
 *  -1       : かけないで警告 (Dark red warning banner, reels stopped)
 * Tap anywhere to skip immediately so deadline visibility is never blocked.
 */
public class SlotEffectView extends View {

    private static final String[] SYMBOLS_UP = {"↑ UP", "★777★", "上昇!!", "WIN", "BTC↑"};
    private static final String[] SYMBOLS_DOWN = {"↓ DOWN", "★777★", "下落!!", "WIN", "BTC↓"};

    private final Paint bgPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint reelPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint borderPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint subPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint particlePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF rect = new RectF();
    private final Random rng = new Random();

    private ValueAnimator animator;
    private LinearGradient cachedReelGradient;
    private int cachedGradH = -1;
    private float progress = 0f;
    private int currentTier = 0;
    private String direction = "UP";
    private String probLabel = "55.0%";
    private String tierLabel = "";
    private boolean active = false;

    private static final int PARTICLE_COUNT = 32;
    private final float[] px = new float[PARTICLE_COUNT];
    private final float[] py = new float[PARTICLE_COUNT];
    private final float[] pvx = new float[PARTICLE_COUNT];
    private final float[] pvy = new float[PARTICLE_COUNT];
    private final int[] pColor = new int[PARTICLE_COUNT];

    public SlotEffectView(Context context) {
        super(context);
        setVisibility(GONE);
        textPaint.setTextAlign(Paint.Align.CENTER);
        textPaint.setTypeface(Typeface.create("sans-serif-black", Typeface.BOLD));
        subPaint.setTextAlign(Paint.Align.CENTER);
        subPaint.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        borderPaint.setStyle(Paint.Style.STROKE);
    }

    private void cancelAnimator() {
        if (animator != null) {
            animator.removeAllUpdateListeners();
            animator.removeAllListeners();
            animator.cancel();
            animator = null;
        }
    }

    public void playHit(int tier, String dir, double winProbPct) {
        cancelAnimator();
        this.currentTier = tier;
        this.direction = dir;
        this.probLabel = String.format(java.util.Locale.US, "%.1f%%", winProbPct);
        switch (tier) {
            case 4: this.tierLabel = "★ 金 (賭け推奨) ★"; break;
            case 3: this.tierLabel = "★ 大当たり (Tier 3) ★"; break;
            case 2: this.tierLabel = "当たり強め (Tier 2)"; break;
            default: this.tierLabel = "★ 金 (賭け推奨) ★"; break;
        }
        initParticles(tier);
        startAnim(tier >= 3 ? 2400 : 1700);
    }

    public void playCancelWarning(String reason) {
        cancelAnimator();
        this.currentTier = -1;
        this.tierLabel = reason;
        startAnim(2200);
    }

    public void skip() {
        cancelAnimator();
        active = false;
        setVisibility(GONE);
    }

    @Override
    protected void onDetachedFromWindow() {
        skip();
        super.onDetachedFromWindow();
    }

    private void initParticles(int tier) {
        int[] palette = new int[]{0xFFFFD700, 0xFFFACC15, 0xFFFDE047, 0xFFFBBF24, 0xFFFFFFFF};
        for (int i = 0; i < PARTICLE_COUNT; i++) {
            px[i] = 0.5f;
            py[i] = 0.45f;
            double angle = rng.nextDouble() * Math.PI * 2.0;
            float speed = 0.25f + rng.nextFloat() * 0.65f;
            pvx[i] = (float) (Math.cos(angle) * speed);
            pvy[i] = (float) (Math.sin(angle) * speed);
            pColor[i] = palette[i % palette.length];
        }
    }

    private void startAnim(long durationMs) {
        active = true;
        progress = 0f;
        setVisibility(VISIBLE);
        animator = ValueAnimator.ofFloat(0f, 1f);
        animator.setDuration(durationMs);
        animator.setInterpolator(new DecelerateInterpolator());
        animator.addUpdateListener(a -> {
            progress = (float) a.getAnimatedValue();
            invalidate();
        });
        animator.addListener(new AnimatorListenerAdapter() {
            @Override
            public void onAnimationEnd(Animator animation) {
                active = false;
                setVisibility(GONE);
            }
        });
        animator.start();
    }

    @Override
    public boolean onTouchEvent(MotionEvent event) {
        if (active && event.getAction() == MotionEvent.ACTION_DOWN) {
            skip();
            return true;
        }
        return super.onTouchEvent(event);
    }

    @Override
    protected void onDraw(Canvas canvas) {
        if (!active) return;
        int w = getWidth();
        int h = getHeight();
        if (w <= 0 || h <= 0) return;

        float fadeAlpha = progress > 0.85f ? (1f - progress) / 0.15f : 1f;
        int alphaBg = Math.round(170 * fadeAlpha);

        if (currentTier == -1) {
            bgPaint.setColor(Color.argb(alphaBg, 60, 10, 15));
            canvas.drawRect(0, 0, w, h, bgPaint);

            rect.set(w * 0.08f, h * 0.25f, w * 0.92f, h * 0.75f);
            reelPaint.setColor(Color.argb(Math.round(240 * fadeAlpha), 35, 12, 16));
            canvas.drawRoundRect(rect, 36f, 36f, reelPaint);

            borderPaint.setStrokeWidth(6f);
            borderPaint.setColor(Color.argb(Math.round(255 * fadeAlpha), 248, 113, 113));
            canvas.drawRoundRect(rect, 36f, 36f, borderPaint);

            textPaint.setTextSize(w * 0.085f);
            textPaint.setColor(Color.argb(Math.round(255 * fadeAlpha), 254, 202, 202));
            canvas.drawText("✕ かけないで ✕", w * 0.5f, h * 0.46f, textPaint);

            subPaint.setTextSize(w * 0.042f);
            subPaint.setColor(Color.argb(Math.round(255 * fadeAlpha), 252, 165, 165));
            canvas.drawText(tierLabel, w * 0.5f, h * 0.58f, subPaint);

            subPaint.setTextSize(w * 0.032f);
            subPaint.setColor(Color.argb(Math.round(200 * fadeAlpha), 203, 213, 225));
            canvas.drawText("タップで即スキップ", w * 0.5f, h * 0.70f, subPaint);
            return;
        }

        // Hit animation
        int accent = 0xFFFFD700;
        float flash = progress < 0.25f ? (float) Math.sin(progress / 0.25f * Math.PI) : 0f;
        bgPaint.setColor(Color.argb(alphaBg,
                Math.round(10 + 40 * flash),
                Math.round(15 + 30 * flash),
                Math.round(28 + 10 * flash)));
        canvas.drawRect(0, 0, w, h, bgPaint);

        // Banner
        subPaint.setTextSize(w * 0.048f);
        subPaint.setColor(accent);
        subPaint.setAlpha(Math.round(255 * fadeAlpha));
        canvas.drawText(tierLabel, w * 0.5f, h * 0.22f, subPaint);

        // 3 Reels
        float boxW = w * 0.26f;
        float boxH = h * 0.34f;
        float gap = w * 0.03f;
        float startX = (w - (boxW * 3 + gap * 2)) / 2f;
        float topY = h * 0.28f;

        String[] finals = {
                "UP".equals(direction) ? "↑ UP" : "↓ DOWN",
                probLabel,
                currentTier >= 4 ? "777★" : (currentTier == 3 ? "BIG!" : "HIT!")
        };
        float[] stopAt = {0.32f, 0.52f, 0.72f};
        String[] pool = "UP".equals(direction) ? SYMBOLS_UP : SYMBOLS_DOWN;

        if (cachedReelGradient == null || cachedGradH != h) {
            cachedGradH = h;
            cachedReelGradient = new LinearGradient(0f, topY, 0f, topY + boxH,
                    0xFF0F172A, 0xFF1E293B, Shader.TileMode.CLAMP);
        }

        for (int r = 0; r < 3; r++) {
            float left = startX + r * (boxW + gap);
            rect.set(left, topY, left + boxW, topY + boxH);
            reelPaint.setShader(cachedReelGradient);
            reelPaint.setAlpha(Math.round(245 * fadeAlpha));
            canvas.drawRoundRect(rect, 24f, 24f, reelPaint);
            reelPaint.setShader(null);

            boolean stopped = progress >= stopAt[r];
            borderPaint.setStrokeWidth(stopped ? 6f : 3f);
            borderPaint.setColor(stopped ? accent : 0xFF475569);
            borderPaint.setAlpha(Math.round(255 * fadeAlpha));
            canvas.drawRoundRect(rect, 24f, 24f, borderPaint);

            String label;
            if (stopped) {
                label = finals[r];
            } else {
                int idx = ((int) (progress * 35) + r * 2) % pool.length;
                label = pool[idx];
            }
            textPaint.setTextSize(w * (r == 1 ? 0.056f : 0.052f));
            textPaint.setColor(stopped ? (r == 2 ? accent : Color.WHITE) : 0xFF94A3B8);
            textPaint.setAlpha(Math.round(255 * fadeAlpha));
            canvas.drawText(label, left + boxW * 0.5f, topY + boxH * 0.58f, textPaint);
        }

        // Particles for Tier >= 2 after reels lock
        if (currentTier >= 2 && progress > 0.35f) {
            float pt = progress - 0.35f;
            int pCount = currentTier >= 3 ? PARTICLE_COUNT : 14;
            for (int i = 0; i < pCount; i++) {
                float cx = (px[i] + pvx[i] * pt) * w;
                float cy = (py[i] + pvy[i] * pt + 0.35f * pt * pt) * h;
                particlePaint.setColor(pColor[i]);
                particlePaint.setAlpha(Math.round(220 * fadeAlpha));
                canvas.drawCircle(cx, cy, currentTier >= 4 ? 10f : 7f, particlePaint);
            }
        }

        subPaint.setTextSize(w * 0.032f);
        subPaint.setColor(Color.argb(Math.round(200 * fadeAlpha), 203, 213, 225));
        canvas.drawText("タップで即スキップ", w * 0.5f, h * 0.72f, subPaint);
    }
}
