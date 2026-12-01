---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:37.027413Z
board_id: 2026-12-01T05:44:37.027413Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (22/30) telemetry.h


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/firmware/GP2040-CE/headers/telemetry/telemetry.h -----
/*
 * SF6 Telemetry (G24L) — docs/LOG_FORMAT.md v0.1
 *
 * Non-blocking, O(1) event logger for the GP2040 main loop.
 * Records input changes, polling/loop interval anomalies and chattering
 * into a static SRAM ring buffer. Storage (MicroSD over SPI1) is flushed
 * outside the play loop via telemetry_flush_to_sd().
 *
 * Play-safety constraints (docs/CONSTRAINTS.md):
 *  - observe() never blocks, never allocates, never touches peripherals.
 *  - No changes to scanning, debounce, SOCD or report timing.
 */
#ifndef TELEMETRY_H_
#define TELEMETRY_H_

#include <cstdint>
#include <cstddef>

// The GP2040 main loop runs from RAM (.time_critical) to avoid XIP flash
// stalls; telemetry hot paths must live in RAM too, or logging itself
// would become a jitter source.
#if __has_include("pico/platform.h")
#define TELEMETRY_HOT __attribute__((section(".time_critical.telemetry")))
#else
#define TELEMETRY_HOT
#endif

#ifndef TELEMETRY_RECORD_CAPACITY
#define TELEMETRY_RECORD_CAPACITY 4096 // 4096 * 16B = 64KB SRAM ring buffer
#endif

#ifndef TELEMETRY_POLL_NOMINAL_US
#define TELEMETRY_POLL_NOMINAL_US 1000 // 1000Hz polling
#endif

// Interval-anomaly thresholds (Gemini guidance, 2026-11-24):
// poll: > max(1.5 * T, T + 300us); severe at > 3 * T. loop: > 1000us initial.
#ifndef TELEMETRY_LOOP_ANOMALY_US
#define TELEMETRY_LOOP_ANOMALY_US 1000
#endif

// A->B->A mask return within this window counts as chattering.
#ifndef TELEMETRY_CHATTER_WINDOW_US
#define TELEMETRY_CHATTER_WINDOW_US 3000
#endif

namespace telemetry {

enum EventType : uint8_t {
    EVENT_INPUT_CHANGE      = 0x01,
    EVENT_INTERVAL_ANOMALY  = 0x02,
    EVENT_CHATTERING        = 0x03,
    EVENT_USB_ERROR         = 0x04,
    EVENT_MARKER            = 0x05,
};

enum Flags : uint8_t {
    FLAG_DEBOUNCE_CONFIRMED = 1 << 0,
    FLAG_SHORT_PULSE        = 1 << 1,
    FLAG_BUFFER_NEAR_FULL   = 1 << 2,
    FLAG_PERIPHERAL_WARNING = 1 << 3,
    FLAG_SEVERE             = 1 << 4, // interval >= 3x nominal
};

struct __attribute__((packed)) Record {
    uint32_t dt_us;          // time since previous record (0xFFFFFFFF = saturated)
    uint32_t buttons_mask;   // buttons (low 24 bits) | dpad << 24
    uint16_t loop_interval_us;
    uint16_t poll_interval_us;
    uint8_t  event_type;
    uint8_t  flags;
    uint16_t aux_val;
};
static_assert(sizeof(Record) == 16, "G24L record must be 16 bytes");

struct __attribute__((packed)) Header {
    char     magic[4];       // "G24L"
    uint16_t version;        // 1
    uint16_t reserved;       // 0
    uint32_t boot_us;        // time_us_32() at session start
    uint32_t record_count;
};
static_assert(sizeof(Header) == 16, "G24L header must be 16 bytes");

// Reset state and emit a session marker record. boot_us = current time_us_32().
void init(uint32_t boot_us);

// Called once per main-loop iteration, after the input driver processed a
// report. report_sent mirrors the driver's "processed" return value.
void observe(uint32_t now_us, uint32_t buttons_mask, bool report_sent);

// Explicit marker (e.g. round boundary), aux = marker id.
void mark(uint32_t now_us, uint16_t marker_id);

uint32_t record_count();
bool buffer_near_full();

// Header for the current buffer content (for streaming writers).
Header make_header();

// Visit records oldest-first. Callback returns false to stop early.
bool for_each_record(bool (*cb)(const Record& rec, void* ctx), void* ctx);

// Random access, oldest-first (for streaming writers). index < record_count().
const Record& record_at(uint32_t index);

// Serialize header + buffered records (oldest first) into out[].
// Returns bytes written, or 0 if out is too small. Does not clear the buffer.
size_t dump(uint8_t* out, size_t out_size);

// Bytes dump() will produce for the current buffer content.
size_t dump_size();

} // namespace telemetry

#endif // TELEMETRY_H_

