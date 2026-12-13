package app.muse.bandlimiter;

import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketException;
import java.nio.charset.StandardCharsets;
import android.util.Log;

import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Minimal SOCKS5 server on 127.0.0.1: CONNECT + UDP ASSOCIATE, no auth.
 * All relayed bytes pass through token buckets (down / up) whose rate the
 * VpnService adjusts dynamically. Our own process is not an allowed VPN app,
 * so upstream sockets go direct and need no protect().
 */
public final class SocksServer {
    private final TokenBucket downBucket = new TokenBucket();
    private final TokenBucket upBucket = new TokenBucket();
    private final AtomicLong bytesDown = new AtomicLong();
    private final AtomicLong bytesUp = new AtomicLong();
    private final Set<Socket> openSockets = ConcurrentHashMap.newKeySet();
    private final Set<DatagramSocket> openUdp = ConcurrentHashMap.newKeySet();

    private ServerSocket server;
    private volatile boolean running = false;
    private Thread acceptThread;

    public void setRateBps(long bps) {
        downBucket.setRateBps(bps);
        upBucket.setRateBps(bps);
    }

    public long getRateBps() {
        return downBucket.getRateBps();
    }

    public long getBytesDown() {
        return bytesDown.get();
    }

    public long getBytesUp() {
        return bytesUp.get();
    }

    /** Starts listening on an ephemeral port; returns the port. */
    public synchronized int start() throws IOException {
        if (running) return server.getLocalPort();
        server = new ServerSocket();
        server.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), 0));
        running = true;
        acceptThread = new Thread(this::acceptLoop, "socks-accept");
        acceptThread.start();
        return server.getLocalPort();
    }

    public synchronized void stop() {
        running = false;
        if (server != null) {
            try { server.close(); } catch (IOException ignored) {}
            server = null;
        }
        for (Socket s : openSockets) {
            try { s.close(); } catch (IOException ignored) {}
        }
        openSockets.clear();
        for (DatagramSocket d : openUdp) d.close();
        openUdp.clear();
    }

    private void acceptLoop() {
        while (running) {
            try {
                Socket client = server.accept();
                openSockets.add(client);
                new Thread(() -> handleClient(client), "socks-client").start();
            } catch (SocketException e) {
                return; // closed
            } catch (IOException e) {
                if (!running) return;
            }
        }
    }

    // ---------- SOCKS5 protocol ----------

    private static void readFully(InputStream in, byte[] buf, int off, int len) throws IOException {
        int got = 0;
        while (got < len) {
            int r = in.read(buf, off + got, len - got);
            if (r < 0) throw new EOFException();
            got += r;
        }
    }

    /** Parses an address (ATYP + addr, no port). Returns {InetAddress or null, hostname or null, bytesConsumed}. */
    private static Object[] readAddress(InputStream in, int atyp) throws IOException {
        switch (atyp) {
            case 1: {
                byte[] b = new byte[4];
                readFully(in, b, 0, 4);
                return new Object[]{InetAddress.getByAddress(b), null};
            }
            case 3: {
                int len = in.read();
                if (len < 0) throw new EOFException();
                byte[] b = new byte[len];
                readFully(in, b, 0, len);
                return new Object[]{null, new String(b, StandardCharsets.UTF_8)};
            }
            case 4: {
                byte[] b = new byte[16];
                readFully(in, b, 0, 16);
                return new Object[]{InetAddress.getByAddress(b), null};
            }
            default:
                throw new IOException("bad atyp " + atyp);
        }
    }

    private void handleClient(Socket client) {
        DatagramSocket udpRelay = null;
        try {
            client.setTcpNoDelay(true);
            InputStream in = client.getInputStream();
            OutputStream out = client.getOutputStream();
            // greeting
            int ver = in.read();
            int nMethods = in.read();
            if (ver != 5 || nMethods < 0) return;
            byte[] methods = new byte[nMethods];
            readFully(in, methods, 0, nMethods);
            out.write(new byte[]{5, 0}); // no auth
            out.flush();
            // request
            int[] hdr = new int[4];
            for (int i = 0; i < 4; i++) {
                hdr[i] = in.read();
                if (hdr[i] < 0) return;
            }
            if (hdr[0] != 5) return;
            int cmd = hdr[1];
            int atyp = hdr[3];
            Object[] addr = readAddress(in, atyp);
            byte[] portB = new byte[2];
            readFully(in, portB, 0, 2);
            int port = ((portB[0] & 0xff) << 8) | (portB[1] & 0xff);
            InetAddress ip = (InetAddress) addr[0];
            String host = (String) addr[1];
            if (ip == null) ip = InetAddress.getByName(host);

            if (cmd == 1) { // CONNECT
                Socket upstream = new Socket();
                openSockets.add(upstream);
                try {
                    upstream.connect(new InetSocketAddress(ip, port), 15000);
                    upstream.setTcpNoDelay(true);
                    writeReply(out, 0, upstream.getLocalAddress(), upstream.getLocalPort());
                    relayTcp(client, upstream);
                } finally {
                    openSockets.remove(upstream);
                    try { upstream.close(); } catch (IOException ignored) {}
                }
            } else if (cmd == 3) { // UDP ASSOCIATE
                udpRelay = new DatagramSocket(0, InetAddress.getByName("127.0.0.1"));
                openUdp.add(udpRelay);
                writeReply(out, 0, InetAddress.getByName("127.0.0.1"), udpRelay.getLocalPort());
                startUdpRelay(udpRelay);
                // Association lives until the TCP connection closes.
                byte[] drain = new byte[256];
                while (in.read(drain) >= 0) { /* wait for close */ }
            } else {
                writeReply(out, 7, InetAddress.getByName("0.0.0.0"), 0); // command not supported
            }
        } catch (IOException e) {
            // Relay failures (upstream connect, mid-stream resets) are worth
            // one log line; without it a dead path looks like a silent hang.
            Log.w("BandLimiter", "socks client error: " + e);
        } finally {
            if (udpRelay != null) {
                openUdp.remove(udpRelay);
                udpRelay.close();
            }
            openSockets.remove(client);
            try { client.close(); } catch (IOException ignored) {}
        }
    }

    private static void writeReply(OutputStream out, int rep, InetAddress ip, int port) throws IOException {
        byte[] addr = ip.getAddress();
        int atyp = addr.length == 4 ? 1 : 4;
        byte[] reply = new byte[4 + addr.length + 2];
        reply[0] = 5;
        reply[1] = (byte) rep;
        reply[2] = 0;
        reply[3] = (byte) atyp;
        System.arraycopy(addr, 0, reply, 4, addr.length);
        reply[4 + addr.length] = (byte) (port >> 8);
        reply[5 + addr.length] = (byte) port;
        out.write(reply);
        out.flush();
    }

    // ---------- TCP relay ----------

    private void relayTcp(Socket client, Socket upstream) {
        Thread up = new Thread(() -> pump(client, upstream, upBucket, bytesUp), "socks-up");
        up.start();
        pump(upstream, client, downBucket, bytesDown);
        try { up.join(2000); } catch (InterruptedException ignored) {}
    }

    private void pump(Socket from, Socket to, TokenBucket bucket, AtomicLong counter) {
        byte[] buf = new byte[16384];
        try {
            InputStream in = from.getInputStream();
            OutputStream out = to.getOutputStream();
            int n;
            while ((n = in.read(buf)) > 0) {
                bucket.acquire(n);
                out.write(buf, 0, n);
                out.flush();
                counter.addAndGet(n);
            }
        } catch (IOException | InterruptedException ignored) {
        } finally {
            try { to.shutdownOutput(); } catch (IOException ignored) {}
        }
    }

    // ---------- UDP relay ----------

    private void startUdpRelay(DatagramSocket relay) {
        DatagramSocket upstream;
        try {
            upstream = new DatagramSocket();
        } catch (SocketException e) {
            return;
        }
        openUdp.add(upstream);
        final AtomicReference<InetSocketAddress> lastClient = new AtomicReference<>();
        // downstream: upstream replies -> client
        Thread down = new Thread(() -> {
            byte[] buf = new byte[65536];
            while (running && !upstream.isClosed()) {
                DatagramPacket p = new DatagramPacket(buf, buf.length);
                try {
                    upstream.receive(p);
                } catch (IOException e) {
                    return;
                }
                InetSocketAddress clientAddr = lastClient.get();
                if (clientAddr == null) continue;
                try {
                    downBucket.acquire(p.getLength());
                } catch (InterruptedException e) {
                    return;
                }
                byte[] wrapped = wrapUdp(p.getAddress(), p.getPort(), p.getData(), p.getOffset(), p.getLength());
                try {
                    relay.send(new DatagramPacket(wrapped, wrapped.length, clientAddr));
                    bytesDown.addAndGet(p.getLength());
                } catch (IOException ignored) {}
            }
        }, "socks-udp-down");
        down.start();
        // upstream: client packets -> destinations
        new Thread(() -> {
            byte[] buf = new byte[65536];
            while (running && !relay.isClosed()) {
                DatagramPacket p = new DatagramPacket(buf, buf.length);
                try {
                    relay.receive(p);
                } catch (IOException e) {
                    return;
                }
                lastClient.set(new InetSocketAddress(p.getAddress(), p.getPort()));
                try {
                    ParsedUdp parsed = parseUdp(p.getData(), p.getOffset(), p.getLength());
                    if (parsed == null) continue;
                    upBucket.acquire(parsed.dataLen);
                    upstream.send(new DatagramPacket(parsed.data, parsed.dataOff, parsed.dataLen,
                            parsed.address, parsed.port));
                    bytesUp.addAndGet(parsed.dataLen);
                } catch (IOException | InterruptedException ignored) {}
            }
        }, "socks-udp-up").start();
    }

    private static final class ParsedUdp {
        InetAddress address;
        int port;
        byte[] data;
        int dataOff;
        int dataLen;
    }

    private static ParsedUdp parseUdp(byte[] data, int off, int len) {
        try {
            if (len < 4 || data[off + 2] != 0) return null; // FRAG must be 0
            int atyp = data[off + 3];
            int pos = off + 4;
            ParsedUdp r = new ParsedUdp();
            if (atyp == 1) {
                byte[] b = new byte[4];
                System.arraycopy(data, pos, b, 0, 4);
                r.address = InetAddress.getByAddress(b);
                pos += 4;
            } else if (atyp == 3) {
                int hl = data[pos] & 0xff;
                pos++;
                String host = new String(data, pos, hl, StandardCharsets.UTF_8);
                r.address = InetAddress.getByName(host);
                pos += hl;
            } else if (atyp == 4) {
                byte[] b = new byte[16];
                System.arraycopy(data, pos, b, 0, 16);
                r.address = InetAddress.getByAddress(b);
                pos += 16;
            } else {
                return null;
            }
            r.port = ((data[pos] & 0xff) << 8) | (data[pos + 1] & 0xff);
            pos += 2;
            r.data = data;
            r.dataOff = pos;
            r.dataLen = off + len - pos;
            return r;
        } catch (Exception e) {
            return null;
        }
    }

    private static byte[] wrapUdp(InetAddress addr, int port, byte[] data, int off, int len) {
        byte[] a = addr.getAddress();
        int atyp = a.length == 4 ? 1 : 4;
        byte[] out = new byte[4 + a.length + 2 + len];
        out[0] = 0;
        out[1] = 0;
        out[2] = 0;
        out[3] = (byte) atyp;
        System.arraycopy(a, 0, out, 4, a.length);
        out[4 + a.length] = (byte) (port >> 8);
        out[5 + a.length] = (byte) port;
        System.arraycopy(data, off, out, 4 + a.length + 2, len);
        return out;
    }
}
