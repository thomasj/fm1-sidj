/* SPDX-License-Identifier: GPL-3.0-only */
/* bt_keep.c's lock as SiDJ builds it (fm1-base with third_party/patches/fm1-base-*.patch, in build/gen): the first
 * core (the render's interrupt) gives up waiting on a second core that stopped holding the lock, encodes nothing,
 * lets its own flag go, and takes the frame once the lock is free; the second core waits as before */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define BT_SBC_SAMPLES_PER_FRAME 128u
#define BA_KEEP 2u
#define BA_SBC_SAME 1
#define IN_POOL
static uint32_t core, encodes;
static void ba_sbc_out(const uint8_t *frame, uint32_t slen) { (void)frame; (void)slen; }
static uint32_t test_encode(const int16_t *pcm, uint8_t *out) { (void)pcm; out[0] = 0x9c; encodes++; return 1; }
#define BA_CORE() core
#define BA_ENCODE(pcm, out) test_encode((pcm), (out))
#include "../build/gen/fm1-base/bt/br/bt_keep.c"

static int fails;
static void check(const char *what, int ok) { printf("  %s %s\n", ok ? "ok  " : "FAIL", what); fails += !ok; }

int main(void)
{
    static int16_t pcm[2 * BT_SBC_SAMPLES_PER_FRAME];
    ba_keep_on = 1;
    check("a frame kept", ba_keep_add(pcm) == 1 && ba_keep_pending() == 1);
    ba_keep_flag[1].v = 1u;                 /* the second core holds the lock (asked, its turn) and stops there */
    ba_keep_turn.v = 0u;
    core = 0;
    check("the first core gives up: nothing encoded, its flag let go, no claim",
          ba_keep_one() == 0 && encodes == 0 && ba_keep_flag[0].v == 0 && ba_keep_busy.v == 0 && ba_keep_pending() == 1);
    ba_keep_flag[1].v = 0u;                 /* (let go: the app gave the core up, sidj_bt_jobs_lost) */
    check("the lock free: the first core takes the frame", ba_keep_one() == 1 && encodes == 1 && ba_keep_flag[0].v == 0);
    core = 1;
    check("the second core: takes and lets go of the lock as before", ba_keep_lock(1) == 1 && ba_keep_flag[1].v == 1);
    ba_keep_unlock(1);
    check("  let go", ba_keep_flag[1].v == 0);
    printf(fails ? "BT KEEP LOCK TEST FAILED\n" : "bt keep lock test passed\n");
    return fails != 0;
}
