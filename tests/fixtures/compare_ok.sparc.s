	.file	"sample.f"
	.text
	.globl	sample_
sample_:
	save	%sp, -112, %sp
	ld	[%fp-20], %f2
	ld	[%fp-24], %f4
	fmuls	%f2, %f4, %f6
	fadds	%f6, %f8, %f10
	st	%f10, [%fp-28]
	ret
	rst
