/* SPDX-License-Identifier: GPL-3.0-only */
/* The Bluetooth stream from SiDJ's mono mix (third_party/patches/fm1-base-sbc-same.patch): bt_sbc_init_same, given
 * one channel, gives the frames bt_sbc_init's joint stereo gives for L = R, byte for byte. A test signal of tones,
 * noise, a quiet stretch (subbands at scale factor 0), full scale and silences of lengths around a frame's 128
 * samples (the silence shortcut moves the filter's state itself), at several bitpools. Built against the patched
 * copy of fm1-base in build/gen (./build.sh makes it) */
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "fm1-base/bt/br/bt_sbc.c"

#define RATE 44100u
#define SECONDS 8u
#define N (RATE * SECONDS)
#define FRAMES (N / BT_SBC_SAMPLES_PER_FRAME)

static int16_t sig[N];

static void make_signal(void)
{
    uint32_t i, lcg = 1u;
    for (i = 0; i < N; i++) {
        double t = (double)i / RATE, v;
        lcg = lcg * 1664525u + 1013904223u;
        v = 9000.0 * __builtin_sin(2 * 3.14159265358979 * 220.0 * t) +
            5000.0 * __builtin_sin(2 * 3.14159265358979 * (1000.0 + 3000.0 * t) * t);
        if ((i / 4410u) % 3u == 1u)
            v += (double)((int32_t)(lcg >> 16) - 32768) * 0.4;     /* noise bursts */
        if (i >= 3u * RATE && i < 4u * RATE)
            v /= 2048.0;                                           /* quiet: most subbands at scale factor 0 */
        if (i >= 5u * RATE && i < 6u * RATE)
            v = (lcg >> 31) ? 32767.0 : -32768.0;                  /* full scale */
        if (v > 32767.0) v = 32767.0;
        if (v < -32768.0) v = -32768.0;
        sig[i] = (int16_t)v;
    }
    {   /* silences of lengths around a frame, at changing phases */
        static const uint32_t len[] = {50, 127, 128, 129, 256, 300, 1000, 5000};
        uint32_t at = 2000, k = 0;
        while (at + 6000u < N) {
            memset(sig + at, 0, len[k % 8u] * sizeof sig[0]);
            at += len[k % 8u] + 700u + 911u * (k % 5u);
            k++;
        }
    }
}

static uint32_t encode(int same, uint8_t bitpool, uint8_t *out, uint32_t *lens)
{
    static struct bt_sbc_ctx c;
    static int16_t pcm[BT_SBC_SAMPLES_PER_FRAME * 2] __attribute__((aligned(4)));
    uint32_t f, i, total = 0;
    if (same)
        bt_sbc_init_same(&c, RATE, bitpool);
    else
        bt_sbc_init(&c, RATE, bitpool, 1);
    memset(pcm, 0, sizeof pcm);
    for (f = 0; f < FRAMES; f++) {
        const int16_t *s = sig + f * BT_SBC_SAMPLES_PER_FRAME;
        for (i = 0; i < BT_SBC_SAMPLES_PER_FRAME; i++) {
            if (same)
                pcm[i] = s[i];
            else
                pcm[2 * i] = pcm[2 * i + 1] = s[i];
        }
        lens[f] = bt_sbc_encode(&c, pcm, out + total);
        total += lens[f];
    }
    return total;
}

int main(void)
{
    static const uint8_t bitpools[] = {2, 20, 35, 46, 53};
    static uint8_t a[FRAMES * 128], b[FRAMES * 128];
    static uint32_t la[FRAMES], lb[FRAMES];
    uint32_t k, fails = 0;
    make_signal();
    for (k = 0; k < sizeof bitpools; k++) {
        uint32_t na = encode(0, bitpools[k], a, la), nb = encode(1, bitpools[k], b, lb), f, off = 0;
        if (na != nb || memcmp(a, b, na)) {
            for (f = 0; f < FRAMES && la[f] == lb[f] && !memcmp(a + off, b + off, la[f]); f++)
                off += la[f];
            printf("  FAIL bitpool %u: frame %u of %u differs\n", bitpools[k], f, FRAMES);
            fails++;
        } else {
            printf("  ok   bitpool %u: %u frames, %u B, the same\n", bitpools[k], FRAMES, na);
        }
    }
    if (fails) return 1;
    printf("bt_sbc_same test passed\n");
    return 0;
}
