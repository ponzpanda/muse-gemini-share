// Command bridge is a c-shared wrapper around xjasonlyu/tun2socks v2.7.0's
// embeddable engine package, for in-process use from an Android VpnService app.
//
// Build (Android/arm64, API 26):
//
//	CGO_ENABLED=1 GOOS=android GOARCH=arm64 \
//	CC=<ndk>/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android26-clang \
//	go build -buildmode=c-shared -trimpath -ldflags "-w -s" \
//	  -o libtun2socks.so .
//
// Exported C ABI (see the generated libtun2socks.h):
//
//	int  StartEngine(int tunFd, const char* proxyUrl, int mtu, const char* logLevel);
//	void StopEngine(void);
//	const char* EngineVersion(void);
//
// StartEngine returns 0 when the engine was handed a valid configuration.
// NOTE: tun2socks' engine.Start() itself calls log.Fatalf on an internal
// start error (os.Exit inside the host process). The wrapper therefore
// validates every input BEFORE calling Start, so a bad fd / bad proxy URL
// can never reach the fatal path. Callers must still guarantee:
//   - StartEngine is called at most once until StopEngine returns.
//   - tunFd stays open for the whole session (the engine closes it on Stop).
package main

/*
#include <stdlib.h>
#include <fcntl.h>
#include <unistd.h>

// fcntl is variadic and cannot be called from cgo directly; wrap it.
static int is_valid_fd(int fd) { return fcntl(fd, F_GETFD) != -1; }
*/
import "C"

import (
	"fmt"
	"net/url"
	"sync"
	"unsafe"

	"github.com/xjasonlyu/tun2socks/v2/engine"
	_ "github.com/xjasonlyu/tun2socks/v2/dns" // register DNS processors, as main.go does
)

var (
	mu      sync.Mutex
	running bool
)

//export StartEngine
func StartEngine(tunFd C.int, proxyURL *C.char, mtu C.int, logLevel *C.char) C.int {
	mu.Lock()
	defer mu.Unlock()
	if running {
		return -1 // already running; call StopEngine first
	}
	// --- validate everything before touching engine.Start (see header note) ---
	if tunFd < 0 || C.is_valid_fd(tunFd) == 0 {
		return -2 // invalid tun fd
	}
	proxy := C.GoString(proxyURL)
	u, err := url.Parse(proxy)
	if err != nil || u.Scheme != "socks5" || u.Host == "" {
		return -3 // proxy must look like socks5://127.0.0.1:1080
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
	running = true
	return 0
}

//export StopEngine
func StopEngine() {
	mu.Lock()
	defer mu.Unlock()
	if !running {
		return
	}
	engine.Stop() // also closes the tun fd (fdbased.FD.Close)
	running = false
}

//export EngineVersion
func EngineVersion() *C.char {
	return C.CString("tun2socks v2.7.0 (xjasonlyu, commit 8dda19e)")
}

func main() {} // required for buildmode=c-shared

var _ = unsafe.Pointer(nil)
