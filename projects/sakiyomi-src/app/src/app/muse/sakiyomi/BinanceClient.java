package app.muse.sakiyomi;

import android.util.Base64;
import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

/**
 * Fetches initial 1m candle history via REST (Binance -> Coinbase -> Kraken)
 * and maintains a zero-dependency RFC 6455 TLS WebSocket connection to Binance
 * kline_1m stream for sub-second updates.
 */
public final class BinanceClient {

    public interface Listener {
        void onCandlesUpdated(List<ModelEngine.Candle> candles, String source);
        void onStatus(String status);
        void onError(String message);
    }

    private final Listener listener;
    private final List<ModelEngine.Candle> candles = new ArrayList<>();
    private final SecureRandom rng = new SecureRandom();
    private final AtomicInteger sessionGen = new AtomicInteger(0);
    private volatile boolean running = false;
    private Thread workerThread;
    private volatile SSLSocket activeSocket;

    public BinanceClient(Listener listener) {
        this.listener = listener;
    }

    public synchronized void start() {
        if (running) return;
        running = true;
        final int gen = sessionGen.incrementAndGet();
        workerThread = new Thread(() -> runLoop(gen), "btc-ws-client");
        workerThread.start();
    }

    public synchronized void stop() {
        running = false;
        sessionGen.incrementAndGet();
        final SSLSocket s = activeSocket;
        activeSocket = null;
        if (s != null) {
            new Thread(() -> {
                try { s.close(); } catch (Exception ignored) {}
            }, "btc-ws-close").start();
        }
        if (workerThread != null) {
            workerThread.interrupt();
            workerThread = null;
        }
    }

    private boolean isActiveSession(int gen) {
        return running && sessionGen.get() == gen;
    }

    private void runLoop(int gen) {
        int backoffMs = 1500;
        while (isActiveSession(gen)) {
            boolean wsEstablished = false;
            try {
                listener.onStatus("履歴データ取得中...");
                String restSrc = loadInitialHistory();
                if (!isActiveSession(gen)) break;
                synchronized (candles) {
                    listener.onCandlesUpdated(new ArrayList<>(candles), restSrc);
                }

                // Connect WebSocket (primary: data-stream.binance.vision, secondary: stream.binance.com)
                wsEstablished = streamWebSocket(gen, "data-stream.binance.vision", 443, "/ws/btcusdt@kline_1m", "Binance WS");
                if (!wsEstablished && isActiveSession(gen)) {
                    wsEstablished = streamWebSocket(gen, "stream.binance.com", 9443, "/ws/btcusdt@kline_1m", "Binance WS(9443)");
                }
                if (wsEstablished) {
                    backoffMs = 1500;
                }
            } catch (Exception e) {
                if (isActiveSession(gen)) {
                    listener.onError("通信エラー: " + e.getMessage());
                }
            }

            if (!isActiveSession(gen)) break;
            try {
                listener.onStatus("再接続待機 (" + (backoffMs / 1000.0) + "s)...");
                Thread.sleep(backoffMs);
            } catch (InterruptedException ignored) {
                break;
            }
            backoffMs = Math.min(15000, backoffMs * 2);
        }
    }

    private String loadInitialHistory() throws Exception {
        // 1. Binance Market Data Only REST (1000 candles ~ 16.6h for causal volatility regime)
        try {
            String body = httpGet("https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=300");
            JSONArray arr = new JSONArray(body);
            List<ModelEngine.Candle> list = new ArrayList<>(arr.length());
            for (int i = 0; i < arr.length(); i++) {
                JSONArray k = arr.getJSONArray(i);
                list.add(new ModelEngine.Candle(
                        k.getLong(0),
                        Double.parseDouble(k.getString(1)),
                        Double.parseDouble(k.getString(2)),
                        Double.parseDouble(k.getString(3)),
                        Double.parseDouble(k.getString(4)),
                        Double.parseDouble(k.getString(5))));
            }
            if (list.size() >= 65) {
                synchronized (candles) {
                    candles.clear();
                    candles.addAll(list);
                }
                return "Binance REST";
            }
        } catch (Exception ignored) {
        }

        // 2. Fallback: Coinbase Exchange (300 candles, newest first)
        try {
            String body = httpGet("https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60");
            JSONArray arr = new JSONArray(body);
            List<ModelEngine.Candle> list = new ArrayList<>(arr.length());
            for (int i = arr.length() - 1; i >= 0; i--) {
                JSONArray k = arr.getJSONArray(i);
                // [time, low, high, open, close, volume]
                list.add(new ModelEngine.Candle(
                        k.getLong(0) * 1000L,
                        k.getDouble(3),
                        k.getDouble(2),
                        k.getDouble(1),
                        k.getDouble(4),
                        k.getDouble(5)));
            }
            if (list.size() >= 65) {
                synchronized (candles) {
                    candles.clear();
                    candles.addAll(list);
                }
                return "Coinbase(fallback)";
            }
        } catch (Exception ignored) {
        }

        // 3. Fallback: Kraken
        String body = httpGet("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1");
        JSONObject j = new JSONObject(body);
        JSONObject res = j.getJSONObject("result");
        String pairKey = null;
        JSONArray keys = res.names();
        if (keys != null) {
            for (int i = 0; i < keys.length(); i++) {
                String k = keys.getString(i);
                if (!"last".equals(k)) {
                    pairKey = k;
                    break;
                }
            }
        }
        if (pairKey == null) throw new IOException("Kraken pair missing");
        JSONArray arr = res.getJSONArray(pairKey);
        List<ModelEngine.Candle> list = new ArrayList<>(arr.length());
        for (int i = 0; i < arr.length(); i++) {
            JSONArray k = arr.getJSONArray(i);
            list.add(new ModelEngine.Candle(
                    k.getLong(0) * 1000L,
                    Double.parseDouble(k.getString(1)),
                    Double.parseDouble(k.getString(2)),
                    Double.parseDouble(k.getString(3)),
                    Double.parseDouble(k.getString(4)),
                    Double.parseDouble(k.getString(6))));
        }
        if (list.size() < 65) throw new IOException("Insufficient candles");
        synchronized (candles) {
            candles.clear();
            candles.addAll(list);
        }
        return "Kraken(fallback)";
    }

    private String httpGet(String urlStr) throws IOException {
        HttpURLConnection conn = (HttpURLConnection) new URL(urlStr).openConnection();
        try {
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(7000);
            conn.setReadTimeout(7000);
            conn.setRequestProperty("User-Agent", "sakiyomi-btc-app/2.0");
            int code = conn.getResponseCode();
            if (code < 200 || code >= 300) {
                throw new IOException("HTTP " + code);
            }
            try (BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                StringBuilder sb = new StringBuilder();
                String line;
                while ((line = br.readLine()) != null) sb.append(line);
                return sb.toString();
            }
        } finally {
            conn.disconnect();
        }
    }

    private boolean streamWebSocket(int gen, String host, int port, String path, String sourceLabel) {
        SSLSocket sock = null;
        boolean receivedKline = false;
        try {
            if (!isActiveSession(gen)) return false;
            Socket plain = new Socket();
            plain.connect(new InetSocketAddress(host, port), 10000);
            SSLSocketFactory factory = (SSLSocketFactory) SSLSocketFactory.getDefault();
            sock = (SSLSocket) factory.createSocket(plain, host, port, true);
            sock.setSoTimeout(45000);
            sock.startHandshake();
            if (!HttpsURLConnection.getDefaultHostnameVerifier().verify(host, sock.getSession())) {
                throw new IOException("TLS hostname verification failed for " + host);
            }
            activeSocket = sock;
            if (!isActiveSession(gen)) return false;

            byte[] keyBytes = new byte[16];
            rng.nextBytes(keyBytes);
            String wsKey = Base64.encodeToString(keyBytes, Base64.NO_WRAP);

            OutputStream out = sock.getOutputStream();
            String req = "GET " + path + " HTTP/1.1\r\n"
                    + "Host: " + host + ":" + port + "\r\n"
                    + "Upgrade: websocket\r\n"
                    + "Connection: Upgrade\r\n"
                    + "Sec-WebSocket-Key: " + wsKey + "\r\n"
                    + "Sec-WebSocket-Version: 13\r\n"
                    + "User-Agent: sakiyomi-btc-app/2.0\r\n\r\n";
            out.write(req.getBytes(StandardCharsets.US_ASCII));
            out.flush();

            BufferedInputStream in = new BufferedInputStream(sock.getInputStream(), 16384);
            String statusLine = readHttpLine(in);
            if (statusLine == null || !statusLine.contains("101")) {
                return false;
            }
            while (true) {
                String line = readHttpLine(in);
                if (line == null || line.isEmpty()) break;
            }

            listener.onStatus("リアルタイム接続中 (" + sourceLabel + ")");
            while (isActiveSession(gen)) {
                int b1 = in.read();
                if (b1 < 0) break;
                int b2 = in.read();
                if (b2 < 0) break;

                int opcode = b1 & 0x0F;
                boolean masked = (b2 & 0x80) != 0;
                long len = b2 & 0x7F;
                if (len == 126) {
                    int hi = readByteOrThrow(in);
                    int lo = readByteOrThrow(in);
                    len = ((hi & 0xFF) << 8) | (lo & 0xFF);
                } else if (len == 127) {
                    len = 0;
                    for (int i = 0; i < 8; i++) {
                        len = (len << 8) | (readByteOrThrow(in) & 0xFFL);
                    }
                }
                byte[] maskKey = null;
                if (masked) {
                    maskKey = readExact(in, 4);
                }
                if (len > 2_000_000L) throw new IOException("Frame too large");
                byte[] payload = readExact(in, (int) len);
                if (masked && maskKey != null) {
                    for (int i = 0; i < payload.length; i++) {
                        payload[i] ^= maskKey[i % 4];
                    }
                }

                if (opcode == 0x8) {
                    // Close
                    break;
                } else if (opcode == 0x9) {
                    // Ping -> must echo exact payload as masked Pong (RFC 6455 + Binance rule)
                    sendWsFrame(out, 0xA, payload);
                } else if (opcode == 0x1) {
                    String msg = new String(payload, StandardCharsets.UTF_8);
                    boolean contiguous = handleKlineMessage(msg, sourceLabel);
                    if (!contiguous) {
                        // Missing-minute gap detected; break out to reload clean 300-bar REST history
                        return false;
                    }
                    receivedKline = true;
                }
            }
            return receivedKline;
        } catch (Exception e) {
            if (isActiveSession(gen)) {
                listener.onError(sourceLabel + " 切断: " + e.getMessage());
            }
            return receivedKline;
        } finally {
            if (activeSocket == sock) {
                activeSocket = null;
            }
            if (sock != null) {
                try { sock.close(); } catch (IOException ignored) {}
            }
        }
    }

    private boolean handleKlineMessage(String json, String sourceLabel) {
        try {
            JSONObject root = new JSONObject(json);
            if (!root.has("k")) return true;
            JSONObject k = root.getJSONObject("k");
            long openTime = k.getLong("t");
            double open = Double.parseDouble(k.getString("o"));
            double high = Double.parseDouble(k.getString("h"));
            double low = Double.parseDouble(k.getString("l"));
            double close = Double.parseDouble(k.getString("c"));
            double vol = Double.parseDouble(k.getString("v"));
            ModelEngine.Candle updated = new ModelEngine.Candle(openTime, open, high, low, close, vol);

            List<ModelEngine.Candle> snapshot;
            synchronized (candles) {
                if (candles.isEmpty()) {
                    candles.add(updated);
                } else {
                    ModelEngine.Candle last = candles.get(candles.size() - 1);
                    if (last.openTimeMs == openTime) {
                        candles.set(candles.size() - 1, updated);
                    } else if (openTime == last.openTimeMs + 60000L) {
                        candles.add(updated);
                        if (candles.size() > 1200) {
                            candles.remove(0);
                        }
                    } else if (openTime > last.openTimeMs + 60000L) {
                        return false;
                    }
                }
                snapshot = new ArrayList<>(candles);
            }
            listener.onCandlesUpdated(snapshot, sourceLabel);
            return true;
        } catch (Exception ignored) {
            return true;
        }
    }

    private void sendWsFrame(OutputStream out, int opcode, byte[] payload) throws IOException {
        ByteArrayOutputStream frame = new ByteArrayOutputStream();
        frame.write(0x80 | (opcode & 0x0F));
        int len = payload.length;
        if (len <= 125) {
            frame.write(0x80 | len);
        } else {
            frame.write(0x80 | 126);
            frame.write((len >> 8) & 0xFF);
            frame.write(len & 0xFF);
        }
        byte[] mask = new byte[4];
        rng.nextBytes(mask);
        frame.write(mask);
        for (int i = 0; i < len; i++) {
            frame.write(payload[i] ^ mask[i % 4]);
        }
        out.write(frame.toByteArray());
        out.flush();
    }

    private static String readHttpLine(InputStream in) throws IOException {
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        int prev = -1;
        while (true) {
            int b = in.read();
            if (b < 0) return baos.size() == 0 ? null : baos.toString("US-ASCII");
            if (b == '\n') {
                byte[] bytes = baos.toByteArray();
                int len = (prev == '\r' && bytes.length > 0) ? bytes.length - 1 : bytes.length;
                return new String(bytes, 0, len, StandardCharsets.US_ASCII);
            }
            baos.write(b);
            prev = b;
        }
    }

    private static int readByteOrThrow(InputStream in) throws IOException {
        int b = in.read();
        if (b < 0) throw new EOFException("Unexpected EOF");
        return b;
    }

    private static byte[] readExact(InputStream in, int len) throws IOException {
        byte[] buf = new byte[len];
        int off = 0;
        while (off < len) {
            int r = in.read(buf, off, len - off);
            if (r < 0) throw new EOFException("Unexpected EOF");
            off += r;
        }
        return buf;
    }
}
