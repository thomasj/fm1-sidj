/* SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Leo Kuroshita (@kurogedelic), Hügelton Instruments */
/* IRQ entry wrappers: save what a C call may clobber, call the C body,
 * restore, csync, rti. clang does not emit the csync needed before rti,
 * so ISRs are not written in C directly. */
	.macro FM1_ISR name, body
	.section .text.\name,"ax",@progbits
	.globl \name
\name:
	[--sp] = {psr, rets, reti}
	[--sp] = {r3-r0}
	call \body
	{r3-r0} = [sp++]
	{psr, rets, reti} = [sp++]
	csync
	rti
	.endm

	FM1_ISR isr_timer5, fm1_timer5_irq
	FM1_ISR isr_alnk0, fm1_alnk0_irq

/* SiDJ: the same two entries in RAM, attached while the second core runs (fm1_cpu1.h), their bodies called through a
 * register (a direct call from RAM does not reach the flash). From optimist's fm1_isr.S (w0ts/optimist, GPL-3.0):
 * with CPU1 running, TIMER5 was dispatched to its entry in the flash + 2 with one address bit wrong (2026-10-15); in
 * SiDJ, CPU0 jumped to 0x84 right after a TIMER5 interrupt, while the radio started (2026-12-20) */
	.macro FM1_ISR_RAM name, body
	.section .ram_text.\name,"ax",@progbits
	.globl \name
\name:
	[--sp] = {psr, rets, reti}
	[--sp] = {r3-r0}
	r3 = \body
	call r3
	{r3-r0} = [sp++]
	{psr, rets, reti} = [sp++]
	csync
	rti
	.endm

	FM1_ISR_RAM isr_timer5_ram, fm1_timer5_irq
	FM1_ISR_RAM isr_alnk0_ram, fm1_alnk0_irq
