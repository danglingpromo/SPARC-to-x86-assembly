! SPARC reference assembly (synthetic, Sun f77 -g -O style).
	.section	".text"
	.align	4
	.global saxpy_
	.type	saxpy_, #function
saxpy_:
	!#PROLOGUE# 0
	save	%sp, -112, %sp
	!#PROLOGUE# 1
	mov	%i0, %l1
	mov	%i1, %l2
	mov	%i2, %l3
	mov	%i3, %l4
	mov	1, %l0
	ba	.LL3
	nop
.LL2:
	sll	%l0, 3, %l5
	add	%l3, %l5, %l5
	sll	%l0, 3, %l6
	add	%l4, %l6, %l6
	ldd	[%l5], %f0
	add	%l0, -1, %l7
	sll	%l7, 3, %l7
	add	%l3, %l7, %l7
	ldd	[%l7], %f2
	ldd	[%l6], %f4
	fmuld	%f2, %f0, %f6
	faddd	%f6, %f4, %f8
	std	%f8, [%l5]
.LL3:
	cmp	%l0, %l1
	ble	.LL2
	nop
	ret
	restore
	.size	saxpy_, .-(saxpy_)
	.LLfe1: