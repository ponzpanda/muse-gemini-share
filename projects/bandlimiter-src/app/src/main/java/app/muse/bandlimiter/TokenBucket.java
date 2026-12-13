package app.muse.bandlimiter;

import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.locks.LockSupport;
import java.util.concurrent.locks.ReentrantLock;

/**
 * Reservation-based FIFO GCRA pacer / token bucket.
 * Rate in bytes/sec; rate <= 0 means unlimited.
 *
 * Acquirers reserve their send timestamp under a short fair lock and sleep
 * outside the lock, eliminating large-chunk starvation and thundering-herd polling.
 */
public final class TokenBucket {
    public static final long MIN_BURST_BYTES = 16384L;
    public static final double BURST_SECONDS = 0.5;

    private static final long NANOS_PER_SECOND = 1_000_000_000L;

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

    private volatile long rateBps;
    private volatile boolean closed;

    // Guarded by lock
    private boolean initialized;
    private long nextFreeNs;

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
                wakeAll = true;
            } else if (oldRate == 0L || !initialized) {
                this.rateBps = newRate;
                this.initialized = false;
            } else {
                long now = clock.nanoTime();
                long oldBurstBytes = computeBurstBytes(oldRate);
                long oldBurstNs = bytesToNanos(oldBurstBytes, oldRate);
                long newBurstBytes = computeBurstBytes(newRate);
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
        return computeBurstBytes(rateBps);
    }

    /**
     * Reserves and waits until {@code bytes} may be transmitted.
     * Immediately throws {@link InterruptedException} if closed or interrupted.
     */
    public void acquire(int bytes) throws InterruptedException {
        reserveAndWait(bytes, 0L, false);
    }

    /**
     * Attempts to reserve {@code bytes} only if the required wait does not exceed {@code maxWaitNs}.
     * If the wait would exceed {@code maxWaitNs}, returns {@code false} immediately without
     * advancing the reservation state (early drop).
     */
    public boolean tryAcquireWithMaxWait(int bytes, long maxWaitNs) throws InterruptedException {
        return reserveAndWait(bytes, maxWaitNs, true);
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
     * Resets closed status and burst state while preserving the configured rate.
     */
    public void reset() {
        lock.lock();
        try {
            closed = false;
            initialized = false;
            nextFreeNs = 0L;
        } finally {
            lock.unlock();
        }
    }

    private boolean reserveAndWait(int bytes, long maxWaitNs, boolean bounded)
            throws InterruptedException {
        if (closed) {
            throw new InterruptedException("TokenBucket closed");
        }
        if (Thread.interrupted()) {
            throw new InterruptedException();
        }
        if (bytes <= 0) {
            return !bounded || maxWaitNs >= 0L;
        }
        if (bounded && maxWaitNs < 0L) {
            return false;
        }
        if (rateBps <= 0L) {
            return true;
        }

        final long targetNs;
        final long initialWaitNs;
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
            long burstBytes = computeBurstBytes(bps);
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
            if (bounded && neededWaitNs > maxWaitNs) {
                return false;
            }
            nextFreeNs = candidateNextFreeNs;
            if (neededWaitNs <= 0L) {
                return true;
            }
            targetNs = candidateNextFreeNs;
            initialWaitNs = neededWaitNs;
        } finally {
            lock.unlock();
        }

        sleepUntil(targetNs, initialWaitNs);
        return true;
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

    private static long computeBurstBytes(long bps) {
        if (bps <= 0L) {
            return MIN_BURST_BYTES;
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
