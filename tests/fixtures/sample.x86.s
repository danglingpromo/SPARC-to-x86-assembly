# x86-64 AT&T assembly (synthetic, gfortran -O1 -g -ffp-contract=off style).
	.text
	.globl	saxpy_
	.type	saxpy_, @function
saxpy_:
.LFB0:
	pushq	%rbp
.LCFI0:
	movq	%rsp, %rbp
.LCFI1:
	movl	%edi, -4(%rbp)
	movsd	%xmm0, -16(%rbp)
	movq	%rsi, -24(%rbp)
	movq	%rdx, -32(%rbp)
	movl	$1, -8(%rbp)
	jmp	.L3
.L2:
	movl	-8(%rbp), %eax
	cltq
	leaq	0(,%rax,8), %rdx
	movq	-32(%rbp), %rax
	addq	%rax, %rdx
	movl	-8(%rbp), %eax
	cltq
	leaq	0(,%rax,8), %rcx
	movq	-24(%rbp), %rax
	addq	%rax, %rcx
	movsd	(%rcx), %xmm0
	mulsd	-16(%rbp), %xmm0
	movsd	(%rdx), %xmm1
	addsd	%xmm1, %xmm0
	movsd	%xmm0, (%rdx)
	addl	$1, -8(%rbp)
.L3:
	movl	-8(%rbp), %eax
	cmpl	-4(%rbp), %eax
	jle	.L2
	nop
	popq	%rbp
	ret
	.size	saxpy_, .-saxpy_