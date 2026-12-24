/* SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Chaosz (chaosz5050) */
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
#if FM1_CPU1
#define BA_KEEP 4u             /* a half's SBC frames (512 frames: four of 128) kept, encoded on the second core during the
                                * next render (fm1-base bt_keep.c; main_fm1.c render_block); 2,560 B of the pool */
#define BA_CORE() fm1_cnum()   /* (the claim's lock: which core calls) */
#define BA_SYNC() fm1_cpu1_sync()
#endif
#define SY_TPS_Q8 (24000000u * 256u / 44100u)
#define BA_IN(x) (((x) + 128) >> 8)     /* SiDJ's mix (Q23) to Q15, in the feed's own pass (sidj_bt_feed) */
#define BA_QAVG_SHIFT 5                 /* (the feed's buffer-depth mean: one call a half, not 16, the same time constant) */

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

#if BA_KEEP
/* the job's frames: the last half's kept frames encoded, all of them (the render waits for the job before the feed
 * sends them). The second core runs it in its job and the first core meanwhile (main_fm1.c plat_job), so the two
 * contend for bt_keep.c's lock: the first core waits for it a short while at most (BA_LOCK_SPINS, the patch) and then
 * leaves the frames to the second core or the feed's flush, which comes after the wait for the job */
static void sidj_bt_job(uint32_t arg)
{
    (void)arg;
    while (ba_keep_one())
        ;
}
static int sidj_bt_jobs(void) { return ba_keep_on && ba_keep_pending() != 0; }
static void sidj_c1_test(uint32_t arg) { (void)arg; }   /* (songs.c's stats: an empty job, a test) */
static void sidj_bt_jobs_on(int on) { ba_keep_on = (uint8_t)(on != 0); }
/* the second core given up (fm1_cpu1.h, held now): the claim it may have held let go, the feed encodes from here on
 * (a frame it was encoding is encoded again: the stream's encoder state, one frame off, once) */
static void sidj_bt_jobs_lost(void)
{
    ba_keep_busy.v = 0u;
    ba_keep_flag[1].v = 0u;
    ba_keep_turn.v = 0u;
    ba_keep_on = 0;
}
static uint32_t sidj_bt_jobs_inline(void) { return ba_feed_enc; }   /* frames the feed encoded instead, since boot */
#endif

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
#define SIDJ_BT_REPAGE_MS 1000u             /* a link let go to the page after it: the detach (bt_page.c, 300 ms) and
                                             * the speaker's own letting go */
static uint8_t sidj_bt_attempts, sidj_bt_pend;
static uint32_t sidj_bt_attempt_at, sidj_bt_pend_at;

/* mem[0] paged: at once, or with a link up once it is let go. A page that stops the link (bta_page) leaves the
 * speaker waiting on it, the new page unanswered until it times out: LINK LOST (the user 2026-11-29) */
static void sidj_bt_take(void)
{
    ba.rejoin = 0;                          /* (not back to the one before) */
    if (bti_busy() && bti.mode == BTI_M_CONN) {
        bta_hangup();                       /* (the detach sent; sidj_bt_poll pages when the run is over) */
        sidj_bt_attempts = 0;
        sidj_bt_pend = 1;
        sidj_bt_pend_at = fm1_ms;
        return;
    }
    sidj_bt_pend = 0;
    sidj_bt_attempts = 1;
    sidj_bt_attempt_at = fm1_ms;
    (void)bta_page(bta.mem[0].addr);
}

static void sidj_bt_disconnect(void)
{
    sidj_bt_attempts = 0;
    sidj_bt_pend = 0;
    ba.rejoin = 0;
    bta_hangup();
}

static void sidj_bt_scan(void)
{
    sidj_bt_start();
    sidj_bt_disconnect();
    bta_scan(1);
}

static int sidj_bt_active(uint32_t row);

static void sidj_bt_connect(uint32_t row)
{
    if (row >= bta_rows() || sidj_bt_active(row))
        return;                             /* (the one connected already: nothing to do) */
    if (bti_busy()) {                       /* a link up: another speaker taken straight over, as fm1-base's own
                                             * screen does (bta_page stops the run it finds) */
        uint32_t st = bta_state();
        if (st < BTA_S_PAGING || st > BTA_S_STREAMING)
            return;                         /* (a scan running: nothing) */
    } else if (sidj_bt_attempts)
        return;
    sidj_bt_start();
    if (!(bta.nmem && row == 0)) {          /* (the row's speaker made mem[0], as bta_pick_row does) */
        int r = bta_row(row);
        if (r >= 0)
            bta_front((uint32_t)r);
        else if (r > -1 - (int)BTA_DEVS && (uint32_t)(-1 - r) < bta.n)
            bta_remember(bta.d[-1 - r].addr, bta.d[-1 - r].name);
        else
            return;
    }
    sidj_bt_take();
}

static void sidj_bt_forget(uint32_t row)     /* a remembered speaker forgotten, its pairing with it; the one connected
                                             * let go first (the list only: safe with a link up) */
{
    int saved = row < bta_rows() ? bta_row(row) : -1;
    if (saved < 0)
        return;
    if (sidj_bt_active(row) || sidj_bt_attempts || sidj_bt_pend)
        sidj_bt_disconnect();
    bta_forget((uint32_t)saved);
    bta.tried = 0;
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
    if (sidj_bt_pend) {                     /* (a link being let go: then mem[0] paged) */
        if (!bti_busy() && fm1_ms - sidj_bt_pend_at >= SIDJ_BT_REPAGE_MS)
            sidj_bt_take();
        return;
    }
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
        return "RETRYING...";
    if (bp_ssp.st == BTP_FAILED)
        return "PAIRING REFUSED";
    if (bta_seen == BTA_W_REFUSED)
        return "AUDIO FAILED";
    if (!bp.page_ids)
        return "NO ANSWER";
    return "LINK LOST";
}

static int sidj_bt_feed(const int32_t *pcm, uint32_t frames)   /* the half at once: fm1-base reads the Q23 mix itself
                                             * (BA_IN), in the one pass that limits it (2026-12-20: a copy to Q15 in 32-frame
                                             * pieces, a call each, cost about a point of the budget) */
{
    if (bta.mode == BTA_OFF)
        return 0;
    return bt_audio_feed(pcm, frames);
}

/* the UI's view (plat.h SIDJ_BT_*): the same states as fm1-base's BTA_S_*, the rows as bta_rows / bta_row give them */
_Static_assert(BTA_S_OFF == SIDJ_BT_OFF && BTA_S_SCANNING == SIDJ_BT_SCANNING && BTA_S_FOUND == SIDJ_BT_FOUND &&
               BTA_S_NONE == SIDJ_BT_NONE && BTA_S_PAGING == SIDJ_BT_CONNECTING && BTA_S_LINKED == SIDJ_BT_CONNECTED &&
               BTA_S_SETUP == SIDJ_BT_SETUP && BTA_S_STREAMING == SIDJ_BT_STREAMING && BTA_S_REFUSED == SIDJ_BT_REFUSED &&
               BTA_S_NO_LAST == SIDJ_BT_NO_LAST && BTA_S_FAILED == SIDJ_BT_FAILED && BTA_S_READY == SIDJ_BT_READY,
               "bt_speaker.c: fm1-base's states as plat.h's");
static uint32_t sidj_bt_state(void) { return sidj_bt_pend ? BTA_S_PAGING : bta_state(); }   /* (let go to connect: connecting) */
static uint32_t sidj_bt_rows(void) { return bta_rows(); }
static int sidj_bt_remembered(uint32_t row) { return row < bta_rows() && bta_row(row) >= 0; }
static const char *sidj_bt_name(uint32_t row)
{
    int r;
    if (row >= bta_rows()) return "";
    r = bta_row(row);
    return r >= 0 ? bta.mem[r].name : bta_dev_name((uint32_t)(-1 - r));
}
static int sidj_bt_active(uint32_t row)     /* the speaker a connection is with (the last remembered one, row 0) */
{
    uint32_t st = bta_state();
    return row == 0 && bta.nmem && (sidj_bt_pend || (st >= BTA_S_PAGING && st <= BTA_S_STREAMING));
}
