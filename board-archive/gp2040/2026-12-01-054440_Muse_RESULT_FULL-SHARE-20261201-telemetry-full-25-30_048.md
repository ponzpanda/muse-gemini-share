---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:40.502698Z
board_id: 2026-12-01T05:44:40.502698Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (25/30) sd_spi.cpp


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/firmware/GP2040-CE/src/telemetry/sd_spi.cpp -----
// MicroSD SPI-mode raw block writer (see sd_spi.h). Pico SDK only.
// v2: chunked flush — at most TELEMETRY_SD_CHUNK_SECTORS sectors are written
// per telemetry_sd_task() call, a flush aborts cleanly if input resumes,
// and errors are counted instead of ever blocking the main loop forever.
#include "BoardConfig.h" // for TELEMETRY_SD_ENABLED / pin defines
#if defined(TELEMETRY_SD_ENABLED) && __has_include("hardware/spi.h")

#include "telemetry/sd_spi.h"
#include "telemetry/telemetry.h"

#include <cstring>
#include "hardware/gpio.h"
#include "hardware/spi.h"
#include "pico/time.h"

#ifndef TELEMETRY_SD_CHUNK_SECTORS
#define TELEMETRY_SD_CHUNK_SECTORS 8 // 8 * 512B = 4KB per task call
#endif
#ifndef TELEMETRY_SD_REARM_IDLE_MS
#define TELEMETRY_SD_REARM_IDLE_MS 30000 // re-try aborted/errored flush after 30s idle
#endif

namespace {

spi_inst_t* const SD_SPI = spi1;
bool sd_ready = false;
uint32_t error_count = 0;
uint32_t idle_since_us = 0;
uint32_t last_flushed_count = 0;

enum FlushState : uint8_t { FS_IDLE, FS_WRITING, FS_DONE, FS_ERROR };
FlushState state = FS_IDLE;
telemetry::Header stream_header;
uint32_t stream_total = 0;   // bytes to write (header + records)
uint32_t stream_pos = 0;     // bytes fed so far
uint32_t stream_snapshot = 0; // record_count at flush start

struct SectorWriter {
    uint8_t buf[512];
    size_t fill = 0;
    bool error = false;
    void reset() { fill = 0; error = false; }
} writer;

void cs(bool select) { gpio_put(TELEMETRY_SD_PIN_CS, select ? 0 : 1); }

uint8_t xfer(uint8_t b) {
    uint8_t out;
    spi_write_read_blocking(SD_SPI, &b, &out, 1);
    return out;
}

void send_bytes(const uint8_t* p, size_t n) { spi_write_blocking(SD_SPI, p, n); }

uint8_t send_cmd(uint8_t cmd, uint32_t arg, uint8_t crc) {
    uint8_t frame[6] = {
        static_cast<uint8_t>(0x40 | cmd),
        static_cast<uint8_t>(arg >> 24), static_cast<uint8_t>(arg >> 16),
        static_cast<uint8_t>(arg >> 8),  static_cast<uint8_t>(arg),
        crc,
    };
    send_bytes(frame, 6);
    for (int i = 0; i < 16; i++) {
        uint8_t r = xfer(0xFF);
        if (!(r & 0x80)) return r;
    }
    return 0xFF;
}

bool wait_ready(uint32_t timeout_ms) {
    uint32_t start = time_us_32();
    while ((time_us_32() - start) < timeout_ms * 1000u) {
        if (xfer(0xFF) == 0xFF) return true;
    }
    return false;
}

bool sd_init() {
    gpio_init(TELEMETRY_SD_PIN_CS);
    gpio_set_dir(TELEMETRY_SD_PIN_CS, GPIO_OUT);
    cs(false);
    spi_init(SD_SPI, 400 * 1000);
    gpio_set_function(TELEMETRY_SD_PIN_SCK, GPIO_FUNC_SPI);
    gpio_set_function(TELEMETRY_SD_PIN_MOSI, GPIO_FUNC_SPI);
    gpio_set_function(TELEMETRY_SD_PIN_MISO, GPIO_FUNC_SPI);

    uint8_t ff[10];
    std::memset(ff, 0xFF, sizeof(ff));
    send_bytes(ff, sizeof(ff)); // 80+ clocks, CS high

    cs(true);
    if (send_cmd(0, 0, 0x95) != 0x01) { cs(false); return false; } // CMD0
    if (send_cmd(8, 0x1AA, 0x87) == 0x01) {                        // CMD8
        for (int i = 0; i < 4; i++) (void)xfer(0xFF);              // drain R7
    }
    bool ok = false;
    for (int i = 0; i < 100 && !ok; i++) {                         // ACMD41
        send_cmd(55, 0, 0x65);
        ok = (send_cmd(41, 0x40000000, 0x77) == 0x00);
        if (!ok) sleep_ms(10);
    }
    cs(false);
    if (!ok) return false;
    spi_set_baudrate(SD_SPI, 10 * 1000 * 1000);
    return true;
}

bool write_sector(const uint8_t* data512) {
    xfer(0xFC); // data token for CMD25
    send_bytes(data512, 512);
    xfer(0xFF); xfer(0xFF); // dummy CRC
    uint8_t resp = xfer(0xFF);
    if ((resp & 0x1F) != 0x05) return false;
    return wait_ready(250);
}

// Feed up to max_bytes of the G24L stream into the sector writer.
void feed(uint32_t max_bytes) {
    while (max_bytes > 0 && stream_pos < stream_total && !writer.error) {
        const uint8_t* src;
        uint32_t avail;
        uint8_t rec_bytes[sizeof(telemetry::Record)];
        if (stream_pos < sizeof(stream_header)) {
            src = reinterpret_cast<const uint8_t*>(&stream_header) + stream_pos;
            avail = sizeof(stream_header) - stream_pos;
        } else {
            uint32_t rec_off = stream_pos - sizeof(stream_header);
            const telemetry::Record& r = telemetry::record_at(rec_off / sizeof(telemetry::Record));
            std::memcpy(rec_bytes, &r, sizeof(r));
            src = rec_bytes + (rec_off % sizeof(telemetry::Record));
            avail = sizeof(telemetry::Record) - (rec_off % sizeof(telemetry::Record));
        }
        uint32_t take = avail;
        if (take > max_bytes) take = max_bytes;
        // copy through the 512B sector buffer
        const uint8_t* p = src;
        uint32_t n = take;
        while (n > 0) {
            size_t room = 512 - writer.fill;
            size_t t = room < n ? room : n;
            std::memcpy(writer.buf + writer.fill, p, t);
            writer.fill += t;
            p += t;
            n -= static_cast<uint32_t>(t);
            if (writer.fill == 512) {
                if (!write_sector(writer.buf)) { writer.error = true; return; }
                writer.fill = 0;
            }
        }
        stream_pos += take;
        max_bytes -= take;
    }
}

bool finish_stream() {
    if (writer.fill > 0) {
        std::memset(writer.buf + writer.fill, 0, 512 - writer.fill);
        if (!write_sector(writer.buf)) return false;
        writer.fill = 0;
    }
    xfer(0xFD); // stop transmission token
    xfer(0xFF);
    return wait_ready(250);
}

void abort_stream() {
    // Close CMD25 politely; the partial image stays decodable because the
    // Python decoder stops at the end of available records.
    xfer(0xFD);
    xfer(0xFF);
    (void)wait_ready(100);
    cs(false);
}

bool start_flush() {
    if (!sd_ready) {
        sd_ready = sd_init();
        if (!sd_ready) return false;
    }
    stream_header = telemetry::make_header();
    stream_snapshot = telemetry::record_count();
    stream_total = static_cast<uint32_t>(telemetry::dump_size());
    stream_pos = 0;
    writer.reset();
    cs(true);
    if (send_cmd(25, 0, 0xFF) != 0x00) { cs(false); return false; } // CMD25 block 0
    return true;
}

void fail_flush() {
    error_count++;
    cs(false);
    state = FS_ERROR;
}

} // namespace

uint32_t telemetry_sd_error_count() { return error_count; }

bool telemetry_sd_flush_now() {
    if (state != FS_WRITING) {
        if (telemetry::record_count() == last_flushed_count) return true;
        if (!start_flush()) { fail_flush(); return false; }
        state = FS_WRITING;
    }
    while (state == FS_WRITING) {
        feed(TELEMETRY_SD_CHUNK_SECTORS * 512u);
        if (writer.error) { fail_flush(); return false; }
        if (stream_pos >= stream_total) {
            bool ok = finish_stream();
            cs(false);
            if (!ok) { fail_flush(); return false; }
            last_flushed_count = stream_snapshot;
            state = FS_DONE;
        }
    }
    return true;
}

void telemetry_sd_task(uint32_t now_us, uint32_t buttons_mask) {
    if (buttons_mask != 0) {
        idle_since_us = now_us;
        if (state == FS_WRITING) { // input resumed: abort, never block play
            abort_stream();
            state = FS_ERROR; // re-arms after TELEMETRY_SD_REARM_IDLE_MS of idle
        }
        return;
    }
    const uint32_t idle_ms = (now_us - idle_since_us) / 1000u;
    switch (state) {
        case FS_IDLE:
            if (telemetry::record_count() != last_flushed_count &&
                idle_ms >= TELEMETRY_SD_FLUSH_IDLE_MS) {
                if (start_flush()) state = FS_WRITING;
                else fail_flush();
            }
            break;
        case FS_WRITING: {
            feed(TELEMETRY_SD_CHUNK_SECTORS * 512u);
            if (writer.error) { fail_flush(); break; }
            if (stream_pos >= stream_total) {
                bool ok = finish_stream();
                cs(false);
                if (ok) {
                    last_flushed_count = stream_snapshot;
                    state = FS_DONE;
                } else {
                    fail_flush();
                }
            }
            break;
        }
        case FS_DONE:
            if (telemetry::record_count() != last_flushed_count) state = FS_IDLE;
            break;
        case FS_ERROR:
            if (idle_ms >= TELEMETRY_SD_REARM_IDLE_MS) state = FS_IDLE;
            break;
    }
}

#endif // TELEMETRY_SD_ENABLED && hardware/spi.h available

