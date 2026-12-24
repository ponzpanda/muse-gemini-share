package main

import (
	"bytes"
	"io"
	"net"
	"net/netip"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"golang.org/x/sys/unix"
	"gvisor.dev/gvisor/pkg/tcpip"
	"gvisor.dev/gvisor/pkg/tcpip/stack"
)

// fakeAdapterTCPConn wraps a net.Conn (from net.Pipe) as an adapter.TCPConn
// for testing directHandler.HandleTCP end-to-end against a real loopback server.
type fakeAdapterTCPConn struct {
	net.Conn
	id stack.TransportEndpointID
}

func (c *fakeAdapterTCPConn) ID() stack.TransportEndpointID {
	return c.id
}

// fakeAdapterUDPConn implements adapter.UDPConn backed by buffered Go channels.
type fakeAdapterUDPConn struct {
	id       stack.TransportEndpointID
	inCh     chan []byte // app -> engine
	outCh    chan []byte // engine -> app
	closed   chan struct{}
	closeOne sync.Once
	mu       sync.Mutex
	rDead    time.Time
}

func newFakeAdapterUDPConn(id stack.TransportEndpointID) *fakeAdapterUDPConn {
	return &fakeAdapterUDPConn{
		id:     id,
		inCh:   make(chan []byte, 64),
		outCh:  make(chan []byte, 64),
		closed: make(chan struct{}),
	}
}

func (c *fakeAdapterUDPConn) ID() stack.TransportEndpointID { return c.id }

func (c *fakeAdapterUDPConn) ReadFrom(p []byte) (int, net.Addr, error) {
	c.mu.Lock()
	dl := c.rDead
	c.mu.Unlock()

	var timerC <-chan time.Time
	var timer *time.Timer
	if !dl.IsZero() {
		d := time.Until(dl)
		if d <= 0 {
			return 0, nil, &timeoutErr{}
		}
		timer = time.NewTimer(d)
		defer timer.Stop()
		timerC = timer.C
	}

	select {
	case <-c.closed:
		return 0, nil, net.ErrClosed
	case data := <-c.inCh:
		n := copy(p, data)
		return n, &net.UDPAddr{IP: net.IPv4(172, 19, 0, 1), Port: int(c.id.RemotePort)}, nil
	case <-timerC:
		return 0, nil, &timeoutErr{}
	}
}

func (c *fakeAdapterUDPConn) WriteTo(p []byte, _ net.Addr) (int, error) {
	cp := append([]byte(nil), p...)
	select {
	case <-c.closed:
		return 0, net.ErrClosed
	case c.outCh <- cp:
		return len(p), nil
	}
}

func (c *fakeAdapterUDPConn) Close() error {
	c.closeOne.Do(func() { close(c.closed) })
	return nil
}

func (c *fakeAdapterUDPConn) Read(p []byte) (int, error) {
	n, _, err := c.ReadFrom(p)
	return n, err
}

func (c *fakeAdapterUDPConn) Write(p []byte) (int, error) {
	return c.WriteTo(p, nil)
}

func (c *fakeAdapterUDPConn) LocalAddr() net.Addr {
	return &net.UDPAddr{IP: net.IP(c.id.LocalAddress.AsSlice()), Port: int(c.id.LocalPort)}
}

func (c *fakeAdapterUDPConn) RemoteAddr() net.Addr {
	return &net.UDPAddr{IP: net.IP(c.id.RemoteAddress.AsSlice()), Port: int(c.id.RemotePort)}
}

func (c *fakeAdapterUDPConn) SetDeadline(t time.Time) error      { return c.SetReadDeadline(t) }
func (c *fakeAdapterUDPConn) SetWriteDeadline(_ time.Time) error { return nil }
func (c *fakeAdapterUDPConn) SetReadDeadline(t time.Time) error {
	c.mu.Lock()
	c.rDead = t
	c.mu.Unlock()
	return nil
}

type timeoutErr struct{}

func (*timeoutErr) Error() string   { return "i/o timeout" }
func (*timeoutErr) Timeout() bool   { return true }
func (*timeoutErr) Temporary() bool { return true }

func makeEndpointID(srcIP string, srcPort uint16, dstIP string, dstPort uint16) stack.TransportEndpointID {
	s := netip.MustParseAddr(srcIP).As4()
	d := netip.MustParseAddr(dstIP).As4()
	return stack.TransportEndpointID{
		RemoteAddress: tcpip.AddrFrom4(s),
		RemotePort:    srcPort,
		LocalAddress:  tcpip.AddrFrom4(d),
		LocalPort:     dstPort,
	}
}

func TestStartDirectEngineValidationAndLifecycle(t *testing.T) {
	// Invalid FDs must return -2 without crashing (zero engine.Start Fatalf risk).
	if rc := startDirectEngineGo(-1, 1500, 62500, 62500); rc != -2 {
		t.Fatalf("negative fd rc = %d, want -2", rc)
	}
	if rc := startDirectEngineGo(999999, 1500, 62500, 62500); rc != -2 {
		t.Fatalf("non-existent fd rc = %d, want -2", rc)
	}

	// Create a valid socketpair to exercise fdbased.Open + core.CreateStack.
	fds, err := unix.Socketpair(unix.AF_UNIX, unix.SOCK_DGRAM, 0)
	if err != nil {
		t.Fatalf("Socketpair failed: %v", err)
	}
	defer func() {
		_ = unix.Close(fds[0])
		_ = unix.Close(fds[1])
	}()

	// MTU bounds check.
	if rc := startDirectEngineGo(fds[0], 100, 62500, 62500); rc != -5 {
		t.Fatalf("small mtu rc = %d, want -5", rc)
	}
	if rc := startDirectEngineGo(fds[0], 10000, 62500, 62500); rc != -5 {
		t.Fatalf("large mtu rc = %d, want -5", rc)
	}

	// Start direct engine (mtu=0 defaults to 1500).
	if rc := startDirectEngineGo(fds[0], 0, 62500, 62500); rc != 0 {
		t.Fatalf("startDirectEngineGo rc = %d, want 0", rc)
	}
	// Second start while running must return -1.
	if rc := startDirectEngineGo(fds[0], 1500, 62500, 62500); rc != -1 {
		t.Fatalf("duplicate start rc = %d, want -1", rc)
	}

	// Stop must finish cleanly well within stopWaitTimeout.
	t0 := time.Now()
	stopDirectEngineGo()
	if elapsed := time.Since(t0); elapsed > 1500*time.Millisecond {
		t.Fatalf("stopDirectEngineGo took %v, expected prompt teardown", elapsed)
	}

	// Caller's original FD must still be open because StartDirectEngine dup'd it (fdsan safe).
	if _, err := unix.FcntlInt(uintptr(fds[0]), unix.F_GETFD, 0); err != nil {
		t.Fatalf("caller fd was unexpectedly closed by StopDirectEngine: %v", err)
	}

	// Restart & stop again to verify clean reusability.
	if rc := startDirectEngineGo(fds[0], 1500, 37500, 37500); rc != 0 {
		t.Fatalf("restart rc = %d, want 0", rc)
	}
	stopDirectEngineGo()
	// Idempotent extra stop must be safe.
	stopDirectEngineGo()
}

func TestDirectHandlerTcpPerUidAndFallback(t *testing.T) {
	// Real local TCP echo server (proves direct dial without SOCKS5).
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("net.Listen failed: %v", err)
	}
	defer ln.Close()
	dstPort := uint16(ln.Addr().(*net.TCPAddr).Port)

	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go func(conn net.Conn) {
				defer conn.Close()
				_, _ = io.Copy(conn, conn)
			}(c)
		}
	}()

	const (
		uidBrave int32 = 10438
		uidX     int32 = 10282
	)
	rates := NewUidRateTable(37500, 37500, nil) // fallback 300 kbps
	rates.SetUidRate(uidBrave, 62500, 62500)    // 500 kbps
	rates.SetUidRate(uidX, 125000, 125000)      // 1000 kbps

	var resolverCalls atomic.Int32
	resolver := func(proto int, localAddr netip.Addr, localPort uint16, remoteAddr netip.Addr, remotePort uint16) int32 {
		resolverCalls.Add(1)
		if proto != ProtoTCP {
			t.Errorf("expected ProtoTCP (%d), got %d", ProtoTCP, proto)
		}
		if localAddr != netip.MustParseAddr("172.19.0.1") {
			t.Errorf("unexpected localAddr %v", localAddr)
		}
		if remoteAddr != netip.MustParseAddr("127.0.0.1") || remotePort != dstPort {
			t.Errorf("unexpected remote %v:%d", remoteAddr, remotePort)
		}
		switch localPort {
		case 41001:
			return uidBrave
		case 41002:
			return uidX
		default:
			return InvalidUid // simulate getConnectionOwnerUid failure
		}
	}

	h := newDirectHandler(rates, resolver)
	defer func() {
		h.stop()
		h.wait()
	}()

	runEcho := func(srcPort uint16, payload []byte) {
		t.Helper()
		appSide, engineSide := net.Pipe()
		h.HandleTCP(&fakeAdapterTCPConn{
			Conn: engineSide,
			id:   makeEndpointID("172.19.0.1", srcPort, "127.0.0.1", dstPort),
		})
		go func() {
			_, _ = appSide.Write(payload)
		}()
		got := make([]byte, len(payload))
		_ = appSide.SetReadDeadline(time.Now().Add(3 * time.Second))
		if _, err := io.ReadFull(appSide, got); err != nil {
			t.Fatalf("TCP echo read failed (port %d): %v", srcPort, err)
		}
		_ = appSide.Close()
		if !bytes.Equal(got, payload) {
			t.Fatalf("TCP echo mismatch on port %d", srcPort)
		}
	}

	payload := bytes.Repeat([]byte("BandLimiterV2"), 200) // 2600B
	runEcho(41001, payload)                              // Brave UID hit
	runEcho(41002, payload)                              // X UID hit
	runEcho(41003, payload)                              // INVALID_UID -> fallback rate

	// Ensure all handler goroutines have flushed final byte counters before asserting.
	h.stop()
	h.wait()

	// Resolver must be invoked strictly once per flow (3 flows = 3 calls).
	if got := resolverCalls.Load(); got != 3 {
		t.Fatalf("resolverCalls = %d, want 3 (once per TCP flow)", got)
	}
	snap := rates.SnapshotStats()
	if snap.UidHits != 2 || snap.UidFallbacks != 1 {
		t.Fatalf("UID stats = hits:%d fallbacks:%d, want 2/1", snap.UidHits, snap.UidFallbacks)
	}
	if snap.FlowsTotal != 3 {
		t.Fatalf("FlowsTotal = %d, want 3", snap.FlowsTotal)
	}
	braveStats := rates.SnapshotUidStats(uidBrave)
	if braveStats.Flows != 1 || braveStats.BytesDown < int64(len(payload)) || braveStats.BytesUp < int64(len(payload)) {
		t.Fatalf("Brave per-UID stats mismatch: %+v", braveStats)
	}
	defStats := rates.SnapshotUidStats(InvalidUid)
	if defStats.Flows != 1 || defStats.BytesDown < int64(len(payload)) {
		t.Fatalf("Fallback per-UID stats mismatch: %+v", defStats)
	}
	wantMinBytes := int64(3 * len(payload))
	if snap.BytesUp < wantMinBytes || snap.BytesDown < wantMinBytes {
		t.Fatalf("byte stats too small: up=%d down=%d, want >=%d", snap.BytesUp, snap.BytesDown, wantMinBytes)
	}
}

func TestDirectHandlerUdpPerUidFallbackAndDnsBypass(t *testing.T) {
	// 1) UDP echo server for normal app traffic.
	echoSrv, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1), Port: 0})
	if err != nil {
		t.Fatalf("ListenUDP echo failed: %v", err)
	}
	defer echoSrv.Close()
	echoPort := uint16(echoSrv.LocalAddr().(*net.UDPAddr).Port)
	go func() {
		buf := make([]byte, 2048)
		for {
			n, addr, err := echoSrv.ReadFromUDP(buf)
			if err != nil {
				return
			}
			_, _ = echoSrv.WriteToUDP(buf[:n], addr)
		}
	}()

	// 2) Mock DNS server responding with 300B packets (>128B so not small-ACK bypass).
	dnsSrv, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1), Port: 0})
	if err != nil {
		t.Fatalf("ListenUDP dns failed: %v", err)
	}
	defer dnsSrv.Close()
	dnsPort := uint16(dnsSrv.LocalAddr().(*net.UDPAddr).Port)
	go func() {
		buf := make([]byte, 2048)
		resp := bytes.Repeat([]byte{0x42}, 300)
		for {
			_, addr, err := dnsSrv.ReadFromUDP(buf)
			if err != nil {
				return
			}
			_, _ = dnsSrv.WriteToUDP(resp, addr)
		}
	}()

	// Ultra-slow fallback (1000 B/s) proves DNS bypass is truly unthrottled.
	rates := NewUidRateTable(1000, 1000, nil)
	rates.SetUidRate(10500, 62500, 62500) // YouTube 500 kbps

	var resolverCalls atomic.Int32
	resolver := func(proto int, _ netip.Addr, localPort uint16, _ netip.Addr, _ uint16) int32 {
		resolverCalls.Add(1)
		if proto != ProtoUDP {
			t.Errorf("expected ProtoUDP (%d), got %d", ProtoUDP, proto)
		}
		if localPort == 52001 {
			return 10500
		}
		return InvalidUid
	}

	h := newDirectHandler(rates, resolver)
	h.dnsPort = dnsPort
	defer func() {
		h.stop()
		h.wait()
	}()

	// A) YouTube UID UDP flow (1 UID lookup across multiple datagrams).
	ytConn := newFakeAdapterUDPConn(makeEndpointID("172.19.0.1", 52001, "127.0.0.1", echoPort))
	h.HandleUDP(ytConn)
	msg := bytes.Repeat([]byte("QUIC"), 50) // 200B (>128B)
	for i := 0; i < 3; i++ {
		ytConn.inCh <- msg
		select {
		case got := <-ytConn.outCh:
			if !bytes.Equal(got, msg) {
				t.Fatalf("YouTube UDP echo mismatch at %d", i)
			}
		case <-time.After(2 * time.Second):
			t.Fatalf("timeout waiting for YouTube UDP echo %d", i)
		}
	}
	_ = ytConn.Close()

	// B) UID resolution failure -> fallback rate still delivers packets cleanly.
	fbConn := newFakeAdapterUDPConn(makeEndpointID("172.19.0.1", 52002, "127.0.0.1", echoPort))
	h.HandleUDP(fbConn)
	fbConn.inCh <- msg
	select {
	case got := <-fbConn.outCh:
		if !bytes.Equal(got, msg) {
			t.Fatalf("fallback UDP echo mismatch")
		}
	case <-time.After(2 * time.Second):
		t.Fatalf("timeout waiting for fallback UDP echo")
	}
	_ = fbConn.Close()

	// C) DNS bypass: 80 x 300B = 24KB (>16KB burst) at 1KB/s fallback would take >8s if throttled.
	dnsConn := newFakeAdapterUDPConn(makeEndpointID("172.19.0.1", 52003, "127.0.0.1", dnsPort))
	h.HandleUDP(dnsConn)
	query := bytes.Repeat([]byte{0x11}, 200)
	t0 := time.Now()
	for i := 0; i < 80; i++ {
		dnsConn.inCh <- query
		select {
		case got := <-dnsConn.outCh:
			if len(got) != 300 {
				t.Fatalf("DNS response len = %d, want 300", len(got))
			}
		case <-time.After(2 * time.Second):
			t.Fatalf("timeout waiting for DNS response %d", i)
		}
	}
	elapsed := time.Since(t0)
	_ = dnsConn.Close()
	if elapsed > 1500*time.Millisecond {
		t.Fatalf("DNS bypass took %v (expected <1.5s; throttling leaked into DNS)", elapsed)
	}

	// Resolver called strictly once per non-DNS UDP session (2 total; 0 for DNS).
	if got := resolverCalls.Load(); got != 2 {
		t.Fatalf("resolverCalls = %d, want 2 (1 YT + 1 fallback, 0 DNS)", got)
	}
	snap := rates.SnapshotStats()
	if snap.UidHits != 1 || snap.UidFallbacks != 1 {
		t.Fatalf("UID stats = hits:%d fallbacks:%d, want 1/1", snap.UidHits, snap.UidFallbacks)
	}
	if snap.DnsBypassPackets < 160 {
		t.Fatalf("DnsBypassPackets = %d, want >= 160 (80 up + 80 down)", snap.DnsBypassPackets)
	}
	if snap.DroppedUdpPackets != 0 {
		t.Fatalf("DroppedUdpPackets = %d, want 0", snap.DroppedUdpPackets)
	}
}
