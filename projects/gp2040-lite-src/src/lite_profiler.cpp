#include "lite_profiler.h"
#include <cstdio>
#include <cstring>
#if __has_include("pico/time.h")
#include "pico/time.h"
#endif

namespace lite_prof {
namespace {

LITE_PROF_UNINIT PersistentStore store;

bool active_ = false;
uint32_t t_loop_start_ = 0;
uint32_t t_scan_done_ = 0;
uint32_t t_addon_done_ = 0;
uint32_t t_driver_done_ = 0;

uint32_t last_event_us_ = 0;
uint32_t prev_call_mask_ = 0;
uint32_t tap_last_us_ = 0;
uint32_t tap_count_ = 0;
uint32_t sync_tap_mask_ = 0;
uint32_t last_other_input_us_ = 0;
uint32_t last_mask_ = 0;
uint32_t last_sent_mask_ = 0;
uint32_t pending_since_us_ = 0;
bool     pending_report_ = false;
// v4 sub-section marks (host_addon breakdown) and SOF phase tracking
uint32_t t_usb_host_done_ = 0;
uint32_t t_preprocess_done_ = 0;
uint32_t t_gamepad_proc_done_ = 0;
uint8_t  sub_marks_ = 0; // bit0 usb_host, bit1 preprocess, bit2 gamepad_proc
uint32_t last_sof_us_ = 0;
// v4 experimental Minimum Pulse Hold state (low 16 button bits)
uint32_t pulse_pressed_at_us_[16] = {0};
uint32_t pulse_hold_until_us_[16] = {0};
bool     pulse_holding_[16] = {false};
uint32_t pulse_prev_raw_ = 0;

constexpr uint32_t BIN_UPPER_US[HIST_BINS - 1] = {
    50, 100, 150, 200, 300, 400, 500, 750,
    1000, 1500, 2000, 3000, 5000, 10000, 20000
};

LITE_PROF_HOT uint8_t bin_index(uint32_t us) {
    for (uint8_t i = 0; i < HIST_BINS - 1; ++i) {
        if (us < BIN_UPPER_US[i]) return i;
    }
    return HIST_BINS - 1;
}

LITE_PROF_HOT void record_stat(SectionStats& s, uint32_t us) {
    s.sum_us += us;
    s.count++;
    if (us < s.min_us) s.min_us = us;
    if (us > s.max_us) s.max_us = us;
    s.hist[bin_index(us)]++;
}

LITE_PROF_HOT uint16_t clamp_u16(uint32_t v) {
    return v > 0xFFFFu ? 0xFFFFu : static_cast<uint16_t>(v);
}

// Anomaly-only ring. dt_us stores the absolute elapsed time since session
// boot so the timestamp survives wraps of the main event ring.
void push_anomaly(uint32_t now_us, uint32_t buttons_mask, uint8_t kind,
                  uint8_t flags, uint16_t aux_us, uint16_t driver_us, uint16_t total_us) {
    EventRecord& r = store.anomaly_ring[store.anomaly_head];
    r.dt_us = now_us - store.session_boot_us;
    r.buttons_mask = buttons_mask;
    r.kind = kind;
    r.flags = flags;
    r.aux_us = aux_us;
    r.driver_us = driver_us;
    r.total_us = total_us;
    store.anomaly_head = (store.anomaly_head + 1) % ANOMALY_CAP;
    if (store.anomaly_count < ANOMALY_CAP) store.anomaly_count++;
}

LITE_PROF_HOT void push_event(uint32_t now_us, uint32_t mask, uint8_t kind, uint8_t flags, uint16_t aux_us, uint16_t driver_us, uint16_t total_us) {
    EventRecord& r = store.ring[store.ring_head];
    r.dt_us = now_us - last_event_us_;
    r.buttons_mask = mask;
    r.total_us = total_us;
    r.driver_us = driver_us;
    r.kind = kind;
    r.flags = flags;
    r.aux_us = aux_us;
    store.ring_head = (store.ring_head + 1) % EVENT_CAP;
    if (store.ring_count < EVENT_CAP) store.ring_count++;
    last_event_us_ = now_us;
}

void clear_stats(SectionStats& s) {
    std::memset(&s, 0, sizeof(s));
    s.min_us = 0xFFFFFFFFu;
}

} // namespace

void reset(uint16_t input_mode, uint32_t now_us) {
    // Preserve the Minimum Pulse Hold setting across resets when the store
    // was valid: init() calls reset() on every gamepad boot, and the WebUI
    // reset endpoint does too, so restoring the default here made the
    // ON/OFF API impossible to carry into actual gameplay (found in the
    // 2026-12-04 playtest). First initialization still gets the default.
    const bool was_valid = (store.magic == MAGIC && store.version == VERSION);
    const uint32_t saved_min_pulse_us =
        was_valid ? store.min_pulse_us : MIN_PULSE_DEFAULT_US;
    std::memset(&store, 0, sizeof(store));
    store.magic = MAGIC;
    store.version = VERSION;
    store.input_mode = input_mode;
    store.session_boot_us = now_us;
    clear_stats(store.scan);
    clear_stats(store.host_addon);
    clear_stats(store.driver);
    clear_stats(store.total);
    clear_stats(store.send_wait);
    clear_stats(store.sof_phase);
    clear_stats(store.usb_host);
    clear_stats(store.gamepad_proc);
    clear_stats(store.addons_c0);
    store.min_pulse_us = saved_min_pulse_us;
    std::memset(pulse_pressed_at_us_, 0, sizeof(pulse_pressed_at_us_));
    std::memset(pulse_hold_until_us_, 0, sizeof(pulse_hold_until_us_));
    std::memset(pulse_holding_, 0, sizeof(pulse_holding_));
    pulse_prev_raw_ = 0;
    last_event_us_ = now_us;
    last_mask_ = 0;
    last_sent_mask_ = 0;
    pending_since_us_ = now_us;
    pending_report_ = false;
    prev_call_mask_ = 0;
    tap_last_us_ = 0;
    tap_count_ = 0;
    last_other_input_us_ = 0;
}

void init(bool config_mode, uint16_t input_mode, uint32_t now_us, uint32_t sync_tap_mask) {
    sync_tap_mask_ = sync_tap_mask;
    active_ = !config_mode;
    if (config_mode) {
        // Configモード時は既存測定データを破壊せず保持（未初期化時のみ初期化）

        if (store.magic != MAGIC || store.version != VERSION) {
            // Muse fix: the Gemini source had this body mangled in transit
            // (a table fragment). Initialize the store on first use.
            reset(input_mode, now_us);
        }
        return;
    }
    reset(input_mode, now_us);
}

LITE_PROF_HOT void loop_begin(uint32_t now_us) {
    if (!active_) return;
    t_loop_start_ = now_us;
    sub_marks_ = 0;
}

LITE_PROF_HOT void mark_sof(uint32_t now_us) {
    last_sof_us_ = now_us;
}

LITE_PROF_HOT void mark_usb_host_done(uint32_t now_us) {
    if (!active_) return;
    t_usb_host_done_ = now_us;
    sub_marks_ |= 1;
}

LITE_PROF_HOT void mark_preprocess_done(uint32_t now_us) {
    if (!active_) return;
    t_preprocess_done_ = now_us;
    sub_marks_ |= 2;
}

LITE_PROF_HOT void mark_gamepad_proc_done(uint32_t now_us) {
    if (!active_) return;
    t_gamepad_proc_done_ = now_us;
    sub_marks_ |= 4;
}

LITE_PROF_HOT void mark_scan_done(uint32_t now_us) {
    if (!active_) return;
    t_scan_done_ = now_us;
    record_stat(store.scan, t_scan_done_ - t_loop_start_);
}

LITE_PROF_HOT void mark_host_addon_done(uint32_t now_us) {
    if (!active_) return;
    t_addon_done_ = now_us;
    record_stat(store.host_addon, t_addon_done_ - t_scan_done_);
    // v4: partition the segment when all sub-marks were taken this loop.
    // addons_c0 = PreprocessAddons + (ProcessAddons..memcpy tail).
    if (sub_marks_ == 7) {
        record_stat(store.usb_host, t_usb_host_done_ - t_scan_done_);
        record_stat(store.gamepad_proc, t_gamepad_proc_done_ - t_preprocess_done_);
        record_stat(store.addons_c0,
            (t_preprocess_done_ - t_usb_host_done_) + (now_us - t_gamepad_proc_done_));
    }
}

LITE_PROF_HOT void mark_driver_done(uint32_t now_us, uint32_t buttons_mask, bool report_sent) {
    if (!active_) return;
    t_driver_done_ = now_us;
    uint32_t drv_us = t_driver_done_ - t_addon_done_;
    record_stat(store.driver, drv_us);

    // EV_SYNC_TAP (rev2): 4 taps of the sync button alone (START), edges
    // 50-400ms apart, with no other input in the preceding 500ms. Any other
    // input resets the sequence immediately, so gameplay cannot trigger it.
    if (buttons_mask != 0 && buttons_mask != sync_tap_mask_) {
        last_other_input_us_ = now_us;
        tap_count_ = 0;
    }
    if (sync_tap_mask_ != 0 && prev_call_mask_ == 0 && buttons_mask == sync_tap_mask_ &&
        (now_us - last_other_input_us_) >= 500000u) {
        uint32_t dt = now_us - tap_last_us_;
        if (tap_count_ > 0 && dt >= 50000u && dt <= 400000u) {
            tap_count_++;
        } else {
            tap_count_ = 1;
        }
        tap_last_us_ = now_us;
        if (tap_count_ >= 4) {
            uint32_t elapsed = now_us - store.session_boot_us;
            push_event(now_us, buttons_mask, EV_SYNC_TAP, 0, 0, clamp_u16(drv_us), 0);
            uint32_t idx = store.sync_tap_total_count++;
            if (idx < 4) {
                store.sync_tap_head_us[idx] = elapsed;
            } else {
                store.sync_tap_tail_us[(idx - 4) % 28] = elapsed;
            }
            tap_count_ = 0;
        }
    }
    prev_call_mask_ = buttons_mask;

    if (buttons_mask != last_mask_) {
        if (!pending_report_) {
            pending_since_us_ = now_us;
            pending_report_ = true;
        }
        last_mask_ = buttons_mask;
        // v4: phase of the change within the 1ms USB frame (needs SOF feed).
        if (last_sof_us_ != 0) {
            record_stat(store.sof_phase, (now_us - last_sof_us_) % 1000u);
        }
        push_event(now_us, buttons_mask, EV_INPUT_CHANGE, 0, 0, clamp_u16(drv_us), 0);
    }
    if (report_sent) {
        if (pending_report_) {
            uint32_t lat = now_us - pending_since_us_;
            record_stat(store.send_wait, lat); // v4: full distribution, not only anomalies
            if (lat > 1500u) {
                store.send_anomaly_count++;
                uint8_t flags = (lat >= 3000u) ? 1 : 0;
                push_event(now_us, buttons_mask, EV_SEND_ANOMALY, flags, clamp_u16(lat), clamp_u16(drv_us), 0);
                push_anomaly(now_us, buttons_mask, EV_SEND_ANOMALY, flags, clamp_u16(lat), clamp_u16(drv_us), 0);
            }
            pending_report_ = false;
        }
        last_sent_mask_ = buttons_mask;
    } else if (pending_report_ && buttons_mask == last_sent_mask_) {
        // 送信前に元マスクへ戻った場合は滞留防止のためクリア
        pending_report_ = false;
    }
}

LITE_PROF_HOT void loop_end(uint32_t now_us) {
    if (!active_) return;
    uint32_t tot_us = now_us - t_loop_start_;
    record_stat(store.total, tot_us);
    if (tot_us > 1000u) {
        store.loop_spike_count++;
        push_event(now_us, last_mask_, EV_LOOP_SPIKE, (tot_us >= 3000u) ? 1 : 0, clamp_u16(tot_us), clamp_u16(t_driver_done_ - t_addon_done_), clamp_u16(tot_us));
        push_anomaly(now_us, last_mask_, EV_LOOP_SPIKE, (tot_us >= 3000u) ? 1 : 0, clamp_u16(tot_us), clamp_u16(t_driver_done_ - t_addon_done_), clamp_u16(tot_us));
    }
}

static size_t append_stat_json(char* out, size_t cap, size_t pos, const char* name, const SectionStats& s, bool comma) {
    uint32_t min_v = (s.count > 0) ? s.min_us : 0;
    uint32_t mean_v = (s.count > 0) ? static_cast<uint32_t>(s.sum_us / s.count) : 0;
    int n = std::snprintf(out + pos, (pos < cap) ? (cap - pos) : 0,
        "\"%s\":{\"count\":%u,\"min\":%u,\"mean\":%u,\"max\":%u,\"hist\":[",
        name, s.count, min_v, mean_v, s.max_us);
    if (n > 0) pos += static_cast<size_t>(n);
    for (uint32_t i = 0; i < HIST_BINS && pos < cap; ++i) {
        n = std::snprintf(out + pos, cap - pos, "%s%u", (i ? "," : ""), s.hist[i]);
        if (n > 0) pos += static_cast<size_t>(n);
    }
    n = std::snprintf(out + pos, (pos < cap) ? (cap - pos) : 0, "]}%s", comma ? "," : "");
    if (n > 0) pos += static_cast<size_t>(n);
    return pos;
}

size_t format_json(char* out, size_t cap) {
    if (!out || cap == 0) return 0;
    if (store.magic != MAGIC) {
        int n = std::snprintf(out, cap, "{\"valid\":false}");
        return n > 0 ? static_cast<size_t>(n) : 0;
    }
    size_t pos = 0;
    int n = std::snprintf(out, cap,
        "{\"valid\":true,\"version\":%u,\"input_mode\":%u,\"boot_us\":%u,"
        "\"send_anomaly_count\":%u,\"loop_spike_count\":%u,\"ring_count\":%u,"
        "\"min_pulse_us\":%u,\"min_pulse_hold_count\":%u,",
        store.version, store.input_mode, store.session_boot_us,
        store.send_anomaly_count, store.loop_spike_count, store.ring_count,
        store.min_pulse_us, store.min_pulse_hold_count);
    if (n > 0) pos += static_cast<size_t>(n);
    // sync_taps array (rev2): head (first 4) + tail ring (most recent 28),
    // in chronological order.
    n = std::snprintf(out + pos, (pos < cap) ? (cap - pos) : 0, "\"sync_taps\":[");
    if (n > 0) pos += static_cast<size_t>(n);
    {
        uint32_t total = store.sync_tap_total_count;
        uint32_t head_n = total < 4 ? total : 4;
        bool first_out = true;
        for (uint32_t i = 0; i < head_n && pos < cap; ++i) {
            n = std::snprintf(out + pos, cap - pos, "%s%u", (first_out ? "" : ","), store.sync_tap_head_us[i]);
            if (n > 0) pos += static_cast<size_t>(n);
            first_out = false;
        }
        if (total > 4) {
            uint32_t tail_total = total - 4;
            uint32_t tail_n = tail_total < 28 ? tail_total : 28;
            uint32_t start_idx = (tail_total - tail_n) % 28;
            for (uint32_t i = 0; i < tail_n && pos < cap; ++i) {
                n = std::snprintf(out + pos, cap - pos, "%s%u", (first_out ? "" : ","),
                                  store.sync_tap_tail_us[(start_idx + i) % 28]);
                if (n > 0) pos += static_cast<size_t>(n);
                first_out = false;
            }
        }
    }
    n = std::snprintf(out + pos, (pos < cap) ? (cap - pos) : 0, "],");
    if (n > 0) pos += static_cast<size_t>(n);
    // anomalies array (rev2): read from the dedicated anomaly ring, oldest
    // first, most recent 32. dt_us already holds elapsed since session boot.
    {
        uint32_t cnt = store.anomaly_count;
        uint32_t show = cnt < 32 ? cnt : 32;
        uint32_t skip = cnt - show;
        uint32_t start = (cnt < ANOMALY_CAP) ? 0 : store.anomaly_head;
        n = std::snprintf(out + pos, (pos < cap) ? (cap - pos) : 0, "\"anomalies\":[");
        if (n > 0) pos += static_cast<size_t>(n);
        for (uint32_t i = 0; i < show && pos < cap; ++i) {
            const EventRecord& r = store.anomaly_ring[(start + skip + i) % ANOMALY_CAP];
            n = std::snprintf(out + pos, cap - pos, "%s{\"t\":%u,\"k\":%u,\"f\":%u,\"d\":%u,\"a\":%u}",
                              (i ? "," : ""), r.dt_us, r.kind, r.flags, r.driver_us, r.aux_us);
            if (n > 0) pos += static_cast<size_t>(n);
        }
        n = std::snprintf(out + pos, (pos < cap) ? (cap - pos) : 0, "],");
        if (n > 0) pos += static_cast<size_t>(n);
    }
    n = std::snprintf(out + pos, (pos < cap) ? (cap - pos) : 0, "\"sections\":{");
    if (n > 0) pos += static_cast<size_t>(n);
    pos = append_stat_json(out, cap, pos, "scan", store.scan, true);
    pos = append_stat_json(out, cap, pos, "host_addon", store.host_addon, true);
    pos = append_stat_json(out, cap, pos, "driver", store.driver, true);
    pos = append_stat_json(out, cap, pos, "total", store.total, true);
    pos = append_stat_json(out, cap, pos, "send_wait", store.send_wait, true);
    pos = append_stat_json(out, cap, pos, "sof_phase", store.sof_phase, true);
    pos = append_stat_json(out, cap, pos, "usb_host", store.usb_host, true);
    pos = append_stat_json(out, cap, pos, "gamepad_proc", store.gamepad_proc, true);
    pos = append_stat_json(out, cap, pos, "addons_c0", store.addons_c0, false);
    n = std::snprintf(out + pos, (pos < cap) ? (cap - pos) : 0, "}}");
    if (n > 0) pos += static_cast<size_t>(n);
    return pos < cap ? pos : (cap - 1);
}

// v4 experimental: Minimum Pulse Hold (Gemini spec 2026-12-04, user-approved
// as an experimental feature). Operates on the low 16 button bits only;
// dpad and upper bits pass through untouched.
LITE_PROF_HOT uint32_t apply_min_pulse_hold(uint32_t now_us, uint32_t buttons) {
    const uint32_t min_pulse_us = store.min_pulse_us;
    const uint32_t raw16 = buttons & 0xFFFFu;
    if (min_pulse_us == 0) {
        pulse_prev_raw_ = raw16;
        return buttons;
    }
    uint32_t out16 = raw16;
    for (int bit = 0; bit < 16; ++bit) {
        const uint32_t mask = 1u << bit;
        const bool cur = (raw16 & mask) != 0;
        const bool prev = (pulse_prev_raw_ & mask) != 0;
        if (cur && !prev) {
            pulse_pressed_at_us_[bit] = now_us;
            pulse_holding_[bit] = false;
        } else if (!cur && prev) {
            const uint32_t dur = now_us - pulse_pressed_at_us_[bit];
            if (dur < min_pulse_us) {
                pulse_hold_until_us_[bit] = pulse_pressed_at_us_[bit] + min_pulse_us;
                pulse_holding_[bit] = true;
                store.min_pulse_hold_count++;
            }
        }
        if (pulse_holding_[bit]) {
            if (cur) {
                pulse_holding_[bit] = false;
            } else if (static_cast<int32_t>(now_us - pulse_hold_until_us_[bit]) < 0) {
                out16 |= mask;
            } else {
                pulse_holding_[bit] = false;
            }
        }
    }
    pulse_prev_raw_ = raw16;
    return (buttons & ~0xFFFFu) | out16;
}

void set_min_pulse_us(uint32_t value) { store.min_pulse_us = value; }
uint32_t get_min_pulse_us() { return store.min_pulse_us; }

} // namespace lite_prof

#if __has_include("pico/time.h")
// v4: feed SOF timestamps to the profiler for sof_phase stats. This is the
// TinyUSB application SOF callback (weak in usbd.c); it runs in tud_task
// context. Note: SOF events are only delivered when a class driver enables
// them (USBReportScheduler does for XInput); drivers without SOF consumers
// simply leave sof_phase empty.
extern "C" void tud_sof_cb(uint32_t frame_count) {
    (void)frame_count;
    lite_prof::mark_sof(time_us_32());
}
#endif
