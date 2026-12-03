	.file	"trouble_sub.sparc.f"
	.section	".text"
	.section	.rodata.cst4,"aM",@progbits,4
	.align 4
.LC0:
	.long	0
	.align 4
.LC1:
	.long	925353388
	.align 4
.LC2:
	.long	1077936128
	.section	".text"
	.align 4
	.global trouble_
	.type	trouble_, #function
	.proc	020
trouble_:
	.register	%g2, #scratch
	.register	%g3, #scratch
	save	%sp, -176, %sp
	sethi	%hi(_GLOBAL_OFFSET_TABLE_-4), %l7
	call	__sparc_get_pc_thunk.l7
	 add	%l7, %lo(_GLOBAL_OFFSET_TABLE_+4), %l7
	ldx	[%fp+2255], %g5
	lduw	[%i2], %g1
	sethi	%gdop_hix22(i.4), %g2
	xor	%g2, %gdop_lox10(i.4), %g2
	ldx	[%l7 + %g2], %g2, %gdop(i.4)
	lduw	[%g2], %g2
	cmp	%g1, %g2
	bge,pt	%icc, .L2
	 sra	%g1, 0, %g4
	sethi	%gdop_hix22(i.4), %g2
	xor	%g2, %gdop_lox10(i.4), %g2
	ldx	[%l7 + %g2], %g2, %gdop(i.4)
	srl	%g1, 31, %g3
	add	%g3, %g1, %g3
	sra	%g3, 1, %g3
	st	%g3, [%g2]
.L2:
	lduw	[%i3], %i3
	cmp	%i3, 0
	ble,pn	%icc, .L60
	 sethi	%gdop_hix22(.LC0), %g2
	ld	[%i0], %f9
	ld	[%i1], %f8
	fsubs	%f9, %f8, %f8
	xor	%g2, %gdop_lox10(.LC0), %g2
	ldx	[%l7 + %g2], %g2, %gdop(.LC0)
	ld	[%g2], %f10
	fcmpes	%fcc0, %f8, %f10
	fble,a,pn %fcc0, .L61
	 fcmpes	%fcc1, %f8, %f10
	ld	[%i0], %f8
.L68:
	ld	[%i1], %f10
	fsubs	%f8, %f10, %f9
	fadds	%f8, %f10, %f8
	fdivs	%f9, %f8, %f8
	fabss	%f8, %f8
	sethi	%gdop_hix22(.LC1), %g1
	xor	%g1, %gdop_lox10(.LC1), %g1
	ldx	[%l7 + %g1], %g1, %gdop(.LC1)
	ld	[%g1], %f10
	fsubs	%f8, %f10, %f8
	sethi	%gdop_hix22(.LC0), %g1
	xor	%g1, %gdop_lox10(.LC0), %g1
	ldx	[%l7 + %g1], %g1, %gdop(.LC0)
	ld	[%g1], %f10
	fcmpes	%fcc2, %f8, %f10
	fble,pn	%fcc2, .L6
	 mov	1, %g1
	st	%g1, [%g5]
	ld	[%i5], %f8
	fmuls	%f9, %f8, %f9
	ld	[%i4], %f10
	fadds	%f9, %f10, %f9
	ldx	[%fp+2239], %g1
	st	%f9, [%g1]
	ldx	[%fp+2247], %g1
	st	%f8, [%g1]
	return	%i7+8
	 nop
.L60:
	ld	[%i0], %f9
	ld	[%i1], %f8
	fsubs	%f9, %f8, %f8
	xor	%g2, %gdop_lox10(.LC0), %g2
	ldx	[%l7 + %g2], %g2, %gdop(.LC0)
	ld	[%g2], %f10
	fcmpes	%fcc0, %f8, %f10
	fble,pn	%fcc0, .L62
	 add	%g4, -1, %g2
	sllx	%g2, 2, %g2
	ld	[%i1+%g2], %f8
	fsubs	%f9, %f8, %f9
	sethi	%gdop_hix22(.LC0), %g2
	xor	%g2, %gdop_lox10(.LC0), %g2
	ldx	[%l7 + %g2], %g2, %gdop(.LC0)
	ld	[%g2], %f8
	fcmpes	%fcc3, %f9, %f8
	fble,a,pn %fcc3, .L63
	 fcmpes	%fcc0, %f9, %f8
	ld	[%i0], %f8
.L69:
	sra	%g1, 0, %g2
	sllx	%g2, 2, %g2
	add	%i1, %g2, %g2
	ld	[%g2-4], %f9
	fsubs	%f8, %f9, %f12
	fadds	%f8, %f9, %f8
	fdivs	%f12, %f8, %f8
	fabss	%f8, %f8
	sethi	%gdop_hix22(.LC1), %g3
	xor	%g3, %gdop_lox10(.LC1), %g3
	ldx	[%l7 + %g3], %g3, %gdop(.LC1)
	ld	[%g3], %f10
	fsubs	%f8, %f10, %f8
	sethi	%gdop_hix22(.LC0), %g3
	xor	%g3, %gdop_lox10(.LC0), %g3
	ldx	[%l7 + %g3], %g3, %gdop(.LC0)
	ld	[%g3], %f10
	fcmpes	%fcc1, %f8, %f10
	fble,pn	%fcc1, .L16
	 add	%g1, -1, %g1
	add	%g4, -2, %g4
	ld	[%g2-8], %f8
	fsubs	%f9, %f8, %f9
	sllx	%g4, 2, %g4
	ld	[%i5+%g4], %f14
	ldx	[%fp+2223], %g1
	ld	[%g1+%g4], %f13
	ldx	[%fp+2231], %g1
	ld	[%g1+%g4], %f8
	fadds	%f13, %f13, %f10
	fmuls	%f10, %f9, %f10
	fadds	%f10, %f14, %f10
	sethi	%gdop_hix22(.LC2), %g1
	xor	%g1, %gdop_lox10(.LC2), %g1
	ldx	[%l7 + %g1], %g1, %gdop(.LC2)
	ld	[%g1], %f11
	fmuls	%f8, %f11, %f11
	fmuls	%f11, %f9, %f11
	fmuls	%f11, %f9, %f11
	fadds	%f10, %f11, %f10
	ldx	[%fp+2247], %g1
	st	%f10, [%g1]
	fmuls	%f9, %f8, %f8
	fadds	%f8, %f13, %f8
	fmuls	%f8, %f9, %f8
	fadds	%f8, %f14, %f8
	fmuls	%f8, %f9, %f8
	ld	[%i4+%g4], %f9
	fadds	%f8, %f9, %f8
	fmuls	%f12, %f10, %f12
	fadds	%f8, %f12, %f8
	ldx	[%fp+2239], %g1
	st	%f8, [%g1]
	mov	2, %g1
	st	%g1, [%g5]
	return	%i7+8
	 nop
.L62:
	fcmpes	%fcc1, %f8, %f10
	fbuge,pt %fcc1, .L6
	 nop
	ba,pt	%xcc, .L68
	 ld	[%i0], %f8
.L63:
	fbl,pn	%fcc0, .L64
	 mov	1, %g3
.L13:
	add	%g1, -1, %g1
.L16:
	sethi	%gdop_hix22(i.4), %g2
	xor	%g2, %gdop_lox10(i.4), %g2
	ldx	[%l7 + %g2], %l7, %gdop(i.4)
	st	%g1, [%l7]
	sra	%g1, 0, %g1
	add	%g1, -1, %g1
	sllx	%g1, 2, %g1
	ld	[%i0], %f9
	ld	[%i1+%g1], %f8
	fsubs	%f9, %f8, %f9
	ldx	[%fp+2231], %g2
	ld	[%g2+%g1], %f10
	ldx	[%fp+2223], %g2
	ld	[%g2+%g1], %f11
	ld	[%i5+%g1], %f12
	fmuls	%f9, %f10, %f8
	fadds	%f8, %f11, %f8
	fmuls	%f8, %f9, %f8
	fadds	%f8, %f12, %f8
	fmuls	%f8, %f9, %f8
	ld	[%i4+%g1], %f13
	fadds	%f8, %f13, %f8
	ldx	[%fp+2239], %g1
	st	%f8, [%g1]
	fadds	%f10, %f10, %f8
	fadds	%f8, %f10, %f8
	fmuls	%f8, %f9, %f8
	fadds	%f8, %f11, %f8
	fadds	%f8, %f11, %f8
	fmuls	%f8, %f9, %f8
	ba,pt	%xcc, .L39
	 fadds	%f8, %f12, %f8
.L64:
	st	%g3, [%g5]
	sethi	%gdop_hix22(jl.3), %g2
	xor	%g2, %gdop_lox10(jl.3), %g2
	ldx	[%l7 + %g2], %g2, %gdop(jl.3)
	st	%g3, [%g2]
	sethi	%gdop_hix22(jr.2), %g2
	xor	%g2, %gdop_lox10(jr.2), %g2
	ldx	[%l7 + %g2], %g2, %gdop(jr.2)
	ba,pt	%xcc, .L36
	 st	%g1, [%g2]
.L65:
	fbuge,pn %fcc3, .L55
	 nop
	lduw	[%g5], %g4
	sub	%g1, %g4, %g4
	sra	%g4, 0, %g1
	add	%g1, -1, %g1
	sllx	%g1, 2, %g1
	ld	[%i1+%g1], %f8
	fsubs	%f10, %f8, %f8
	fcmpes	%fcc0, %f8, %f9
	fbug,pn	%fcc0, .L56
	 nop
	fcmpes	%fcc1, %f8, %f9
	fbuge,pn %fcc1, .L57
	 nop
	ba,pt	%xcc, .L27
	 mov	%o7, %o4
.L58:
	mov	%o7, %o5
.L27:
	add	%g4, %g3, %g2
	srl	%g2, 31, %g1
	add	%g1, %g2, %g1
	sra	%g1, 1, %g1
	mov	%o7, %i2
.L25:
	sra	%g1, 0, %g2
	add	%g2, -1, %g2
	sllx	%g2, 2, %g2
	ld	[%i1+%g2], %f8
	fsubs	%f10, %f8, %f8
	fcmpes	%fcc2, %f8, %f9
	fble,a,pn %fcc2, .L65
	 fcmpes	%fcc3, %f8, %f9
	lduw	[%g5], %g3
	add	%g1, %g3, %g3
	sra	%g3, 0, %g2
	add	%g2, -1, %g2
	sllx	%g2, 2, %g2
	ld	[%i1+%g2], %f8
	fsubs	%f10, %f8, %f8
	fcmpes	%fcc2, %f8, %f9
	fbug,pt	%fcc2, .L58
	 nop
	sethi	%gdop_hix22(jl.3), %g2
	xor	%g2, %gdop_lox10(jl.3), %g2
	ldx	[%l7 + %g2], %g2, %gdop(jl.3)
	andcc	%o4, 0xff, %g0
	be,pn	%icc, .L29
	 st	%g3, [%g2]
	sethi	%gdop_hix22(jr.2), %g2
	xor	%g2, %gdop_lox10(jr.2), %g2
	ldx	[%l7 + %g2], %g2, %gdop(jr.2)
	st	%g4, [%g2]
.L29:
	sethi	%gdop_hix22(.LC0), %g2
	xor	%g2, %gdop_lox10(.LC0), %g2
	ldx	[%l7 + %g2], %g2, %gdop(.LC0)
	ld	[%g2], %f9
	fcmpes	%fcc3, %f8, %f9
	fbl,pn	%fcc3, .L16
	 sub	%g1, %i3, %g1
	sethi	%gdop_hix22(i.4), %g1
	xor	%g1, %gdop_lox10(i.4), %g1
	ldx	[%l7 + %g1], %g1, %gdop(i.4)
	ba,pt	%xcc, .L9
	 st	%g3, [%g1]
.L57:
	andcc	%o5, 0xff, %g0
	be,pn	%icc, .L26
	 sethi	%gdop_hix22(jl.3), %g1
	xor	%g1, %gdop_lox10(jl.3), %g1
	ldx	[%l7 + %g1], %g1, %gdop(jl.3)
	st	%g3, [%g1]
.L26:
	sethi	%gdop_hix22(jr.2), %g1
	xor	%g1, %gdop_lox10(jr.2), %g1
	ldx	[%l7 + %g1], %g1, %gdop(jr.2)
	st	%g4, [%g1]
	sethi	%gdop_hix22(i.4), %g1
	xor	%g1, %gdop_lox10(i.4), %g1
	ldx	[%l7 + %g1], %g1, %gdop(i.4)
	ba,pt	%xcc, .L9
	 st	%g4, [%g1]
.L61:
	fbl,pn	%fcc1, .L66
	 add	%g4, -1, %g2
.L6:
	sethi	%gdop_hix22(i.4), %g1
	xor	%g1, %gdop_lox10(i.4), %g1
	ldx	[%l7 + %g1], %g1, %gdop(i.4)
	mov	1, %g2
	st	%g2, [%g1]
.L9:
	sethi	%gdop_hix22(i.4), %g1
	xor	%g1, %gdop_lox10(i.4), %g1
	ldx	[%l7 + %g1], %g1, %gdop(i.4)
	ldsw	[%g1], %g1
	add	%g1, -1, %g1
	sllx	%g1, 2, %g1
	ld	[%i4+%g1], %f8
	ldx	[%fp+2239], %g2
	st	%f8, [%g2]
	ld	[%i5+%g1], %f8
.L39:
	ldx	[%fp+2247], %g1
	st	%f8, [%g1]
	st	%g0, [%g5]
	return	%i7+8
	 nop
.L66:
	sllx	%g2, 2, %g2
	ld	[%i1+%g2], %f8
	fsubs	%f9, %f8, %f9
	fcmpes	%fcc2, %f9, %f10
	fble,pn	%fcc2, .L67
	 mov	-1, %g2
	st	%g2, [%g5]
	sethi	%gdop_hix22(jr.2), %g2
	xor	%g2, %gdop_lox10(jr.2), %g2
	ldx	[%l7 + %g2], %g2, %gdop(jr.2)
	mov	1, %g3
	st	%g3, [%g2]
	sethi	%gdop_hix22(jl.3), %g2
	xor	%g2, %gdop_lox10(jl.3), %g2
	ldx	[%l7 + %g2], %g2, %gdop(jl.3)
	st	%g1, [%g2]
.L36:
	ld	[%i0], %f10
	sethi	%gdop_hix22(i.4), %g1
	xor	%g1, %gdop_lox10(i.4), %g1
	ldx	[%l7 + %g1], %g1, %gdop(i.4)
	lduw	[%g1], %g1
	sethi	%gdop_hix22(jr.2), %g2
	xor	%g2, %gdop_lox10(jr.2), %g2
	ldx	[%l7 + %g2], %g2, %gdop(jr.2)
	lduw	[%g2], %g4
	sethi	%gdop_hix22(jl.3), %g2
	xor	%g2, %gdop_lox10(jl.3), %g2
	ldx	[%l7 + %g2], %g2, %gdop(jl.3)
	lduw	[%g2], %g3
	mov	0, %o5
	mov	0, %o4
	mov	0, %i2
	sethi	%gdop_hix22(.LC0), %g2
	xor	%g2, %gdop_lox10(.LC0), %g2
	ldx	[%l7 + %g2], %g2, %gdop(.LC0)
	ld	[%g2], %f9
	ba,pt	%xcc, .L25
	 mov	1, %o7
.L67:
	fcmpes	%fcc3, %f9, %f10
	fbuge,pt %fcc3, .L13
	 nop
	ba,pt	%xcc, .L69
	 ld	[%i0], %f8
.L55:
	andcc	%o5, 0xff, %g0
	be,pn	%icc, .L37
	 sethi	%gdop_hix22(jl.3), %g2
	xor	%g2, %gdop_lox10(jl.3), %g2
	ldx	[%l7 + %g2], %g2, %gdop(jl.3)
	st	%g3, [%g2]
.L37:
	andcc	%o4, 0xff, %g0
	be,pn	%icc, .L38
	 sethi	%gdop_hix22(jr.2), %g2
	xor	%g2, %gdop_lox10(jr.2), %g2
	ldx	[%l7 + %g2], %g2, %gdop(jr.2)
	st	%g4, [%g2]
.L38:
	andcc	%i2, 0xff, %g0
	be,pn	%icc, .L9
	 sethi	%gdop_hix22(i.4), %g2
	xor	%g2, %gdop_lox10(i.4), %g2
	ldx	[%l7 + %g2], %g2, %gdop(i.4)
	ba,pt	%xcc, .L9
	 st	%g1, [%g2]
.L56:
	andcc	%o5, 0xff, %g0
	be,a,pn	%icc, .L70
	 sethi	%gdop_hix22(jr.2), %g1
	sethi	%gdop_hix22(jl.3), %g1
	xor	%g1, %gdop_lox10(jl.3), %g1
	ldx	[%l7 + %g1], %g1, %gdop(jl.3)
	st	%g3, [%g1]
	sethi	%gdop_hix22(jr.2), %g1
.L70:
	xor	%g1, %gdop_lox10(jr.2), %g1
	ldx	[%l7 + %g1], %g1, %gdop(jr.2)
	st	%g4, [%g1]
	ba,pt	%xcc, .L16
	 sub	%g4, %i3, %g1
	.size	trouble_, .-trouble_
	.local	jr.2
	.common	jr.2,4,4
	.local	jl.3
	.common	jl.3,4,4
	.section	".data"
	.align 4
	.type	i.4, #object
	.size	i.4, 4
i.4:
	.long	1
	.ident	"GCC: (Debian 12.2.0-13) 12.2.0"
	.section	.text.__sparc_get_pc_thunk.l7,"axG",@progbits,__sparc_get_pc_thunk.l7,comdat
	.align 4
	.weak	__sparc_get_pc_thunk.l7
	.hidden	__sparc_get_pc_thunk.l7
	.type	__sparc_get_pc_thunk.l7, #function
	.proc	020
__sparc_get_pc_thunk.l7:
	jmp	%o7+8
	 add	%o7, %l7, %l7
	.section	.note.GNU-stack,"",@progbits
