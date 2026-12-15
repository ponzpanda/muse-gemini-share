// SF6SystemProbe - SF6 session kit v3.1 lightweight system & LAN probe.
// Replaces sampler.ps1, net-sampler.ps1, and nvidia-smi.exe process spawning
// with a single low-overhead executable using direct Win32 APIs:
//   - Win32 PDH (pdh.dll) for CPU%, PageFaults/sec, DiskAvgSec, DiskMBs,
//     PagesInput/sec, and Free & Zero Page List MB (zero blind-spot intervals).
//   - GlobalMemoryStatusEx (kernel32.dll) for AvailMB.
//   - Dynamic nvml.dll loading for GPU util/power/temp/VRAM used (graceful
//     fallback to empty fields if NVML is absent).
//   - Toolhelp32 + GetProcessTimes + K32GetProcessMemoryInfo for TopCpu/TopMem.
//   - Direct iphlpapi.dll IcmpCreateFile/IcmpSendEcho for LAN gateway ping
//     (minimum 1000 ms timeout to avoid the Windows <1000 ms ICMP timer bug).
//   - Self-configured BelowNormal priority and CPU0-excluded affinity mask.
// C# 5 compatible (built with built-in .NET Framework 64-bit csc.exe).

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

internal static class Program
{
    // ---------------- Priority & Affinity ----------------
    private const uint BELOW_NORMAL_PRIORITY_CLASS = 0x00004000;
    private const uint PROCESS_QUERY_LIMITED_INFORMATION = 0x1000;
    private const uint TH32CS_SNAPPROCESS = 0x00000002;
    private const uint PDH_FMT_DOUBLE = 0x00000200;
    private const uint NVML_TEMPERATURE_GPU = 0;

    [DllImport("kernel32.dll")]
    private static extern IntPtr GetCurrentProcess();

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetPriorityClass(IntPtr hProcess, uint dwPriorityClass);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetProcessAffinityMask(IntPtr hProcess, UIntPtr dwProcessAffinityMask);

    // ---------------- Memory ----------------
    [StructLayout(LayoutKind.Sequential)]
    private struct MemoryStatusEx
    {
        public uint dwLength;
        public uint dwMemoryLoad;
        public ulong ullTotalPhys;
        public ulong ullAvailPhys;
        public ulong ullTotalPageFile;
        public ulong ullAvailPageFile;
        public ulong ullTotalVirtual;
        public ulong ullAvailVirtual;
        public ulong ullAvailExtendedVirtual;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GlobalMemoryStatusEx(ref MemoryStatusEx lpBuffer);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetSystemTimes(out FileTime64 lpIdleTime, out FileTime64 lpKernelTime, out FileTime64 lpUserTime);

    // ---------------- PDH ----------------
    [StructLayout(LayoutKind.Explicit, Size = 16)]
    private struct PdhFmtCounterValue
    {
        [FieldOffset(0)] public uint CStatus;
        [FieldOffset(8)] public double doubleValue;
    }

    [DllImport("pdh.dll", CharSet = CharSet.Unicode)]
    private static extern uint PdhOpenQueryW(string szDataSource, IntPtr dwUserData, out IntPtr phQuery);

    [DllImport("pdh.dll", CharSet = CharSet.Unicode)]
    private static extern uint PdhAddEnglishCounterW(IntPtr hQuery, string szFullCounterPath, IntPtr dwUserData, out IntPtr phCounter);

    [DllImport("pdh.dll", CharSet = CharSet.Unicode)]
    private static extern uint PdhAddCounterW(IntPtr hQuery, string szFullCounterPath, IntPtr dwUserData, out IntPtr phCounter);

    [DllImport("pdh.dll")]
    private static extern uint PdhCollectQueryData(IntPtr hQuery);

    [DllImport("pdh.dll")]
    private static extern uint PdhGetFormattedCounterValue(IntPtr hCounter, uint dwFormat, out uint lpdwType, out PdhFmtCounterValue pValue);

    [DllImport("pdh.dll")]
    private static extern uint PdhCloseQuery(IntPtr hQuery);

    // ---------------- Process Snapshot ----------------
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct ProcessEntry32W
    {
        public uint dwSize;
        public uint cntUsage;
        public uint th32ProcessID;
        public IntPtr th32DefaultHeapID;
        public uint th32ModuleID;
        public uint cntThreads;
        public uint th32ParentProcessID;
        public int pcPriClassBase;
        public uint dwFlags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)]
        public string szExeFile;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct FileTime64
    {
        public uint dwLowDateTime;
        public uint dwHighDateTime;
        public ulong ToUInt64() { return ((ulong)dwHighDateTime << 32) | dwLowDateTime; }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ProcessMemoryCounters
    {
        public uint cb;
        public uint PageFaultCount;
        public UIntPtr PeakWorkingSetSize;
        public UIntPtr WorkingSetSize;
        public UIntPtr QuotaPeakPagedPoolUsage;
        public UIntPtr QuotaPagedPoolUsage;
        public UIntPtr QuotaPeakNonPagedPoolUsage;
        public UIntPtr QuotaNonPagedPoolUsage;
        public UIntPtr PagefileUsage;
        public UIntPtr PeakPagefileUsage;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr CreateToolhelp32Snapshot(uint dwFlags, uint th32ProcessID);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool Process32FirstW(IntPtr hSnapshot, ref ProcessEntry32W lppe);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool Process32NextW(IntPtr hSnapshot, ref ProcessEntry32W lppe);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr OpenProcess(uint dwDesiredAccess, bool bInheritHandle, uint dwProcessId);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetProcessTimes(IntPtr hProcess, out FileTime64 creation, out FileTime64 exit, out FileTime64 kernel, out FileTime64 user);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool K32GetProcessMemoryInfo(IntPtr hProcess, out ProcessMemoryCounters ppsmemCounters, uint cb);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(IntPtr hObject);

    // ---------------- Dynamic NVML ----------------
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr LoadLibraryW(string lpLibFileName);

    [DllImport("kernel32.dll", CharSet = CharSet.Ansi, SetLastError = true)]
    private static extern IntPtr GetProcAddress(IntPtr hModule, string lpProcName);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool FreeLibrary(IntPtr hModule);

    [StructLayout(LayoutKind.Sequential)]
    private struct NvmlUtilization
    {
        public uint gpu;
        public uint memory;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct NvmlMemory
    {
        public ulong total;
        public ulong free;
        public ulong used;
    }

    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int NvmlInitV2Delegate();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int NvmlShutdownDelegate();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int NvmlDeviceGetHandleByIndexV2Delegate(uint index, out IntPtr device);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int NvmlDeviceGetUtilizationRatesDelegate(IntPtr device, out NvmlUtilization utilization);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int NvmlDeviceGetPowerUsageDelegate(IntPtr device, out uint powerMw);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int NvmlDeviceGetTemperatureDelegate(IntPtr device, uint sensorType, out uint tempC);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int NvmlDeviceGetMemoryInfoDelegate(IntPtr device, out NvmlMemory memory);

    private sealed class NvmlClient : IDisposable
    {
        private IntPtr _lib = IntPtr.Zero;
        private IntPtr _dev = IntPtr.Zero;
        private bool _initialized;
        private NvmlShutdownDelegate _shutdown;
        private NvmlDeviceGetUtilizationRatesDelegate _getUtil;
        private NvmlDeviceGetPowerUsageDelegate _getPower;
        private NvmlDeviceGetTemperatureDelegate _getTemp;
        private NvmlDeviceGetMemoryInfoDelegate _getMem;

        public bool Available { get { return _initialized && _dev != IntPtr.Zero; } }

        public NvmlClient()
        {
            try
            {
                _lib = LoadLibraryW("nvml.dll");
                if (_lib == IntPtr.Zero)
                {
                    string fallback = Path.Combine(
                        Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                        @"NVIDIA Corporation\NVSMI\nvml.dll");
                    if (File.Exists(fallback)) _lib = LoadLibraryW(fallback);
                }
                if (_lib == IntPtr.Zero) return;

                var init = GetDel<NvmlInitV2Delegate>("nvmlInit_v2");
                _shutdown = GetDel<NvmlShutdownDelegate>("nvmlShutdown");
                var getDev = GetDel<NvmlDeviceGetHandleByIndexV2Delegate>("nvmlDeviceGetHandleByIndex_v2");
                _getUtil = GetDel<NvmlDeviceGetUtilizationRatesDelegate>("nvmlDeviceGetUtilizationRates");
                _getPower = GetDel<NvmlDeviceGetPowerUsageDelegate>("nvmlDeviceGetPowerUsage");
                _getTemp = GetDel<NvmlDeviceGetTemperatureDelegate>("nvmlDeviceGetTemperature");
                _getMem = GetDel<NvmlDeviceGetMemoryInfoDelegate>("nvmlDeviceGetMemoryInfo");

                if (init == null || getDev == null) return;
                if (init() != 0) return;
                _initialized = true;
                IntPtr dev;
                if (getDev(0, out dev) == 0) _dev = dev;
            }
            catch
            {
                _dev = IntPtr.Zero;
            }
        }

        private T GetDel<T>(string name) where T : class
        {
            IntPtr p = GetProcAddress(_lib, name);
            if (p == IntPtr.Zero) return null;
            return Marshal.GetDelegateForFunctionPointer(p, typeof(T)) as T;
        }

        public void Sample(out string utilPct, out string powerW, out string tempC, out string memUsedMb)
        {
            utilPct = "";
            powerW = "";
            tempC = "";
            memUsedMb = "";
            if (!Available) return;

            try
            {
                if (_getUtil != null)
                {
                    NvmlUtilization u;
                    if (_getUtil(_dev, out u) == 0)
                        utilPct = u.gpu.ToString(CultureInfo.InvariantCulture);
                }
                if (_getPower != null)
                {
                    uint mw;
                    if (_getPower(_dev, out mw) == 0)
                        powerW = (mw / 1000.0).ToString("F2", CultureInfo.InvariantCulture);
                }
                if (_getTemp != null)
                {
                    uint tc;
                    if (_getTemp(_dev, NVML_TEMPERATURE_GPU, out tc) == 0)
                        tempC = tc.ToString(CultureInfo.InvariantCulture);
                }
                if (_getMem != null)
                {
                    NvmlMemory m;
                    if (_getMem(_dev, out m) == 0)
                        memUsedMb = (m.used / 1048576UL).ToString(CultureInfo.InvariantCulture);
                }
            }
            catch
            {
                // Keep partial/empty values and never crash.
            }
        }

        public void Dispose()
        {
            try
            {
                if (_initialized && _shutdown != null) _shutdown();
            }
            catch { }
            _initialized = false;
            _dev = IntPtr.Zero;
            if (_lib != IntPtr.Zero)
            {
                FreeLibrary(_lib);
                _lib = IntPtr.Zero;
            }
        }
    }

    // ---------------- Win32 ICMP (iphlpapi.dll) ----------------
    [DllImport("iphlpapi.dll", SetLastError = true)]
    private static extern IntPtr IcmpCreateFile();

    [DllImport("iphlpapi.dll", SetLastError = true)]
    private static extern bool IcmpCloseHandle(IntPtr IcmpHandle);

    [DllImport("iphlpapi.dll", SetLastError = true)]
    private static extern uint IcmpSendEcho(
        IntPtr IcmpHandle,
        uint DestinationAddress,
        byte[] RequestData,
        ushort RequestSize,
        IntPtr RequestOptions,
        byte[] ReplyBuffer,
        uint ReplySize,
        uint Timeout);

    private static string IcmpStatusName(uint status)
    {
        switch (status)
        {
            case 0: return "Success";
            case 11001: return "BufferTooSmall";
            case 11002: return "DestNetUnreachable";
            case 11003: return "DestHostUnreachable";
            case 11004: return "DestProtUnreachable";
            case 11005: return "DestPortUnreachable";
            case 11006: return "NoResources";
            case 11010: return "TimedOut";
            case 11013: return "TtlExpired";
            case 11018: return "BadDestination";
            case 11050: return "GeneralFailure";
            default: return "Win32_" + status.ToString(CultureInfo.InvariantCulture);
        }
    }

    // ---------------- PDH Wrapper ----------------
    private sealed class PdhSampler : IDisposable
    {
        private IntPtr _query = IntPtr.Zero;
        private IntPtr _cpu = IntPtr.Zero;
        private IntPtr _pf = IntPtr.Zero;
        private IntPtr _diskAvg = IntPtr.Zero;
        private IntPtr _diskBytes = IntPtr.Zero;
        private IntPtr _pagesIn = IntPtr.Zero;
        private IntPtr _freeZeroBytes = IntPtr.Zero;

        public PdhSampler()
        {
            if (PdhOpenQueryW(null, IntPtr.Zero, out _query) != 0)
            {
                _query = IntPtr.Zero;
                return;
            }
            AddCounter(@"\Processor(_Total)\% Processor Time", out _cpu);
            AddCounter(@"\Memory\Page Faults/sec", out _pf);
            AddCounter(@"\PhysicalDisk(_Total)\Avg. Disk sec/Transfer", out _diskAvg);
            AddCounter(@"\PhysicalDisk(_Total)\Disk Bytes/sec", out _diskBytes);
            AddCounter(@"\Memory\Pages Input/sec", out _pagesIn);
            AddCounter(@"\Memory\Free & Zero Page List Bytes", out _freeZeroBytes);
            // Baseline collect so the first emitted sample has valid cooked rates.
            PdhCollectQueryData(_query);
        }

        private void AddCounter(string path, out IntPtr handle)
        {
            handle = IntPtr.Zero;
            if (_query == IntPtr.Zero) return;
            IntPtr h;
            if (PdhAddEnglishCounterW(_query, path, IntPtr.Zero, out h) == 0)
                handle = h;
            else if (PdhAddCounterW(_query, path, IntPtr.Zero, out h) == 0)
                handle = h;
        }

        private static bool ReadDouble(IntPtr counter, out double val)
        {
            val = 0.0;
            if (counter == IntPtr.Zero) return false;
            uint ctype;
            PdhFmtCounterValue fmt;
            if (PdhGetFormattedCounterValue(counter, PDH_FMT_DOUBLE, out ctype, out fmt) != 0) return false;
            if (fmt.CStatus != 0 && fmt.CStatus != 1) return false;
            if (double.IsNaN(fmt.doubleValue) || double.IsInfinity(fmt.doubleValue)) return false;
            val = fmt.doubleValue;
            return true;
        }

        public void Sample(
            out string cpuPct,
            out string pfPerSec,
            out string diskAvgSec,
            out string diskMBs,
            out string pagesInPerSec,
            out string freeMemMb)
        {
            cpuPct = "";
            pfPerSec = "";
            diskAvgSec = "";
            diskMBs = "";
            pagesInPerSec = "";
            freeMemMb = "";
            if (_query == IntPtr.Zero) return;
            if (PdhCollectQueryData(_query) != 0) return;

            double v;
            if (ReadDouble(_cpu, out v)) cpuPct = v.ToString("F1", CultureInfo.InvariantCulture);
            if (ReadDouble(_pf, out v)) pfPerSec = v.ToString("F1", CultureInfo.InvariantCulture);
            if (ReadDouble(_diskAvg, out v)) diskAvgSec = v.ToString("F6", CultureInfo.InvariantCulture);
            if (ReadDouble(_diskBytes, out v)) diskMBs = (v / 1048576.0).ToString("F3", CultureInfo.InvariantCulture);
            if (ReadDouble(_pagesIn, out v)) pagesInPerSec = v.ToString("F1", CultureInfo.InvariantCulture);
            if (ReadDouble(_freeZeroBytes, out v)) freeMemMb = (v / 1048576.0).ToString("F0", CultureInfo.InvariantCulture);
        }

        public void Dispose()
        {
            if (_query != IntPtr.Zero)
            {
                PdhCloseQuery(_query);
                _query = IntPtr.Zero;
            }
        }
    }

    // ---------------- Top Process Tracker ----------------
    private struct ProcKey : IEquatable<ProcKey>
    {
        public uint Pid;
        public ulong CreationTime;
        public bool Equals(ProcKey other) { return Pid == other.Pid && CreationTime == other.CreationTime; }
        public override bool Equals(object obj) { return obj is ProcKey && Equals((ProcKey)obj); }
        public override int GetHashCode() { return (int)(Pid * 397U ^ (uint)(CreationTime & 0xFFFFFFFFUL)); }
    }

    private sealed class ProcessTracker
    {
        private Dictionary<ProcKey, ulong> _prevCpuTicks = new Dictionary<ProcKey, ulong>(256);
        private bool _hasBaseline;

        public void Sample(out string topCpuProc, out string topCpuMs, out string topMemProc, out string topMemMb)
        {
            topCpuProc = "";
            topCpuMs = "";
            topMemProc = "";
            topMemMb = "";

            IntPtr snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
            if (snap == IntPtr.Zero || snap == new IntPtr(-1)) return;

            var currCpuTicks = new Dictionary<ProcKey, ulong>(256);
            ulong bestDeltaTicks = 0;
            string bestCpuName = "";
            ulong bestWsBytes = 0;
            string bestMemName = "";

            try
            {
                ProcessEntry32W pe = new ProcessEntry32W();
                pe.dwSize = (uint)Marshal.SizeOf(typeof(ProcessEntry32W));
                if (Process32FirstW(snap, ref pe))
                {
                    do
                    {
                        uint pid = pe.th32ProcessID;
                        if (pid == 0) continue; // Skip System Idle Process

                        IntPtr hProc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid);
                        if (hProc == IntPtr.Zero) continue;
                        try
                        {
                            FileTime64 ftCreate, ftExit, ftKernel, ftUser;
                            if (GetProcessTimes(hProc, out ftCreate, out ftExit, out ftKernel, out ftUser))
                            {
                                ulong totalTicks = ftKernel.ToUInt64() + ftUser.ToUInt64();
                                ProcKey key = new ProcKey { Pid = pid, CreationTime = ftCreate.ToUInt64() };
                                currCpuTicks[key] = totalTicks;

                                ulong prevTicks;
                                if (_hasBaseline && _prevCpuTicks.TryGetValue(key, out prevTicks) && totalTicks >= prevTicks)
                                {
                                    ulong delta = totalTicks - prevTicks;
                                    if (delta > bestDeltaTicks)
                                    {
                                        bestDeltaTicks = delta;
                                        bestCpuName = pe.szExeFile ?? "";
                                    }
                                }
                            }

                            ProcessMemoryCounters pmc = new ProcessMemoryCounters();
                            pmc.cb = (uint)Marshal.SizeOf(typeof(ProcessMemoryCounters));
                            if (K32GetProcessMemoryInfo(hProc, out pmc, pmc.cb))
                            {
                                ulong ws = pmc.WorkingSetSize.ToUInt64();
                                if (ws > bestWsBytes)
                                {
                                    bestWsBytes = ws;
                                    bestMemName = pe.szExeFile ?? "";
                                }
                            }
                        }
                        finally
                        {
                            CloseHandle(hProc);
                        }
                    } while (Process32NextW(snap, ref pe));
                }
            }
            finally
            {
                CloseHandle(snap);
            }

            _prevCpuTicks = currCpuTicks;
            _hasBaseline = true;

            if (!string.IsNullOrEmpty(bestCpuName))
            {
                topCpuProc = SanitizeCsv(bestCpuName);
                // 100ns ticks -> ms
                topCpuMs = (bestDeltaTicks / 10000.0).ToString("F1", CultureInfo.InvariantCulture);
            }
            if (!string.IsNullOrEmpty(bestMemName))
            {
                topMemProc = SanitizeCsv(bestMemName);
                topMemMb = (bestWsBytes / 1048576UL).ToString(CultureInfo.InvariantCulture);
            }
        }
    }

    private static string SanitizeCsv(string s)
    {
        if (string.IsNullOrEmpty(s)) return "";
        return s.Replace(',', '_').Replace('\r', ' ').Replace('\n', ' ').Trim();
    }

    private static string NowIso()
    {
        return DateTimeOffset.Now.ToString("yyyy-MM-ddTHH:mm:ss.fffzzz", CultureInfo.InvariantCulture);
    }

    private static ulong ComputeAffinityMask(int cpuCount)
    {
        if (cpuCount <= 1) return 1UL;
        int capped = cpuCount > 64 ? 64 : cpuCount;
        if (capped >= 6)
        {
            int lowHalf = capped / 2;
            ulong all = capped == 64 ? ulong.MaxValue : ((1UL << capped) - 1UL);
            ulong lowMask = (1UL << lowHalf) - 1UL;
            return all & ~lowMask; // e.g. 12 CPUs -> CPU 6..11 = 0xFC0
        }
        return ((1UL << capped) - 1UL) & ~1UL; // Exclude CPU0
    }

    private static void ApplyPriorityAndAffinity()
    {
        IntPtr self = GetCurrentProcess();
        SetPriorityClass(self, BELOW_NORMAL_PRIORITY_CLASS);
        int cpuCount = Environment.ProcessorCount;
        if (cpuCount >= 2)
        {
            ulong mask = ComputeAffinityMask(cpuCount);
            SetProcessAffinityMask(self, new UIntPtr(mask));
        }
    }

    private static string GetAvailMemMb()
    {
        MemoryStatusEx ms = new MemoryStatusEx();
        ms.dwLength = (uint)Marshal.SizeOf(typeof(MemoryStatusEx));
        if (!GlobalMemoryStatusEx(ref ms)) return "";
        return (ms.ullAvailPhys / 1048576UL).ToString(CultureInfo.InvariantCulture);
    }

    private static bool WaitStopOrTimeout(ManualResetEventSlim stopEvent, string stopFlag, int waitMs, Stopwatch totalSw, long maxMs)
    {
        int elapsed = 0;
        while (elapsed < waitMs)
        {
            if (stopEvent.IsSet) return true;
            if (!string.IsNullOrEmpty(stopFlag) && File.Exists(stopFlag))
            {
                stopEvent.Set();
                return true;
            }
            if (totalSw.ElapsedMilliseconds >= maxMs)
            {
                stopEvent.Set();
                return true;
            }
            int step = Math.Min(200, waitMs - elapsed);
            if (stopEvent.Wait(step)) return true;
            elapsed += step;
        }
        return stopEvent.IsSet;
    }

    public static int Main(string[] args)
    {
        string sysOut = null;
        string netOut = null;
        string stopFlag = null;
        string lanTarget = "192.168.1.1";
        int sysIntervalMs = 5000;
        int netIntervalMs = 1000;
        int pingTimeoutMs = 1000;
        int maxSeconds = 21600;

        for (int i = 0; i < args.Length; i++)
        {
            string a = args[i];
            if (a == "--sys-out" && i + 1 < args.Length) sysOut = args[++i];
            else if (a == "--net-out" && i + 1 < args.Length) netOut = args[++i];
            else if (a == "--stopflag" && i + 1 < args.Length) stopFlag = args[++i];
            else if (a == "--lan-target" && i + 1 < args.Length) lanTarget = args[++i];
            else if (a == "--sys-interval-ms" && i + 1 < args.Length) int.TryParse(args[++i], out sysIntervalMs);
            else if (a == "--net-interval-ms" && i + 1 < args.Length) int.TryParse(args[++i], out netIntervalMs);
            else if (a == "--ping-timeout-ms" && i + 1 < args.Length) int.TryParse(args[++i], out pingTimeoutMs);
            else if (a == "--maxseconds" && i + 1 < args.Length) int.TryParse(args[++i], out maxSeconds);
        }

        if (string.IsNullOrEmpty(sysOut) && string.IsNullOrEmpty(netOut))
        {
            Console.Error.WriteLine("Usage: SF6SystemProbe.exe --sys-out <csv> --net-out <csv> --stopflag <file> [--lan-target 192.168.1.1] [--sys-interval-ms 5000] [--net-interval-ms 1000] [--ping-timeout-ms 1000] [--maxseconds 21600]");
            return 2;
        }

        if (sysIntervalMs < 500) sysIntervalMs = 500;
        if (netIntervalMs < 250) netIntervalMs = 250;
        // Enforce >=1000 ms to avoid the Windows IcmpSendEcho <1000 ms early-timeout bug.
        if (pingTimeoutMs < 1000) pingTimeoutMs = 1000;
        if (maxSeconds < 1) maxSeconds = 1;

        ApplyPriorityAndAffinity();

        var stopEvent = new ManualResetEventSlim(false);
        var totalSw = Stopwatch.StartNew();
        long maxMs = (long)maxSeconds * 1000L;

        Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e)
        {
            e.Cancel = true;
            stopEvent.Set();
        };

        Thread netThread = null;
        if (!string.IsNullOrEmpty(netOut))
        {
            string netDir = Path.GetDirectoryName(Path.GetFullPath(netOut));
            if (!string.IsNullOrEmpty(netDir)) Directory.CreateDirectory(netDir);

            netThread = new Thread(delegate()
            {
                RunNetLoop(netOut, lanTarget, netIntervalMs, pingTimeoutMs, stopFlag, stopEvent, totalSw, maxMs);
            });
            netThread.IsBackground = true;
            netThread.Name = "LanPingWorker";
            netThread.Start();
        }

        if (!string.IsNullOrEmpty(sysOut))
        {
            string sysDir = Path.GetDirectoryName(Path.GetFullPath(sysOut));
            if (!string.IsNullOrEmpty(sysDir)) Directory.CreateDirectory(sysDir);
            RunSysLoop(sysOut, sysIntervalMs, stopFlag, stopEvent, totalSw, maxMs);
        }
        else
        {
            while (!WaitStopOrTimeout(stopEvent, stopFlag, 200, totalSw, maxMs)) { }
        }

        stopEvent.Set();
        if (netThread != null)
        {
            netThread.Join(3000);
        }
        return 0;
    }

    private static void RunSysLoop(
        string sysOut,
        int intervalMs,
        string stopFlag,
        ManualResetEventSlim stopEvent,
        Stopwatch totalSw,
        long maxMs)
    {
        using (var pdh = new PdhSampler())
        using (var nvml = new NvmlClient())
        using (var writer = new StreamWriter(sysOut, false, new UTF8Encoding(false)))
        {
            var tracker = new ProcessTracker();
            // Prime ProcessTracker and GetSystemTimes baselines at t=0.
            string d1, d2, d3, d4;
            tracker.Sample(out d1, out d2, out d3, out d4);
            FileTime64 prevIdle, prevKernel, prevUser;
            bool hasSysTimes = GetSystemTimes(out prevIdle, out prevKernel, out prevUser);

            // First 12 columns match v3.1 manual verbatim; last 4 append VRAM/DiskMBs/HardFaultPages/FreeMem.
            writer.WriteLine("Timestamp,CPUPct,AvailMB,PageFaultsPerSec,DiskAvgSec,GpuUtilPct,GpuPowerW,GpuTempC,TopCpuProc,TopCpuMs,TopMemProc,TopMemMB,GpuMemUsedMB,DiskMBs,PagesInputPerSec,FreeMemMB");
            writer.Flush();

            var sw = new Stopwatch();
            var sb = new StringBuilder(256);

            while (true)
            {
                if (WaitStopOrTimeout(stopEvent, stopFlag, intervalMs, totalSw, maxMs)) break;

                sw.Restart();
                string ts = NowIso();
                string availMb = GetAvailMemMb();
                string cpuPct, pfPerSec, diskAvgSec, diskMBs, pagesInPerSec, freeMemMb;
                pdh.Sample(out cpuPct, out pfPerSec, out diskAvgSec, out diskMBs, out pagesInPerSec, out freeMemMb);

                // Fallback to GetSystemTimes for CPUPct if PDH counter was unavailable.
                FileTime64 curIdle, curKernel, curUser;
                if (GetSystemTimes(out curIdle, out curKernel, out curUser))
                {
                    if (string.IsNullOrEmpty(cpuPct) && hasSysTimes)
                    {
                        ulong di = curIdle.ToUInt64() - prevIdle.ToUInt64();
                        ulong dk = curKernel.ToUInt64() - prevKernel.ToUInt64();
                        ulong du = curUser.ToUInt64() - prevUser.ToUInt64();
                        ulong total = dk + du;
                        if (total > 0 && total >= di)
                        {
                            double pct = ((double)(total - di) / (double)total) * 100.0;
                            cpuPct = pct.ToString("F1", CultureInfo.InvariantCulture);
                        }
                    }
                    prevIdle = curIdle; prevKernel = curKernel; prevUser = curUser;
                    hasSysTimes = true;
                }

                string gpuUtil, gpuPower, gpuTemp, gpuMemUsed;
                nvml.Sample(out gpuUtil, out gpuPower, out gpuTemp, out gpuMemUsed);

                string topCpuProc, topCpuMs, topMemProc, topMemMb;
                tracker.Sample(out topCpuProc, out topCpuMs, out topMemProc, out topMemMb);

                sb.Length = 0;
                sb.Append(ts).Append(',')
                  .Append(cpuPct).Append(',')
                  .Append(availMb).Append(',')
                  .Append(pfPerSec).Append(',')
                  .Append(diskAvgSec).Append(',')
                  .Append(gpuUtil).Append(',')
                  .Append(gpuPower).Append(',')
                  .Append(gpuTemp).Append(',')
                  .Append(topCpuProc).Append(',')
                  .Append(topCpuMs).Append(',')
                  .Append(topMemProc).Append(',')
                  .Append(topMemMb).Append(',')
                  .Append(gpuMemUsed).Append(',')
                  .Append(diskMBs).Append(',')
                  .Append(pagesInPerSec).Append(',')
                  .Append(freeMemMb);

                writer.WriteLine(sb.ToString());
                writer.Flush();
                sw.Stop();
            }
        }
    }

    private static void RunNetLoop(
        string netOut,
        string lanTarget,
        int intervalMs,
        int timeoutMs,
        string stopFlag,
        ManualResetEventSlim stopEvent,
        Stopwatch totalSw,
        long maxMs)
    {
        IPAddress ip;
        if (!IPAddress.TryParse(lanTarget, out ip) || ip.AddressFamily != System.Net.Sockets.AddressFamily.InterNetwork)
        {
            ip = IPAddress.Parse("192.168.1.1");
        }
        uint destAddr = BitConverter.ToUInt32(ip.GetAddressBytes(), 0);
        byte[] payload = Encoding.ASCII.GetBytes("sf6probe0123456789abcdef01234567");
        byte[] replyBuf = new byte[256];

        IntPtr icmp = IcmpCreateFile();
        if (icmp == IntPtr.Zero || icmp == new IntPtr(-1))
        {
            using (var w = new StreamWriter(netOut, false, new UTF8Encoding(false)))
            {
                w.WriteLine("Timestamp,Target,RttMs,Status");
                w.WriteLine(NowIso() + ",lan,-1,IcmpCreateFileFailed");
                w.Flush();
            }
            return;
        }

        try
        {
            using (var writer = new StreamWriter(netOut, false, new UTF8Encoding(false)))
            {
                writer.WriteLine("Timestamp,Target,RttMs,Status");
                writer.Flush();

                var sw = new Stopwatch();
                while (!stopEvent.IsSet && totalSw.ElapsedMilliseconds < maxMs)
                {
                    if (!string.IsNullOrEmpty(stopFlag) && File.Exists(stopFlag))
                    {
                        stopEvent.Set();
                        break;
                    }

                    sw.Restart();
                    uint count = IcmpSendEcho(icmp, destAddr, payload, (ushort)payload.Length, IntPtr.Zero, replyBuf, (uint)replyBuf.Length, (uint)timeoutMs);
                    string ts = NowIso();
                    string rttStr = "-1";
                    string statusStr;

                    if (count > 0)
                    {
                        // Offsets 4 (Status) and 8 (RoundTripTime) are identical in ICMP_ECHO_REPLY and ICMP_ECHO_REPLY32.
                        uint st = BitConverter.ToUInt32(replyBuf, 4);
                        uint rtt = BitConverter.ToUInt32(replyBuf, 8);
                        statusStr = IcmpStatusName(st);
                        if (st == 0) rttStr = rtt.ToString(CultureInfo.InvariantCulture);
                    }
                    else
                    {
                        uint err = (uint)Marshal.GetLastWin32Error();
                        statusStr = IcmpStatusName(err);
                    }

                    writer.WriteLine(ts + ",lan," + rttStr + "," + statusStr);
                    writer.Flush();

                    sw.Stop();
                    int remaining = intervalMs - (int)sw.ElapsedMilliseconds;
                    if (remaining > 0)
                    {
                        if (WaitStopOrTimeout(stopEvent, stopFlag, remaining, totalSw, maxMs)) break;
                    }
                }
            }
        }
        finally
        {
            IcmpCloseHandle(icmp);
        }
    }
}
