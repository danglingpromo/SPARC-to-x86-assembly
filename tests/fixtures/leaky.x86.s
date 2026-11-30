# x86-64 variant WITH an FMA leak and x87 leak, used to test failure detection.
	.text
	.globl	leaky_
	.type	leaky_, @function
leaky_:
	pushq	%rbp
	movq	%rsp, %rbp
	movsd	(%rdi), %xmm1
	movsd	(%rsi), %xmm2
	vfmadd231sd	%xmm2, %xmm1, %xmm0
	fldl	(%rdi)
	fsin
	fstpl	(%rsi)
	call	exp@PLT
	popq	%rbp
	ret
	.size	leaky_, .-leaky_