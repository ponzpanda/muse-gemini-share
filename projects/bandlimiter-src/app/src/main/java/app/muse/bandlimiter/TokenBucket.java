package app.muse.bandlimiter;

/** Shared token bucket. Rate in bytes/sec; rate <= 0 means unlimited. */
public final class TokenBucket {
    private volatile long rateBps = 0;
    private double tokens = 0;
    private long capacity = 0;
    private long lastRefillNs = System.nanoTime();

    public synchronized void setRateBps(long bps) {
        rateBps = bps;
        if (bps > 0) {
            // Burst capacity: ~1 second worth of the configured rate,
            // with a 32KB floor so small rates still pass page-load bursts.
            capacity = Math.max(bps, 32768);
            if (tokens > capacity) tokens = capacity;
        }
        lastRefillNs = System.nanoTime();
    }

    public long getRateBps() {
        return rateBps;
    }

    private void refillLocked() {
        long now = System.nanoTime();
        double elapsedSec = (now - lastRefillNs) / 1e9;
        lastRefillNs = now;
        if (rateBps > 0) {
            tokens = Math.min(capacity, tokens + elapsedSec * rateBps);
        }
    }

    /** Blocks until n bytes may pass. Chunks larger than capacity are let through when the bucket is full. */
    public void acquire(int n) throws InterruptedException {
        if (rateBps <= 0) return;
        while (true) {
            long waitMs;
            synchronized (this) {
                if (rateBps <= 0) return;
                refillLocked();
                if (tokens >= n || tokens >= capacity) {
                    tokens -= n;
                    return;
                }
                double deficit = n - tokens;
                waitMs = (long) Math.ceil(deficit / rateBps * 1000.0);
                if (waitMs < 1) waitMs = 1;
                if (waitMs > 100) waitMs = 100;
            }
            Thread.sleep(waitMs);
        }
    }
}
