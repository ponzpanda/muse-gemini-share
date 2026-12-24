// Command bridge is a c-shared wrapper around xjasonlyu/tun2socks v2.7.0
// for in-process use from an Android VpnService app (BandLimiter).
//
// It preserves full ABI compatibility with v0.6/v0.7.2 (StartEngine / StopEngine /
// EngineVersion) while adding the v2 Direct Engine API that eliminates the
// loopback SOCKS5 hop and Java SocksServer completely:
//
//   - Direct mode builds the gVisor stack via fdbased.Open + core.CreateStack
//     and a custom adapter.TransportHandler (zero engine.Start log.Fatalf risk).
//   - Per-UID bandwidth shaping via a C/JNI callback invoked once per new TCP
//     connection or UDP session using ConnectivityManager.getConnectionOwnerUid().
//   - DNS (port 53) bypass, small outbound UDP ACK bypass (<=128B), TCP 4KB
//     GCRA pacing, bounded UDP SO_RCVBUF + 400ms early drop, and non-hanging
//     context-cancelled StopDirectEngine().
//
// Build (Android/arm64, API 26):
//
//	CGO_ENABLED=1 GOOS=android GOARCH=arm64 \
//	CC=<ndk>/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android26-clang \
//	go build -buildmode=c-shared -trimpath -ldflags "-w -s" \
//	  -o ../build/libtun2socks.so .
package main

/*
#include <stdlib.h>
#include "uid_callback.h"
*/
import "C"

import (
	"context"
	"fmt"
	"io"
	"net"
	"net/netip"
	"net/url"
	"runtime"
	"strconv"
	"sync"
	"sync/atomic"
	"time"
	"unsafe"

	"github.com/xjasonlyu/tun2socks/v2/core"
	"github.com/xjasonlyu/tun2socks/v2/core/adapter"
	"github.com/xjasonlyu/tun2socks/v2/core/device"
	"github.com/xjasonlyu/tun2socks/v2/core/device/fdbased"
	_ "github.com/xjasonlyu/tun2socks/v2/dns" // register DNS processors for legacy mode
	"github.com/xjasonlyu/tun2socks/v2/engine"
)

const (
	engineVersionString = "tun2socks v2.7.0 + bandlimiter-v2 (xjasonlyu, commit 8dda19e)"
	v2ApiVersionNumber  = 3
	stopWaitTimeout     = 2 * time.Second
)

type stackCloser interface {
	Close()
	Wait()
}

// uidResolverFunc resolves an Android UID for a flow's 5-tuple.
// Production uses resolveUidViaCallback (C/JNI); unit tests may inject a mock.
type uidResolverFunc func(proto int, localAddr netip.Addr, localPort uint16, remoteAddr netip.Addr, remotePort uint16) int32

var (
	mu sync.Mutex

	// Legacy SOCKS5 mode state (v0.6/v0.7.2 backward compatible).
	legacyRunning bool

	// v2 Direct engine state.
	directRunning bool
	directDev     device.Device
	directStack   stackCloser
	directHdl     *directHandler

	// Shared per-UID rate table (self-synchronized via its own RWMutex/atomics)
	// so SetUidRate/SetDefaultRate/GetDirectStats never contend on lifecycle mu.
	globalRates = NewUidRateTable(0, 0, nil)
)

var (
	tcpBufPool = sync.Pool{
		New: func() any {
			b := make([]byte, TcpPacingChunkBytes)
			return &b
		},
	}
	udpBufPool = sync.Pool{
		New: func() any {
			b := make([]byte, 65535)
			return &b
		},
	}
)

// ---------- Legacy v0.6 / v0.7.2 Exports (Backward Compatible) ----------

//export StartEngine
func StartEngine(tunFd C.int, proxyURL *C.char, mtu C.int, logLevel *C.char) C.int {
	mu.Lock()
	defer mu.Unlock()
	if legacyRunning || directRunning {
		return -1 // already running; stop first
	}
	if tunFd < 0 || C.bl_is_valid_fd(tunFd) == 0 {
		return -2 // invalid tun fd
	}
	if proxyURL == nil {
		return -3
	}
	proxy := C.GoString(proxyURL)
	u, err := url.Parse(proxy)
	if err != nil || u.Scheme != "socks5" || u.Host == "" {
		return -3 // proxy must look like socks5://[user:pass@]127.0.0.1:1080
	}
	host, portStr, err := net.SplitHostPort(u.Host)
	if err != nil || host == "" {
		return -3
	}
	portNum, err := strconv.Atoi(portStr)
	if err != nil || portNum < 1 || portNum > 65535 {
		return -3
	}
	if logLevel == nil {
		return -4
	}
	level := C.GoString(logLevel)
	switch level {
	case "debug", "info", "warn", "error", "silent":
	default:
		return -4
	}
	m := int(mtu)
	if m == 0 {
		m = 1500
	}
	if m < 576 || m > 9000 {
		return -5
	}

	engine.Insert(&engine.Key{
		Device:   fmt.Sprintf("fd://%d", int(tunFd)),
		Proxy:    proxy,
		MTU:      m,
		LogLevel: level,
	})
	engine.Start()
	legacyRunning = true
	return 0
}

//export StopEngine
func StopEngine() {
	mu.Lock()
	defer mu.Unlock()
	if !legacyRunning {
		return
	}
	engine.Stop() // also closes the tun fd (fdbased.FD.Close)
	legacyRunning = false
}

//export EngineVersion
func EngineVersion() *C.char {
	return C.CString(engineVersionString)
}

//export FreeCString
func FreeCString(s *C.char) {
	if s != nil {
		C.free(unsafe.Pointer(s))
	}
}

// ---------- v2 Direct Engine Exports ----------

//export V2ApiVersion
func V2ApiVersion() C.int {
	return C.int(v2ApiVersionNumber)
}

//export RegisterUidResolver
func RegisterUidResolver(fn unsafe.Pointer) {
	C.bl_set_uid_resolver_ptr(fn)
}

// StartDirectEngine starts the direct-dial gVisor data plane without any
// loopback SOCKS5 hop or engine.Start() log.Fatalf path.
//
// FD ownership: tunFd is duplicated via F_DUPFD_CLOEXEC so the caller retains
// ownership of its ParcelFileDescriptor (no detachFd() required, preventing
// Android fdsan double-close and startup-failure FD leaks).
//
// Return codes:
//
//	 0: started
//	-1: already running
//	-2: invalid tunFd or dup failed
//	-5: mtu out of range [576..9000]
//	-6: fdbased.Open failed
//	-7: core.CreateStack failed
//
//export StartDirectEngine
func StartDirectEngine(tunFd C.int, mtu C.int, defaultDownBps C.longlong, defaultUpBps C.longlong) C.int {
	return C.int(startDirectEngineGo(int(tunFd), int(mtu), int64(defaultDownBps), int64(defaultUpBps)))
}

func startDirectEngineGo(tunFd int, mtu int, defaultDownBps int64, defaultUpBps int64) int {
	mu.Lock()
	defer mu.Unlock()

	if legacyRunning || directRunning {
		return -1
	}
	if tunFd < 0 || C.bl_is_valid_fd(C.int(tunFd)) == 0 {
		return -2
	}
	m := mtu
	if m == 0 {
		m = 1500
	}
	if m < 576 || m > 9000 {
		return -5
	}

	dupFd := int(C.bl_dup_fd_cloexec(C.int(tunFd)))
	if dupFd < 0 {
		return -2
	}

	dev, err := fdbased.Open(strconv.Itoa(dupFd), uint32(m), 0)
	if err != nil {
		C.bl_close_fd(C.int(dupFd))
		return -6
	}

	globalRates.SetDefaultRate(defaultDownBps, defaultUpBps)
	globalRates.ResetStats()

	handler := newDirectHandler(globalRates, resolveUidViaCallback)
	stk, err := core.CreateStack(&core.Config{
		LinkEndpoint:     dev,
		TransportHandler: handler,
	})
	if err != nil {
		handler.stop()
		dev.Close() // closes dupFd
		return -7
	}

	directDev = dev
	directStack = stk
	directHdl = handler
	directRunning = true
	return 0
}

//export StopDirectEngine
func StopDirectEngine() {
	stopDirectEngineGo()
}

func stopDirectEngineGo() {
	mu.Lock()
	defer mu.Unlock()
	if !directRunning {
		return
	}
	dev := directDev
	stk := directStack
	hdl := directHdl
	directDev = nil
	directStack = nil
	directHdl = nil
	directRunning = false

	// Hold lifecycle mu across teardown (bounded by stopWaitTimeout) so a
	// concurrent StartDirectEngine/StartEngine cannot overlap with teardown.
	// 1. Cancel all pacing waits & close every active upstream/gVisor socket.
	if hdl != nil {
		hdl.stop()
	}
	// 2. Signal gVisor stack stop BEFORE closing the TUN fd to avoid FD-reuse
	// races with the fdbased read dispatcher.
	if stk != nil {
		stk.Close()
	}
	// 3. Close our duplicated TUN fd so any pending I/O unblocks cleanly.
	if dev != nil {
		dev.Close()
	}

	done := make(chan struct{})
	go func() {
		if stk != nil {
			stk.Wait()
		}
		if hdl != nil {
			hdl.wait()
		}
		close(done)
	}()

	timer := time.NewTimer(stopWaitTimeout)
	defer timer.Stop()
	select {
	case <-done:
	case <-timer.C:
	}
}

//export SetUidRate
func SetUidRate(uid C.int, downBps C.longlong, upBps C.longlong) {
	globalRates.SetUidRate(int32(uid), int64(downBps), int64(upBps))
}

//export SetDefaultRate
func SetDefaultRate(downBps C.longlong, upBps C.longlong) {
	globalRates.SetDefaultRate(int64(downBps), int64(upBps))
}

//export SetUidBurst
func SetUidBurst(uid C.int, downBurstBytes C.longlong, upBurstBytes C.longlong) {
	globalRates.SetUidBurst(int32(uid), int64(downBurstBytes), int64(upBurstBytes))
}

//export SetDefaultBurst
func SetDefaultBurst(downBurstBytes C.longlong, upBurstBytes C.longlong) {
	globalRates.SetDefaultBurst(int64(downBurstBytes), int64(upBurstBytes))
}

//export GetDirectStats
func GetDirectStats(out6 *C.longlong) {
	if out6 == nil {
		return
	}
	snap := globalRates.SnapshotStats()
	dst := unsafe.Slice(out6, 6)
	dst[0] = C.longlong(snap.BytesDown)
	dst[1] = C.longlong(snap.BytesUp)
	dst[2] = C.longlong(snap.DroppedUdpPackets)
	dst[3] = C.longlong(snap.DnsBypassPackets)
	dst[4] = C.longlong(snap.UidHits)
	dst[5] = C.longlong(snap.UidFallbacks)
}

//export GetDirectStatsV2
func GetDirectStatsV2(out12 *C.longlong) {
	if out12 == nil {
		return
	}
	snap := globalRates.SnapshotStats()
	dst := unsafe.Slice(out12, 12)
	dst[0] = C.longlong(snap.BytesDown)
	dst[1] = C.longlong(snap.BytesUp)
	dst[2] = C.longlong(snap.DroppedUdpPackets)
	dst[3] = C.longlong(snap.DnsBypassPackets)
	dst[4] = C.longlong(snap.UidHits)
	dst[5] = C.longlong(snap.UidFallbacks)
	dst[6] = C.longlong(snap.FlowsTotal)
	dst[7] = C.longlong(snap.BurstConsumedBytes)
	dst[8] = C.longlong(snap.BurstDepletions)
	dst[9] = C.longlong(snap.WaitCapHits)
	dst[10] = C.longlong(snap.ActiveSeconds)
	dst[11] = 0
}

//export GetUidStats
func GetUidStats(uid C.int, out8 *C.longlong) {
	if out8 == nil {
		return
	}
	snap := globalRates.SnapshotUidStats(int32(uid))
	dst := unsafe.Slice(out8, 8)
	dst[0] = C.longlong(snap.BytesDown)
	dst[1] = C.longlong(snap.BytesUp)
	dst[2] = C.longlong(snap.Flows)
	dst[3] = C.longlong(snap.BurstConsumedBytes)
	dst[4] = C.longlong(snap.BurstDepletions)
	dst[5] = C.longlong(snap.WaitCapHits)
	dst[6] = C.longlong(snap.ActiveSeconds)
	dst[7] = C.longlong(snap.DroppedUdpPackets)
}

// ---------- Direct TransportHandler Implementation ----------

type activeConnSet struct {
	mu     sync.Mutex
	closed bool
	items  map[io.Closer]struct{}
}

func newActiveConnSet() *activeConnSet {
	return &activeConnSet{items: make(map[io.Closer]struct{})}
}

func (s *activeConnSet) Add(c io.Closer) bool {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		_ = c.Close()
		return false
	}
	s.items[c] = struct{}{}
	s.mu.Unlock()
	return true
}

func (s *activeConnSet) Remove(c io.Closer) {
	s.mu.Lock()
	delete(s.items, c)
	s.mu.Unlock()
}

func (s *activeConnSet) CloseAll() {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		return
	}
	s.closed = true
	toClose := make([]io.Closer, 0, len(s.items))
	for c := range s.items {
		toClose = append(toClose, c)
	}
	clear(s.items)
	s.mu.Unlock()

	for _, c := range toClose {
		_ = c.Close()
	}
}

type directHandler struct {
	ctx        context.Context
	cancel     context.CancelFunc
	rates      *UidRateTable
	resolveUid uidResolverFunc
	dnsPort    uint16 // 53 in production; overridable in unit tests
	conns      *activeConnSet
	tcpSem     chan struct{}
	udpSem     chan struct{}

	mu      sync.Mutex
	stopped bool
	wg      sync.WaitGroup
}

var _ adapter.TransportHandler = (*directHandler)(nil)

func newDirectHandler(rates *UidRateTable, resolver uidResolverFunc) *directHandler {
	if resolver == nil {
		resolver = resolveUidViaCallback
	}
	ctx, cancel := context.WithCancel(context.Background())
	return &directHandler{
		ctx:        ctx,
		cancel:     cancel,
		rates:      rates,
		resolveUid: resolver,
		dnsPort:    DnsPort,
		conns:      newActiveConnSet(),
		tcpSem:     make(chan struct{}, MaxConcurrentTCP),
		udpSem:     make(chan struct{}, MaxConcurrentUDP),
	}
}

func (h *directHandler) isDns(srcPort, dstPort uint16) bool {
	return srcPort == h.dnsPort || dstPort == h.dnsPort
}

func (h *directHandler) tryBegin() bool {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.stopped {
		return false
	}
	h.wg.Add(1)
	return true
}

func (h *directHandler) stop() {
	h.mu.Lock()
	h.stopped = true
	h.mu.Unlock()
	h.cancel()
	h.conns.CloseAll()
}

func (h *directHandler) wait() {
	h.wg.Wait()
}

func (h *directHandler) HandleTCP(conn adapter.TCPConn) {
	if !h.tryBegin() {
		_ = conn.Close()
		return
	}
	go func() {
		defer h.wg.Done()
		h.serveTCP(conn)
	}()
}

func (h *directHandler) HandleUDP(uc adapter.UDPConn) {
	if !h.tryBegin() {
		_ = uc.Close()
		return
	}
	go func() {
		defer h.wg.Done()
		h.serveUDP(uc)
	}()
}

func resolveUidViaCallback(proto int, localAddr netip.Addr, localPort uint16, remoteAddr netip.Addr, remotePort uint16) int32 {
	lBytes := localAddr.Unmap().AsSlice()
	rBytes := remoteAddr.Unmap().AsSlice()
	if (len(lBytes) != 4 && len(lBytes) != 16) || (len(rBytes) != 4 && len(rBytes) != 16) {
		return InvalidUid
	}
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	uid := C.bl_invoke_uid_resolver(
		C.int(proto),
		(*C.uchar)(unsafe.Pointer(&lBytes[0])), C.int(len(lBytes)), C.int(localPort),
		(*C.uchar)(unsafe.Pointer(&rBytes[0])), C.int(len(rBytes)), C.int(remotePort),
	)
	return int32(uid)
}

func closeWrite(c any) {
	if cw, ok := c.(interface{ CloseWrite() error }); ok {
		_ = cw.CloseWrite()
	}
}

func (h *directHandler) serveTCP(origin adapter.TCPConn) {
	select {
	case h.tcpSem <- struct{}{}:
		defer func() { <-h.tcpSem }()
	default:
		_ = origin.Close()
		return
	}

	if !h.conns.Add(origin) {
		return
	}
	defer func() {
		h.conns.Remove(origin)
		_ = origin.Close()
	}()

	id := origin.ID()
	srcAddr, ok1 := netip.AddrFromSlice(id.RemoteAddress.AsSlice())
	dstAddr, ok2 := netip.AddrFromSlice(id.LocalAddress.AsSlice())
	if !ok1 || !ok2 {
		return
	}
	srcPort := id.RemotePort
	dstPort := id.LocalPort
	isDns := h.isDns(srcPort, dstPort)

	var pair *UidPacerPair
	if !isDns {
		uid := h.resolveUid(ProtoTCP, srcAddr, srcPort, dstAddr, dstPort)
		pair, _ = h.rates.ResolvePair(uid)
		h.rates.RecordFlow(pair)
	}

	// BandLimiter's own UID is excluded from VPN allowedApplications (SPEC §3.5),
	// so upstream dials go direct over the underlying network without protect().
	dialer := &net.Dialer{
		Timeout:   TcpDialTimeout,
		KeepAlive: 30 * time.Second,
	}
	upstream, err := dialer.DialContext(h.ctx, "tcp", netip.AddrPortFrom(dstAddr.Unmap(), dstPort).String())
	if err != nil {
		return
	}
	if !h.conns.Add(upstream) {
		return
	}
	defer func() {
		h.conns.Remove(upstream)
		_ = upstream.Close()
	}()

	if tc, ok := upstream.(*net.TCPConn); ok {
		_ = tc.SetNoDelay(true)
	}

	var downPacer, upPacer *TokenPacer
	if pair != nil {
		downPacer = pair.Down
		upPacer = pair.Up
	}

	sessCtx, sessCancel := context.WithCancel(h.ctx)
	defer sessCancel()

	var upPeerEOF atomic.Bool
	var downPeerEOF atomic.Bool

	var pumpWG sync.WaitGroup
	pumpWG.Add(1)
	go func() {
		defer pumpWG.Done()
		cleanEOF := h.pumpTCP(sessCtx, origin, upstream, upPacer, pair, false, isDns, &upPeerEOF, &downPeerEOF)
		if cleanEOF {
			downPeerEOF.Store(true)
			closeWrite(upstream)
			_ = upstream.SetReadDeadline(time.Now().Add(TcpHalfCloseDrainTimeout))
		} else {
			sessCancel()
			_ = origin.Close()
			_ = upstream.Close()
		}
	}()

	cleanEOF := h.pumpTCP(sessCtx, upstream, origin, downPacer, pair, true, isDns, &downPeerEOF, &upPeerEOF)
	if cleanEOF {
		upPeerEOF.Store(true)
		closeWrite(origin)
		_ = origin.SetReadDeadline(time.Now().Add(TcpHalfCloseDrainTimeout))
	} else {
		sessCancel()
		_ = origin.Close()
		_ = upstream.Close()
	}
	pumpWG.Wait()
}

func (h *directHandler) pumpTCP(
	ctx context.Context,
	src, dst net.Conn,
	pacer *TokenPacer,
	pair *UidPacerPair,
	isDown bool,
	isDns bool,
	myPeerEOF *atomic.Bool,
	otherPeerEOF *atomic.Bool,
) bool {
	bufPtr := tcpBufPool.Get().(*[]byte)
	buf := *bufPtr
	defer tcpBufPool.Put(bufPtr)

	for {
		if ctx.Err() != nil {
			return false
		}
		readTimeout := TcpIdleTimeout
		if myPeerEOF.Load() {
			readTimeout = TcpHalfCloseDrainTimeout
		}
		_ = src.SetReadDeadline(time.Now().Add(readTimeout))
		n, err := src.Read(buf)
		if n > 0 {
			if !isDns && pacer != nil {
				if acqErr := pacer.AcquireWithWaitCap(ctx, n, TcpMaxQueueWait); acqErr != nil {
					return false
				}
			}
			_ = dst.SetWriteDeadline(time.Now().Add(TcpIdleTimeout))
			if _, werr := dst.Write(buf[:n]); werr != nil {
				return false
			}
			// Keep the reverse direction alive during long unidirectional transfers
			// (e.g. >180s downloads where the client sends no application-layer uploads).
			if !otherPeerEOF.Load() {
				_ = dst.SetReadDeadline(time.Now().Add(TcpIdleTimeout))
			}
			h.rates.RecordTransfer(pair, isDown, int64(n))
		}
		if err != nil {
			return err == io.EOF
		}
	}
}

func (h *directHandler) serveUDP(uc adapter.UDPConn) {
	select {
	case h.udpSem <- struct{}{}:
		defer func() { <-h.udpSem }()
	default:
		_ = uc.Close()
		return
	}

	if !h.conns.Add(uc) {
		return
	}
	defer func() {
		h.conns.Remove(uc)
		_ = uc.Close()
	}()

	id := uc.ID()
	srcAddr, ok1 := netip.AddrFromSlice(id.RemoteAddress.AsSlice())
	dstAddr, ok2 := netip.AddrFromSlice(id.LocalAddress.AsSlice())
	if !ok1 || !ok2 {
		return
	}
	srcPort := id.RemotePort
	dstPort := id.LocalPort
	dstNorm := dstAddr.Unmap()
	dstAP := netip.AddrPortFrom(dstNorm, dstPort)
	isDns := h.isDns(srcPort, dstPort)

	idleTimeout := UdpIdleTimeout
	if isDns {
		idleTimeout = UdpDnsIdleTimeout
	}

	var pair *UidPacerPair
	if !isDns {
		uid := h.resolveUid(ProtoUDP, srcAddr, srcPort, dstAddr, dstPort)
		pair, _ = h.rates.ResolvePair(uid)
		h.rates.RecordFlow(pair)
	}

	udpNet := "udp4"
	if dstNorm.Is6() {
		udpNet = "udp6"
	}
	upstream, err := net.ListenUDP(udpNet, nil)
	if err != nil {
		return
	}
	// Limit kernel UDP receive buffer to bound standing queue delay (bufferbloat)
	// under QUIC/BBR throttling. Best-effort; ignore error if kernel clamps it.
	_ = upstream.SetReadBuffer(UdpRcvBufBytes)

	if !h.conns.Add(upstream) {
		return
	}
	defer func() {
		h.conns.Remove(upstream)
		_ = upstream.Close()
	}()

	sessCtx, sessCancel := context.WithCancel(h.ctx)
	defer sessCancel()

	var wg sync.WaitGroup
	wg.Add(2)

	// Upstream: app (gVisor) -> destination server
	go func() {
		defer wg.Done()
		defer func() {
			sessCancel()
			_ = upstream.Close()
		}()
		bufPtr := udpBufPool.Get().(*[]byte)
		buf := *bufPtr
		defer udpBufPool.Put(bufPtr)

		for {
			if sessCtx.Err() != nil {
				return
			}
			_ = uc.SetReadDeadline(time.Now().Add(idleTimeout))
			n, _, err := uc.ReadFrom(buf)
			if err != nil {
				return
			}
			if n <= 0 {
				continue
			}
			if isDns {
				h.rates.DnsBypassPackets.Add(1)
			} else if pair != nil && !(n <= UdpSmallAckBypassMaxBytes) {
				if acqErr := pair.Up.AcquireWithWaitCap(sessCtx, n, TcpMaxQueueWait); acqErr != nil {
					return
				}
			}
			if _, werr := upstream.WriteToUDPAddrPort(buf[:n], dstAP); werr != nil {
				return
			}
			h.rates.RecordTransfer(pair, false, int64(n))
			_ = upstream.SetReadDeadline(time.Now().Add(idleTimeout))
		}
	}()

	// Downstream: destination server -> app (gVisor)
	go func() {
		defer wg.Done()
		defer func() {
			sessCancel()
			_ = uc.Close()
		}()
		bufPtr := udpBufPool.Get().(*[]byte)
		buf := *bufPtr
		defer udpBufPool.Put(bufPtr)

		for {
			if sessCtx.Err() != nil {
				return
			}
			_ = upstream.SetReadDeadline(time.Now().Add(idleTimeout))
			n, fromAP, err := upstream.ReadFromUDPAddrPort(buf)
			if err != nil {
				return
			}
			if n <= 0 {
				continue
			}
			// Symmetric-NAT filter matching tun2socks tunnel/udp.go.
			if fromAP.Addr().Unmap() != dstNorm || fromAP.Port() != dstPort {
				continue
			}
			if isDns {
				h.rates.DnsBypassPackets.Add(1)
			} else if pair != nil {
				ok, acqErr := pair.Down.TryAcquireWithMaxWait(sessCtx, n, UdpDownMaxWait)
				if acqErr != nil {
					return
				}
				if !ok {
					h.rates.RecordDroppedUdp(pair)
					continue
				}
			}
			if _, werr := uc.WriteTo(buf[:n], nil); werr != nil {
				return
			}
			h.rates.RecordTransfer(pair, true, int64(n))
			_ = uc.SetReadDeadline(time.Now().Add(idleTimeout))
		}
	}()

	wg.Wait()
}

func main() {} // required for buildmode=c-shared
