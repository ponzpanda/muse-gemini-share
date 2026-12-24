package main

import (
	"context"
	"math"
	"sync"
	"sync/atomic"
	"time"
)

const (
	// DefaultBurstSeconds is the burst duration for the GCRA token pacer.
	// 0.5s allows TLS/QUIC handshakes and control metadata while avoiding
	// overly large bursts that fool YouTube ABR into probing higher tiers.
	DefaultBurstSeconds = 0.5

	// MinBurstBytes guarantees enough burst headroom even at low bitrates.
	MinBurstBytes int64 = 16384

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
	TcpPacingChunkBytes      = 4096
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

// TokenPacer is a reservation-based GCRA (Generic Cell Rate Algorithm) FIFO pacer.
// Goroutines hold the mutex only to reserve their transmission timestamp and sleep
// outside the lock, avoiding thundering herds and large-chunk starvation.
type TokenPacer struct {
	mu         sync.Mutex
	clock      Clock
	rateBps    int64
	burstBytes int64
	nextFree   time.Time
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

// SetRate dynamically updates the rate in bytes/sec while smoothly preserving
// existing burst credit or bounded scheduled backlog across rate changes.
func (p *TokenPacer) SetRate(bytesPerSec int64) {
	p.mu.Lock()
	defer p.mu.Unlock()

	if bytesPerSec <= 0 {
		p.rateBps = 0
		p.burstBytes = 0
		p.nextFree = time.Time{}
		return
	}

	newBurst := computeBurstBytes(bytesPerSec)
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

// Acquire reserves bandwidth for n bytes and waits until the reserved slot
// arrives or ctx is cancelled.
func (p *TokenPacer) Acquire(ctx context.Context, n int) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if n <= 0 {
		return nil
	}

	p.mu.Lock()
	if p.rateBps <= 0 {
		p.mu.Unlock()
		return nil
	}
	now := p.clock.Now()
	burstDur := durationForBytes(p.burstBytes, p.rateBps)
	minTAT := now.Add(-burstDur)
	if p.nextFree.IsZero() || p.nextFree.Before(minTAT) {
		p.nextFree = minTAT
	}
	cost := durationForBytes(int64(n), p.rateBps)
	newTAT := p.nextFree.Add(cost)
	p.nextFree = newTAT
	wait := newTAT.Sub(now)
	p.mu.Unlock()

	if wait <= 0 {
		return nil
	}
	return p.clock.Sleep(ctx, wait)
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

// UidPacerPair holds independent download and upload pacers for one UID (or default).
type UidPacerPair struct {
	Down *TokenPacer
	Up   *TokenPacer
}

// DirectStatsSnapshot is a point-in-time copy of all engine atomic counters.
type DirectStatsSnapshot struct {
	BytesDown         int64
	BytesUp           int64
	DroppedUdpPackets int64
	DnsBypassPackets  int64
	UidHits           int64
	UidFallbacks      int64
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

// ResetStats clears all atomic statistics counters (used on engine restart).
func (t *UidRateTable) ResetStats() {
	t.BytesDown.Store(0)
	t.BytesUp.Store(0)
	t.DroppedUdpPackets.Store(0)
	t.DnsBypassPackets.Store(0)
	t.UidHits.Store(0)
	t.UidFallbacks.Store(0)
}

// SnapshotStats returns an atomic point-in-time snapshot of all counters.
func (t *UidRateTable) SnapshotStats() DirectStatsSnapshot {
	return DirectStatsSnapshot{
		BytesDown:         t.BytesDown.Load(),
		BytesUp:           t.BytesUp.Load(),
		DroppedUdpPackets: t.DroppedUdpPackets.Load(),
		DnsBypassPackets:  t.DnsBypassPackets.Load(),
		UidHits:           t.UidHits.Load(),
		UidFallbacks:      t.UidFallbacks.Load(),
	}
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
