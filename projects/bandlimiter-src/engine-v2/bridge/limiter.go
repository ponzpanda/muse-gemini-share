package main

import (
	"context"
	"math"
	"sync"
	"sync/atomic"
	"time"
)

const (
	// DefaultBurstSeconds is the fallback burst duration when no explicit burst
	// capacity is configured on a TokenPacer.
	DefaultBurstSeconds = 0.5

	// MinBurstBytes guarantees enough burst headroom even at low bitrates.
	MinBurstBytes int64 = 16384

	// MaxBurstBytes bounds configurable burst capacity (2 MiB).
	MaxBurstBytes int64 = 2 * 1024 * 1024

	// DnsPort is always bypassed from bandwidth shaping so name resolution
	// never stalls behind saturated media downloads.
	DnsPort uint16 = 53

	// UdpSmallAckBypassMaxBytes bypasses small outbound UDP packets (e.g. QUIC ACKs)
	// from upload pacing so BBR RTT/ACK estimation is not distorted.
	UdpSmallAckBypassMaxBytes = 128

	// InvalidUid matches android.os.Process.INVALID_UID (-1).
	InvalidUid int32 = -1

	// Transport protocol numbers matching Linux / android.system.OsConstants.
	ProtoTCP = 6
	ProtoUDP = 17

	// Data-plane tuning parameters for smooth 500kbps YouTube/QUIC convergence.
	// TcpPacingChunkBytes is 1 IPv4 TCP MSS (1460B, ~23.4ms @ 500kbps) instead of
	// 4096B (~65.5ms) to eliminate stop-and-burst chunking and smooth pacing.
	TcpPacingChunkBytes = 1460
	// TcpMaxQueueWait bounds how far ahead TCP reservations can extend nextFree
	// when the bucket is depleted. Keeping this strictly below UdpDownMaxWait
	// (400ms) prevents concurrent TCP flows from starving/dropping QUIC video.
	TcpMaxQueueWait          = 250 * time.Millisecond
	waitCapBackoffMin        = 5 * time.Millisecond
	waitCapBackoffMax        = 30 * time.Millisecond
	UdpDownMaxWait           = 400 * time.Millisecond
	UdpIdleTimeout           = 60 * time.Second
	UdpDnsIdleTimeout        = 10 * time.Second
	TcpIdleTimeout           = 180 * time.Second
	TcpHalfCloseDrainTimeout = 5 * time.Second
	TcpDialTimeout           = 15 * time.Second
	UdpRcvBufBytes           = 24576
	MaxConcurrentTCP         = 128
	MaxConcurrentUDP         = 256
)

// Clock abstracts time for deterministic unit testing of TokenPacer.
type Clock interface {
	Now() time.Time
	Sleep(ctx context.Context, d time.Duration) error
}

type realClock struct{}

func (realClock) Now() time.Time {
	return time.Now()
}

func (realClock) Sleep(ctx context.Context, d time.Duration) error {
	if d <= 0 {
		return ctx.Err()
	}
	timer := time.NewTimer(d)
	defer func() {
		if !timer.Stop() {
			select {
			case <-timer.C:
			default:
			}
		}
	}()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-timer.C:
		return nil
	}
}

func defaultClock(c Clock) Clock {
	if c != nil {
		return c
	}
	return realClock{}
}

func computeBurstBytes(rateBps int64) int64 {
	if rateBps <= 0 {
		return 0
	}
	b := int64(float64(rateBps) * DefaultBurstSeconds)
	if b < MinBurstBytes {
		return MinBurstBytes
	}
	return b
}

func clampCustomBurstBytes(burstBytes int64) int64 {
	if burstBytes <= 0 {
		return 0
	}
	if burstBytes < MinBurstBytes {
		return MinBurstBytes
	}
	if burstBytes > MaxBurstBytes {
		return MaxBurstBytes
	}
	return burstBytes
}

func durationForBytes(bytes int64, rateBps int64) time.Duration {
	if bytes <= 0 || rateBps <= 0 {
		return 0
	}
	ns := math.Ceil((float64(bytes) / float64(rateBps)) * float64(time.Second))
	if ns < 1 {
		return time.Nanosecond
	}
	if ns >= 9e18 {
		return time.Duration(math.MaxInt64)
	}
	return time.Duration(ns)
}

func bytesForDuration(d time.Duration, rateBps int64) int64 {
	if d <= 0 || rateBps <= 0 {
		return 0
	}
	b := int64(math.Floor(d.Seconds() * float64(rateBps)))
	if b < 0 {
		return 0
	}
	return b
}

// TokenPacer is a reservation-based GCRA (Generic Cell Rate Algorithm) FIFO pacer.
// Goroutines hold the mutex only to reserve their transmission timestamp and sleep
// outside the lock, avoiding thundering herds and large-chunk starvation.
type TokenPacer struct {
	mu               sync.Mutex
	clock            Clock
	rateBps          int64
	customBurstBytes int64 // 0 = auto (0.5s floor 16KB); >0 = explicit burst capacity
	burstBytes       int64
	nextFree         time.Time
	depleted         bool

	burstConsumedBytes atomic.Int64
	burstDepletions    atomic.Int64
	waitCapHits        atomic.Int64
}

// NewTokenPacer creates a TokenPacer with bytesPerSec (<= 0 means unlimited).
func NewTokenPacer(bytesPerSec int64, clock Clock) *TokenPacer {
	p := &TokenPacer{clock: defaultClock(clock)}
	p.SetRate(bytesPerSec)
	return p
}

// RateBps returns the currently configured rate in bytes/sec (0 means unlimited).
func (p *TokenPacer) RateBps() int64 {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.rateBps
}

// BurstBytes returns the current burst capacity in bytes.
func (p *TokenPacer) BurstBytes() int64 {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.burstBytes
}

// BurstConsumedBytes returns total bytes served directly from burst credit.
func (p *TokenPacer) BurstConsumedBytes() int64 {
	return p.burstConsumedBytes.Load()
}

// BurstDepletions returns how many times burst credit transitioned to depleted.
func (p *TokenPacer) BurstDepletions() int64 {
	return p.burstDepletions.Load()
}

// WaitCapHits returns how many times bounded-queue pacing deferred reservation.
func (p *TokenPacer) WaitCapHits() int64 {
	return p.waitCapHits.Load()
}

// ResetStats clears pacing telemetry counters while preserving rate and burst.
func (p *TokenPacer) ResetStats() {
	p.mu.Lock()
	p.depleted = false
	p.mu.Unlock()
	p.burstConsumedBytes.Store(0)
	p.burstDepletions.Store(0)
	p.waitCapHits.Store(0)
}

func (p *TokenPacer) effectiveBurstLocked(rateBps int64) int64 {
	if rateBps <= 0 {
		return 0
	}
	if p.customBurstBytes > 0 {
		return p.customBurstBytes
	}
	return computeBurstBytes(rateBps)
}

// SetBurstBytes configures an explicit burst capacity in bytes (<=0 reverts to
// automatic 0.5s burst). Existing burst credit is smoothly clamped to the new cap.
func (p *TokenPacer) SetBurstBytes(burstBytes int64) {
	p.mu.Lock()
	defer p.mu.Unlock()

	p.customBurstBytes = clampCustomBurstBytes(burstBytes)
	if p.rateBps <= 0 {
		p.burstBytes = 0
		return
	}
	newBurst := p.effectiveBurstLocked(p.rateBps)
	if !p.nextFree.IsZero() {
		now := p.clock.Now()
		newBurstDur := durationForBytes(newBurst, p.rateBps)
		minTAT := now.Add(-newBurstDur)
		if p.nextFree.Before(minTAT) {
			p.nextFree = minTAT
		}
	}
	p.burstBytes = newBurst
}

// SetRate dynamically updates the rate in bytes/sec while smoothly preserving
// existing burst credit or bounded scheduled backlog across rate changes.
func (p *TokenPacer) SetRate(bytesPerSec int64) {
	p.mu.Lock()
	defer p.mu.Unlock()

	if bytesPerSec <= 0 {
		p.rateBps = 0
		p.burstBytes = 0
		p.nextFree = time.Time{}
		p.depleted = false
		return
	}

	newBurst := p.effectiveBurstLocked(bytesPerSec)
	if p.rateBps > 0 && !p.nextFree.IsZero() {
		now := p.clock.Now()
		oldBurstDur := durationForBytes(p.burstBytes, p.rateBps)
		remainingDur := now.Sub(p.nextFree) // >0: credit, <0: scheduled backlog
		if remainingDur > oldBurstDur {
			remainingDur = oldBurstDur
		}
		creditBytes := remainingDur.Seconds() * float64(p.rateBps)
		if creditBytes > float64(newBurst) {
			creditBytes = float64(newBurst)
		}
		// Bound carried-over backlog when dropping to a much lower rate.
		maxBacklogBytes := -2.0 * float64(newBurst)
		if creditBytes < maxBacklogBytes {
			creditBytes = maxBacklogBytes
		}
		newOffsetNs := (creditBytes / float64(bytesPerSec)) * float64(time.Second)
		p.nextFree = now.Add(-time.Duration(newOffsetNs))
	} else {
		p.nextFree = time.Time{}
	}

	p.rateBps = bytesPerSec
	p.burstBytes = newBurst
}

func (p *TokenPacer) recordReservationTelemetry(now, base, newTAT time.Time, n int, rateBps int64) {
	if now.After(base) {
		creditAvail := bytesForDuration(now.Sub(base), rateBps)
		consumed := int64(n)
		if creditAvail < consumed {
			consumed = creditAvail
		}
		if consumed > 0 {
			p.burstConsumedBytes.Add(consumed)
		}
	}
	// Count transitions from non-depleted (serving within burst) to depleted (pacing wait > 0).
	if newTAT.After(now) {
		if !p.depleted {
			p.depleted = true
			p.burstDepletions.Add(1)
		}
	} else {
		p.depleted = false
	}
}

// Acquire reserves bandwidth for n bytes and waits until the reserved slot
// arrives or ctx is cancelled.
func (p *TokenPacer) Acquire(ctx context.Context, n int) error {
	return p.AcquireWithWaitCap(ctx, n, 0)
}

// AcquireWithWaitCap reserves bandwidth for n bytes while bounding scheduled queue
// depth to maxQueueWait when maxQueueWait > 0. If existing backlog would push
// wait beyond maxQueueWait (and the bucket is already depleted, base > now), it
// backs off briefly without extending nextFree so average bitrate stays exact
// while preventing multi-flow TCP queues from starving/dropping QUIC/UDP packets.
func (p *TokenPacer) AcquireWithWaitCap(ctx context.Context, n int, maxQueueWait time.Duration) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if n <= 0 {
		return nil
	}

	for {
		if err := ctx.Err(); err != nil {
			return err
		}
		p.mu.Lock()
		if p.rateBps <= 0 {
			p.mu.Unlock()
			return nil
		}
		now := p.clock.Now()
		burstDur := durationForBytes(p.burstBytes, p.rateBps)
		minTAT := now.Add(-burstDur)
		base := p.nextFree
		if base.IsZero() || base.Before(minTAT) {
			base = minTAT
		}
		cost := durationForBytes(int64(n), p.rateBps)
		newTAT := base.Add(cost)
		wait := newTAT.Sub(now)

		// Defer reservation only when already depleted (base > now) so a single
		// chunk whose own duration exceeds maxQueueWait never deadlocks.
		if maxQueueWait > 0 && wait > maxQueueWait && base.After(now) {
			p.mu.Unlock()
			p.waitCapHits.Add(1)
			backoff := wait - maxQueueWait
			if backoff < waitCapBackoffMin {
				backoff = waitCapBackoffMin
			} else if backoff > waitCapBackoffMax {
				backoff = waitCapBackoffMax
			}
			if err := p.clock.Sleep(ctx, backoff); err != nil {
				return err
			}
			continue
		}

		p.recordReservationTelemetry(now, base, newTAT, n, p.rateBps)
		p.nextFree = newTAT
		p.mu.Unlock()

		if wait <= 0 {
			return nil
		}
		return p.clock.Sleep(ctx, wait)
	}
}

// TryAcquireWithMaxWait attempts to reserve bandwidth for n bytes only if the
// required wait is <= maxWait. When wait > maxWait, it returns (false, nil)
// without advancing the pacer state so dropped UDP packets never pollute queue budget.
func (p *TokenPacer) TryAcquireWithMaxWait(ctx context.Context, n int, maxWait time.Duration) (bool, error) {
	if err := ctx.Err(); err != nil {
		return false, err
	}
	if n <= 0 {
		return true, nil
	}
	if maxWait < 0 {
		maxWait = 0
	}

	p.mu.Lock()
	if p.rateBps <= 0 {
		p.mu.Unlock()
		return true, nil
	}
	now := p.clock.Now()
	burstDur := durationForBytes(p.burstBytes, p.rateBps)
	minTAT := now.Add(-burstDur)
	base := p.nextFree
	if base.IsZero() || base.Before(minTAT) {
		base = minTAT
	}
	cost := durationForBytes(int64(n), p.rateBps)
	newTAT := base.Add(cost)
	wait := newTAT.Sub(now)
	if wait > maxWait {
		p.mu.Unlock()
		return false, nil
	}
	p.recordReservationTelemetry(now, base, newTAT, n, p.rateBps)
	p.nextFree = newTAT
	p.mu.Unlock()

	if wait <= 0 {
		return true, nil
	}
	if err := p.clock.Sleep(ctx, wait); err != nil {
		return false, err
	}
	return true, nil
}

// recordActiveSecond increments activeSeconds at most once per Unix second.
func recordActiveSecond(lastSec *atomic.Int64, activeSec *atomic.Int64, nowSec int64) {
	if nowSec <= 0 {
		return
	}
	for {
		prev := lastSec.Load()
		if nowSec <= prev {
			return
		}
		if lastSec.CompareAndSwap(prev, nowSec) {
			activeSec.Add(1)
			return
		}
	}
}

// UidStatsSnapshot captures per-UID (or default fallback) telemetry counters.
type UidStatsSnapshot struct {
	BytesDown          int64
	BytesUp            int64
	Flows              int64
	BurstConsumedBytes int64
	BurstDepletions    int64
	WaitCapHits        int64
	ActiveSeconds      int64
	DroppedUdpPackets  int64
}

// UidPacerPair holds independent download and upload pacers plus per-UID telemetry
// for one UID (or the default fallback bucket).
type UidPacerPair struct {
	Down *TokenPacer
	Up   *TokenPacer

	BytesDown         atomic.Int64
	BytesUp           atomic.Int64
	Flows             atomic.Int64
	DroppedUdpPackets atomic.Int64
	activeSeconds     atomic.Int64
	lastActiveSec     atomic.Int64
}

func (p *UidPacerPair) recordTransfer(isDown bool, n int64, nowSec int64) {
	if n <= 0 {
		return
	}
	if isDown {
		p.BytesDown.Add(n)
	} else {
		p.BytesUp.Add(n)
	}
	recordActiveSecond(&p.lastActiveSec, &p.activeSeconds, nowSec)
}

func (p *UidPacerPair) resetStats() {
	p.BytesDown.Store(0)
	p.BytesUp.Store(0)
	p.Flows.Store(0)
	p.DroppedUdpPackets.Store(0)
	p.activeSeconds.Store(0)
	p.lastActiveSec.Store(0)
	p.Down.ResetStats()
	p.Up.ResetStats()
}

func (p *UidPacerPair) snapshotStats() UidStatsSnapshot {
	return UidStatsSnapshot{
		BytesDown:          p.BytesDown.Load(),
		BytesUp:            p.BytesUp.Load(),
		Flows:              p.Flows.Load(),
		BurstConsumedBytes: p.Down.BurstConsumedBytes() + p.Up.BurstConsumedBytes(),
		BurstDepletions:    p.Down.BurstDepletions() + p.Up.BurstDepletions(),
		WaitCapHits:        p.Down.WaitCapHits() + p.Up.WaitCapHits(),
		ActiveSeconds:      p.activeSeconds.Load(),
		DroppedUdpPackets:  p.DroppedUdpPackets.Load(),
	}
}

// DirectStatsSnapshot is a point-in-time copy of all engine atomic counters.
type DirectStatsSnapshot struct {
	BytesDown          int64
	BytesUp            int64
	DroppedUdpPackets  int64
	DnsBypassPackets   int64
	UidHits            int64
	UidFallbacks       int64
	FlowsTotal         int64
	BurstConsumedBytes int64
	BurstDepletions    int64
	WaitCapHits        int64
	ActiveSeconds      int64
}

// UidRateTable manages per-UID TokenPacer pairs, safe default fallback, and
// lock-free atomic traffic/attribution statistics.
type UidRateTable struct {
	mu          sync.RWMutex
	clock       Clock
	defaultPair *UidPacerPair
	byUid       map[int32]*UidPacerPair

	BytesDown         atomic.Int64
	BytesUp           atomic.Int64
	DroppedUdpPackets atomic.Int64
	DnsBypassPackets  atomic.Int64
	UidHits           atomic.Int64
	UidFallbacks      atomic.Int64
	FlowsTotal        atomic.Int64
	activeSeconds     atomic.Int64
	lastActiveSec     atomic.Int64
}

// NewUidRateTable creates a thread-safe per-UID pacer table with default rates.
func NewUidRateTable(defaultDownBps, defaultUpBps int64, clock Clock) *UidRateTable {
	c := defaultClock(clock)
	return &UidRateTable{
		clock: c,
		defaultPair: &UidPacerPair{
			Down: NewTokenPacer(defaultDownBps, c),
			Up:   NewTokenPacer(defaultUpBps, c),
		},
		byUid: make(map[int32]*UidPacerPair),
	}
}

// SetDefaultRate updates the fallback pacer used for unregistered or INVALID_UID flows.
func (t *UidRateTable) SetDefaultRate(downBps, upBps int64) {
	t.mu.RLock()
	pair := t.defaultPair
	t.mu.RUnlock()
	pair.Down.SetRate(downBps)
	pair.Up.SetRate(upBps)
}

// SetDefaultBurst updates the explicit burst capacities for the fallback pacer pair.
func (t *UidRateTable) SetDefaultBurst(downBurstBytes, upBurstBytes int64) {
	t.mu.RLock()
	pair := t.defaultPair
	t.mu.RUnlock()
	pair.Down.SetBurstBytes(downBurstBytes)
	pair.Up.SetBurstBytes(upBurstBytes)
}

// SetUidRate configures or updates an independent pacer pair for uid.
// If uid < 0, the call is ignored. If both downBps < 0 and upBps < 0, the UID
// override is removed so it falls back to the default pacer.
func (t *UidRateTable) SetUidRate(uid int32, downBps, upBps int64) {
	if uid < 0 {
		return
	}
	if downBps < 0 && upBps < 0 {
		t.RemoveUidRate(uid)
		return
	}
	if downBps < 0 {
		downBps = 0
	}
	if upBps < 0 {
		upBps = 0
	}

	t.mu.Lock()
	pair, exists := t.byUid[uid]
	if !exists {
		pair = &UidPacerPair{
			Down: NewTokenPacer(downBps, t.clock),
			Up:   NewTokenPacer(upBps, t.clock),
		}
		t.byUid[uid] = pair
		t.mu.Unlock()
		return
	}
	t.mu.Unlock()

	pair.Down.SetRate(downBps)
	pair.Up.SetRate(upBps)
}

// SetUidBurst configures explicit download/upload burst capacities for uid.
// If uid does not yet exist in the table, it is created with the default rate
// so burst configuration can safely precede or follow SetUidRate.
func (t *UidRateTable) SetUidBurst(uid int32, downBurstBytes, upBurstBytes int64) {
	if uid < 0 {
		return
	}
	t.mu.Lock()
	pair, exists := t.byUid[uid]
	if !exists {
		pair = &UidPacerPair{
			Down: NewTokenPacer(t.defaultPair.Down.RateBps(), t.clock),
			Up:   NewTokenPacer(t.defaultPair.Up.RateBps(), t.clock),
		}
		t.byUid[uid] = pair
	}
	t.mu.Unlock()

	pair.Down.SetBurstBytes(downBurstBytes)
	pair.Up.SetBurstBytes(upBurstBytes)
}

// RemoveUidRate deletes a UID-specific entry so future flows fall back to default.
func (t *UidRateTable) RemoveUidRate(uid int32) {
	if uid < 0 {
		return
	}
	t.mu.Lock()
	delete(t.byUid, uid)
	t.mu.Unlock()
}

// ResolvePair returns the pacer pair for uid, falling back safely to defaultPair
// when uid == InvalidUid or no UID-specific rule exists.
func (t *UidRateTable) ResolvePair(uid int32) (*UidPacerPair, bool) {
	t.mu.RLock()
	if uid >= 0 {
		if pair, ok := t.byUid[uid]; ok {
			t.mu.RUnlock()
			t.UidHits.Add(1)
			return pair, true
		}
	}
	def := t.defaultPair
	t.mu.RUnlock()
	t.UidFallbacks.Add(1)
	return def, false
}

// DefaultPair returns the fallback pacer pair without mutating UID counters.
func (t *UidRateTable) DefaultPair() *UidPacerPair {
	t.mu.RLock()
	defer t.mu.RUnlock()
	return t.defaultPair
}

// RecordFlow records a newly established non-DNS flow on both global and pair counters.
func (t *UidRateTable) RecordFlow(pair *UidPacerPair) {
	t.FlowsTotal.Add(1)
	if pair != nil {
		pair.Flows.Add(1)
	}
}

// RecordTransfer records transferred bytes and active transfer seconds globally and per-pair.
func (t *UidRateTable) RecordTransfer(pair *UidPacerPair, isDown bool, n int64) {
	if n <= 0 {
		return
	}
	nowSec := t.clock.Now().Unix()
	if isDown {
		t.BytesDown.Add(n)
	} else {
		t.BytesUp.Add(n)
	}
	recordActiveSecond(&t.lastActiveSec, &t.activeSeconds, nowSec)
	if pair != nil {
		pair.recordTransfer(isDown, n, nowSec)
	}
}

// RecordDroppedUdp records an early-dropped UDP packet globally and per-pair.
func (t *UidRateTable) RecordDroppedUdp(pair *UidPacerPair) {
	t.DroppedUdpPackets.Add(1)
	if pair != nil {
		pair.DroppedUdpPackets.Add(1)
	}
}

// ResetStats clears all atomic statistics counters (used on engine restart)
// while preserving configured rates and burst capacities.
func (t *UidRateTable) ResetStats() {
	t.BytesDown.Store(0)
	t.BytesUp.Store(0)
	t.DroppedUdpPackets.Store(0)
	t.DnsBypassPackets.Store(0)
	t.UidHits.Store(0)
	t.UidFallbacks.Store(0)
	t.FlowsTotal.Store(0)
	t.activeSeconds.Store(0)
	t.lastActiveSec.Store(0)

	t.mu.RLock()
	t.defaultPair.resetStats()
	for _, pair := range t.byUid {
		pair.resetStats()
	}
	t.mu.RUnlock()
}

// SnapshotStats returns an atomic point-in-time snapshot of all global counters
// including aggregated burst/wait-cap metrics across all pacers.
func (t *UidRateTable) SnapshotStats() DirectStatsSnapshot {
	var burstConsumed int64
	var burstDepletions int64
	var waitCapHits int64

	t.mu.RLock()
	defSnap := t.defaultPair.snapshotStats()
	burstConsumed += defSnap.BurstConsumedBytes
	burstDepletions += defSnap.BurstDepletions
	waitCapHits += defSnap.WaitCapHits
	for _, pair := range t.byUid {
		ps := pair.snapshotStats()
		burstConsumed += ps.BurstConsumedBytes
		burstDepletions += ps.BurstDepletions
		waitCapHits += ps.WaitCapHits
	}
	t.mu.RUnlock()

	return DirectStatsSnapshot{
		BytesDown:          t.BytesDown.Load(),
		BytesUp:            t.BytesUp.Load(),
		DroppedUdpPackets:  t.DroppedUdpPackets.Load(),
		DnsBypassPackets:   t.DnsBypassPackets.Load(),
		UidHits:            t.UidHits.Load(),
		UidFallbacks:       t.UidFallbacks.Load(),
		FlowsTotal:         t.FlowsTotal.Load(),
		BurstConsumedBytes: burstConsumed,
		BurstDepletions:    burstDepletions,
		WaitCapHits:        waitCapHits,
		ActiveSeconds:      t.activeSeconds.Load(),
	}
}

// SnapshotUidStats returns telemetry for a specific uid, or for defaultPair when uid < 0.
func (t *UidRateTable) SnapshotUidStats(uid int32) UidStatsSnapshot {
	t.mu.RLock()
	var pair *UidPacerPair
	if uid < 0 {
		pair = t.defaultPair
	} else {
		pair = t.byUid[uid]
	}
	t.mu.RUnlock()
	if pair == nil {
		return UidStatsSnapshot{}
	}
	return pair.snapshotStats()
}

// IsDnsPort returns true when either endpoint port is DNS (53).
func IsDnsPort(srcPort, dstPort uint16) bool {
	return srcPort == DnsPort || dstPort == DnsPort
}

// ShouldBypassUpUdp returns true for DNS or small outbound UDP packets (<=128B,
// such as QUIC ACK / control frames) so upload pacing does not inflate QUIC RTT.
func ShouldBypassUpUdp(srcPort, dstPort uint16, payloadLen int) bool {
	if IsDnsPort(srcPort, dstPort) {
		return true
	}
	return payloadLen > 0 && payloadLen <= UdpSmallAckBypassMaxBytes
}

// ShouldBypassDownUdp returns true only for DNS responses/queries on port 53.
func ShouldBypassDownUdp(srcPort, dstPort uint16) bool {
	return IsDnsPort(srcPort, dstPort)
}
