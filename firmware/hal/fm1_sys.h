/* SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Leo Kuroshita (@kurogedelic), Hügelton Instruments */
/* FM-1 system HAL: P33 access, watchdog, reset reason, reboot / UBOOT entry.
 * Call with interrupts off so nothing else touches P33.
 *
 *   fm1_reset_reason()   snapshot P3_RST_SRC / RST_SRC (call first thing)
 *   fm1_wdt_arm(t)       reset-mode watchdog, t = 0xA 1 s .. 0xF 32 s
 *   fm1_wdt_feed()       in the main loop
 *   fm1_reboot()         chip reset through P33 (P3_PR_PWR bit 4)
 *   fm1_enter_uboot()    "usb_update_mode" at 0x01C7FD80 + chip reset
 *   fm1_enter_update(p)  112-byte UPDATA_PARM record at 0x01C7FD88 + core reset
 *                        (the SPL then runs the staged update loader)
 *   fm1_core_reset()     PWR_CON core reset
 *   fm1_updata_parm_clear()  zero the record (CRC 0: ignored on a warm reset)
 *   fm1_mailbox_clear()  zero 0x01C7FD80..0x01C7FDFF (boot info, mailbox) at cold start
 *   fm1_mem_readable(a, n) / fm1_peek8(a)   debug reads of RAM / XIP only
 *   fm1_vdc14_raise(l)   VDC14 up to level l, a step at a time; fm1_vdc14() reads it (X0X)
 *   fm1_sysvdd_raise(l)  SYSVDD (the core and SRAM rail) the same; fm1_sysvdd() reads it (X0X)
 */
#pragma once
#include <stdint.h>
#include "fm1_cc.h"
#include "fm1_time.h"
#include "fm1_cpu1_stop.h"

#define FM1_P33_CON (*(volatile uint32_t *)0x13E08u)
#define FM1_P33_DAT (*(volatile uint32_t *)0x13E0Cu)
#define FM1_RST_SRC (*(volatile uint32_t *)0x100C0u)
#define FM1_BOOT_STATE ((volatile uint8_t *)0x01C7FD80u)
#define FM1_PWR_CON (*(volatile uint32_t *)0x10000u)
#define FM1_UPDATA_PARM ((volatile uint8_t *)0x01C7FD88u)
#define FM1_UPDATA_PARM_LEN 112u

static uint32_t fm1_p33_timeouts;

static uint8_t fm1__p33_xfer(uint8_t b)
{
    uint32_t n = 100000u;
    FM1_P33_DAT = b;
    FM1_P33_CON |= 1u << 4;
    (void)FM1_P33_CON;                           /* stands in for csync */
    while (FM1_P33_CON & (1u << 1))
        if (--n == 0) {
            fm1_p33_timeouts++;
            break;
        }
    return (uint8_t)FM1_P33_DAT;
}

static void fm1__p33_cs(uint32_t a)
{
    if (a & 0x8000u) {
        FM1_P33_CON |= (1u << 0) | (1u << 8);    /* R3 (RTC) domain */
    } else {
        FM1_P33_CON &= ~(1u << 8);
        FM1_P33_CON |= 1u << 0;
    }
}

static void fm1__p33_op(uint32_t op, uint32_t a, uint8_t d)   /* 0 wr, 1 or, 2 and, 3 xor */
{
    fm1__p33_cs(a);
    fm1__p33_xfer((uint8_t)((op << 5) | ((a >> 8) & 3u)));
    fm1__p33_xfer((uint8_t)a);
    fm1__p33_xfer(d);
    FM1_P33_CON &= ~((1u << 0) | (1u << 8));
}

static uint8_t fm1_p33_read(uint32_t a)
{
    uint8_t v;
    fm1__p33_cs(a);
    fm1__p33_xfer((uint8_t)(0x80u | ((a >> 8) & 3u)));
    fm1__p33_xfer((uint8_t)a);
    v = fm1__p33_xfer(0x5E);
    FM1_P33_CON &= ~((1u << 0) | (1u << 8));
    return v;
}
static void fm1_p33_write(uint32_t a, uint8_t d) { fm1__p33_op(0, a, d); }
static void fm1_p33_or(uint32_t a, uint8_t d) { fm1__p33_op(1, a, d); }
static void fm1_p33_and(uint32_t a, uint8_t d) { fm1__p33_op(2, a, d); }

/* ------------------------------------------------------- VDC14, SYSVDD --- */
/* From X0X (fm1-x0x#21). VDC14 (P3_ANA_CON6 [2:0]): 1.25 V + 50 mV a level; SYSVDD (P3_ANA_CON9 [3:0],
 * the core and SRAM): 0.93 V + 30 mV a level. The boot loader leaves 3 (1.40 V) and 11 (1.26 V); M-VAVE's
 * own firmware (V15) raises them to 7 (1.60 V) and 15 (1.38 V) as it starts, at the same 360 MHz. At the
 * boot loader's, under load, some units read flash and SRAM wrong. Up only, a level per 100 us, VDC14
 * first: SYSVDD is regulated from it. */
#define FM1_P3_ANA_CON6 0x06u
#define FM1_P3_ANA_CON9 0x09u
static uint32_t fm1_vdc14(void) { return fm1_p33_read(FM1_P3_ANA_CON6) & 7u; }
static void fm1_vdc14_raise(uint32_t level)
{
    uint32_t v = fm1_vdc14();
    while (v < level && v < 7u) {
        v++;
        fm1_p33_write(FM1_P3_ANA_CON6, (uint8_t)((fm1_p33_read(FM1_P3_ANA_CON6) & ~7u) | v));
        fm1_delay_us(100);
    }
}
static uint32_t fm1_sysvdd(void) { return fm1_p33_read(FM1_P3_ANA_CON9) & 15u; }
static void fm1_sysvdd_raise(uint32_t level)
{
    uint32_t v = fm1_sysvdd();
    while (v < level && v < 15u) {
        v++;
        fm1_p33_write(FM1_P3_ANA_CON9, (uint8_t)((fm1_p33_read(FM1_P3_ANA_CON9) & ~15u) | v));
        fm1_delay_us(100);
    }
}

/* The stock M-VAVE application's supply start-up (FM-1_015 app_core 0x02004F90..0x0200509A), as Melodee's
 * hal/fm1_power.h ports it (keremimo/melodee, GPL-3.0-only) and optimist's hal/fm1_supply.h fm1_supply_stock
 * (w0ts/optimist, GPL-3.0-only) has it, with the SDK's p33.h names: the 1.4 V rail handed from the LDO to the DC-DC
 * (P3_ANA_CON0: LDO13 on, DCDC13 on, LDO13 off), CON1 = 0x20 (MAIN_VDD_LOAD_EN), CON5 = 0x74 (VDDIO_HD_SEL 1,
 * VDDIOW and VDDIOM 3.2 V), CON6 VD14_HD_SEL 1, CON7 = 0xA5 / CON8 = 0x96 (the Bluetooth DC-DC's bias and duty),
 * CON9 SYSVDD_VOL_HD_SEL 1, VDC14 to 7 (1.60 V), CON0 RC_250k_EN, P3_ANA_KEEP [5:0] cleared, CON2 VDDOK_DIS,
 * P3_VLD_KEEP bit 5 cleared, SYSVDD to 15 (1.38 V) last; levels a step at a time, never lowered. optimist: on the
 * boot loader's LDO "CPU1 merely spinning crashed CPU0"; SiDJ saw the first core misread its RAM with the second
 * started and the radio connecting a speaker (2026-12-20). Not the stock low-voltage detector. IRQs off, the second
 * core not started. -> 0 when it reads back (DC-DC on, LDO off, VDC14 7, SYSVDD 15, VDDIOM 4); else bits:
 * 1 a P33 timeout (stopped there), 2 the regulator bits, 4 a level */
static uint32_t fm1_supply_stock(void)
{
    static const struct { uint8_t reg, clr, set, wait; } STEP[] = {
        {0x00u, 0x00u, 0x04u, 1u}, {0x00u, 0x00u, 0x08u, 1u}, {0x00u, 0x04u, 0x00u, 1u},   /* LDO13 on, DCDC13 on, LDO13 off */
        {0x01u, 0xFFu, 0x20u, 0u}, {0x05u, 0xFFu, 0x74u, 0u}, {0x06u, 0x18u, 0x08u, 0u},
        {0x07u, 0xFFu, 0xA5u, 0u}, {0x08u, 0xFFu, 0x96u, 0u}, {0x09u, 0x00u, 0x10u, 0u},
    };
    static const struct { uint8_t reg, clr, set; } LATE[] = {
        {0x00u, 0x00u, 0x80u}, {0x16u, 0x3Fu, 0x00u}, {0x02u, 0x00u, 0x40u}, {0x17u, 0x20u, 0x00u},
    };
    uint32_t i, err = 0, t0 = fm1_p33_timeouts;
    for (i = 0; i < sizeof STEP / sizeof STEP[0]; i++) {
        fm1_p33_write(STEP[i].reg, (uint8_t)((fm1_p33_read(STEP[i].reg) & ~STEP[i].clr) | STEP[i].set));
        if (STEP[i].wait)
            fm1_delay_us(100);
        if (fm1_p33_timeouts != t0)
            return 1u;                          /* (stopped: no field written from a failed read) */
    }
    fm1_vdc14_raise(7);
    for (i = 0; i < sizeof LATE / sizeof LATE[0] && fm1_p33_timeouts == t0; i++)
        fm1_p33_write(LATE[i].reg, (uint8_t)((fm1_p33_read(LATE[i].reg) & ~LATE[i].clr) | LATE[i].set));
    if (fm1_p33_timeouts != t0)
        return 1u;
    fm1_sysvdd_raise(15);
    fm1_delay_us(1000);
    if ((fm1_p33_read(0x00u) & 0x0Cu) != 0x08u)
        err |= 2u;
    if ((fm1_p33_read(0x05u) & 7u) != 4u || fm1_vdc14() != 7u || fm1_sysvdd() != 15u)
        err |= 4u;
    if (fm1_p33_timeouts != t0)
        err |= 1u;
    return err;
}
static int fm1_supply_on_dcdc(void) { return (fm1_p33_read(0x00u) & 0x0Cu) == 0x08u; }

/* ------------------------------------------------------- PLL2, 540 MHz --- */
/* M-VAVE's boot loaders differ, and an FM-1 keeps the one it last had from M-VAVE (custom firmware
 * updates leave the flash head). V15's (isd_config SYS_CLK 360 MHz) programs PLL2 to 540 MHz and runs
 * the system clock from it (CLK_CON2 bit 2: 540 / 1.5); V16's (SYS_CLK 320 MHz) leaves PLL2 off, both
 * its registers 0, and runs at 320 MHz: 12 % slower. fm1_pll2_540 sets PLL2 up as V15's does, in the
 * order of the AC79 SDK's pll2_init (the fields with the PLL off, then on, then its output); the switch
 * to it is fl_clock_v15_ram (fm1_flash.h). */
#define FM1_PLL2_CON0 (*(volatile uint32_t *)0x119A8u)
#define FM1_PLL2_CON1 (*(volatile uint32_t *)0x119ACu)
#define FM1_SYS_CLK_CON2 (*(volatile uint32_t *)0x10014u)
#define FM1_PLL2_CON0_V15 0x0940022Bu       /* ref 24 MHz / 2, on (bit 0), output (bit 1) */
#define FM1_PLL2_CON1_V15 0x0750310Cu       /* x 270 (0x10C + 2): 540 MHz */
static int fm1_clock_v16(void) { return FM1_PLL2_CON0 == 0u && FM1_PLL2_CON1 == 0u && !(FM1_SYS_CLK_CON2 & 4u); }
static void fm1_pll2_540(void)
{
    FM1_PLL2_CON0 = FM1_PLL2_CON0_V15 & ~3u;
    FM1_PLL2_CON1 = FM1_PLL2_CON1_V15;
    __asm__ volatile("csync" ::: "memory");
    FM1_PLL2_CON0 |= 1u;
    fm1_delay_us(160);
    FM1_PLL2_CON0 |= 2u;
    fm1_delay_us(10);
}

/* ------------------------------------------------------------ watchdog --- */
#define FM1_P3_WDT_CON 0x80u
#define FM1_P3_VLD_KEEP 0x17u
#define FM1_P3_RST_SRC 0x12u
#define FM1_P3_PR_PWR 0xA0u

static void fm1_wdt_arm(uint8_t t)
{
    fm1_p33_write(FM1_P3_WDT_CON, 0);
    fm1_p33_and(FM1_P3_VLD_KEEP, (uint8_t)~0x40u);           /* WDT_EXPT_EN = 0: plain reset */
    fm1_p33_write(FM1_P3_WDT_CON, (uint8_t)((t & 0x0Fu) | 0x40u));   /* timeout, reset mode, clear */
    fm1_p33_or(FM1_P3_WDT_CON, 0x10);                        /* enable */
}
static void fm1_wdt_feed(void) { fm1_p33_or(FM1_P3_WDT_CON, 0x40); }
static void fm1_wdt_stop(void) { fm1_p33_write(FM1_P3_WDT_CON, 0); }

/* ---------------------------------------------------- reset and reboot --- */
static struct {
    uint8_t p3_rst;      /* bit0 power-on, 1 VDDIO low, 2 WDT, 3 VCM, 4 long press, 5 1.2 V, 6 soft (P33) */
    uint32_t rst_src;    /* bit5 soft (PWR_CON) */
    uint8_t wdt_con;     /* as found at boot */
} fm1_boot;

static void fm1_reset_reason(void)
{
    fm1_boot.p3_rst = fm1_p33_read(FM1_P3_RST_SRC);
    fm1_boot.rst_src = FM1_RST_SRC;
    fm1_boot.wdt_con = fm1_p33_read(FM1_P3_WDT_CON);
}

static void fm1_reboot(void)
{
    __asm__ volatile("cli");
    fm1_cpu1_stop();                                    /* the second core held (fm1_cpu1_stop.h) */
    fm1_p33_or(FM1_P3_PR_PWR, 0x10);
    for (;;)
        ;
}

static void fm1_enter_uboot(void)
{
    static const char k[16] = "usb_update_mode";
    uint32_t i;
    __asm__ volatile("cli");
    fm1_cpu1_stop();
    /* CPU0 write limits (fm1_guard.h) may cover the mailbox: drop them all */
    if (!(*(volatile uint32_t *)0x1EEE240u & 1u))
        *(volatile uint32_t *)0x1EEE240u = 0xE7u;
    *(volatile uint32_t *)0x1EEE348u = 0;
    for (i = 0; i < 16u; i++)
        FM1_BOOT_STATE[i] = (uint8_t)k[i];
    fm1_p33_or(FM1_P3_PR_PWR, 0x10);
    for (;;)
        ;
}

FM1_INLINE void fm1_core_reset(void)
{
    fm1_cpu1_stop();                                    /* the second core held first: it must not run old
                                                         * code while the loader writes */
    FM1_PWR_CON |= 0x10u;
    for (;;)
        ;
}

FM1_INLINE void fm1_enter_update(const uint8_t *parm)
{
    uint32_t i;
    __asm__ volatile("cli");
    fm1_cpu1_stop();                                    /* before writing the bootloader's update record */
    if (!(*(volatile uint32_t *)0x1EEE240u & 1u))       /* drop CPU0 write limits, as fm1_enter_uboot */
        *(volatile uint32_t *)0x1EEE240u = 0xE7u;
    *(volatile uint32_t *)0x1EEE348u = 0;
    for (i = 0; i < FM1_UPDATA_PARM_LEN; i++)
        FM1_UPDATA_PARM[i] = parm[i];
    fm1_core_reset();
}

FM1_INLINE void fm1_updata_parm_clear(void)
{
    uint32_t i;
    for (i = 0; i < FM1_UPDATA_PARM_LEN; i++)
        FM1_UPDATA_PARM[i] = 0;
}

FM1_INLINE void fm1_mailbox_clear(void)   /* before fm1_guard_enable (it write-protects the top) */
{
    uint32_t *s;
    for (s = (uint32_t *)0x01C7FD80u; s < (uint32_t *)0x01C7FE00u; s++)
        *s = 0;
}

/* RAM and the XIP window only: SFR reads can have side effects */
static int fm1_mem_readable(uint32_t a, uint32_t n)
{
    return (a >= 0x01C00000u && a + n <= 0x01C80000u && a + n >= a) ||
           (a >= 0x02000000u && a + n <= 0x02100000u && a + n >= a);
}
FM1_INLINE uint8_t fm1_peek8(uint32_t a) { return *(const volatile uint8_t *)a; }
