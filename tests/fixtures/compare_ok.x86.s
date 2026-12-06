sample_:
	pushq	%rbp
	movq	%rsp, %rbp
	movss	-4(%rbp), %xmm0
	movss	-8(%rbp), %xmm1
	mulss	%xmm1, %xmm0
	addss	%xmm2, %xmm0
	movss	%xmm0, -12(%rbp)
	popq	%rbp
	ret
