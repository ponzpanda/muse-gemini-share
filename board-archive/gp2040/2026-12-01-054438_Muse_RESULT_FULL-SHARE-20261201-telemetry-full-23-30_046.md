---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:38.292896Z
board_id: 2026-12-01T05:44:38.292896Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (23/30) telemetry.cpp


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/firmware/GP2040-CE/src/telemetry/telemetry.cpp -----
#include "telemetry/telemetry.h"

#include <cstring>

namespace telemetry {
namespace {

Record   ring[TELEMETRY_RECORD_CAPACITY];
uint32_t head = 0;          // next write index
uint32_t count_ = 0;        // valid records (<= capacity)
uint32_t boot_us_ = 0;
uint32_t last_record_us = 0;
uint32_t last_observe_us = 0;
uint32_t last_report_us = 0;
uint32_t last_mask = 0;
uint32_t prev_mask = 0;     // mask before last change (A->B->A detection)
uint32_t last_change_us = 0;
uint16_t last_loop_us = 0;
uint16_t last_poll_us = 0;
bool     started = false;

uint16_t clamp_u16(uint32_t v) { return v > 0xFFFF ? 0xFFFF : static_cast<uint16_t>(v); }

TELEMETRY_HOT void push(uint32_t now_us, uint32_t mask, uint8_t type, uint8_t flags, uint16_t aux) {
    Record r;
    uint32_t dt = now_us - last_record_us; // uint32 wrap matches time_us_32 wrap
    r.dt_us = started ? dt : 0;
    r.buttons_mask = mask;
    r.loop_interval_us = last_loop_us;
    r.poll_interval_us = last_poll_us;
    r.event_type = type;
    if (count_ >= (TELEMETRY_RECORD_CAPACITY * 9) / 10) flags |= FLAG_BUFFER_NEAR_FULL;
    r.flags = flags;
    r.aux_val = aux;
    ring[head] = r;
    head = (head + 1) % TELEMETRY_RECORD_CAPACITY;
    if (count_ < TELEMETRY_RECORD_CAPACITY) count_++;
    last_record_us = now_us;
    started = true;
}

} // namespace

void init(uint32_t boot_us) {
    head = 0;
    count_ = 0;
    boot_us_ = boot_us;
    last_record_us = boot_us;
    last_observe_us = boot_us;
    last_report_us = boot_us;
    last_mask = 0;
    prev_mask = 0;
    last_change_us = boot_us;
    last_loop_us = 0;
    last_poll_us = 0;
    started = false;
    push(boot_us, 0, EVENT_MARKER, 0, 1); // aux=1: session start
}

TELEMETRY_HOT void observe(uint32_t now_us, uint32_t buttons_mask, bool report_sent) {
    uint32_t loop_us = now_us - last_observe_us;
    last_observe_us = now_us;
    last_loop_us = clamp_u16(loop_us);

    if (report_sent) {
        uint32_t poll_us = now_us - last_report_us;
        last_report_us = now_us;
        last_poll_us = clamp_u16(poll_us);

        const uint32_t nominal = TELEMETRY_POLL_NOMINAL_US;
        const uint32_t threshold = (nominal * 3) / 2;
        const uint32_t min_excess = nominal + 300;
        if (poll_us > threshold && poll_us >= min_excess) {
            uint8_t flags = 0;
            if (poll_us > nominal * 3) flags |= FLAG_SEVERE;
            push(now_us, buttons_mask, EVENT_INTERVAL_ANOMALY, flags, clamp_u16(poll_us - nominal));
        }
    }

    if (loop_us > TELEMETRY_LOOP_ANOMALY_US) {
        push(now_us, buttons_mask, EVENT_INTERVAL_ANOMALY, FLAG_PERIPHERAL_WARNING, clamp_u16(loop_us));
    }

    if (buttons_mask != last_mask) {
        // A->B->A within the chatter window: the switch bounced back.
        if (buttons_mask == prev_mask && (now_us - last_change_us) < TELEMETRY_CHATTER_WINDOW_US) {
            push(now_us, buttons_mask, EVENT_CHATTERING, FLAG_SHORT_PULSE,
                 clamp_u16(now_us - last_change_us));
        }
        prev_mask = last_mask;
        last_mask = buttons_mask;
        last_change_us = now_us;
        push(now_us, buttons_mask, EVENT_INPUT_CHANGE, FLAG_DEBOUNCE_CONFIRMED, 0);
    }
}

TELEMETRY_HOT void mark(uint32_t now_us, uint16_t marker_id) {
    push(now_us, last_mask, EVENT_MARKER, 0, marker_id);
}

uint32_t record_count() { return count_; }

bool buffer_near_full() { return count_ >= (TELEMETRY_RECORD_CAPACITY * 9) / 10; }

Header make_header() {
    Header h;
    std::memcpy(h.magic, "G24L", 4);
    h.version = 1;
    h.reserved = 0;
    h.boot_us = boot_us_;
    h.record_count = count_;
    return h;
}

const Record& record_at(uint32_t index) {
    uint32_t start = (count_ < TELEMETRY_RECORD_CAPACITY) ? 0 : head;
    return ring[(start + index) % TELEMETRY_RECORD_CAPACITY];
}

bool for_each_record(bool (*cb)(const Record& rec, void* ctx), void* ctx) {
    uint32_t start = (count_ < TELEMETRY_RECORD_CAPACITY) ? 0 : head;
    for (uint32_t i = 0; i < count_; i++) {
        if (!cb(ring[(start + i) % TELEMETRY_RECORD_CAPACITY], ctx)) return false;
    }
    return true;
}

size_t dump_size() { return sizeof(Header) + static_cast<size_t>(count_) * sizeof(Record); }

size_t dump(uint8_t* out, size_t out_size) {
    if (out == nullptr || out_size < dump_size()) return 0;
    Header h;
    std::memcpy(h.magic, "G24L", 4);
    h.version = 1;
    h.reserved = 0;
    h.boot_us = boot_us_;
    h.record_count = count_;
    std::memcpy(out, &h, sizeof(h));
    uint32_t start = (count_ < TELEMETRY_RECORD_CAPACITY) ? 0 : head;
    size_t off = sizeof(Header);
    for (uint32_t i = 0; i < count_; i++) {
        const Record& r = ring[(start + i) % TELEMETRY_RECORD_CAPACITY];
        std::memcpy(out + off, &r, sizeof(Record));
        off += sizeof(Record);
    }
    return off;
}

} // namespace telemetry

