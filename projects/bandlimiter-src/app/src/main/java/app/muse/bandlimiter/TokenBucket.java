package app.muse.bandlimiter;

import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.locks.LockSupport;
import java.util.concurrent.locks.ReentrantLock;

/**
 * Reservation-based FIFO GCRA pacer / token bucket.
 * Rate in bytes/sec; rate <= 0 means unlimited.
 *
 * Acquirers reserve their send timestamp under a short fair lock and sleep
 * outside the lock, eliminating large-chunk starvation and thundering-herd polling.
 *
 * Supports explicit configurable burst capacity (e.g. 256-512 KB for UI bursts),
 * bounded-queue pacing (acquireWithWaitCap) for smooth 240p playback, and lock-free
 * burst consumption / depletion / wait-cap telemetry counters.
 */
public final class TokenBucket {
    public static final long MIN_BURST_BYTES = 16384L;
    public static final long MAX_BURST_BYTES = 2L * 1024L * 1024L;
    public static final double BURST_SECONDS = 0.5;

    private static final long NANOS_PER_SECOND = 1_000_000_000L;
    private static final long WAIT_CAP_BACKOFF_MIN_NS = 5_000_000L;  // 5ms
    private static final long WAIT_CAP_BACKOFF_MAX_NS = 30_000_000L; // 30ms

    public interface Clock {
        long nanoTime();

        void sleepNanos(long nanos) throws InterruptedException;
    }

    private static final Clock SYSTEM_CLOCK = new Clock() {
        @Override
        public long nanoTime() {
            return System.nanoTime();
        }

        @Override
        public void sleepNanos(long nanos) throws InterruptedException {
            if (nanos <= 0L) {
                return;
            }
            LockSupport.parkNanos(nanos);
            if (Thread.interrupted()) {
                throw new InterruptedException();
            }
        }
    };

    private final Clock clock;
    private final ReentrantLock lock = new ReentrantLock(true);
    private final Set<Thread> waiters = ConcurrentHashMap.newKeySet();

    private final AtomicLong burstConsumedBytes = new AtomicLong();
    private final AtomicLong burstDepletions = new AtomicLong();
    private final AtomicLong waitCapHits = new AtomicLong();

    private volatile long rateBps;
    private volatile long customBurstBytes; // 0 = auto 0.5s burst, >0 = explicit burst cap
    private volatile boolean closed;

    // Guarded by lock
    private boolean initialized;
    private long nextFreeNs;
    private boolean depleted;

    public TokenBucket() {
        this(0L, SYSTEM_CLOCK);
    }

    public TokenBucket(long bytesPerSec) {
        this(bytesPerSec, SYSTEM_CLOCK);
    }

    public TokenBucket(long bytesPerSec, Clock clock) {
        if (clock == null) {
            throw new NullPointerException("clock must not be null");
        }
        this.clock = clock;
        this.rateBps = Math.max(0L, bytesPerSec);
    }

    /**
     * Sets an explicit burst capacity in bytes (<= 0 reverts to automatic 0.5s burst).
     * Clamps any existing banked credit to the new burst cap smoothly.
     */
    public void setBurstBytes(long burstBytes) {
        long clamped = clampCustomBurstBytes(burstBytes);
        lock.lock();
        try {
            this.customBurstBytes = clamped;
            long bps = this.rateBps;
            if (bps > 0L && initialized) {
                long now = clock.nanoTime();
                long newBurstBytes = effectiveBurstBytes(bps, clamped);
                long newBurstNs = bytesToNanos(newBurstBytes, bps);
                long minNextFreeNs = now - newBurstNs;
                if (nextFreeNs - minNextFreeNs < 0L) {
                    nextFreeNs = minNextFreeNs;
                }
            }
        } finally {
            lock.unlock();
        }
    }

    /**
     * Updates the pacing rate smoothly, preserving banked credits or queued reservations
     * without discarding elapsed tokens or introducing negative debt.
     */
    public void setRateBps(long bytesPerSec) {
        long newRate = Math.max(0L, bytesPerSec);
        boolean wakeAll = false;
        lock.lock();
        try {
            long oldRate = this.rateBps;
            if (newRate == oldRate) {
                return;
            }
            if (newRate == 0L) {
                this.rateBps = 0L;
                this.initialized = false;
                this.nextFreeNs = 0L;
                this.depleted = false;
                wakeAll = true;
            } else if (oldRate == 0L || !initialized) {
                this.rateBps = newRate;
                this.initialized = false;
            } else {
                long now = clock.nanoTime();
                long custom = this.customBurstBytes;
                long oldBurstBytes = effectiveBurstBytes(oldRate, custom);
                long oldBurstNs = bytesToNanos(oldBurstBytes, oldRate);
                long newBurstBytes = effectiveBurstBytes(newRate, custom);
                long diffNs = now - nextFreeNs;
                if (diffNs >= 0L) {
                    long creditNs = Math.min(diffNs, oldBurstNs);
                    double creditBytes = ((double) creditNs * (double) oldRate) / (double) NANOS_PER_SECOND;
                    if (creditBytes > (double) newBurstBytes) {
                        creditBytes = (double) newBurstBytes;
                    }
                    long newCreditNs = (long) Math.floor(
                            (creditBytes * (double) NANOS_PER_SECOND) / (double) newRate);
                    nextFreeNs = now - newCreditNs;
                } else {
                    long pendingNs = nextFreeNs - now;
                    double pendingBytes = ((double) pendingNs * (double) oldRate) / (double) NANOS_PER_SECOND;
                    double maxPendingBytes = 2.0 * (double) newBurstBytes;
                    if (pendingBytes > maxPendingBytes) {
                        pendingBytes = maxPendingBytes;
                    }
                    long newPendingNs = (long) Math.ceil(
                            (pendingBytes * (double) NANOS_PER_SECOND) / (double) newRate);
                    nextFreeNs = now + newPendingNs;
                }
                this.rateBps = newRate;
            }
        } finally {
            lock.unlock();
        }
        if (wakeAll) {
            unparkAll();
        }
    }

    public long getRateBps() {
        return rateBps;
    }

    public long getBurstBytes() {
        return effectiveBurstBytes(rateBps, customBurstBytes);
    }

    public long getBurstConsumedBytes() {
        return burstConsumedBytes.get();
    }

    public long getBurstDepletions() {
        return burstDepletions.get();
    }

    public long getWaitCapHits() {
        return waitCapHits.get();
    }

    public void resetStats() {
        lock.lock();
        try {
            depleted = false;
        } finally {
            lock.unlock();
        }
        burstConsumedBytes.set(0L);
        burstDepletions.set(0L);
        waitCapHits.set(0L);
    }

    /**
     * Reserves and waits until {@code bytes} may be transmitted.
     * Immediately throws {@link InterruptedException} if closed or interrupted.
     */
    public void acquire(int bytes) throws InterruptedException {
        reserveAndWait(bytes, 0L, false, 0L);
    }

    /**
     * Reserves and waits for {@code bytes} while capping scheduled queue lookahead
     * to {@code maxQueueWaitNs}. When the bucket is already depleted and adding
     * this chunk would exceed {@code maxQueueWaitNs}, backs off briefly without
     * advancing {@code nextFreeNs} and retries. Average rate stays strictly exact
     * while preventing multi-flow TCP queues from starving/dropping UDP packets.
     */
    public void acquireWithWaitCap(int bytes, long maxQueueWaitNs) throws InterruptedException {
        reserveAndWait(bytes, 0L, false, Math.max(0L, maxQueueWaitNs));
    }

    /**
     * Attempts to reserve {@code bytes} only if the required wait does not exceed {@code maxWaitNs}.
     * If the wait would exceed {@code maxWaitNs}, returns {@code false} immediately without
     * advancing the reservation state (early drop).
     */
    public boolean tryAcquireWithMaxWait(int bytes, long maxWaitNs) throws InterruptedException {
        return reserveAndWait(bytes, maxWaitNs, true, 0L);
    }

    /**
     * Closes the bucket, waking all waiting threads and causing all current and subsequent
     * acquisitions to throw {@link InterruptedException}.
     */
    public void close() {
        lock.lock();
        try {
            closed = true;
        } finally {
            lock.unlock();
        }
        unparkAll();
    }

    /**
     * Resets closed status and burst state while preserving the configured rate and burst cap.
     */
    public void reset() {
        lock.lock();
        try {
            closed = false;
            initialized = false;
            nextFreeNs = 0L;
            depleted = false;
        } finally {
            lock.unlock();
        }
    }

    private boolean reserveAndWait(int bytes, long maxWaitNs, boolean boundedDrop, long maxQueueWaitNs)
            throws InterruptedException {
        if (closed) {
            throw new InterruptedException("TokenBucket closed");
        }
        if (Thread.interrupted()) {
            throw new InterruptedException();
        }
        if (bytes <= 0) {
            return !boundedDrop || maxWaitNs >= 0L;
        }
        if (boundedDrop && maxWaitNs < 0L) {
            return false;
        }
        if (rateBps <= 0L) {
            return true;
        }

        while (true) {
            final long targetNs;
            final long initialWaitNs;
            long retryBackoffNs = 0L;

            lock.lockInterruptibly();
            try {
                if (closed) {
                    throw new InterruptedException("TokenBucket closed");
                }
                long bps = this.rateBps;
                if (bps <= 0L) {
                    return true;
                }
                long now = clock.nanoTime();
                long burstBytes = effectiveBurstBytes(bps, this.customBurstBytes);
                long burstNs = bytesToNanos(burstBytes, bps);
                if (!initialized) {
                    nextFreeNs = now - burstNs;
                    initialized = true;
                }
                long minNextFreeNs = now - burstNs;
                long startNs = (nextFreeNs - minNextFreeNs < 0L) ? minNextFreeNs : nextFreeNs;
                long costNs = bytesToNanos(bytes, bps);
                long candidateNextFreeNs = startNs + costNs;
                long diffNs = candidateNextFreeNs - now;
                long neededWaitNs = (diffNs > 0L) ? diffNs : 0L;

                if (boundedDrop && neededWaitNs > maxWaitNs) {
                    return false;
                }

                boolean alreadyDepleted = (startNs - now) > 0L;
                if (!boundedDrop && maxQueueWaitNs > 0L && neededWaitNs > maxQueueWaitNs && alreadyDepleted) {
                    waitCapHits.incrementAndGet();
                    long excess = neededWaitNs - maxQueueWaitNs;
                    if (excess < WAIT_CAP_BACKOFF_MIN_NS) {
                        retryBackoffNs = WAIT_CAP_BACKOFF_MIN_NS;
                    } else if (excess > WAIT_CAP_BACKOFF_MAX_NS) {
                        retryBackoffNs = WAIT_CAP_BACKOFF_MAX_NS;
                    } else {
                        retryBackoffNs = excess;
                    }
                    targetNs = now + retryBackoffNs;
                    initialWaitNs = retryBackoffNs;
                } else {
                    recordReservationTelemetry(now, startNs, neededWaitNs, bytes, bps);
                    nextFreeNs = candidateNextFreeNs;
                    if (neededWaitNs <= 0L) {
                        return true;
                    }
                    targetNs = candidateNextFreeNs;
                    initialWaitNs = neededWaitNs;
                }
            } finally {
                lock.unlock();
            }

            sleepUntil(targetNs, initialWaitNs);
            if (retryBackoffNs == 0L) {
                return true;
            }
        }
    }

    private void recordReservationTelemetry(
            long now,
            long startNs,
            long neededWaitNs,
            int bytes,
            long bps) {
        long creditNs = now - startNs;
        if (creditNs > 0L) {
            long creditBytes = (long) Math.floor(
                    ((double) creditNs * (double) bps) / (double) NANOS_PER_SECOND);
            long consumed = Math.min((long) bytes, Math.max(0L, creditBytes));
            if (consumed > 0L) {
                burstConsumedBytes.addAndGet(consumed);
            }
        }
        if (neededWaitNs > 0L) {
            if (!depleted) {
                depleted = true;
                burstDepletions.incrementAndGet();
            }
        } else {
            depleted = false;
        }
    }

    private void sleepUntil(long targetNs, long initialWaitNs) throws InterruptedException {
        Thread current = Thread.currentThread();
        waiters.add(current);
        try {
            if (clock == SYSTEM_CLOCK) {
                while (true) {
                    if (closed) {
                        throw new InterruptedException("TokenBucket closed");
                    }
                    if (Thread.interrupted()) {
                        throw new InterruptedException();
                    }
                    if (rateBps <= 0L) {
                        return;
                    }
                    long remaining = targetNs - clock.nanoTime();
                    if (remaining <= 0L) {
                        return;
                    }
                    clock.sleepNanos(remaining);
                }
            } else {
                if (closed) {
                    throw new InterruptedException("TokenBucket closed");
                }
                if (Thread.interrupted()) {
                    throw new InterruptedException();
                }
                if (rateBps <= 0L) {
                    return;
                }
                clock.sleepNanos(initialWaitNs);
                if (closed) {
                    throw new InterruptedException("TokenBucket closed");
                }
                if (Thread.interrupted()) {
                    throw new InterruptedException();
                }
            }
        } finally {
            waiters.remove(current);
        }
    }

    private void unparkAll() {
        for (Thread t : waiters) {
            LockSupport.unpark(t);
        }
    }

    private static long clampCustomBurstBytes(long burstBytes) {
        if (burstBytes <= 0L) {
            return 0L;
        }
        if (burstBytes < MIN_BURST_BYTES) {
            return MIN_BURST_BYTES;
        }
        if (burstBytes > MAX_BURST_BYTES) {
            return MAX_BURST_BYTES;
        }
        return burstBytes;
    }

    private static long effectiveBurstBytes(long bps, long customBurst) {
        if (bps <= 0L) {
            return MIN_BURST_BYTES;
        }
        if (customBurst > 0L) {
            return customBurst;
        }
        long scaled = (long) (bps * BURST_SECONDS);
        return Math.max(scaled, MIN_BURST_BYTES);
    }

    private static long bytesToNanos(long bytes, long bps) {
        if (bytes <= 0L || bps <= 0L) {
            return 0L;
        }
        long wholeSec = bytes / bps;
        long remBytes = bytes % bps;
        long remNs;
        if (remBytes <= Long.MAX_VALUE / NANOS_PER_SECOND) {
            remNs = (remBytes * NANOS_PER_SECOND + bps - 1L) / bps;
        } else {
            remNs = (long) Math.ceil(((double) remBytes * (double) NANOS_PER_SECOND) / (double) bps);
        }
        if (wholeSec > (Long.MAX_VALUE - remNs) / NANOS_PER_SECOND) {
            return Long.MAX_VALUE;
        }
        return wholeSec * NANOS_PER_SECOND + remNs;
    }
}
