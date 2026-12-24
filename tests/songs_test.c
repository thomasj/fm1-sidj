/* SPDX-License-Identifier: GPL-3.0-only */
/* Host test of the song store (firmware/src/app/songs.c, without its SysEx transfer) against a
 * simulated NOR flash: erase -> 0xFF, program can only clear bits. A new song always lands where
 * the walk at boot finds it: after an entry cut off before its header (a power cut), after stale
 * bytes in the last entry's sector, and over another firmware's data; the songs before it stay. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define SIDJ_POOL
#define SIDJ_SPARE
#define ENG_FILE_MAX 61440u
#define PSID_HDR_V1_SIZE 0x76
#define PSID_HDR_NAME 0x16
#define PSID_HDR_VERSION 0x04
#define PSID_HDR_SID2 0x7a
#define SONGS_STORE_ONLY

static uint8_t nor[0x100000];
static int fail_after = -1;                 /* programs that still work, then a power cut (-1: all) */
static const uint8_t *song_ptr(uint32_t off) { return nor + off; }
static int song_blank(uint32_t off, uint32_t n)
{
    uint32_t i;
    for (i = 0; i < n; i++)
        if (nor[off + i] != 0xFF) return 0;
    return 1;
}
static int song_erase_sector(uint32_t off) { memset(nor + off, 0xFF, 4096); return 0; }
static int song_prog(uint32_t off, const uint8_t *src, uint32_t n)
{
    uint32_t i;
    if (fail_after == 0) return -1;
    if (fail_after > 0) fail_after--;
    for (i = 0; i < n; i++) nor[off + i] &= src[i];
    return memcmp(nor + off, src, n) ? -2 : 0;
}
#include "../firmware/src/app/songs.c"

static int fails;
static void check(const char *what, int ok)
{
    printf("  %-4s %s\n", ok ? "ok" : "FAIL", what);
    if (!ok) fails++;
}

static uint8_t file[3][6000];
static int stored(int k, int which, uint32_t size)  /* entry k holds file `which`, size bytes, as written */
{
    uint32_t n;
    const uint8_t *f = song_file(k, &n, 0, 0);
    return f && n == size && !memcmp(f, file[which], size) && song_file_ok(k);
}

int main(void)
{
    int i, j, rc;
    printf("== songs_test (the song store: entries found again after a power cut, stale bytes, other data)\n");
    for (j = 0; j < 3; j++)
        for (i = 0; i < 6000; i++) file[j][i] = (uint8_t)(i * (7 + 2 * j) + j + 1);

    memset(nor, 0xFF, sizeof nor);
    songs_scan();
    rc = song_put(file[0], 5000, 0, 0, 0);
    check("a song into the empty store", rc == 0 && song_count == 1 && stored(0, 0, 5000));

    fail_after = 1;                         /* its file written, its header not: the power went */
    rc = song_put(file[1], 3000, 0, 0, 0);
    fail_after = -1;
    songs_scan();                           /* the next start */
    check("a song cut off before its header: not there, the first one is", rc == -3 && song_count == 1 && stored(0, 0, 5000));
    rc = song_put(file[1], 3000, 0, 0, 0);
    check("the next song after it: there", rc == 0 && song_count == 2 && stored(1, 1, 3000));
    rc = song_put(file[2], 2000, 0, 0, 0);
    songs_scan();
    check("and the one after, after a restart: all three", rc == 0 && song_count == 3 && stored(0, 0, 5000) &&
          stored(1, 1, 3000) && stored(2, 2, 2000));

    memset(nor, 0xFF, sizeof nor);          /* stale bytes in the last song's sector, past the next header's place */
    songs_scan();
    song_put(file[0], 1000, 0, 0, 0);
    memset(nor + song_end + 1500, 0x5A, 200);
    rc = song_put(file[1], 3000, 0, 0, 0);
    songs_scan();
    check("stale bytes after the last song in its sector: the new song found", rc == 0 && song_count == 2 &&
          stored(0, 0, 1000) && stored(1, 1, 3000));

    for (i = 0; i < 0x16000; i++) nor[SONG_POOL_BASE + i] = (uint8_t)(i * 13 + 5);   /* another firmware over the pool's start */
    songs_scan();
    rc = song_put(file[2], 4000, 0, 0, 0);
    songs_scan();
    check("another firmware's data at the pool's start: the song found", rc == 0 && song_count == 1 && stored(0, 2, 4000));

    memset(nor, 0xFF, sizeof nor);
    songs_scan();
    for (i = 0; i < 200 && song_put(file[i % 3], 5900, 0, 0, 0) == 0; i++) {}
    j = song_count;
    songs_scan();
    check("the store filled: all found again, then full", j == i && song_count == j && song_put(file[0], 5900, 0, 0, 0) == -2);

    printf(fails ? "SONGS TEST FAILED\n" : "songs tests passed\n");
    return fails != 0;
}
