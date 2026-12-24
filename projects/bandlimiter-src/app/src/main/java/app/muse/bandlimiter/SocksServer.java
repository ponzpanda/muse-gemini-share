package app.muse.bandlimiter;

import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.ConnectException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.NoRouteToHostException;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketException;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.nio.charset.StandardCharsets;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Future;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.SynchronousQueue;
import java.util.concurrent.ThreadFactory;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Pure Java SOCKS5 server on 127.0.0.1 supporting CONNECT and UDP ASSOCIATE.
 *
 * Features for BandLimiter v0.7:
 * - Optional RFC 1929 Username/Password authentication (constant-time comparison).
 * - Reservation-based GCRA TokenBucket pacing with 4096B TCP chunks.
 * - Complete UDP ASSOCIATE lifecycle tracking (zero upstream socket/thread leaks).
 * - DNS (UDP/53) complete bypass (upstream and downstream).
 * - QUIC/UDP optimization: 24KB upstream SO_RCVBUF, 400ms downstream early drop,
 *   <=128B upstream ACK bypass, and per-thread reusable buffers.
 * - Bounded worker thread pool and socket timeouts across handshake, TCP, and UDP.
 */
public final class SocksServer {
    public static final int DEFAULT_DNS_PORT = 53;

    private static final int SOCKS_VERSION = 5;
    private static final byte METHOD_NO_AUTH = 0x00;
    private static final byte METHOD_USER_PASS = 0x02;
    private static final byte METHOD_NO_ACCEPTABLE = (byte) 0xFF;

    private static final int RFC1929_VERSION = 0x01;
    private static final byte RFC1929_SUCCESS = 0x00;
    private static final byte RFC1929_FAILURE = 0x01;

    private static final int CMD_CONNECT = 1;
    private static final int CMD_UDP_ASSOCIATE = 3;

    private static final int ATYP_IPV4 = 1;
    private static final int ATYP_DOMAIN = 3;
    private static final int ATYP_IPV6 = 4;

    private static final int REP_SUCCESS = 0x00;
    private static final int REP_GENERAL_FAILURE = 0x01;
    private static final int REP_HOST_UNREACHABLE = 0x04;
    private static final int REP_CONNECTION_REFUSED = 0x05;
    private static final int REP_COMMAND_NOT_SUPPORTED = 0x07;
    private static final int REP_ADDRESS_TYPE_NOT_SUPPORTED = 0x08;

    private static final int MAX_WORKER_THREADS = 128;
    private static final int HANDSHAKE_TIMEOUT_MS = 10_000;
    private static final int CONNECT_TIMEOUT_MS = 15_000;
    private static final int TCP_IDLE_TIMEOUT_MS = 180_000;
    private static final long TCP_IDLE_TIMEOUT_NS = TimeUnit.MILLISECONDS.toNanos(TCP_IDLE_TIMEOUT_MS);
    private static final long TCP_HALF_CLOSE_GRACE_MS = 2_000L;
    private static final int UDP_IDLE_TIMEOUT_MS = 60_000;
    private static final long UDP_IDLE_TIMEOUT_NS = TimeUnit.MILLISECONDS.toNanos(UDP_IDLE_TIMEOUT_MS);

    private static final int TCP_CHUNK_SIZE = 1460;
    private static final long TCP_MAX_QUEUE_WAIT_NS = 250_000_000L;
    private static final int UDP_UPSTREAM_RCVBUF = 24576;
    private static final long UDP_DOWN_MAX_WAIT_NS = 400_000_000L;
    private static final int UDP_UP_ACK_BYPASS_BYTES = 128;
    private static final int UDP_MAX_PAYLOAD = 65535;
    private static final int UDP_MAX_HEADER_BYTES = 22; // 4 + 16 (IPv6) + 2
    private static final int UDP_MAX_SOCKS_HEADER_BYTES = 4 + 1 + 255 + 2;

    private static final InetAddress LOOPBACK_IPV4;
    private static final InetAddress UNSPECIFIED_IPV4;

    static {
        try {
            LOOPBACK_IPV4 = InetAddress.getByAddress(new byte[]{ 127, 0, 0, 1 });
            UNSPECIFIED_IPV4 = InetAddress.getByAddress(new byte[]{ 0, 0, 0, 0 });
        } catch (UnknownHostException e) {
            throw new ExceptionInInitializerError(e);
        }
    }

    public interface Logger {
        void warn(String msg, Throwable t);
    }

    private final TokenBucket downBucket;
    private final TokenBucket upBucket;
    private final boolean authEnabled;
    private final byte[] authUserBytes;
    private final byte[] authPassBytes;
    private final Logger logger;

    private final AtomicLong bytesDown = new AtomicLong();
    private final AtomicLong bytesUp = new AtomicLong();
    private final AtomicLong droppedUdpPackets = new AtomicLong();
    private final AtomicLong dnsBypassPackets = new AtomicLong();
    private final AtomicLong flowsTotal = new AtomicLong();
    private final AtomicLong activeSeconds = new AtomicLong();
    private final AtomicLong lastActiveSec = new AtomicLong();

    private final Set<Socket> openSockets = ConcurrentHashMap.newKeySet();
    private final Set<UdpRelaySession> udpSessions = ConcurrentHashMap.newKeySet();

    private volatile int dnsPort = DEFAULT_DNS_PORT;
    private volatile boolean running = false;
    private volatile ExecutorService workerPool;
    private ServerSocket server;
    private Thread acceptThread;

    public SocksServer() {
        this(0L, 0L, null, null, null);
    }

    public SocksServer(long downBps, long upBps) {
        this(downBps, upBps, null, null, null);
    }

    public SocksServer(long downBps, long upBps, String authUser, String authPass, Logger logger) {
        this.downBucket = new TokenBucket(downBps);
        this.upBucket = new TokenBucket(upBps);
        this.logger = logger;

        boolean useAuth = authUser != null && !authUser.isEmpty()
                && authPass != null && !authPass.isEmpty();
        if (useAuth) {
            byte[] u = authUser.getBytes(StandardCharsets.UTF_8);
            byte[] p = authPass.getBytes(StandardCharsets.UTF_8);
            if (u.length > 255 || p.length > 255) {
                throw new IllegalArgumentException("SOCKS5 auth user/pass must be <= 255 UTF-8 bytes");
            }
            this.authEnabled = true;
            this.authUserBytes = u;
            this.authPassBytes = p;
        } else {
            this.authEnabled = false;
            this.authUserBytes = null;
            this.authPassBytes = null;
        }
    }

    /** Starts listening on 127.0.0.1 with an ephemeral port and returns the bound port. */
    public synchronized int start() throws IOException {
        if (running && server != null) {
            return server.getLocalPort();
        }
        ServerSocket srv = new ServerSocket();
        try {
            srv.bind(new InetSocketAddress(LOOPBACK_IPV4, 0));
        } catch (IOException e) {
            try { srv.close(); } catch (IOException ignored) {}
            throw e;
        }

        downBucket.reset();
        upBucket.reset();

        AtomicInteger threadSeq = new AtomicInteger(1);
        ThreadFactory tf = r -> {
            Thread t = new Thread(r, "socks-worker-" + threadSeq.getAndIncrement());
            t.setDaemon(true);
            return t;
        };
        ExecutorService pool = new ThreadPoolExecutor(
                0,
                MAX_WORKER_THREADS,
                30L,
                TimeUnit.SECONDS,
                new SynchronousQueue<>(),
                tf,
                new ThreadPoolExecutor.AbortPolicy());

        this.server = srv;
        this.workerPool = pool;
        this.running = true;

        Thread accept = new Thread(this::acceptLoop, "socks-accept");
        accept.setDaemon(true);
        this.acceptThread = accept;
        accept.start();
        return srv.getLocalPort();
    }

    public void setRateBps(long downBps, long upBps) {
        downBucket.setRateBps(downBps);
        upBucket.setRateBps(upBps);
    }

    public void setRateBps(long bps) {
        setRateBps(bps, bps);
    }

    public void setBurstBytes(long downBurstBytes, long upBurstBytes) {
        downBucket.setBurstBytes(downBurstBytes);
        upBucket.setBurstBytes(upBurstBytes);
    }

    public long getDownBurstBytes() {
        return downBucket.getBurstBytes();
    }

    public long getUpBurstBytes() {
        return upBucket.getBurstBytes();
    }

    public long getRateBps() {
        return downBucket.getRateBps();
    }

    public long getDownRateBps() {
        return downBucket.getRateBps();
    }

    public long getUpRateBps() {
        return upBucket.getRateBps();
    }

    public long getBytesDown() {
        return bytesDown.get();
    }

    public long getBytesUp() {
        return bytesUp.get();
    }

    public long getDroppedUdpPackets() {
        return droppedUdpPackets.get();
    }

    public long getDnsBypassPackets() {
        return dnsBypassPackets.get();
    }

    public long getFlowsTotal() {
        return flowsTotal.get();
    }

    public long getActiveSeconds() {
        return activeSeconds.get();
    }

    public long getBurstConsumedBytes() {
        return downBucket.getBurstConsumedBytes() + upBucket.getBurstConsumedBytes();
    }

    public long getBurstDepletions() {
        return downBucket.getBurstDepletions() + upBucket.getBurstDepletions();
    }

    public long getWaitCapHits() {
        return downBucket.getWaitCapHits() + upBucket.getWaitCapHits();
    }

    public int getActiveUdpSessions() {
        return udpSessions.size();
    }

    private void recordActiveSecond() {
        long nowSec = System.currentTimeMillis() / 1000L;
        if (nowSec <= 0L) {
            return;
        }
        while (true) {
            long prev = lastActiveSec.get();
            if (nowSec <= prev) {
                return;
            }
            if (lastActiveSec.compareAndSet(prev, nowSec)) {
                activeSeconds.incrementAndGet();
                return;
            }
        }
    }

    /** Package-private DNS port check helper for tests. */
    static boolean isDnsPort(int port) {
        return port == DEFAULT_DNS_PORT;
    }

    /** Package-private hook allowing loopback tests to redirect the DNS bypass port. */
    void setDnsPortForTest(int port) {
        this.dnsPort = port;
    }

    private boolean isBypassDnsPort(int port) {
        return port == dnsPort;
    }

    /**
     * Stops the server immediately: closes token buckets first to unblock sleeping threads,
     * then closes the server socket, all active UDP sessions and TCP sockets, and shuts down workers.
     */
    public synchronized void stop() {
        running = false;
        downBucket.close();
        upBucket.close();

        ServerSocket srv = server;
        server = null;
        if (srv != null) {
            try { srv.close(); } catch (IOException ignored) {}
        }

        for (UdpRelaySession session : udpSessions) {
            session.close();
        }
        udpSessions.clear();

        for (Socket s : openSockets) {
            closeQuietly(s);
        }
        openSockets.clear();

        ExecutorService pool = workerPool;
        workerPool = null;
        if (pool != null) {
            pool.shutdownNow();
        }

        Thread accept = acceptThread;
        acceptThread = null;
        if (accept != null && accept != Thread.currentThread()) {
            accept.interrupt();
        }
    }

    private void logWarn(String msg, Throwable t) {
        Logger l = this.logger;
        if (l != null) {
            try {
                l.warn(msg, t);
            } catch (RuntimeException ignored) {}
        }
    }

    private boolean registerSocket(Socket s) {
        openSockets.add(s);
        if (!running) {
            openSockets.remove(s);
            closeQuietly(s);
            return false;
        }
        return true;
    }

    private boolean registerUdpSession(UdpRelaySession session) {
        udpSessions.add(session);
        if (!running) {
            session.close();
            return false;
        }
        return true;
    }

    private static void closeQuietly(Socket s) {
        if (s != null) {
            try { s.close(); } catch (IOException ignored) {}
        }
    }

    private void acceptLoop() {
        while (running) {
            Socket client;
            try {
                ServerSocket srv = server;
                if (srv == null) {
                    return;
                }
                client = srv.accept();
            } catch (SocketException e) {
                return;
            } catch (IOException e) {
                if (!running) {
                    return;
                }
                logWarn("SOCKS5 accept error", e);
                continue;
            }
            if (!registerSocket(client)) {
                continue;
            }
            ExecutorService pool = workerPool;
            if (pool == null || !running) {
                openSockets.remove(client);
                closeQuietly(client);
                return;
            }
            try {
                pool.execute(() -> handleClient(client));
            } catch (RejectedExecutionException e) {
                logWarn("SOCKS5 worker pool full; rejecting connection", e);
                openSockets.remove(client);
                closeQuietly(client);
            }
        }
    }

    // ---------- SOCKS5 protocol ----------

    private static void readFully(InputStream in, byte[] buf, int off, int len) throws IOException {
        int got = 0;
        while (got < len) {
            int r = in.read(buf, off + got, len - got);
            if (r < 0) {
                throw new EOFException();
            }
            got += r;
        }
    }

    private static boolean constantTimeEquals(byte[] expected, byte[] actual) {
        int maxLen = Math.max(expected.length, actual.length);
        int diff = expected.length ^ actual.length;
        for (int i = 0; i < maxLen; i++) {
            byte a = (i < expected.length) ? expected[i] : 0;
            byte b = (i < actual.length) ? actual[i] : 0;
            diff |= (a ^ b);
        }
        return diff == 0;
    }

    private boolean negotiateAuth(InputStream in, OutputStream out) throws IOException {
        int ver = in.read();
        int nMethods = in.read();
        if (ver != SOCKS_VERSION || nMethods <= 0) {
            return false;
        }
        byte[] methods = new byte[nMethods];
        readFully(in, methods, 0, nMethods);

        byte requiredMethod = authEnabled ? METHOD_USER_PASS : METHOD_NO_AUTH;
        boolean offered = false;
        for (int i = 0; i < nMethods; i++) {
            if (methods[i] == requiredMethod) {
                offered = true;
                break;
            }
        }
        if (!offered) {
            out.write(new byte[]{ SOCKS_VERSION, METHOD_NO_ACCEPTABLE });
            out.flush();
            logWarn("SOCKS5 client did not offer required auth method 0x"
                    + Integer.toHexString(requiredMethod & 0xFF), null);
            return false;
        }

        out.write(new byte[]{ SOCKS_VERSION, requiredMethod });
        out.flush();

        if (!authEnabled) {
            return true;
        }

        // RFC 1929 Username/Password subnegotiation
        int authVer = in.read();
        if (authVer < 0) {
            throw new EOFException();
        }
        if (authVer != RFC1929_VERSION) {
            out.write(new byte[]{ RFC1929_VERSION, RFC1929_FAILURE });
            out.flush();
            logWarn("SOCKS5 RFC 1929 invalid subnegotiation version: " + authVer, null);
            return false;
        }
        int uLen = in.read();
        if (uLen < 0) {
            throw new EOFException();
        }
        byte[] uBytes = new byte[uLen];
        readFully(in, uBytes, 0, uLen);

        int pLen = in.read();
        if (pLen < 0) {
            throw new EOFException();
        }
        byte[] pBytes = new byte[pLen];
        readFully(in, pBytes, 0, pLen);

        boolean userOk = constantTimeEquals(authUserBytes, uBytes);
        boolean passOk = constantTimeEquals(authPassBytes, pBytes);
        if (!(userOk & passOk)) {
            out.write(new byte[]{ RFC1929_VERSION, RFC1929_FAILURE });
            out.flush();
            logWarn("SOCKS5 RFC 1929 authentication rejected", null);
            return false;
        }

        out.write(new byte[]{ RFC1929_VERSION, RFC1929_SUCCESS });
        out.flush();
        return true;
    }

    private void handleClient(Socket client) {
        try {
            client.setTcpNoDelay(true);
            client.setSoTimeout(HANDSHAKE_TIMEOUT_MS);
            InputStream in = client.getInputStream();
            OutputStream out = client.getOutputStream();

            if (!negotiateAuth(in, out)) {
                return;
            }

            byte[] hdr = new byte[4];
            readFully(in, hdr, 0, 4);
            if ((hdr[0] & 0xFF) != SOCKS_VERSION) {
                return;
            }
            int cmd = hdr[1] & 0xFF;
            int atyp = hdr[3] & 0xFF;

            InetAddress ip = null;
            String host = null;
            if (atyp == ATYP_IPV4) {
                byte[] b = new byte[4];
                readFully(in, b, 0, 4);
                ip = InetAddress.getByAddress(b);
            } else if (atyp == ATYP_DOMAIN) {
                int len = in.read();
                if (len < 0) {
                    throw new EOFException();
                }
                if (len == 0) {
                    writeReplyQuietly(out, REP_GENERAL_FAILURE, UNSPECIFIED_IPV4, 0);
                    return;
                }
                byte[] b = new byte[len];
                readFully(in, b, 0, len);
                host = new String(b, StandardCharsets.UTF_8);
            } else if (atyp == ATYP_IPV6) {
                byte[] b = new byte[16];
                readFully(in, b, 0, 16);
                ip = InetAddress.getByAddress(b);
            } else {
                writeReplyQuietly(out, REP_ADDRESS_TYPE_NOT_SUPPORTED, UNSPECIFIED_IPV4, 0);
                return;
            }

            byte[] portB = new byte[2];
            readFully(in, portB, 0, 2);
            int port = ((portB[0] & 0xFF) << 8) | (portB[1] & 0xFF);

            if (cmd == CMD_CONNECT) {
                handleConnect(client, out, ip, host, port);
            } else if (cmd == CMD_UDP_ASSOCIATE) {
                // RFC 1928: do not perform DNS resolution on UDP ASSOCIATE target address
                handleUdpAssociate(client, in, out);
            } else {
                writeReplyQuietly(out, REP_COMMAND_NOT_SUPPORTED, UNSPECIFIED_IPV4, 0);
            }
        } catch (IOException e) {
            if (running) {
                logWarn("SOCKS5 client error", e);
            }
        } finally {
            openSockets.remove(client);
            closeQuietly(client);
        }
    }

    private void handleConnect(
            Socket client,
            OutputStream out,
            InetAddress ip,
            String host,
            int port) throws IOException {
        if (port <= 0) {
            writeReplyQuietly(out, REP_GENERAL_FAILURE, UNSPECIFIED_IPV4, 0);
            return;
        }
        if (ip == null) {
            try {
                ip = InetAddress.getByName(host);
            } catch (UnknownHostException e) {
                writeReplyQuietly(out, REP_HOST_UNREACHABLE, UNSPECIFIED_IPV4, 0);
                logWarn("SOCKS5 upstream host resolution failed", e);
                return;
            }
        }

        Socket upstream = new Socket();
        if (!registerSocket(upstream)) {
            return;
        }
        try {
            try {
                upstream.connect(new InetSocketAddress(ip, port), CONNECT_TIMEOUT_MS);
                upstream.setTcpNoDelay(true);
                upstream.setSoTimeout(TCP_IDLE_TIMEOUT_MS);
                client.setSoTimeout(TCP_IDLE_TIMEOUT_MS);
            } catch (IOException e) {
                writeReplyQuietly(out, mapConnectError(e), UNSPECIFIED_IPV4, 0);
                logWarn("SOCKS5 upstream connect failed", e);
                return;
            }

            ExecutorService pool = workerPool;
            if (pool == null || !running) {
                writeReplyQuietly(out, REP_GENERAL_FAILURE, UNSPECIFIED_IPV4, 0);
                return;
            }

            final AtomicLong lastActivityNs = new AtomicLong(System.nanoTime());
            final CountDownLatch startGate = new CountDownLatch(1);
            final AtomicBoolean aborted = new AtomicBoolean(false);
            final Future<?> upFuture;
            try {
                upFuture = pool.submit(() -> {
                    try {
                        startGate.await();
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                        return;
                    }
                    if (aborted.get()) {
                        return;
                    }
                    pump(client, upstream, upBucket, bytesUp, lastActivityNs);
                });
            } catch (RejectedExecutionException e) {
                writeReplyQuietly(out, REP_GENERAL_FAILURE, UNSPECIFIED_IPV4, 0);
                logWarn("SOCKS5 worker pool exhausted on CONNECT", e);
                return;
            }

            try {
                InetAddress localAddr = upstream.getLocalAddress();
                if (localAddr == null) {
                    localAddr = UNSPECIFIED_IPV4;
                }
                writeReply(out, REP_SUCCESS, localAddr, upstream.getLocalPort());
            } catch (IOException e) {
                aborted.set(true);
                startGate.countDown();
                upFuture.cancel(true);
                throw e;
            }

            flowsTotal.incrementAndGet();
            startGate.countDown();
            pump(upstream, client, downBucket, bytesDown, lastActivityNs);
            try {
                upFuture.get(TCP_HALF_CLOSE_GRACE_MS, TimeUnit.MILLISECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (ExecutionException | TimeoutException ignored) {
                upFuture.cancel(true);
            }
        } finally {
            openSockets.remove(upstream);
            closeQuietly(upstream);
        }
    }

    private static int mapConnectError(IOException e) {
        if (e instanceof ConnectException) {
            return REP_CONNECTION_REFUSED;
        }
        if (e instanceof NoRouteToHostException
                || e instanceof UnknownHostException
                || e instanceof SocketTimeoutException) {
            return REP_HOST_UNREACHABLE;
        }
        return REP_GENERAL_FAILURE;
    }

    private static void writeReply(OutputStream out, int rep, InetAddress ip, int port) throws IOException {
        InetAddress target = (ip != null) ? ip : UNSPECIFIED_IPV4;
        byte[] addr = target.getAddress();
        int atyp = (addr.length == 4) ? ATYP_IPV4 : ATYP_IPV6;
        byte[] reply = new byte[4 + addr.length + 2];
        reply[0] = SOCKS_VERSION;
        reply[1] = (byte) rep;
        reply[2] = 0;
        reply[3] = (byte) atyp;
        System.arraycopy(addr, 0, reply, 4, addr.length);
        reply[4 + addr.length] = (byte) (port >>> 8);
        reply[5 + addr.length] = (byte) port;
        out.write(reply);
        out.flush();
    }

    private static void writeReplyQuietly(OutputStream out, int rep, InetAddress ip, int port) {
        try {
            writeReply(out, rep, ip, port);
        } catch (IOException ignored) {}
    }

    // ---------- TCP relay ----------

    private void pump(
            Socket from,
            Socket to,
            TokenBucket bucket,
            AtomicLong counter,
            AtomicLong lastActivityNs) {
        byte[] buf = new byte[TCP_CHUNK_SIZE];
        boolean cleanEof = false;
        try {
            InputStream in = from.getInputStream();
            OutputStream out = to.getOutputStream();
            while (running) {
                int n;
                try {
                    n = in.read(buf);
                } catch (SocketTimeoutException e) {
                    if (!running || System.nanoTime() - lastActivityNs.get() >= TCP_IDLE_TIMEOUT_NS) {
                        break;
                    }
                    continue;
                }
                if (n < 0) {
                    cleanEof = true;
                    break;
                }
                if (n == 0) {
                    continue;
                }
                lastActivityNs.set(System.nanoTime());
                bucket.acquireWithWaitCap(n, TCP_MAX_QUEUE_WAIT_NS);
                out.write(buf, 0, n);
                out.flush();
                counter.addAndGet(n);
                recordActiveSecond();
            }
        } catch (IOException | InterruptedException ignored) {
        } finally {
            if (cleanEof) {
                try { to.shutdownOutput(); } catch (IOException ignored) {}
            } else {
                closeQuietly(from);
                closeQuietly(to);
            }
        }
    }

    // ---------- UDP relay ----------

    private void handleUdpAssociate(Socket client, InputStream in, OutputStream out) {
        DatagramSocket udpRelay = null;
        DatagramSocket upstream = null;
        UdpRelaySession session = null;
        try {
            udpRelay = new DatagramSocket(0, LOOPBACK_IPV4);
            upstream = new DatagramSocket();
            try {
                upstream.setReceiveBufferSize(UDP_UPSTREAM_RCVBUF);
            } catch (SocketException | IllegalArgumentException e) {
                logWarn("Failed to set UDP upstream SO_RCVBUF=" + UDP_UPSTREAM_RCVBUF, e);
            }
            udpRelay.setSoTimeout(UDP_IDLE_TIMEOUT_MS);
            upstream.setSoTimeout(UDP_IDLE_TIMEOUT_MS);

            session = new UdpRelaySession(udpRelay, upstream, client);
            udpRelay = null;
            upstream = null;

            if (!registerUdpSession(session)) {
                writeReplyQuietly(out, REP_GENERAL_FAILURE, UNSPECIFIED_IPV4, 0);
                return;
            }
            if (!startUdpRelayWorkers(session)) {
                writeReplyQuietly(out, REP_GENERAL_FAILURE, UNSPECIFIED_IPV4, 0);
                session.close();
                return;
            }

            flowsTotal.incrementAndGet();
            writeReply(out, REP_SUCCESS, LOOPBACK_IPV4, session.getRelayLocalPort());

            // UDP association lifetime is bounded by TCP control close, 60s UDP idle timeout, or stop().
            client.setSoTimeout(0);
            byte[] drain = new byte[256];
            while (running && !session.isClosed() && in.read(drain) >= 0) {
                // wait for TCP control socket EOF
            }
        } catch (IOException e) {
            if (session == null) {
                writeReplyQuietly(out, REP_GENERAL_FAILURE, UNSPECIFIED_IPV4, 0);
            }
            if (running && (session == null || !session.isClosed())) {
                logWarn("SOCKS5 UDP ASSOCIATE error", e);
            }
        } finally {
            if (udpRelay != null) {
                udpRelay.close();
            }
            if (upstream != null) {
                upstream.close();
            }
            if (session != null) {
                session.close();
            }
        }
    }

    private boolean startUdpRelayWorkers(UdpRelaySession session) {
        ExecutorService pool = workerPool;
        if (pool == null || !running || session.isClosed()) {
            return false;
        }
        CountDownLatch startGate = new CountDownLatch(1);
        AtomicBoolean aborted = new AtomicBoolean(false);
        Future<?> downFuture = null;
        try {
            downFuture = pool.submit(() -> {
                try {
                    startGate.await();
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return;
                }
                if (aborted.get()) {
                    return;
                }
                runUdpDown(session);
            });
            pool.submit(() -> {
                try {
                    startGate.await();
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return;
                }
                if (aborted.get()) {
                    return;
                }
                runUdpUp(session);
            });
            startGate.countDown();
            return true;
        } catch (RejectedExecutionException e) {
            aborted.set(true);
            startGate.countDown();
            if (downFuture != null) {
                downFuture.cancel(true);
            }
            logWarn("SOCKS5 worker pool exhausted on UDP ASSOCIATE", e);
            return false;
        }
    }

    private void runUdpDown(UdpRelaySession session) {
        if (!session.attachDownThread(Thread.currentThread())) {
            return;
        }
        byte[] buf = new byte[UDP_MAX_HEADER_BYTES + UDP_MAX_PAYLOAD];
        DatagramPacket recvPacket = new DatagramPacket(buf, UDP_MAX_HEADER_BYTES, UDP_MAX_PAYLOAD);
        DatagramPacket sendPacket = new DatagramPacket(buf, 0, 0);
        try {
            while (running && !session.isClosed()) {
                recvPacket.setData(buf, UDP_MAX_HEADER_BYTES, UDP_MAX_PAYLOAD);
                try {
                    session.upstream.receive(recvPacket);
                } catch (SocketTimeoutException e) {
                    if (!running || session.isClosed() || session.isIdleExpired()) {
                        return;
                    }
                    continue;
                } catch (IOException e) {
                    if (running && !session.isClosed()) {
                        logWarn("UDP downstream receive error", e);
                    }
                    return;
                }

                session.touch();
                InetSocketAddress clientAddr = session.lastClient.get();
                if (clientAddr == null) {
                    continue;
                }

                int payloadLen = recvPacket.getLength();
                int srcPort = recvPacket.getPort();
                if (isBypassDnsPort(srcPort)) {
                    dnsBypassPackets.incrementAndGet();
                } else {
                    try {
                        if (!downBucket.tryAcquireWithMaxWait(payloadLen, UDP_DOWN_MAX_WAIT_NS)) {
                            droppedUdpPackets.incrementAndGet();
                            continue;
                        }
                    } catch (InterruptedException e) {
                        return;
                    }
                }

                int headerStart = writeUdpHeaderInPlace(
                        buf, UDP_MAX_HEADER_BYTES, recvPacket.getAddress(), srcPort);
                if (headerStart < 0) {
                    continue;
                }
                int totalLen = (UDP_MAX_HEADER_BYTES - headerStart) + payloadLen;
                sendPacket.setData(buf, headerStart, totalLen);
                sendPacket.setSocketAddress(clientAddr);
                try {
                    session.relay.send(sendPacket);
                    bytesDown.addAndGet(payloadLen);
                    recordActiveSecond();
                } catch (IOException e) {
                    if (!running || session.isClosed()) {
                        return;
                    }
                    logWarn("UDP downstream send error", e);
                }
            }
        } finally {
            session.detachDownThread();
            session.close();
        }
    }

    private void runUdpUp(UdpRelaySession session) {
        if (!session.attachUpThread(Thread.currentThread())) {
            return;
        }
        byte[] buf = new byte[UDP_MAX_SOCKS_HEADER_BYTES + UDP_MAX_PAYLOAD];
        DatagramPacket recvPacket = new DatagramPacket(buf, buf.length);
        DatagramPacket sendPacket = new DatagramPacket(buf, 0, 0);
        ParsedUdp parsed = new ParsedUdp();
        try {
            while (running && !session.isClosed()) {
                recvPacket.setData(buf, 0, buf.length);
                try {
                    session.relay.receive(recvPacket);
                } catch (SocketTimeoutException e) {
                    if (!running || session.isClosed() || session.isIdleExpired()) {
                        return;
                    }
                    continue;
                } catch (IOException e) {
                    if (running && !session.isClosed()) {
                        logWarn("UDP upstream receive error", e);
                    }
                    return;
                }

                InetAddress senderAddr = recvPacket.getAddress();
                int senderPort = recvPacket.getPort();
                if (senderAddr == null || !senderAddr.isLoopbackAddress()) {
                    continue;
                }

                session.touch();
                InetSocketAddress prev = session.lastClient.get();
                if (prev == null
                        || prev.getPort() != senderPort
                        || !prev.getAddress().equals(senderAddr)) {
                    session.lastClient.set(new InetSocketAddress(senderAddr, senderPort));
                }

                if (!parseUdp(recvPacket.getData(), recvPacket.getOffset(), recvPacket.getLength(), parsed)) {
                    continue;
                }

                if (isBypassDnsPort(parsed.port)) {
                    dnsBypassPackets.incrementAndGet();
                } else if (parsed.dataLen > UDP_UP_ACK_BYPASS_BYTES) {
                    try {
                        upBucket.acquireWithWaitCap(parsed.dataLen, TCP_MAX_QUEUE_WAIT_NS);
                    } catch (InterruptedException e) {
                        return;
                    }
                }

                sendPacket.setData(parsed.data, parsed.dataOff, parsed.dataLen);
                sendPacket.setAddress(parsed.address);
                sendPacket.setPort(parsed.port);
                try {
                    session.upstream.send(sendPacket);
                    bytesUp.addAndGet(parsed.dataLen);
                    recordActiveSecond();
                } catch (IOException e) {
                    if (!running || session.isClosed()) {
                        return;
                    }
                    logWarn("UDP upstream send error", e);
                }
            }
        } finally {
            session.detachUpThread();
            session.close();
        }
    }

    private final class UdpRelaySession {
        final DatagramSocket relay;
        final DatagramSocket upstream;
        final Socket controlSocket;
        final AtomicReference<InetSocketAddress> lastClient = new AtomicReference<>();
        final AtomicLong lastActivityNs = new AtomicLong(System.nanoTime());

        private final AtomicBoolean closed = new AtomicBoolean(false);
        private final Object threadLock = new Object();
        private Thread upThread;
        private Thread downThread;

        UdpRelaySession(DatagramSocket relay, DatagramSocket upstream, Socket controlSocket) {
            this.relay = relay;
            this.upstream = upstream;
            this.controlSocket = controlSocket;
        }

        int getRelayLocalPort() {
            return relay.getLocalPort();
        }

        boolean isClosed() {
            return closed.get();
        }

        void touch() {
            lastActivityNs.set(System.nanoTime());
        }

        boolean isIdleExpired() {
            return System.nanoTime() - lastActivityNs.get() >= UDP_IDLE_TIMEOUT_NS;
        }

        boolean attachUpThread(Thread t) {
            synchronized (threadLock) {
                if (closed.get()) {
                    return false;
                }
                upThread = t;
                return true;
            }
        }

        void detachUpThread() {
            synchronized (threadLock) {
                upThread = null;
                Thread.interrupted();
            }
        }

        boolean attachDownThread(Thread t) {
            synchronized (threadLock) {
                if (closed.get()) {
                    return false;
                }
                downThread = t;
                return true;
            }
        }

        void detachDownThread() {
            synchronized (threadLock) {
                downThread = null;
                Thread.interrupted();
            }
        }

        void close() {
            if (!closed.compareAndSet(false, true)) {
                return;
            }
            udpSessions.remove(this);
            try { relay.close(); } catch (Exception ignored) {}
            try { upstream.close(); } catch (Exception ignored) {}
            closeQuietly(controlSocket);

            Thread current = Thread.currentThread();
            Thread u;
            Thread d;
            synchronized (threadLock) {
                u = upThread;
                d = downThread;
                upThread = null;
                downThread = null;
                if (u != null && u != current) {
                    u.interrupt();
                }
                if (d != null && d != current) {
                    d.interrupt();
                }
            }
        }
    }

    static final class ParsedUdp {
        InetAddress address;
        int port;
        byte[] data;
        int dataOff;
        int dataLen;
    }

    /**
     * Strictly parses a SOCKS5 UDP request datagram (RFC 1928 section 7) into {@code out}.
     * Validates all bounds before reading and rejects fragmented or malformed packets.
     */
    static boolean parseUdp(byte[] data, int off, int len, ParsedUdp out) {
        if (data == null || out == null || off < 0 || len < 4 || off > data.length - len) {
            return false;
        }
        int end = off + len;
        // RSV (2 bytes) must be 0x0000 and FRAG must be 0x00 (no fragmentation)
        if (data[off] != 0 || data[off + 1] != 0 || data[off + 2] != 0) {
            return false;
        }
        int atyp = data[off + 3] & 0xFF;
        int pos = off + 4;
        InetAddress address;
        try {
            if (atyp == ATYP_IPV4) {
                if (end - pos < 4 + 2) {
                    return false;
                }
                byte[] b = new byte[4];
                System.arraycopy(data, pos, b, 0, 4);
                address = InetAddress.getByAddress(b);
                pos += 4;
            } else if (atyp == ATYP_DOMAIN) {
                if (end - pos < 1) {
                    return false;
                }
                int hostLen = data[pos] & 0xFF;
                pos++;
                if (hostLen == 0 || end - pos < hostLen + 2) {
                    return false;
                }
                String host = new String(data, pos, hostLen, StandardCharsets.UTF_8);
                address = InetAddress.getByName(host);
                pos += hostLen;
            } else if (atyp == ATYP_IPV6) {
                if (end - pos < 16 + 2) {
                    return false;
                }
                byte[] b = new byte[16];
                System.arraycopy(data, pos, b, 0, 16);
                address = InetAddress.getByAddress(b);
                pos += 16;
            } else {
                return false;
            }
        } catch (Exception e) {
            return false;
        }
        if (end - pos < 2) {
            return false;
        }
        int port = ((data[pos] & 0xFF) << 8) | (data[pos + 1] & 0xFF);
        pos += 2;
        int dataLen = end - pos;
        if (port <= 0 || dataLen < 0) {
            return false;
        }
        out.address = address;
        out.port = port;
        out.data = data;
        out.dataOff = pos;
        out.dataLen = dataLen;
        return true;
    }

    /**
     * Writes a SOCKS5 UDP reply header directly before {@code payloadOffset} in {@code buf}.
     * Returns the starting offset of the header, or -1 if invalid.
     */
    static int writeUdpHeaderInPlace(byte[] buf, int payloadOffset, InetAddress addr, int port) {
        if (buf == null || addr == null || payloadOffset < 0 || payloadOffset > buf.length) {
            return -1;
        }
        byte[] a = addr.getAddress();
        int atyp;
        if (a.length == 4) {
            atyp = ATYP_IPV4;
        } else if (a.length == 16) {
            atyp = ATYP_IPV6;
        } else {
            return -1;
        }
        int headerLen = 4 + a.length + 2;
        int start = payloadOffset - headerLen;
        if (start < 0) {
            return -1;
        }
        buf[start] = 0;
        buf[start + 1] = 0;
        buf[start + 2] = 0;
        buf[start + 3] = (byte) atyp;
        System.arraycopy(a, 0, buf, start + 4, a.length);
        buf[start + 4 + a.length] = (byte) (port >>> 8);
        buf[start + 5 + a.length] = (byte) port;
        return start;
    }
}
