/* SPDX-License-Identifier: GPL-3.0-only */
/* SiDJ settings: what SAVE keeps in OBJ_SET. Included by the unity build (and the host)
 * after plat.h. */
#define SET_MAGIC 0x59415031u               /* "1PAY" */
#define SET_FORMAT 1u

typedef struct {
    uint32_t magic, format;
    uint8_t unused0;                        /* (kept: the saved layout stays the same) */
    uint8_t model;                          /* chip override: 0 the file's, 1 6581, 2 8580 */
    uint8_t clock_unused;                   /* was the clock override (now always the file's) */
    uint8_t output;                         /* 0 emulated, 1 ASID over USB-MIDI, 2 both, 3 emulated and a MIDI clock */
    uint16_t song;                          /* the entry to select at boot */
    uint8_t usb4;                           /* USB audio: 0 the mix (L R), 1 the mix and the three voices
                                             * (five channels; the tempo then caps at 100 %) */
    uint8_t clk_click;                      /* the clock's click (GLO + PLAY); saved, but off at every start */
    uint8_t rsv[4];
} settings_t;

static settings_t set;

static void settings_defaults(void)
{
    uint32_t i;
    for (i = 0; i < sizeof set; i++) ((uint8_t *)&set)[i] = 0;
    set.magic = SET_MAGIC;
    set.format = SET_FORMAT;
}

#ifndef SIDJ_HOST
#define BT_SETTINGS_MAGIC 0x31544142u   /* BAT1 */
typedef struct {
    settings_t sidj;                    /* original prefix, readable by stock SiDJ */
    uint32_t bt_magic;
    uint8_t address[6], address_set, count;
    struct bta_mem devices[BTA_MEMS];
} settings_with_bt_t;
#endif

static int settings_load(void)             /* 0 = loaded; else the defaults are in place */
{
    settings_defaults();
#ifdef SIDJ_HOST
    settings_t s;
    int size = plat_store_load(OBJ_SET, &s, sizeof s);
#else
    settings_with_bt_t record;
    int size = plat_store_load(OBJ_SET, &record, sizeof record);
#endif
    if (size < (int)sizeof(settings_t))
        return -1;
#ifndef SIDJ_HOST
    settings_t s = record.sidj;
#endif
    if (s.magic != SET_MAGIC || s.format != SET_FORMAT)
        return -1;
    set = s;
#ifndef SIDJ_HOST
    if (size == (int)sizeof record && record.bt_magic == BT_SETTINGS_MAGIC &&
        record.address_set == 1 && record.count <= BTA_MEMS) {
        memcpy(bta.own, record.address, sizeof bta.own);
        bta.own_set = 1;
        bta.nmem = record.count;
        memcpy(bta.mem, record.devices, sizeof bta.mem);
        for (uint32_t i = 0; i < bta.nmem; i++)
            bta.mem[i].name[sizeof bta.mem[i].name - 1] = 0;
    }
#endif
    if (set.model > 2) set.model = 0;
    if (set.output > 3) set.output = 0;
    if (set.usb4 > 1) set.usb4 = 0;
    set.clk_click = 0;                      /* SID+CLK always starts without the click: GLO + PLAY */
    return 0;
}

static int settings_save(void)
{
#ifdef SIDJ_HOST
    return plat_store_save(OBJ_SET, &set, sizeof set);
#else
    settings_with_bt_t record;
    memset(&record, 0, sizeof record);
    record.sidj = set;
    record.bt_magic = BT_SETTINGS_MAGIC;
    record.address_set = bta.own_set;
    record.count = bta.nmem;
    memcpy(record.address, bta.own, sizeof record.address);
    memcpy(record.devices, bta.mem, sizeof record.devices);
    int status = plat_store_save(OBJ_SET, &record, sizeof record);
    if (!status)
        bta.key_new = 0;
    return status;
#endif
}
