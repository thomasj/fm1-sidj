/* SPDX-License-Identifier: GPL-3.0-only
 * After X0X's plat_fm1.c (charlesvestal/fm1-x0x, GPL-3.0-only), a Felucca fork. */
/* SiDJ platform on the FM-1: plat.h over Felucca's HAL, panel map, USB rings and storage.
 * Part of the unity build (sidj.c), after the HAL, usb.c, storage.c and panel.c. */

uint32_t plat_ms(void) { return fm1_ms; }

uint32_t plat_buttons(void)
{
    uint32_t raw = fm1_in.buttons, out = 0, i;
    for (i = 0; i < NB; i++)
        if (raw & (1u << panel.btn[i]))
            out |= 1u << i;
    return out;
}

uint32_t plat_keys(void) { return fm1_in.notes & ((1u << NKEYS) - 1u); }

int32_t plat_enc(int role)
{
    if (role < 0 || role >= NE)
        return 0;
    return fm1_enc_take(panel.enc[role]) * panel.dir[role];
}

static volatile uint32_t master_q12 = 2048;
static volatile uint32_t adc_min = 1023, adc_max, adc_jumps, adc_reads;   /* the MASTER pot's readings */
void plat_usb_audio_mode(int wide)          /* main loop: off the bus, the new descriptors, back on */
{
#if FELUCCA_UAC_STEMS
    usb.up = 0;                             /* (TIMER5 stops polling it) */
    fm1_usb_off();
    fm1_delay_ms(300);                      /* long enough for the computer to see it gone */
    usb_audio_mode(wide);
    usb_start();
#else
    (void)wide;
#endif
}

void plat_master_stats(uint32_t s[5])       /* lowest, highest reading since last time; jumps; reads; gain */
{
    s[0] = adc_min; s[1] = adc_max; s[2] = adc_jumps; s[3] = adc_reads; s[4] = master_q12;
    adc_min = 1023; adc_max = 0;
}
uint32_t plat_master(void) { return master_q12; }

/* LEDs: the picture is built off-line and copied one byte per column (clearing and relighting
 * would let the 10 kHz scan catch the dark gap and flicker) */
static uint8_t led_pos[FM1_NKEY];
static void led_pos_init(void)
{
    uint32_t id, p, r;
    for (id = 0; id < FM1_NKEY; id++) {
        led_pos[id] = 0xFF;
        for (p = 0; p < FM1_NCOL; p++)
            for (r = 1; r < 5u; r++)
                if (FM1_KEYMAP[r][p] == (int8_t)id)
                    led_pos[id] = (uint8_t)((p << 3) | r);
    }
}
static uint32_t led_dim_btn;                /* plat_leds_dim: the buttons that glow dimly where not lit */
void plat_leds_dim(uint32_t buttons) { led_dim_btn = buttons; }
void plat_leds(uint32_t buttons, uint32_t keys)
{
    uint8_t nl[FM1_NCOL] = {0};
    uint8_t dim[FM1_NCOL] = {0};
    uint32_t i, c;
    for (i = 0; i < NB + NKEYS; i++) {
        uint32_t id = i < NB ? panel.btn[i] : 14u + (i - NB);
        int on = i < NB ? (buttons >> i) & 1u : (keys >> (i - NB)) & 1u;
        uint8_t q = led_pos[id];
        if (q == 0xFF)
            continue;
        uint8_t bit = (uint8_t)(1u << (q & 7u));
        if (on)
            nl[q >> 3] |= bit;
        if (i < NB && (led_dim_btn >> i) & 1u)
            dim[q >> 3] |= bit;
    }
    for (c = 0; c < FM1_NCOL; c++) {
        fm1_led[c] = nl[c];
        fm1_led_dim[c] = dim[c];
    }
}

/* MIDI: Felucca's rings carry 4-byte USB-MIDI event packets, byte 0 = cable / CIN */
int plat_midi_in(uint32_t *pkt)
{
    if (mi_r == mi_w)
        return 0;
    *pkt = midi_in_q[mi_r % MQ];
    mi_r++;
    return 1;
}
int plat_clock_in(uint32_t *t, uint32_t *k)
{
    if (ci_r == ci_w)
        return 0;
    *t = ci_t[ci_r % CQ];
    *k = ci_k[ci_r % CQ];
    ci_r++;
    return 1;
}
uint32_t plat_ticks(void) { return fm1_ticks(); }
void plat_midi_out(uint32_t pkt)            /* the audio ISR: TIMER5 (the clock) must not preempt the write */
{
    uint32_t f = irq_save();
    midi_out_event(pkt);
    irq_restore(f);
}
void plat_keepalive(void) { fm1_wdt_feed(); }
void plat_midi_out_msg(const uint32_t *pkt, int n)  /* the clock's TIMER5 nests into the render: not between these */
{
    uint32_t f = irq_save();
    int i;
    for (i = 0; i < n; i++) midi_out_event(pkt[i]);
    irq_restore(f);
}
int plat_midi_out_free(void) { return usb.config ? (int)(MQ - (mo_w - mo_r)) : 0; }

int plat_store_load(uint32_t obj, void *dst, uint32_t max) { return flash_ok ? st_load(obj, dst, max) : -1; }
int plat_store_save(uint32_t obj, const void *src, uint32_t len) { return flash_ok ? st_save(obj, src, len) : -9; }

static volatile uint32_t audio_cpu_pct, audio_xruns;
static volatile uint32_t audio_sum_q8, audio_n, audio_peak_q8;   /* a window of half buffers (plat_cpu_stats) */
uint32_t plat_cpu_pct(void) { return audio_cpu_pct; }
uint32_t plat_xruns(void) { return audio_xruns; }
void plat_usb_audio(uint32_t s[6])
{
#if FELUCCA_UAC
    s[0] = uac.alt && uac.flowing; s[1] = uac.pkts; s[2] = uac.underruns; s[3] = uac.overruns;
    s[4] = uac.missed; s[5] = uac.stalls;
#else
    s[0] = s[1] = s[2] = s[3] = s[4] = s[5] = 0;
#endif
}
static uint8_t supply_vdc14, supply_sysvdd;   /* read back at boot (main_fm1.c), where P33 is ours */
static uint8_t supply_clock;                /* 1: V16's boot loader left 320 MHz, raised to 360 at boot */
void plat_stop_for_flash(void) { flash_quiet(0); }
static uint8_t supply_mode;                 /* 1 the stock start-up ran, 2 the 1.4 V rail on the DC-DC, its errors << 2 */
void plat_supplies(uint8_t s[4]) { s[0] = supply_vdc14; s[1] = supply_sysvdd; s[2] = supply_clock; s[3] = supply_mode; }

void plat_cpu_stats(uint32_t *mean_x10, uint32_t *peak_x10)
{
    uint32_t f = irq_save(), sum = audio_sum_q8, n = audio_n, peak = audio_peak_q8;
    audio_sum_q8 = audio_n = audio_peak_q8 = 0;
    irq_restore(f);
    /* the mean in 32 bits (no 64-bit divide here): sum x 1000 would overflow within minutes, so the
     * whole part and the remainder each (sum lasts days of half buffers, n x 1000 over 13 hours) */
    *mean_x10 = n ? ((sum / n) * 1000u + (sum % n) * 1000u / n) / 256u : 0;
    *peak_x10 = peak * 1000u / 256u;
}
