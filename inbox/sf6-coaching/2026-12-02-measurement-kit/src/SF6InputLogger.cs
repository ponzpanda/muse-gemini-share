// SF6InputLogger - SF6 session kit tool.
// Mode 1 (default): poll an XInput controller and log input STATE CHANGES
//   to a CSV (time_s,dir,buttons,raw) with wall-clock metadata in a sidecar.
//   The leverless (GP2040-CE, XInput mode) is read at OS level only;
//   the game process is never touched.
// Mode 2: --obs-start / --obs-stop / --obs-status
//   Control OBS Studio recording through its built-in WebSocket server
//   (obs-websocket v5 protocol, hand-rolled client, no dependencies).
//   Connection settings and the password are read from OBS's own
//   config.json on this machine and never leave it.
// C# 5 compatible (built with the .NET Framework csc.exe on the PC).

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

internal static class Program
{
    // ---------------- XInput ----------------
    [StructLayout(LayoutKind.Sequential)]
    private struct XInputGamepad
    {
        public ushort wButtons;
        public byte bLeftTrigger;
        public byte bRightTrigger;
        public short sThumbLX;
        public short sThumbLY;
        public short sThumbRX;
        public short sThumbRY;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct XInputState
    {
        public uint dwPacketNumber;
        public XInputGamepad Gamepad;
    }

    [DllImport("xinput1_4.dll", EntryPoint = "XInputGetState")]
    private static extern uint XInputGetState14(int dwUserIndex, ref XInputState pState);

    [DllImport("xinput9_1_0.dll", EntryPoint = "XInputGetState")]
    private static extern uint XInputGetState910(int dwUserIndex, ref XInputState pState);

    [DllImport("winmm.dll")]
    private static extern uint timeBeginPeriod(uint uMilliseconds);

    [DllImport("winmm.dll")]
    private static extern uint timeEndPeriod(uint uMilliseconds);

    private static bool _use910;

    private static uint GetState(int idx, ref XInputState st)
    {
        try
        {
            return _use910 ? XInputGetState910(idx, ref st) : XInputGetState14(idx, ref st);
        }
        catch (DllNotFoundException)
        {
            _use910 = true;
            return XInputGetState910(idx, ref st);
        }
    }

    // XInput button bits
    private const ushort BtnUp = 0x0001, BtnDown = 0x0002, BtnLeft = 0x0004, BtnRight = 0x0008;
    private const ushort BtnStart = 0x0010, BtnBack = 0x0020;
    private const ushort BtnLS = 0x0040, BtnRS = 0x0080;
    private const ushort BtnLB = 0x0100, BtnRB = 0x0200;
    private const ushort BtnA = 0x1000, BtnB = 0x2000, BtnX = 0x4000, BtnY = 0x8000;
    private const int TriggerThreshold = 30;
    private const int StickDeadzone = 8000;

    private static int DirFromState(XInputGamepad g)
    {
        int dx = 0, dy = 0;
        if ((g.wButtons & BtnRight) != 0) dx += 1;
        if ((g.wButtons & BtnLeft) != 0) dx -= 1;
        if ((g.wButtons & BtnUp) != 0) dy += 1;
        if ((g.wButtons & BtnDown) != 0) dy -= 1;
        if (dx == 0 && dy == 0)
        {
            if (g.sThumbLX > StickDeadzone) dx = 1; else if (g.sThumbLX < -StickDeadzone) dx = -1;
            if (g.sThumbLY > StickDeadzone) dy = 1; else if (g.sThumbLY < -StickDeadzone) dy = -1;
        }
        if (dx == 0 && dy == 1) return 8;
        if (dx == 1 && dy == 1) return 9;
        if (dx == 1 && dy == 0) return 6;
        if (dx == 1 && dy == -1) return 3;
        if (dx == 0 && dy == -1) return 2;
        if (dx == -1 && dy == -1) return 1;
        if (dx == -1 && dy == 0) return 4;
        if (dx == -1 && dy == 1) return 7;
        return 5;
    }

    // Home layout (profile 1, XInput / Modern): X=weak, Y=medium, RB=strong,
    // RT=special(SP), A=strong+special, LB=throw, LT=assist(AUTO),
    // LS click=Drive Parry(DP), B=Drive Impact(DI).
    private static string TokensFromState(XInputGamepad g)
    {
        var parts = new List<string>();
        ushort b = g.wButtons;
        if ((b & BtnX) != 0) parts.Add("L");
        if ((b & BtnY) != 0) parts.Add("M");
        if ((b & BtnRB) != 0) parts.Add("H");
        if (g.bRightTrigger >= TriggerThreshold) parts.Add("SP");
        if ((b & BtnA) != 0) parts.Add("SP+H");
        if ((b & BtnLB) != 0) parts.Add("L+M");
        if (g.bLeftTrigger >= TriggerThreshold) parts.Add("AUTO");
        if ((b & BtnLS) != 0) parts.Add("DP");
        if ((b & BtnB) != 0) parts.Add("DI");
        if ((b & BtnRS) != 0) parts.Add("RS");
        if ((b & BtnBack) != 0) parts.Add("SELECT");
        if ((b & BtnStart) != 0) parts.Add("START");
        return string.Join("+", parts.ToArray());
    }

    private static int Signature(XInputGamepad g, int dir)
    {
        int sig = g.wButtons;
        if (g.bLeftTrigger >= TriggerThreshold) sig |= 1 << 16;
        if (g.bRightTrigger >= TriggerThreshold) sig |= 1 << 17;
        sig |= dir << 20;
        return sig;
    }

    // ---------------- logger mode ----------------
    private static int RunLogger(string outCsv, string stopFlag, int maxSeconds)
    {
        string metaPath = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(outCsv)), "inputs.meta.txt");
        timeBeginPeriod(1);
        try { Process.GetCurrentProcess().PriorityClass = ProcessPriorityClass.BelowNormal; }
        catch { }
        var sw = Stopwatch.StartNew();
        string startWall = DateTimeOffset.Now.ToString("o", CultureInfo.InvariantCulture);
        int controllerIndex = -1;
        long events = 0;

        using (var writer = new StreamWriter(new FileStream(outCsv, FileMode.Create, FileAccess.Write, FileShare.Read)))
        {
            writer.AutoFlush = true;
            writer.WriteLine("time_s,dir,buttons,raw");
            int lastSig = int.MinValue;
            var st = new XInputState();
            int iter = 0;
            while (sw.Elapsed.TotalSeconds < maxSeconds)
            {
                iter++;
                if (stopFlag != null && (iter & 31) == 0 && File.Exists(stopFlag)) break;

                if (controllerIndex < 0)
                {
                    for (int i = 0; i < 4; i++)
                    {
                        if (GetState(i, ref st) == 0) { controllerIndex = i; break; }
                    }
                    if (controllerIndex < 0) { Thread.Sleep(200); continue; }
                    lastSig = int.MinValue; // force a first row for the new controller
                }

                if (GetState(controllerIndex, ref st) != 0)
                {
                    controllerIndex = -1; // disconnected; search again
                    Thread.Sleep(100);
                    continue;
                }

                int dir = DirFromState(st.Gamepad);
                int sig = Signature(st.Gamepad, dir);
                if (sig != lastSig)
                {
                    lastSig = sig;
                    string t = sw.Elapsed.TotalSeconds.ToString("0.000", CultureInfo.InvariantCulture);
                    writer.WriteLine(t + "," + dir + "," + TokensFromState(st.Gamepad) + "," +
                                     sig.ToString("X8", CultureInfo.InvariantCulture));
                    events++;
                }
                Thread.Sleep(1);
            }
        }

        var meta = new List<string>();
        meta.Add("logger=SF6InputLogger 1.0");
        meta.Add("start_wall=" + startWall);
        meta.Add("end_wall=" + DateTimeOffset.Now.ToString("o", CultureInfo.InvariantCulture));
        meta.Add("controller_index=" + controllerIndex);
        meta.Add("events=" + events);
        meta.Add("mapping=profile1-xinput-modern (X=L, Y=M, RB=H, RT=SP, A=SP+H, LB=L+M throw, LT=AUTO, LS=DP parry, B=DI)");
        File.WriteAllLines(metaPath, meta.ToArray());
        timeEndPeriod(1);
        Console.WriteLine("INPUTLOG_DONE events=" + events + " controller=" + controllerIndex);
        return 0;
    }

    // ---------------- OBS WebSocket (v5, hand-rolled) ----------------
    private sealed class ObsConfig
    {
        public int Port = 4455;
        public bool AuthRequired;
        public string Password = "";
    }

    private static ObsConfig LoadObsConfig()
    {
        var cfg = new ObsConfig();
        string path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                                   "obs-studio", "plugin_config", "obs-websocket", "config.json");
        if (!File.Exists(path)) return cfg;
        string json = File.ReadAllText(path);
        string port = ExtractJsonValue(json, "server_port");
        int p;
        if (port != null && int.TryParse(port, out p)) cfg.Port = p;
        cfg.AuthRequired = ExtractJsonBool(json, "auth_required");
        cfg.Password = ExtractJsonString(json, "server_password") ?? "";
        return cfg;
    }

    private static string ExtractJsonValue(string json, string key)
    {
        var m = Regex.Match(json, "\"" + Regex.Escape(key) + "\"\\s*:\\s*([^,}\\]]+)");
        return m.Success ? m.Groups[1].Value.Trim() : null;
    }

    private static bool ExtractJsonBool(string json, string key)
    {
        string v = ExtractJsonValue(json, key);
        return v != null && v.Trim().ToLowerInvariant() == "true";
    }

    private static string ExtractJsonString(string json, string key)
    {
        var m = Regex.Match(json, "\"" + Regex.Escape(key) + "\"\\s*:\\s*\"");
        if (!m.Success) return null;
        int i = m.Index + m.Length;
        var sb = new StringBuilder();
        while (i < json.Length)
        {
            char c = json[i];
            if (c == '\\' && i + 1 < json.Length)
            {
                char n = json[i + 1];
                switch (n)
                {
                    case 'n': sb.Append('\n'); i += 2; break;
                    case 't': sb.Append('\t'); i += 2; break;
                    case 'r': sb.Append('\r'); i += 2; break;
                    case 'u':
                        if (i + 5 < json.Length)
                        {
                            sb.Append((char)int.Parse(json.Substring(i + 2, 4), NumberStyles.HexNumber));
                            i += 6;
                        }
                        else i += 2;
                        break;
                    default: sb.Append(n); i += 2; break;
                }
            }
            else if (c == '"') break;
            else { sb.Append(c); i++; }
        }
        return sb.ToString();
    }

    private static string JsonEscape(string s)
    {
        var sb = new StringBuilder();
        foreach (char c in s)
        {
            switch (c)
            {
                case '"': sb.Append("\\\""); break;
                case '\\': sb.Append("\\\\"); break;
                case '\n': sb.Append("\\n"); break;
                case '\r': sb.Append("\\r"); break;
                case '\t': sb.Append("\\t"); break;
                default:
                    if (c < 0x20) sb.Append("\\u").Append(((int)c).ToString("x4"));
                    else sb.Append(c);
                    break;
            }
        }
        return sb.ToString();
    }

    private sealed class WsClient : IDisposable
    {
        private readonly TcpClient _tcp;
        private readonly NetworkStream _stream;
        private readonly Random _rng = new Random();

        public WsClient(string host, int port, int timeoutMs)
        {
            _tcp = new TcpClient();
            _tcp.ReceiveTimeout = timeoutMs;
            _tcp.SendTimeout = timeoutMs;
            _tcp.Connect(host, port);
            _stream = _tcp.GetStream();
            _stream.ReadTimeout = timeoutMs;
            _stream.WriteTimeout = timeoutMs;
            Handshake(host, port);
        }

        private void Handshake(string host, int port)
        {
            var keyBytes = new byte[16];
            _rng.NextBytes(keyBytes);
            string key = Convert.ToBase64String(keyBytes);
            string req = "GET / HTTP/1.1\r\n" +
                         "Host: " + host + ":" + port + "\r\n" +
                         "Upgrade: websocket\r\n" +
                         "Connection: Upgrade\r\n" +
                         "Sec-WebSocket-Key: " + key + "\r\n" +
                         "Sec-WebSocket-Version: 13\r\n" +
                         "Sec-WebSocket-Protocol: obswebsocket.json\r\n\r\n";
            byte[] rb = Encoding.ASCII.GetBytes(req);
            _stream.Write(rb, 0, rb.Length);
            // read headers byte by byte until \r\n\r\n
            var sb = new StringBuilder();
            int matched = 0;
            while (matched < 4)
            {
                int b = _stream.ReadByte();
                if (b < 0) throw new IOException("connection closed during handshake");
                sb.Append((char)b);
                if ((matched == 0 || matched == 2) && b == '\r') matched++;
                else if ((matched == 1 || matched == 3) && b == '\n') matched++;
                else matched = 0;
            }
            if (!sb.ToString().Contains("101")) throw new IOException("websocket upgrade refused: " + sb);
        }

        private byte[] ReadExactly(int n)
        {
            var buf = new byte[n];
            int off = 0;
            while (off < n)
            {
                int r = _stream.Read(buf, off, n - off);
                if (r <= 0) throw new IOException("connection closed");
                off += r;
            }
            return buf;
        }

        private void SendFrame(int opcode, byte[] payload)
        {
            var mask = new byte[4];
            _rng.NextBytes(mask);
            var head = new List<byte>();
            head.Add((byte)(0x80 | opcode));
            long len = payload.Length;
            if (len < 126) head.Add((byte)(0x80 | (int)len));
            else if (len <= 0xFFFF) { head.Add(0x80 | 126); head.Add((byte)(len >> 8)); head.Add((byte)len); }
            else
            {
                head.Add(0x80 | 127);
                for (int i = 7; i >= 0; i--) head.Add((byte)(len >> (8 * i)));
            }
            head.AddRange(mask);
            var masked = new byte[payload.Length];
            for (int i = 0; i < payload.Length; i++) masked[i] = (byte)(payload[i] ^ mask[i % 4]);
            byte[] hb = head.ToArray();
            _stream.Write(hb, 0, hb.Length);
            if (masked.Length > 0) _stream.Write(masked, 0, masked.Length);
            _stream.Flush();
        }

        public void SendText(string text)
        {
            SendFrame(1, Encoding.UTF8.GetBytes(text));
        }

        // Returns the next complete text message, answering pings on the way.
        public string ReceiveText()
        {
            var acc = new MemoryStream();
            while (true)
            {
                byte[] h = ReadExactly(2);
                bool fin = (h[0] & 0x80) != 0;
                int opcode = h[0] & 0x0F;
                long len = h[1] & 0x7F;
                if (len == 126) { byte[] e = ReadExactly(2); len = (e[0] << 8) | e[1]; }
                else if (len == 127)
                {
                    byte[] e = ReadExactly(8);
                    len = 0;
                    for (int i = 0; i < 8; i++) len = (len << 8) | e[i];
                }
                byte[] payload = len > 0 ? ReadExactly((int)len) : new byte[0];
                if (opcode == 9) { SendFrame(10, payload); continue; } // ping -> pong
                if (opcode == 8) throw new IOException("websocket closed by server");
                if (opcode == 1 || opcode == 2 || opcode == 0)
                {
                    acc.Write(payload, 0, payload.Length);
                    if (fin) return Encoding.UTF8.GetString(acc.ToArray());
                }
            }
        }

        public void Dispose()
        {
            try { _stream.Dispose(); } catch { }
            try { _tcp.Close(); } catch { }
        }
    }

    private static string Sha256B64(string s)
    {
        using (var sha = SHA256.Create())
        {
            return Convert.ToBase64String(sha.ComputeHash(Encoding.UTF8.GetBytes(s)));
        }
    }

    // Connects and completes the obs-websocket v5 Identify handshake.
    private static WsClient ObsConnect(ObsConfig cfg, int timeoutMs)
    {
        var ws = new WsClient("127.0.0.1", cfg.Port, timeoutMs);
        string hello = ws.ReceiveText(); // op 0
        string authField = "";
        if (hello.Contains("\"authentication\""))
        {
            string challenge = ExtractJsonString(hello, "challenge") ?? "";
            string salt = ExtractJsonString(hello, "salt") ?? "";
            string secret = Sha256B64(cfg.Password + salt);
            string auth = Sha256B64(secret + challenge);
            authField = ",\"authentication\":\"" + auth + "\"";
        }
        ws.SendText("{\"op\":1,\"d\":{\"rpcVersion\":1,\"eventSubscriptions\":0" + authField + "}}");
        string identified = ws.ReceiveText(); // op 2
        if (!identified.Contains("\"op\":2") && !identified.Contains("\"op\": 2"))
            throw new IOException("identify failed: " + identified);
        return ws;
    }

    private static string ObsRequest(WsClient ws, string requestType, string requestId)
    {
        ws.SendText("{\"op\":6,\"d\":{\"requestType\":\"" + requestType + "\",\"requestId\":\"" + requestId + "\"}}");
        // Skip any non-response messages until our RequestResponse arrives.
        for (int i = 0; i < 20; i++)
        {
            string msg = ws.ReceiveText();
            if (msg.Contains("\"op\":7") || msg.Contains("\"op\": 7")) return msg;
        }
        throw new IOException("no response for " + requestType);
    }

    private static int RunObs(string mode)
    {
        var cfg = LoadObsConfig();
        int timeoutMs = mode == "start" ? 5000 : 8000;
        DateTime deadline = DateTime.Now.AddSeconds(mode == "start" ? 30 : 10);
        WsClient ws = null;
        while (ws == null)
        {
            try { ws = ObsConnect(cfg, timeoutMs); }
            catch (Exception ex)
            {
                if (DateTime.Now >= deadline)
                {
                    Console.WriteLine("OBS_CONNECT_FAILED " + ex.Message);
                    return 2;
                }
                Thread.Sleep(1000);
            }
        }
        using (ws)
        {
            if (mode == "status")
            {
                string resp = ObsRequest(ws, "GetRecordStatus", "sf6kit-status");
                bool active = ExtractJsonBool(resp, "outputActive");
                string path = ExtractJsonString(resp, "outputPath") ?? "";
                Console.WriteLine("OBS_RECORDING=" + (active ? "true" : "false") + " OUTPUT_PATH=" + path);
                return 0;
            }
            if (mode == "start")
            {
                // OBS answers code 207 ("not ready") while it is still
                // initializing after launch; retry the request for a while.
                DateTime dl = DateTime.Now.AddSeconds(30);
                while (true)
                {
                    string resp = ObsRequest(ws, "StartRecord", "sf6kit-start");
                    bool ok = resp.Contains("\"result\":true") || resp.Contains("\"result\": true");
                    if (ok) { Console.WriteLine("OBS_RECORD_STARTED"); return 0; }
                    if (DateTime.Now >= dl) { Console.WriteLine("OBS_START_FAILED " + resp); return 3; }
                    Thread.Sleep(1500);
                }
            }
            // stop
            string sresp = ObsRequest(ws, "StopRecord", "sf6kit-stop");
            bool sok = sresp.Contains("\"result\":true") || sresp.Contains("\"result\": true");
            string opath = ExtractJsonString(sresp, "outputPath") ?? "";
            Console.WriteLine(sok ? "OBS_RECORD_STOPPED OUTPUT_PATH=" + opath : "OBS_STOP_SKIPPED " + sresp);
            return 0; // stop is best-effort for the kit
        }
    }

    // ---------------- entry point ----------------
    private static int Main(string[] args)
    {
        if (args.Length >= 1 && args[0].StartsWith("--obs-"))
        {
            return RunObs(args[0].Substring(6));
        }
        string outCsv = null, stopFlag = null;
        int maxSeconds = 21600;
        for (int i = 0; i + 1 < args.Length; i += 2)
        {
            if (args[i] == "--out") outCsv = args[i + 1];
            else if (args[i] == "--stopflag") stopFlag = args[i + 1];
            else if (args[i] == "--maxseconds") int.TryParse(args[i + 1], out maxSeconds);
        }
        if (outCsv == null)
        {
            Console.WriteLine("usage: SF6InputLogger --out <csv> --stopflag <file> [--maxseconds N]");
            Console.WriteLine("   or: SF6InputLogger --obs-start | --obs-stop | --obs-status");
            return 64;
        }
        return RunLogger(outCsv, stopFlag, maxSeconds);
    }
}
