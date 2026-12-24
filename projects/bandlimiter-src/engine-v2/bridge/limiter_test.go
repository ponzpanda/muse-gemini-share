package main

import (
	"context"
	"errors"
	"math"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// fakeClock provides deterministic virtual time for unit testing TokenPacer.
type fakeClock struct {
	mu         sync.Mutex
	now        time.Time
	totalSlept time.Duration
	sleepCalls int
}

func newFakeClock() *fakeClock {
	return &fakeClock{now: time.Unix(1_700_000_000, 0)}
}

func (f *fakeClock) Now() time.Time {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.now
}

func (f *fakeClock) Advance(d time.Duration) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.now = f.now.Add(d)
}

func (f *fakeClock) Sleep(ctx context.Context, d time.Duration) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	f.mu.Lock()
	f.now = f.now.Add(d)
	f.totalSlept += d
	f.sleepCalls++
	f.mu.Unlock()
	return ctx.Err()
}

func (f *fakeClock) TotalSlept() time.Duration {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.totalSlept
}

func (f *fakeClock) SleepCalls() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.sleepCalls
}

func TestTokenPacerBurstSizes(t *testing.T) {
	clk := newFakeClock()

	cases := []struct {
		name      string
		rateBps   int64
		wantBurst int64
	}{
		{"unlimited", 0, 0},
		{"negative_unlimited", -100, 0},
		{"low_rate_hits_floor_16KB", 12500, MinBurstBytes}, // 100 kbps -> 0.5s=6250B -> floor 16384B
		{"300kbps_uses_0_5s", 37500, 18750},                // 300 kbps -> 18750B
		{"500kbps_uses_0_5s", 62500, 31250},                // 500 kbps -> 31250B
		{"1000kbps_uses_0_5s", 125000, 62500},              // 1000 kbps -> 62500B
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			p := NewTokenPacer(tc.rateBps, clk)
			if got := p.BurstBytes(); got != tc.wantBurst {
				t.Fatalf("BurstBytes() = %d, want %d", got, tc.wantBurst)
			}
		})
	}
}

func TestTokenPacerBurstAndSteadyRate(t *testing.T) {
	clk := newFakeClock()
	const rateBps = 62500 // 500 kbps
	p := NewTokenPacer(rateBps, clk)
	ctx := context.Background()

	// Initial burst of 31250 bytes should pass immediately with zero sleep.
	for i := 0; i < 7; i++ {
		if err := p.Acquire(ctx, 4096); err != nil {
			t.Fatalf("burst chunk %d failed: %v", i, err)
		}
	}
	if clk.SleepCalls() != 0 {
		t.Fatalf("expected 0 sleep calls within initial burst (28672B <= 31250B), got %d", clk.SleepCalls())
	}

	// Drain remaining burst and measure 100 steady-state 4096B chunks.
	if err := p.Acquire(ctx, 4096); err != nil {
		t.Fatalf("transition chunk failed: %v", err)
	}
	start := clk.Now()
	const chunks = 100
	const chunkSize = 4096
	for i := 0; i < chunks; i++ {
		if err := p.Acquire(ctx, chunkSize); err != nil {
			t.Fatalf("steady chunk %d failed: %v", i, err)
		}
	}
	elapsed := clk.Now().Sub(start)
	actualBps := float64(chunks*chunkSize) / elapsed.Seconds()
	relErr := math.Abs(actualBps-float64(rateBps)) / float64(rateBps)
	if relErr > 0.01 {
		t.Fatalf("steady rate = %.1f B/s, want %d B/s (relErr=%.4f)", actualBps, rateBps, relErr)
	}
}

func TestTokenPacerUnlimited(t *testing.T) {
	clk := newFakeClock()
	p := NewTokenPacer(0, clk)
	for i := 0; i < 50; i++ {
		if err := p.Acquire(context.Background(), 65536); err != nil {
			t.Fatalf("Acquire failed: %v", err)
		}
	}
	if clk.TotalSlept() != 0 {
		t.Fatalf("unlimited pacer slept %v, want 0", clk.TotalSlept())
	}
}

func TestTokenPacerDynamicSetRateSmooth(t *testing.T) {
	clk := newFakeClock()
	p := NewTokenPacer(125000, clk) // 1000 kbps, burst 62500B
	ctx := context.Background()

	// Consume half the burst (31250B) -> 31250B credit remains.
	if err := p.Acquire(ctx, 31250); err != nil {
		t.Fatalf("initial acquire failed: %v", err)
	}
	if clk.TotalSlept() != 0 {
		t.Fatalf("expected zero sleep inside burst, got %v", clk.TotalSlept())
	}

	// Lower rate to 500 kbps (62500 B/s, burst 31250B). Remaining credit (~31250B)
	// should stay available without being wiped out.
	p.SetRate(62500)
	if err := p.Acquire(ctx, 16384); err != nil {
		t.Fatalf("acquire after rate drop failed: %v", err)
	}
	if clk.TotalSlept() != 0 {
		t.Fatalf("expected preserved credit after SetRate, slept %v", clk.TotalSlept())
	}

	// Toggle unlimited and back to 300 kbps.
	p.SetRate(0)
	if err := p.Acquire(ctx, 100000); err != nil {
		t.Fatalf("unlimited acquire failed: %v", err)
	}
	p.SetRate(37500) // 300 kbps -> burst 18750B
	if p.RateBps() != 37500 || p.BurstBytes() != 18750 {
		t.Fatalf("unexpected rate=%d burst=%d after re-enable", p.RateBps(), p.BurstBytes())
	}
}

func TestTokenPacerTryAcquireWithMaxWaitEarlyDrop(t *testing.T) {
	clk := newFakeClock()
	p := NewTokenPacer(62500, clk) // 500 kbps, burst 31250B
	ctx := context.Background()

	// Exhaust initial burst.
	ok, err := p.TryAcquireWithMaxWait(ctx, 31250, 400*time.Millisecond)
	if err != nil || !ok {
		t.Fatalf("burst TryAcquire = (%v, %v), want (true, nil)", ok, err)
	}

	// Request a single 30000B chunk (480ms > 400ms maxWait) -> early drop.
	ok, err = p.TryAcquireWithMaxWait(ctx, 30000, 400*time.Millisecond)
	if err != nil || ok {
		t.Fatalf("oversized TryAcquire = (%v, %v), want (false, nil)", ok, err)
	}
	if clk.SleepCalls() != 0 {
		t.Fatalf("dropped TryAcquire must not sleep, got %d sleeps", clk.SleepCalls())
	}

	// Dropped packet must NOT pollute nextFree; a 1200B packet (~19.2ms) passes cleanly.
	ok, err = p.TryAcquireWithMaxWait(ctx, 1200, 400*time.Millisecond)
	if err != nil || !ok {
		t.Fatalf("follow-up TryAcquire = (%v, %v), want (true, nil)", ok, err)
	}
	if got := clk.TotalSlept(); got < 18*time.Millisecond || got > 22*time.Millisecond {
		t.Fatalf("follow-up slept %v, want ~19.2ms (proving dropped packet did not pollute TAT)", got)
	}
}

func TestTokenPacerContextCancelImmediate(t *testing.T) {
	p := NewTokenPacer(10000, nil) // real clock, 10 KB/s (burst 16384B)
	ctx, cancel := context.WithCancel(context.Background())

	// Exhaust burst first.
	if err := p.Acquire(ctx, 16384); err != nil {
		t.Fatalf("burst acquire failed: %v", err)
	}

	// Queue a 1-second wait and cancel after 25ms.
	go func() {
		time.Sleep(25 * time.Millisecond)
		cancel()
	}()

	start := time.Now()
	err := p.Acquire(ctx, 10000)
	elapsed := time.Since(start)
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("Acquire err = %v, want context.Canceled", err)
	}
	if elapsed > 250*time.Millisecond {
		t.Fatalf("cancel took %v, expected immediate return (<250ms)", elapsed)
	}
}

func TestTokenPacerConcurrentFairnessNoStarvation(t *testing.T) {
	// 400 KB/s (burst 200 KB) with 437,760 B total (~0.6s of real concurrent pacing waits)
	// verifies FIFO fairness between 4096B (TCP) and 1200B (UDP) goroutines under -race.
	p := NewTokenPacer(400_000, nil)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	var tcpBytes atomic.Int64
	var udpBytes atomic.Int64
	var wg sync.WaitGroup

	for i := 0; i < 4; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for j := 0; j < 15; j++ {
				if err := p.Acquire(ctx, TcpPacingChunkBytes); err != nil {
					return
				}
				tcpBytes.Add(TcpPacingChunkBytes)
			}
		}()
	}

	for i := 0; i < 4; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for j := 0; j < 40; j++ {
				if err := p.Acquire(ctx, 1200); err != nil {
					return
				}
				udpBytes.Add(1200)
			}
		}()
	}

	wg.Wait()
	if tcpBytes.Load() != 4*15*TcpPacingChunkBytes {
		t.Fatalf("TCP goroutines starved: got %d bytes, want %d", tcpBytes.Load(), 4*15*TcpPacingChunkBytes)
	}
	if udpBytes.Load() != 4*40*1200 {
		t.Fatalf("UDP goroutines incomplete: got %d bytes, want %d", udpBytes.Load(), 4*40*1200)
	}
}

func TestUidRateTablePerUidAndFallback(t *testing.T) {
	clk := newFakeClock()
	table := NewUidRateTable(62500, 62500, clk) // default 500 kbps

	const (
		uidBrave   int32 = 10438
		uidYouTube int32 = 10500
		uidX       int32 = 10282
		uidUnknown int32 = 10999
	)

	table.SetUidRate(uidBrave, 62500, 62500)   // 500 kbps
	table.SetUidRate(uidYouTube, 37500, 37500) // 300 kbps
	table.SetUidRate(uidX, 125000, 125000)     // 1000 kbps

	bravePair, ok := table.ResolvePair(uidBrave)
	if !ok || bravePair.Down.RateBps() != 62500 {
		t.Fatalf("Brave resolve failed: ok=%v rate=%d", ok, bravePair.Down.RateBps())
	}
	ytPair, ok := table.ResolvePair(uidYouTube)
	if !ok || ytPair.Down.RateBps() != 37500 {
		t.Fatalf("YouTube resolve failed: ok=%v rate=%d", ok, ytPair.Down.RateBps())
	}
	xPair, ok := table.ResolvePair(uidX)
	if !ok || xPair.Down.RateBps() != 125000 {
		t.Fatalf("X resolve failed: ok=%v rate=%d", ok, xPair.Down.RateBps())
	}

	// Verify independence: exhausting YouTube burst must NOT throttle X.
	if err := ytPair.Down.Acquire(context.Background(), 18750); err != nil {
		t.Fatalf("YouTube burst failed: %v", err)
	}
	if err := xPair.Down.Acquire(context.Background(), 32768); err != nil {
		t.Fatalf("X burst failed: %v", err)
	}
	if clk.TotalSlept() != 0 {
		t.Fatalf("X was affected by YouTube burst drain: slept %v", clk.TotalSlept())
	}

	// Verify INVALID_UID and unknown UID fall back safely to defaultPair.
	fbInvalid, ok := table.ResolvePair(InvalidUid)
	if ok || fbInvalid != table.DefaultPair() {
		t.Fatalf("INVALID_UID should use defaultPair: ok=%v", ok)
	}
	fbUnknown, ok := table.ResolvePair(uidUnknown)
	if ok || fbUnknown != table.DefaultPair() {
		t.Fatalf("unknown UID should use defaultPair: ok=%v", ok)
	}

	// In-place update preserves pointer identity and updates rate.
	table.SetUidRate(uidYouTube, 100000, 100000)
	ytPair2, ok := table.ResolvePair(uidYouTube)
	if !ok || ytPair2 != ytPair || ytPair2.Down.RateBps() != 100000 {
		t.Fatalf("in-place SetUidRate mismatch: ok=%v same=%v rate=%d", ok, ytPair2 == ytPair, ytPair2.Down.RateBps())
	}

	// Negative sentinel (-1, -1) removes UID entry back to default.
	table.SetUidRate(uidYouTube, -1, -1)
	ytAfterRemove, ok := table.ResolvePair(uidYouTube)
	if ok || ytAfterRemove != table.DefaultPair() {
		t.Fatalf("removed UID should fall back to default: ok=%v", ok)
	}

	// SetDefaultRate updates default fallback immediately.
	table.SetDefaultRate(37500, 37500)
	if got := table.DefaultPair().Down.RateBps(); got != 37500 {
		t.Fatalf("DefaultPair rate = %d, want 37500", got)
	}

	snap := table.SnapshotStats()
	if snap.UidHits != 4 || snap.UidFallbacks != 3 {
		t.Fatalf("stats mismatch: hits=%d fallbacks=%d, want 4/3", snap.UidHits, snap.UidFallbacks)
	}
}

func TestUidRateTableConcurrentAccess(t *testing.T) {
	table := NewUidRateTable(62500, 62500, newFakeClock())
	var wg sync.WaitGroup

	for w := 0; w < 4; w++ {
		wg.Add(1)
		go func(id int) {
			defer wg.Done()
			for i := 0; i < 200; i++ {
				uid := int32(10000 + (i % 10))
				table.SetUidRate(uid, int64(37500+i*100), int64(37500+i*100))
				if i%7 == 0 {
					table.SetDefaultRate(int64(50000+id*1000), int64(50000+id*1000))
				}
				if i%11 == 0 {
					table.RemoveUidRate(uid)
				}
			}
		}(w)
	}

	for r := 0; r < 8; r++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := 0; i < 400; i++ {
				uid := int32(10000 + (i % 12))
				pair, _ := table.ResolvePair(uid)
				if pair == nil || pair.Down == nil || pair.Up == nil {
					t.Errorf("nil pacer pair for uid %d", uid)
					return
				}
				_ = pair.Down.RateBps()
			}
		}()
	}

	wg.Wait()
}

func TestDnsAndSmallUdpAckBypassPolicies(t *testing.T) {
	if !IsDnsPort(53, 51234) || !IsDnsPort(51234, 53) {
		t.Fatalf("port 53 must be detected as DNS in either direction")
	}
	if IsDnsPort(443, 51234) {
		t.Fatalf("QUIC 443 must not be detected as DNS")
	}

	if !ShouldBypassUpUdp(51234, 53, 600) {
		t.Fatalf("DNS upload must bypass regardless of length")
	}
	if !ShouldBypassUpUdp(51234, 443, 64) || !ShouldBypassUpUdp(51234, 443, 128) {
		t.Fatalf("small QUIC ACK upload (<=128B) must bypass")
	}
	if ShouldBypassUpUdp(51234, 443, 129) || ShouldBypassUpUdp(51234, 443, 1200) {
		t.Fatalf("normal QUIC upload (>128B) must be paced")
	}
	if ShouldBypassUpUdp(51234, 443, 0) {
		t.Fatalf("zero-length payload should not match small ACK bypass")
	}

	if !ShouldBypassDownUdp(53, 51234) || !ShouldBypassDownUdp(51234, 53) {
		t.Fatalf("DNS download must bypass")
	}
	if ShouldBypassDownUdp(443, 51234) {
		t.Fatalf("non-DNS download must NOT bypass")
	}
}

func TestDirectStatsResetAndSnapshot(t *testing.T) {
	table := NewUidRateTable(62500, 62500, newFakeClock())
	table.BytesDown.Add(1024)
	table.BytesUp.Add(256)
	table.DroppedUdpPackets.Add(3)
	table.DnsBypassPackets.Add(7)
	table.UidHits.Add(11)
	table.UidFallbacks.Add(2)

	snap := table.SnapshotStats()
	if snap.BytesDown != 1024 || snap.BytesUp != 256 || snap.DroppedUdpPackets != 3 ||
		snap.DnsBypassPackets != 7 || snap.UidHits != 11 || snap.UidFallbacks != 2 {
		t.Fatalf("unexpected snapshot: %+v", snap)
	}

	table.ResetStats()
	snap2 := table.SnapshotStats()
	if snap2 != (DirectStatsSnapshot{}) {
		t.Fatalf("expected zeroed snapshot after ResetStats, got %+v", snap2)
	}
}
