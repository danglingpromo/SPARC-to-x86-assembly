	.file	"sample.f"
	.text
	.globl	sample_
sample_:
	!#PROLOGUE# 0
	save	%sp, -128, %sp
	ld	[%fp-20], %f2
	fmuls	%f2, %f4, %f6
	fadds	%f6, %f8, %f10
	ret
	rst
