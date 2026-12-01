---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:39.440636Z
board_id: 2026-12-01T05:44:39.440636Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (24/30) sd_spi.h


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/firmware/GP2040-CE/headers/telemetry/sd_spi.h -----
/*
 * SF6 Telemetry — MicroSD raw writer over SPI1 (docs/PINMAP_ANALYSIS.md).
 * Pins (SF6Telemetry board): SCK=GP26, MOSI=GP27, MISO=GP28, CS=GP29.
 * Writes the G24L stream as raw sectors from block 0 (no filesystem);
 * read the card image with tools/log-analyzer (dd the first N KB).
 *
 * STATUS: compile-verified only, NOT yet hardware-tested.
 * Flush policy: telemetry_sd_task() writes only after the pad has been
 * fully idle (no buttons/dpad) for TELEMETRY_SD_FLUSH_IDLE_MS, so a flush
 * never lands mid-match. A 64KB flush at 10MHz SPI takes roughly 60-100ms.
 */
#ifndef TELEMETRY_SD_SPI_H_
#define TELEMETRY_SD_SPI_H_

#include <cstdint>

#ifndef TELEMETRY_SD_PIN_SCK
#define TELEMETRY_SD_PIN_SCK 26
#endif
#ifndef TELEMETRY_SD_PIN_MOSI
#define TELEMETRY_SD_PIN_MOSI 27
#endif
#ifndef TELEMETRY_SD_PIN_MISO
#define TELEMETRY_SD_PIN_MISO 28
#endif
#ifndef TELEMETRY_SD_PIN_CS
#define TELEMETRY_SD_PIN_CS 29
#endif
#ifndef TELEMETRY_SD_FLUSH_IDLE_MS
#define TELEMETRY_SD_FLUSH_IDLE_MS 5000
#endif

// Call once per main-loop iteration (cheap when idle timing not met).
void telemetry_sd_task(uint32_t now_us, uint32_t buttons_mask);

// Force a flush attempt now (blocks while writing). Returns success.
bool telemetry_sd_flush_now();

// Number of failed/aborted flush attempts since boot (never blocks play).
uint32_t telemetry_sd_error_count();

#endif // TELEMETRY_SD_SPI_H_

