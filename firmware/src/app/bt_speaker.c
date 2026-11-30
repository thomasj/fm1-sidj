/* SPDX-License-Identifier: GPL-3.0-only */
/* SiDJ adapter for the fm1-base BR/EDR and A2DP source stack. */
#define FELUCCA_BT_AUDIO 1
#define FELUCCA_BT_AFH 1
#define FELUCCA_FLASH 1
#define FELUCCA_BLE 0
#define FELUCCA_BT_DIAG 0
#define BA_SBC_SAME 1          /* SiDJ's mix is mono: the stereo stream encoded from one channel (third_party/patches) */
#define FELUCCA_DUAL 0
#define BTI_RING 12u
#define BP_MQ 22u  /* packet queue sized for SiDJ's RAM budget */
#define IN_POOL __attribute__((section(".pool")))
#define SY_TPS_Q8 (24000000u * 256u / 44100u)

#include "ble_util.h"
#include "bt_audio.h"

static void con_puts(const char *s) { (void)s; }
static void con_putc(char c) { (void)c; }
static void con_hex(uint32_t v, uint32_t n) { (void)v; (void)n; }
static void con_dec(uint32_t v) { (void)v; }

struct ble_rf_trims;
static int sidj_bt_trims(struct ble_rf_trims *trims);
#define BTI_RADIO_TRIMS sidj_bt_trims
#pragma push_macro("FELUCCA_CDC")
#undef FELUCCA_CDC
#define FELUCCA_CDC 0
#include "bt_inq.c"
#pragma pop_macro("FELUCCA_CDC")

static int sidj_bt_trims(struct ble_rf_trims *trims)
{
    /* Same measured calibration path and board constants as fm1-base. */
    static const struct ble_rf_trims defaults = {{0x0B, 0x0B}, {1, 7, 4, 7, 11, 1, 7}, {0}, {0}};
    *trims = defaults;
    fm1_rf_cal_on = 1;
    return 1;
}

static void sidj_bt_start(void)
{
    static uint8_t attached;
    if (!attached) {
        uint32_t irq = irq_save();
        fm1_guard_unlock_top();
        bti_attach();
        fm1_guard_lock_top();
        irq_restore(irq);
        attached = 1;
    }
    if (bta.mode == BTA_OFF)
        bta_start(BTA_MAN);
}

static int settings_save(void);

#define SIDJ_BT_MAX_ATTEMPTS 5u
#define SIDJ_BT_RETRY_MS 4000u
static uint8_t sidj_bt_attempts;
static uint32_t sidj_bt_attempt_at;

static void sidj_bt_disconnect(void)
{
    sidj_bt_attempts = 0;
    ba.rejoin = 0;
    bta_hangup();
}

static void sidj_bt_scan(void)
{
    sidj_bt_start();
    sidj_bt_disconnect();
    bta_scan(1);
}

static void sidj_bt_connect(uint32_t row)
{
    if (bti_busy() || sidj_bt_attempts)
        return;
    sidj_bt_start();
    sidj_bt_attempts = 1;
    sidj_bt_attempt_at = fm1_ms;
    if (bta.nmem && row == 0)
        (void)bta_page(bta.mem[0].addr);
    else
        bta_pick_row(row);
}

static void sidj_bt_forget(uint32_t row)
{
    if (bti_busy() || sidj_bt_attempts)
        return;
    int saved = bta_row(row);
    if (saved >= 0) {
        bta_forget((uint32_t)saved);
        bta.tried = 0;
    }
}

static void sidj_bt_poll(void)
{
    static uint32_t save_at;
    if (bta.mode != BTA_OFF)
        bti_poll();
    if (bta.key_new && bta.own_set && !bti_busy() &&
        (int32_t)(fm1_ms - save_at) >= 0) {
        save_at = fm1_ms + 1000u;
        (void)settings_save();
    }
    if (bta.mode == BTA_OFF)
        return;
    if (bta_rejoin()) {
        sidj_bt_attempt_at = fm1_ms;
    } else if (bta_state() == BTA_S_STREAMING || !bta.tried) {
        sidj_bt_attempts = 0;
    } else if (sidj_bt_attempts && bta_state() == BTA_S_FAILED &&
               fm1_ms - sidj_bt_attempt_at >= SIDJ_BT_RETRY_MS) {
        if (sidj_bt_attempts < SIDJ_BT_MAX_ATTEMPTS && bta.nmem) {
            sidj_bt_attempts++;
            sidj_bt_attempt_at = fm1_ms;
            /* A clock estimate from inquiry may have aged or been wrong.
             * Without it, the page procedure searches both trains. */
            bti.nseen = 0;
            (void)bta_page(bta.mem[0].addr);
        } else {
            sidj_bt_attempts = 0;
        }
    }
}

static const char *sidj_bt_failure(void)
{
    if (sidj_bt_attempts)
        return "Retrying connection...";
    if (bp_ssp.st == BTP_FAILED)
        return "Pairing rejected";
    if (bta_seen == BTA_W_REFUSED)
        return "Audio setup failed";
    if (!bp.page_ids)
        return "Speaker did not answer";
    return "Bluetooth link lost";
}

static int sidj_bt_feed(const int32_t *pcm, uint32_t frames)
{
    int32_t q15[64];
    int streaming = 0;
    if (bta.mode == BTA_OFF)
        return 0;
    for (uint32_t offset = 0; offset < frames; offset += 32) {
        uint32_t count = frames - offset > 32 ? 32 : frames - offset;
        for (uint32_t i = 0; i < 2 * count; i++)
            q15[i] = (pcm[2 * offset + i] + 128) >> 8;
        streaming = bt_audio_feed(q15, count);
    }
    return streaming;
}
