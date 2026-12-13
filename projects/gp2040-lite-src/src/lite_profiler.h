#ifndef LITE_PROFILER_H_
#define LITE_PROFILER_H_

#include <cstdint>
#include <cstddef>

#if __has_include("pico/platform.h")
#define LITE_PROF_HOT __attribute__((section(".time_critical.lite_prof")))
#define LITE_PROF_UNINIT __attribute__((section(".uninitialized_data.lite_prof")))
#else
#define LITE_PROF_HOT
#define LITE_PROF_UNINIT
#endif

namespace lite_prof {

constexpr uint32_t MAGIC = 0x4C505246u; // "LPRF"
constexpr uint16_t VERSION = 4; // v4: send_wait/sof_phase stats + host_addon sub-sections (layout change)
constexpr uint32_t EVENT_CAP = 1024;    // 1024 * 16B = 16KB
constexpr uint32_t ANOMALY_CAP = 64;   // 64 * 16B = 1KB
constexpr uint32_t HIST_BINS = 16;      // 対数ビン（<50, <100, <150, <200, <300, <400, <500, <750, <1000, <1500, <2000, <3000, <5000, <10000, <20000, >=20000 us）

enum EventKind : uint8_t {
    EV_INPUT_CHANGE = 0x01,
    EV_SEND_ANOMALY = 0x02, // send_latency_us > 1500us
    EV_LOOP_SPIKE   = 0x03, // total_us > 1000us
    EV_SYNC_TAP     = 0x05, // 同期タップ（PC側 inputs.csv 突合用）
};

struct __attribute__((packed)) EventRecord {
    uint32_t dt_us;
    uint32_t buttons_mask;
    uint16_t total_us;
    uint16_t driver_us;
    uint8_t  kind;
    uint8_t  flags; // bit0: severe (>=3000us)
    uint16_t aux_us;
};
static_assert(sizeof(EventRecord) == 16, "EventRecord must be 16 bytes");

struct SectionStats {
    uint64_t sum_us;
    uint32_t count;
    uint32_t min_us;
    uint32_t max_us;
    uint32_t hist[HIST_BINS];
};

struct PersistentStore {
    uint32_t magic;
    uint16_t version;
    uint16_t input_mode;
    uint32_t session_boot_us;
    uint32_t send_anomaly_count;
    uint32_t loop_spike_count;
    SectionStats scan;
    SectionStats host_addon;
    SectionStats driver;
    SectionStats total;
    SectionStats send_wait;   // v4: input change -> endpoint accepted latency (all sends)
    SectionStats sof_phase;   // v4: input change phase within the 1ms USB frame (0..999us)
    SectionStats usb_host;    // v4: host_addon sub-section (USBHostManager::process)
    SectionStats gamepad_proc;// v4: host_addon sub-section (gamepad->process)
    SectionStats addons_c0;   // v4: host_addon sub-section (Core0 addons Pre/Process + tail)
    uint32_t ring_head;
    uint32_t ring_count;
    uint32_t sync_tap_total_count;       // all sync taps detected this session
    uint32_t sync_tap_head_us[4];         // first 4 taps, fixed
    uint32_t sync_tap_tail_us[28];        // later taps, overwrite ring (most recent 28)
    uint32_t anomaly_head;                // next write index in anomaly_ring
    uint32_t anomaly_count;               // valid entries in anomaly_ring (<= ANOMALY_CAP)
    EventRecord anomaly_ring[ANOMALY_CAP];// anomalies only; dt_us = elapsed since session boot
    EventRecord ring[EVENT_CAP];
    uint32_t min_pulse_us;        // v4 experimental: Minimum Pulse Hold (0 = off, default 17000)
    uint32_t min_pulse_hold_count;// v4 experimental: number of pulses extended
};

// config_mode == true のときは既存データを保持し計測を停止する
void init(bool config_mode, uint16_t input_mode, uint32_t now_us, uint32_t sync_tap_mask);
void reset(uint16_t input_mode, uint32_t now_us);

// Core 0 メインループ（Configモード以外）から毎周回呼ぶ
void loop_begin(uint32_t now_us);
void mark_scan_done(uint32_t now_us);
void mark_usb_host_done(uint32_t now_us);
void mark_preprocess_done(uint32_t now_us);
void mark_gamepad_proc_done(uint32_t now_us);
void mark_host_addon_done(uint32_t now_us);
void mark_sof(uint32_t now_us);

// v4 experimental feature: Minimum Pulse Hold. Extends button pulses
// (low 16 bits of the buttons mask) shorter than min_pulse_us so they are
// held for at least min_pulse_us. Returns the mask to send to the driver.
// No-op when min_pulse_us == 0.
constexpr uint32_t MIN_PULSE_DEFAULT_US = 17000;
uint32_t apply_min_pulse_hold(uint32_t now_us, uint32_t buttons);
void set_min_pulse_us(uint32_t value);
uint32_t get_min_pulse_us();
void mark_driver_done(uint32_t now_us, uint32_t buttons_mask, bool report_sent);
void loop_end(uint32_t now_us);

// WebUI (/api/liteProfile) 用 JSON 生成
size_t format_json(char* out, size_t cap);

} // namespace lite_prof

#endif // LITE_PROFILER_H_
