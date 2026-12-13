; ___sdcc_external_startup for RL6449: runs before SDCC's XINIT copy and RAM clear.
; At reset XRAM, XFR and bank switching are off (MCU_FFFC); SDCC large model needs XRAM for params/locals.
; Same writes as ScalerMcuInitial() / Realtek STARTUP.a51 speed-up block (Kernel/Common, ScalerMcu.c) (#8).
; #29 / #138: reset-vector snapshot (20 B no-init XDATA at 0xF69C, RL6449_Project.h g_stAwtoSnap) before the WDT write.
	.module	awto_startup
	.globl	___sdcc_external_startup

	.macro	SFRCP	sfr
	mov	a,sfr
	movx	@dptr,a
	inc	dptr
	.endm

	.macro	XFRCP	src, dst
	mov	dptr,#src
	movx	a,@dptr
	mov	dptr,#dst
	movx	@dptr,a
	.endm

	.area	CSEG	(CODE)
___sdcc_external_startup:
	mov	dptr,#0xFFFC		; MCU_FFFC_BANK_SWICH_CONTROL: remap, XRAM+XFR, Pbank_switch, banking on
	movx	a,@dptr
	orl	a,#0x1F
	movx	@dptr,a
	clr	a
	inc	dptr			; MCU_FFFD_XDATA_BANK_START = 0
	movx	@dptr,a
	inc	dptr			; MCU_FFFE_XDATA_BANK_SEL = 0
	movx	@dptr,a
	inc	dptr			; MCU_FFFF_PBANK_SWITCH = bank 0 (= _FLASH_PARTITION_INIT_BANK)
	movx	@dptr,a
	mov	dptr,#0xFDA1		; #466: code cache on before RAM init (SDK _STARTUP_SPEED_UP_SUPPORT = ScalerMcuCacheInitial here)
	movx	a,@dptr			; MCU_FDA1_CACHE_OPTION: bit0 cache reset pulse, bit1 common bank function off
	orl	a,#0x01
	movx	@dptr,a
	anl	a,#0xFC
	movx	@dptr,a
	mov	dptr,#0xFDA0		; MCU_FDA0_CACHE_FUNCTION bit0 cache enable
	movx	a,@dptr
	orl	a,#0x01
	movx	@dptr,a
	mov	dptr,#0xF69E		; snapshot: SFRs EICON PCON EXIF CKCON IE EIE IP EIP
	SFRCP	0xD8
	SFRCP	0x87
	SFRCP	0x91
	SFRCP	0x8E
	SFRCP	0xA8
	SFRCP	0xE8
	SFRCP	0xB8
	SFRCP	0xF8
	mov	r6,#0xA6		; XFRs FFEA FFEB FFAA..FFAD FFE0 FFED FFEE -> F6A6..F6AE (table loop: the residual area is full)
	mov	r5,#0
00001$:
	mov	a,r5
	mov	dptr,#00002$
	movc	a,@a+dptr
	mov	dpl,a
	mov	dph,#0xFF
	movx	a,@dptr
	mov	dpl,r6
	mov	dph,#0xF6
	movx	@dptr,a
	inc	r6
	inc	r5
	cjne	r5,#9,00001$
	XFRCP	0x0001, 0xF6AF		; P0_01 HOST_CTRL
	mov	dptr,#0xF69C
	mov	a,#0x52			; 'R' 'S': snapshot valid
	movx	@dptr,a
	inc	dptr
	mov	a,#0x53
	movx	@dptr,a
	mov	dptr,#0xFFEA		; WDT clear + CNT1 N = 8 (~4.7 s; reset default N = 1) at once (#138). On from reset:
	movx	a,@dptr			; FFEA[7] / FFE9[7] / FF3A[6] ORed, all 1; never cleared (docs/watchdog.md)
	orl	a,#0xC7
	movx	@dptr,a
	anl	0x8E,#0xF8		; #471: CKCON MOVX stretch 0 (SDK _CKCON_MOVX_DEFAULT_CYCLE, ScalerMcuInitial) + crystal clock, for the RAM clear
	mov	dptr,#0xFFED		; = ScalerMcuFlashClockGroupSetting(_EXT_XTAL_CLK): FFED[5:2] 1 (reset 2), FFEE[5:2] 1, FFE9[3:0] 1, source bit1 = 0; FF6C tune already the slow value (stock 0x60)
	movx	a,@dptr
	anl	a,#0xC1
	orl	a,#0x04
	movx	@dptr,a
	mov	dptr,#0xFFE9
	movx	a,@dptr
	anl	a,#0xF0
	orl	a,#0x01
	movx	@dptr,a
	mov	dptr,#0xFFEE
	movx	a,@dptr
	anl	a,#0xC3
	orl	a,#0x04
	movx	@dptr,a
	mov	dpl,#0			; 0 = let SDCC initialise RAM (crtstart before awto-sdcc#18 reads dpl)
	mov	r7,#0			; same, Keil convention (sc3 crtstart reads r7, awto-sdcc#18; #92)
	ret
00002$:
	.db	0xEA, 0xEB, 0xAA, 0xAB, 0xAC, 0xAD, 0xE0, 0xED, 0xEE
