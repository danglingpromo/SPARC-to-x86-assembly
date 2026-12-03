	.file	"trouble_sub.f"
	.text
.Ltext0:
	.file 0 "/home/dangling/Documents/PrivateRepos/SPARC-to-x86-assembly" "/tmp/fresh/trouble_sub.f"
	.globl	trouble_
	.type	trouble_, @function
trouble_:
.LVL0:
.LFB0:
	.file 1 "/tmp/fresh/trouble_sub.f"
	.loc 1 3 7 view -0
	.cfi_startproc
	.loc 1 3 7 is_stmt 0 view .LVU1
	pushq	%rbp
	.cfi_def_cfa_offset 16
	.cfi_offset 6, -16
	movq	%rsp, %rbp
	subq	$16, %rsp
	stmxcsr	-56(%rbp)
	movl	-56(%rbp), %eax
	andl	$-57409, %eax
	movl	%eax, -52(%rbp)
	ldmxcsr	-52(%rbp)
	.cfi_def_cfa_register 6
	leaq	-40(%rsp), %rsp
	movq	%rbx, -40(%rbp)
	.cfi_offset 3, -56
	movq	%rdx, %rax
	movq	%rcx, %rdx
.LVL1:
	.loc 1 3 7 view .LVU2
	movq	48(%rbp), %r10
	.loc 1 3 30 is_stmt 1 view .LVU3
	movl	(%rax), %eax
.LVL2:
	.loc 1 3 30 is_stmt 0 view .LVU4
	movslq	%eax, %r11
.LVL3:
	.loc 1 7 9 is_stmt 1 view .LVU5
	cmpl	i.4(%rip), %eax
	jge	.L2
	.loc 1 7 22 discriminator 1 view .LVU6
	movl	%eax, %ecx
.LVL4:
	.loc 1 7 22 is_stmt 0 discriminator 1 view .LVU7
	shrl	$31, %ecx
	addl	%eax, %ecx
	sarl	%ecx
	movl	%ecx, i.4(%rip)
.L2:
.LBB2:
	.loc 1 8 26 is_stmt 1 view .LVU8
	movl	(%rdx), %ebx
	testl	%ebx, %ebx
	jle	.L63
.LBE2:
.LBB3:
	.loc 1 36 34 view .LVU9
	movss	(%rdi), %xmm0
	movaps	%xmm0, %xmm1
	subss	(%rsi), %xmm1
	pxor	%xmm2, %xmm2
	comiss	%xmm1, %xmm2
	jnb	.L64
.L31:
	.loc 1 36 34 is_stmt 0 view .LVU10
.LBE3:
.LBB4:
	.loc 1 10 60 is_stmt 1 view .LVU11
	movss	(%rdi), %xmm0
	movss	(%rsi), %xmm1
	movaps	%xmm0, %xmm2
	subss	%xmm1, %xmm2
	addss	%xmm0, %xmm1
	movaps	%xmm2, %xmm0
	divss	%xmm1, %xmm0
	andps	.LC1(%rip), %xmm0
	subss	.LC2(%rip), %xmm0
	pxor	%xmm1, %xmm1
	comiss	%xmm0, %xmm1
	jnb	.L6
.LBE4:
	.loc 1 14 12 view .LVU12
	movl	$1, (%r10)
	.loc 1 53 27 view .LVU13
	movss	(%r9), %xmm0
	mulss	%xmm0, %xmm2
	addss	(%r8), %xmm2
	movq	32(%rbp), %rax
	movss	%xmm2, (%rax)
	.loc 1 54 13 view .LVU14
	movq	40(%rbp), %rax
	movss	%xmm0, (%rax)
	.loc 1 55 12 discriminator 1 view .LVU15
	jmp	.L1
.L63:
.LBB5:
	.loc 1 9 33 view .LVU16
	movss	(%rdi), %xmm0
	movaps	%xmm0, %xmm1
	subss	(%rsi), %xmm1
	pxor	%xmm2, %xmm2
	comiss	%xmm1, %xmm2
	jnb	.L65
.LBE5:
.LBB6:
	.loc 1 18 33 view .LVU17
	subss	-4(%rsi,%r11,4), %xmm0
	pxor	%xmm1, %xmm1
	comiss	%xmm0, %xmm1
	jnb	.L66
.L10:
	.loc 1 18 33 is_stmt 0 view .LVU18
.LBE6:
.LBB7:
	.loc 1 19 61 is_stmt 1 discriminator 1 view .LVU19
	movss	(%rdi), %xmm0
	movss	-4(%rsi,%r11,4), %xmm2
	movaps	%xmm0, %xmm4
	subss	%xmm2, %xmm4
	addss	%xmm2, %xmm0
	movaps	%xmm0, %xmm1
	movaps	%xmm4, %xmm0
	divss	%xmm1, %xmm0
	andps	.LC1(%rip), %xmm0
	subss	.LC2(%rip), %xmm0
	pxor	%xmm1, %xmm1
	comiss	%xmm0, %xmm1
	jnb	.L13
.LBE7:
	.loc 1 56 22 view .LVU20
	leaq	-2(%r11), %rax
	subss	-8(%rsi,%r11,4), %xmm2
	.loc 1 57 44 view .LVU21
	movss	(%r9,%rax,4), %xmm6
	movq	16(%rbp), %rbx
	movss	(%rbx,%rax,4), %xmm5
	movq	24(%rbp), %rbx
	movss	(%rbx,%rax,4), %xmm0
	movaps	%xmm5, %xmm3
	addss	%xmm5, %xmm3
	mulss	%xmm2, %xmm3
	addss	%xmm6, %xmm3
	movaps	%xmm0, %xmm1
	mulss	.LC3(%rip), %xmm1
	mulss	%xmm2, %xmm1
	mulss	%xmm2, %xmm1
	addss	%xmm1, %xmm3
	movq	40(%rbp), %rbx
	movss	%xmm3, (%rbx)
	.loc 1 58 54 view .LVU22
	mulss	%xmm2, %xmm0
	movaps	%xmm0, %xmm1
	addss	%xmm5, %xmm1
	mulss	%xmm2, %xmm1
	movaps	%xmm1, %xmm0
	addss	%xmm6, %xmm0
	mulss	%xmm2, %xmm0
	addss	(%r8,%rax,4), %xmm0
	.loc 1 59 25 view .LVU23
	mulss	%xmm3, %xmm4
	addss	%xmm4, %xmm0
	movq	32(%rbp), %rax
	movss	%xmm0, (%rax)
	.loc 1 60 12 view .LVU24
	movl	$2, (%r10)
	.loc 1 61 12 view .LVU25
	jmp	.L1
.L65:
.LBB8:
	.loc 1 9 33 discriminator 1 view .LVU26
	jbe	.L6
	jmp	.L31
.L66:
	.loc 1 9 33 is_stmt 0 discriminator 1 view .LVU27
.LBE8:
.LBB9:
	.loc 1 18 33 is_stmt 1 discriminator 2 view .LVU28
	ja	.L67
.L13:
	.loc 1 18 33 is_stmt 0 discriminator 2 view .LVU29
.LBE9:
	.loc 1 20 15 is_stmt 1 view .LVU30
	subl	$1, %eax
.LVL5:
.L16:
	.loc 1 20 15 is_stmt 0 view .LVU31
	movl	%eax, i.4(%rip)
	.loc 1 48 20 is_stmt 1 view .LVU32
	cltq
	leaq	-1(%rax), %rdx
	movss	(%rdi), %xmm1
	subss	-4(%rsi,%rax,4), %xmm1
	.loc 1 49 55 view .LVU33
	movq	24(%rbp), %rax
	movss	(%rax,%rdx,4), %xmm2
	movq	16(%rbp), %rax
	movss	(%rax,%rdx,4), %xmm3
	movss	(%r9,%rdx,4), %xmm4
	movaps	%xmm1, %xmm0
	mulss	%xmm2, %xmm0
	addss	%xmm3, %xmm0
	mulss	%xmm1, %xmm0
	addss	%xmm4, %xmm0
	mulss	%xmm1, %xmm0
	addss	(%r8,%rdx,4), %xmm0
	movq	32(%rbp), %rax
	movss	%xmm0, (%rax)
	.loc 1 50 66 view .LVU34
	movaps	%xmm2, %xmm0
	addss	%xmm2, %xmm0
	addss	%xmm2, %xmm0
	mulss	%xmm1, %xmm0
	addss	%xmm3, %xmm0
	addss	%xmm3, %xmm0
	mulss	%xmm1, %xmm0
	addss	%xmm4, %xmm0
	jmp	.L39
.LVL6:
.L67:
	.loc 1 50 66 is_stmt 0 view .LVU35
	movq	%r12, -32(%rbp)
	movq	%r13, -24(%rbp)
	movq	%r14, -16(%rbp)
	movq	%r15, -8(%rbp)
	.loc 1 22 11 is_stmt 1 view .LVU36
	movl	$1, (%r10)
	.loc 1 23 12 view .LVU37
	movl	$1, jl.3(%rip)
	.loc 1 24 12 view .LVU38
	movl	%eax, jr.2(%rip)
	.cfi_offset 12, -48
	.cfi_offset 13, -40
	.cfi_offset 14, -32
	.cfi_offset 15, -24
	jmp	.L36
.LVL7:
.L68:
.LBB10:
	.loc 1 25 36 discriminator 1 view .LVU39
	jbe	.L55
.LBE10:
	.loc 1 26 17 view .LVU40
	subl	(%r10), %eax
	movl	%eax, %edx
.LBB11:
	.loc 1 27 37 view .LVU41
	cltq
	movaps	%xmm2, %xmm1
	subss	-4(%rdi,%rax,4), %xmm1
	comiss	%xmm1, %xmm0
	jb	.L56
	.loc 1 27 37 is_stmt 0 discriminator 1 view .LVU42
	jbe	.L57
.LBE11:
	.loc 1 27 37 discriminator 2 view .LVU43
	movl	%r11d, %r12d
	jmp	.L27
	.loc 1 27 37 discriminator 2 view .LVU44
	.p2align 6
.L58:
	.loc 1 27 37 discriminator 4 view .LVU45
	movl	%r11d, %r15d
.L27:
	.loc 1 28 25 is_stmt 1 view .LVU46
	leal	(%rdx,%rcx), %esi
	movl	%esi, %eax
	shrl	$31, %eax
	addl	%esi, %eax
	sarl	%eax
	.loc 1 29 15 discriminator 1 view .LVU47
	movl	%r11d, %r14d
.L25:
.LBB12:
	.loc 1 25 36 view .LVU48
	movslq	%eax, %rsi
	movaps	%xmm2, %xmm1
	subss	-4(%rdi,%rsi,4), %xmm1
	comiss	%xmm1, %xmm0
	jnb	.L68
.LBE12:
	.loc 1 32 17 view .LVU49
	movl	%eax, %ecx
	addl	(%r10), %ecx
.LBB13:
	.loc 1 33 37 view .LVU50
	movslq	%ecx, %rsi
	movaps	%xmm2, %xmm1
	subss	-4(%rdi,%rsi,4), %xmm1
	comiss	%xmm1, %xmm0
	jb	.L58
	movq	%rdi, %rsi
	movq	%r13, %rdi
.LVL8:
	.loc 1 33 37 is_stmt 0 view .LVU51
	movq	%r8, %r11
	movq	%r9, %r8
.LVL9:
	.loc 1 33 37 view .LVU52
	movq	%r11, %r9
.LVL10:
	.loc 1 33 37 view .LVU53
	movl	%ecx, jl.3(%rip)
	testb	%r12b, %r12b
	je	.L29
.LVL11:
	.loc 1 33 37 view .LVU54
	movl	%edx, jr.2(%rip)
.L29:
	.loc 1 33 37 discriminator 1 view .LVU55
	pxor	%xmm0, %xmm0
	comiss	%xmm1, %xmm0
	ja	.L30
.LBE13:
	.loc 1 34 12 is_stmt 1 view .LVU56
	movl	%ecx, i.4(%rip)
	.loc 1 35 15 discriminator 1 view .LVU57
	movq	-32(%rbp), %r12
	.cfi_remember_state
	.cfi_restore 12
	movq	-24(%rbp), %r13
	.cfi_restore 13
	movq	-16(%rbp), %r14
	.cfi_restore 14
	movq	-8(%rbp), %r15
	.cfi_restore 15
	jmp	.L9
.LVL12:
.L57:
	.cfi_restore_state
	.loc 1 35 15 is_stmt 0 discriminator 1 view .LVU58
	movq	%r8, %rax
	movq	%r9, %r8
.LVL13:
	.loc 1 35 15 discriminator 1 view .LVU59
	movq	%rax, %r9
.LVL14:
	.loc 1 35 15 discriminator 1 view .LVU60
	testb	%r15b, %r15b
	je	.L26
	.loc 1 35 15 discriminator 1 view .LVU61
	movl	%ecx, jl.3(%rip)
.L26:
	movl	%edx, jr.2(%rip)
	.loc 1 30 12 is_stmt 1 view .LVU62
	movl	%edx, i.4(%rip)
	.loc 1 31 15 discriminator 1 view .LVU63
	movq	-32(%rbp), %r12
	.cfi_restore 12
	movq	-24(%rbp), %r13
	.cfi_restore 13
.LVL15:
	.loc 1 31 15 is_stmt 0 discriminator 1 view .LVU64
	movq	-16(%rbp), %r14
	.cfi_restore 14
	movq	-8(%rbp), %r15
	.cfi_restore 15
	jmp	.L9
.LVL16:
.L64:
.LBB14:
	.loc 1 36 34 is_stmt 1 discriminator 1 view .LVU65
	ja	.L69
.L6:
	.loc 1 36 34 is_stmt 0 discriminator 1 view .LVU66
.LBE14:
	.loc 1 16 11 is_stmt 1 view .LVU67
	movl	$1, i.4(%rip)
.LVL17:
.L9:
	.loc 1 42 14 view .LVU68
	movslq	i.4(%rip), %rax
	subq	$1, %rax
	movss	(%r8,%rax,4), %xmm0
	movq	32(%rbp), %rbx
	movss	%xmm0, (%rbx)
	.loc 1 43 15 view .LVU69
	movss	(%r9,%rax,4), %xmm0
.L39:
	.loc 1 43 15 is_stmt 0 view .LVU70
	movq	40(%rbp), %rax
	movss	%xmm0, (%rax)
	.loc 1 51 12 is_stmt 1 view .LVU71
	movl	$0, (%r10)
.L1:
	.loc 1 62 9 view .LVU72
	movq	-40(%rbp), %rbx
	ldmxcsr	-56(%rbp)
	leave
	.cfi_remember_state
	.cfi_def_cfa 7, 8
.LVL18:
	.loc 1 62 9 is_stmt 0 view .LVU73
	ret
.LVL19:
.L69:
	.cfi_restore_state
.LBB15:
	.loc 1 37 34 is_stmt 1 view .LVU74
	subss	-4(%rsi,%r11,4), %xmm0
	comiss	%xmm0, %xmm2
	jnb	.L70
	movq	%r12, -32(%rbp)
	movq	%r13, -24(%rbp)
	movq	%r14, -16(%rbp)
	movq	%r15, -8(%rbp)
.LBE15:
	.loc 1 38 13 view .LVU75
	movl	$-1, (%r10)
	.loc 1 39 12 view .LVU76
	movl	$1, jr.2(%rip)
	.loc 1 40 12 view .LVU77
	movl	%eax, jl.3(%rip)
	.cfi_offset 12, -48
	.cfi_offset 13, -40
	.cfi_offset 14, -32
	.cfi_offset 15, -24
.L36:
.LBB16:
	.loc 1 25 36 view .LVU78
	movss	(%rdi), %xmm2
	movl	i.4(%rip), %eax
	movl	jr.2(%rip), %edx
.LVL20:
	.loc 1 25 36 is_stmt 0 view .LVU79
	movl	jl.3(%rip), %ecx
	movl	$0, %r15d
	movl	$0, %r12d
	movl	$0, %r14d
	pxor	%xmm0, %xmm0
.LBE16:
	.loc 1 27 37 is_stmt 1 discriminator 4 view .LVU80
	movl	$1, %r11d
.LVL21:
	.loc 1 27 37 is_stmt 0 discriminator 4 view .LVU81
	movq	%rdi, %r13
	movq	%rsi, %rdi
.LVL22:
	.loc 1 27 37 discriminator 4 view .LVU82
	movq	%r9, %rsi
.LVL23:
	.loc 1 27 37 discriminator 4 view .LVU83
	movq	%r8, %r9
.LVL24:
	.loc 1 27 37 discriminator 4 view .LVU84
	movq	%rsi, %r8
.LVL25:
	.loc 1 27 37 discriminator 4 view .LVU85
	jmp	.L25
.LVL26:
.L70:
	.cfi_restore 12
	.cfi_restore 13
	.cfi_restore 14
	.cfi_restore 15
.LBB17:
	.loc 1 37 34 is_stmt 1 discriminator 2 view .LVU86
	jbe	.L13
	jmp	.L10
.LVL27:
.L55:
	.cfi_offset 12, -48
	.cfi_offset 13, -40
	.cfi_offset 14, -32
	.cfi_offset 15, -24
	.loc 1 37 34 is_stmt 0 discriminator 2 view .LVU87
	movq	%r8, %rbx
	movq	%r9, %r8
.LVL28:
	.loc 1 37 34 discriminator 2 view .LVU88
	movq	%rbx, %r9
.LVL29:
	.loc 1 37 34 discriminator 2 view .LVU89
	testb	%r15b, %r15b
	je	.L37
	.loc 1 37 34 discriminator 2 view .LVU90
	movl	%ecx, jl.3(%rip)
.L37:
	testb	%r12b, %r12b
	je	.L38
	movl	%edx, jr.2(%rip)
.L38:
	testb	%r14b, %r14b
	je	.L61
	movl	%eax, i.4(%rip)
	movq	-32(%rbp), %r12
	.cfi_remember_state
	.cfi_restore 12
	movq	-24(%rbp), %r13
	.cfi_restore 13
.LVL30:
	.loc 1 37 34 discriminator 2 view .LVU91
	movq	-16(%rbp), %r14
	.cfi_restore 14
	movq	-8(%rbp), %r15
	.cfi_restore 15
	jmp	.L9
.LVL31:
.L61:
	.cfi_restore_state
	.loc 1 37 34 discriminator 2 view .LVU92
	movq	-32(%rbp), %r12
	.cfi_remember_state
	.cfi_restore 12
	movq	-24(%rbp), %r13
	.cfi_restore 13
.LVL32:
	.loc 1 37 34 discriminator 2 view .LVU93
	movq	-16(%rbp), %r14
	.cfi_restore 14
	movq	-8(%rbp), %r15
	.cfi_restore 15
	jmp	.L9
.LVL33:
.L56:
	.cfi_restore_state
	.loc 1 37 34 discriminator 2 view .LVU94
	movq	%rdi, %rsi
	movq	%r13, %rdi
.LVL34:
	.loc 1 37 34 discriminator 2 view .LVU95
	movq	%r8, %rax
	movq	%r9, %r8
.LVL35:
	.loc 1 37 34 discriminator 2 view .LVU96
	movq	%rax, %r9
.LVL36:
	.loc 1 37 34 discriminator 2 view .LVU97
	testb	%r15b, %r15b
	je	.L40
.LVL37:
	.loc 1 37 34 discriminator 2 view .LVU98
	movl	%ecx, jl.3(%rip)
.L40:
	movl	%edx, jr.2(%rip)
.LBE17:
	.loc 1 45 16 is_stmt 1 view .LVU99
	movl	%edx, %eax
.LVL38:
	.loc 1 45 16 is_stmt 0 view .LVU100
	subl	%ebx, %eax
	.loc 1 46 15 is_stmt 1 discriminator 1 view .LVU101
	movq	-32(%rbp), %r12
	.cfi_remember_state
	.cfi_restore 12
	movq	-24(%rbp), %r13
	.cfi_restore 13
	movq	-16(%rbp), %r14
	.cfi_restore 14
	movq	-8(%rbp), %r15
	.cfi_restore 15
	jmp	.L16
.L30:
	.cfi_restore_state
	.loc 1 47 15 view .LVU102
	subl	%ebx, %eax
	movq	-32(%rbp), %r12
	.cfi_restore 12
	movq	-24(%rbp), %r13
	.cfi_restore 13
	movq	-16(%rbp), %r14
	.cfi_restore 14
	movq	-8(%rbp), %r15
	.cfi_restore 15
	jmp	.L16
	.cfi_endproc
.LFE0:
	.size	trouble_, .-trouble_
	.local	jr.2
	.comm	jr.2,4,4
	.local	jl.3
	.comm	jl.3,4,4
	.data
	.align 4
	.type	i.4, @object
	.size	i.4, 4
i.4:
	.long	1
	.section	.rodata.cst16,"aM",@progbits,16
	.align 16
.LC1:
	.long	2147483647
	.long	0
	.long	0
	.long	0
	.section	.rodata.cst4,"aM",@progbits,4
	.align 4
.LC2:
	.long	925353388
	.align 4
.LC3:
	.long	1077936128
	.text
.Letext0:
	.section	.debug_info,"",@progbits
.Ldebug_info0:
	.long	0x1f9
	.value	0x5
	.byte	0x1
	.byte	0x8
	.long	.Ldebug_abbrev0
	.uleb128 0x7
	.long	.LASF6
	.byte	0x23
	.byte	0x2
	.long	.LASF0
	.long	.LASF1
	.quad	.Ltext0
	.quad	.Letext0-.Ltext0
	.long	.Ldebug_line0
	.uleb128 0x8
	.long	.LASF7
	.byte	0x1
	.byte	0x3
	.byte	0x7
	.long	.LASF8
	.quad	.LFB0
	.quad	.LFE0-.LFB0
	.uleb128 0x1
	.byte	0x9c
	.long	0x18c
	.uleb128 0x1
	.string	"x"
	.long	0x18c
	.long	.LLST0
	.long	.LVUS0
	.uleb128 0x1
	.string	"xt"
	.long	0x193
	.long	.LLST1
	.long	.LVUS1
	.uleb128 0x1
	.string	"n"
	.long	0x1ad
	.long	.LLST2
	.long	.LVUS2
	.uleb128 0x1
	.string	"k"
	.long	0x1ad
	.long	.LLST3
	.long	.LVUS3
	.uleb128 0x1
	.string	"a"
	.long	0x1b4
	.long	.LLST4
	.long	.LVUS4
	.uleb128 0x1
	.string	"b"
	.long	0x1c7
	.long	.LLST5
	.long	.LVUS5
	.uleb128 0x9
	.string	"c"
	.byte	0x1
	.byte	0x3
	.byte	0x7
	.long	0x1da
	.uleb128 0x3
	.byte	0x91
	.sleb128 0
	.byte	0x6
	.uleb128 0x1
	.string	"d"
	.long	0x1ed
	.long	.LLST6
	.long	.LVUS6
	.uleb128 0x1
	.string	"y"
	.long	0x18c
	.long	.LLST7
	.long	.LVUS7
	.uleb128 0x1
	.string	"yp"
	.long	0x18c
	.long	.LLST8
	.long	.LVUS8
	.uleb128 0x1
	.string	"ie"
	.long	0x1ad
	.long	.LLST9
	.long	.LVUS9
	.uleb128 0x2
	.long	0x1a6
	.long	.LLST10
	.long	.LVUS10
	.uleb128 0x2
	.long	0x1a6
	.long	.LLST10
	.long	.LVUS10
	.uleb128 0x2
	.long	0x1a6
	.long	.LLST10
	.long	.LVUS10
	.uleb128 0x2
	.long	0x1a6
	.long	.LLST10
	.long	.LVUS10
	.uleb128 0xa
	.string	"dx"
	.byte	0x1
	.byte	0x38
	.byte	0x7
	.long	0x18c
	.uleb128 0x5
	.string	"i"
	.byte	0x6
	.byte	0xb
	.long	0x1ad
	.uleb128 0x9
	.byte	0x3
	.quad	i.4
	.uleb128 0x5
	.string	"jl"
	.byte	0x17
	.byte	0x7
	.long	0x1ad
	.uleb128 0x9
	.byte	0x3
	.quad	jl.3
	.uleb128 0x5
	.string	"jr"
	.byte	0x18
	.byte	0x7
	.long	0x1ad
	.uleb128 0x9
	.byte	0x3
	.quad	jr.2
	.uleb128 0x2
	.long	0x1a6
	.long	.LLST10
	.long	.LVUS10
	.uleb128 0xb
	.long	.LASF2
	.byte	0x1
	.byte	0x3a
	.byte	0x7
	.long	0x18c
	.byte	0
	.uleb128 0x6
	.byte	0x4
	.byte	0x4
	.long	.LASF3
	.uleb128 0x4
	.long	0x18c
	.long	0x1a6
	.uleb128 0x3
	.long	0x1a6
	.long	0x172
	.byte	0
	.uleb128 0x6
	.byte	0x8
	.byte	0x5
	.long	.LASF4
	.uleb128 0x6
	.byte	0x4
	.byte	0x5
	.long	.LASF5
	.uleb128 0x4
	.long	0x18c
	.long	0x1c7
	.uleb128 0x3
	.long	0x1a6
	.long	0xf8
	.byte	0
	.uleb128 0x4
	.long	0x18c
	.long	0x1da
	.uleb128 0x3
	.long	0x1a6
	.long	0x105
	.byte	0
	.uleb128 0x4
	.long	0x18c
	.long	0x1ed
	.uleb128 0x3
	.long	0x1a6
	.long	0x112
	.byte	0
	.uleb128 0xc
	.long	0x18c
	.uleb128 0x3
	.long	0x1a6
	.long	0x11f
	.byte	0
	.byte	0
	.section	.debug_abbrev,"",@progbits
.Ldebug_abbrev0:
	.uleb128 0x1
	.uleb128 0x5
	.byte	0
	.uleb128 0x3
	.uleb128 0x8
	.uleb128 0x3a
	.uleb128 0x21
	.sleb128 1
	.uleb128 0x3b
	.uleb128 0x21
	.sleb128 3
	.uleb128 0x39
	.uleb128 0x21
	.sleb128 7
	.uleb128 0x49
	.uleb128 0x13
	.uleb128 0x2
	.uleb128 0x17
	.uleb128 0x2137
	.uleb128 0x17
	.byte	0
	.byte	0
	.uleb128 0x2
	.uleb128 0x34
	.byte	0
	.uleb128 0x49
	.uleb128 0x13
	.uleb128 0x34
	.uleb128 0x19
	.uleb128 0x2
	.uleb128 0x17
	.uleb128 0x2137
	.uleb128 0x17
	.byte	0
	.byte	0
	.uleb128 0x3
	.uleb128 0x21
	.byte	0
	.uleb128 0x49
	.uleb128 0x13
	.uleb128 0x2f
	.uleb128 0x13
	.byte	0
	.byte	0
	.uleb128 0x4
	.uleb128 0x1
	.byte	0x1
	.uleb128 0x49
	.uleb128 0x13
	.uleb128 0x1
	.uleb128 0x13
	.byte	0
	.byte	0
	.uleb128 0x5
	.uleb128 0x34
	.byte	0
	.uleb128 0x3
	.uleb128 0x8
	.uleb128 0x3a
	.uleb128 0x21
	.sleb128 1
	.uleb128 0x3b
	.uleb128 0xb
	.uleb128 0x39
	.uleb128 0xb
	.uleb128 0x49
	.uleb128 0x13
	.uleb128 0x2
	.uleb128 0x18
	.byte	0
	.byte	0
	.uleb128 0x6
	.uleb128 0x24
	.byte	0
	.uleb128 0xb
	.uleb128 0xb
	.uleb128 0x3e
	.uleb128 0xb
	.uleb128 0x3
	.uleb128 0xe
	.byte	0
	.byte	0
	.uleb128 0x7
	.uleb128 0x11
	.byte	0x1
	.uleb128 0x25
	.uleb128 0xe
	.uleb128 0x13
	.uleb128 0xb
	.uleb128 0x42
	.uleb128 0xb
	.uleb128 0x3
	.uleb128 0x1f
	.uleb128 0x1b
	.uleb128 0x1f
	.uleb128 0x11
	.uleb128 0x1
	.uleb128 0x12
	.uleb128 0x7
	.uleb128 0x10
	.uleb128 0x17
	.byte	0
	.byte	0
	.uleb128 0x8
	.uleb128 0x2e
	.byte	0x1
	.uleb128 0x3f
	.uleb128 0x19
	.uleb128 0x3
	.uleb128 0xe
	.uleb128 0x3a
	.uleb128 0xb
	.uleb128 0x3b
	.uleb128 0xb
	.uleb128 0x39
	.uleb128 0xb
	.uleb128 0x6e
	.uleb128 0xe
	.uleb128 0x11
	.uleb128 0x1
	.uleb128 0x12
	.uleb128 0x7
	.uleb128 0x40
	.uleb128 0x18
	.uleb128 0x7a
	.uleb128 0x19
	.uleb128 0x1
	.uleb128 0x13
	.byte	0
	.byte	0
	.uleb128 0x9
	.uleb128 0x5
	.byte	0
	.uleb128 0x3
	.uleb128 0x8
	.uleb128 0x3a
	.uleb128 0xb
	.uleb128 0x3b
	.uleb128 0xb
	.uleb128 0x39
	.uleb128 0xb
	.uleb128 0x49
	.uleb128 0x13
	.uleb128 0x2
	.uleb128 0x18
	.byte	0
	.byte	0
	.uleb128 0xa
	.uleb128 0x34
	.byte	0
	.uleb128 0x3
	.uleb128 0x8
	.uleb128 0x3a
	.uleb128 0xb
	.uleb128 0x3b
	.uleb128 0xb
	.uleb128 0x39
	.uleb128 0xb
	.uleb128 0x49
	.uleb128 0x13
	.byte	0
	.byte	0
	.uleb128 0xb
	.uleb128 0x34
	.byte	0
	.uleb128 0x3
	.uleb128 0xe
	.uleb128 0x3a
	.uleb128 0xb
	.uleb128 0x3b
	.uleb128 0xb
	.uleb128 0x39
	.uleb128 0xb
	.uleb128 0x49
	.uleb128 0x13
	.byte	0
	.byte	0
	.uleb128 0xc
	.uleb128 0x1
	.byte	0x1
	.uleb128 0x49
	.uleb128 0x13
	.byte	0
	.byte	0
	.byte	0
	.section	.debug_loclists,"",@progbits
	.long	.Ldebug_loc3-.Ldebug_loc2
.Ldebug_loc2:
	.value	0x5
	.byte	0x8
	.byte	0
	.long	0
.Ldebug_loc0:
.LVUS0:
	.uleb128 0
	.uleb128 .LVU39
	.uleb128 .LVU39
	.uleb128 .LVU54
	.uleb128 .LVU54
	.uleb128 .LVU58
	.uleb128 .LVU58
	.uleb128 .LVU64
	.uleb128 .LVU64
	.uleb128 .LVU65
	.uleb128 .LVU65
	.uleb128 .LVU68
	.uleb128 .LVU68
	.uleb128 .LVU74
	.uleb128 .LVU74
	.uleb128 .LVU82
	.uleb128 .LVU82
	.uleb128 .LVU86
	.uleb128 .LVU86
	.uleb128 .LVU87
	.uleb128 .LVU87
	.uleb128 .LVU91
	.uleb128 .LVU91
	.uleb128 .LVU92
	.uleb128 .LVU92
	.uleb128 .LVU93
	.uleb128 .LVU93
	.uleb128 .LVU94
	.uleb128 .LVU94
	.uleb128 .LVU98
	.uleb128 .LVU98
	.uleb128 0
.LLST0:
	.byte	0x4
	.uleb128 .LVL0-.Ltext0
	.uleb128 .LVL7-.Ltext0
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL7-.Ltext0
	.uleb128 .LVL11-.Ltext0
	.uleb128 0x2
	.byte	0x7d
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL11-.Ltext0
	.uleb128 .LVL12-.Ltext0
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL12-.Ltext0
	.uleb128 .LVL15-.Ltext0
	.uleb128 0x2
	.byte	0x7d
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL15-.Ltext0
	.uleb128 .LVL16-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x55
	.byte	0x4
	.uleb128 .LVL16-.Ltext0
	.uleb128 .LVL17-.Ltext0
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL17-.Ltext0
	.uleb128 .LVL19-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x55
	.byte	0x4
	.uleb128 .LVL19-.Ltext0
	.uleb128 .LVL22-.Ltext0
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL22-.Ltext0
	.uleb128 .LVL26-.Ltext0
	.uleb128 0x2
	.byte	0x7d
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL26-.Ltext0
	.uleb128 .LVL27-.Ltext0
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL27-.Ltext0
	.uleb128 .LVL30-.Ltext0
	.uleb128 0x2
	.byte	0x7d
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL30-.Ltext0
	.uleb128 .LVL31-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x55
	.byte	0x4
	.uleb128 .LVL31-.Ltext0
	.uleb128 .LVL32-.Ltext0
	.uleb128 0x2
	.byte	0x7d
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL32-.Ltext0
	.uleb128 .LVL33-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x55
	.byte	0x4
	.uleb128 .LVL33-.Ltext0
	.uleb128 .LVL37-.Ltext0
	.uleb128 0x2
	.byte	0x7d
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL37-.Ltext0
	.uleb128 .LFE0-.Ltext0
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.byte	0
.LVUS1:
	.uleb128 0
	.uleb128 .LVU39
	.uleb128 .LVU39
	.uleb128 .LVU51
	.uleb128 .LVU51
	.uleb128 .LVU58
	.uleb128 .LVU58
	.uleb128 .LVU65
	.uleb128 .LVU65
	.uleb128 .LVU68
	.uleb128 .LVU68
	.uleb128 .LVU74
	.uleb128 .LVU74
	.uleb128 .LVU83
	.uleb128 .LVU83
	.uleb128 .LVU86
	.uleb128 .LVU86
	.uleb128 .LVU87
	.uleb128 .LVU87
	.uleb128 .LVU95
	.uleb128 .LVU95
	.uleb128 0
.LLST1:
	.byte	0x4
	.uleb128 .LVL0-.Ltext0
	.uleb128 .LVL7-.Ltext0
	.uleb128 0x2
	.byte	0x74
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL7-.Ltext0
	.uleb128 .LVL8-.Ltext0
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL8-.Ltext0
	.uleb128 .LVL12-.Ltext0
	.uleb128 0x2
	.byte	0x74
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL12-.Ltext0
	.uleb128 .LVL16-.Ltext0
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL16-.Ltext0
	.uleb128 .LVL17-.Ltext0
	.uleb128 0x2
	.byte	0x74
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL17-.Ltext0
	.uleb128 .LVL19-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x54
	.byte	0x4
	.uleb128 .LVL19-.Ltext0
	.uleb128 .LVL23-.Ltext0
	.uleb128 0x2
	.byte	0x74
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL23-.Ltext0
	.uleb128 .LVL26-.Ltext0
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL26-.Ltext0
	.uleb128 .LVL27-.Ltext0
	.uleb128 0x2
	.byte	0x74
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL27-.Ltext0
	.uleb128 .LVL34-.Ltext0
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL34-.Ltext0
	.uleb128 .LFE0-.Ltext0
	.uleb128 0x2
	.byte	0x74
	.sleb128 0
	.byte	0
.LVUS2:
	.uleb128 0
	.uleb128 .LVU2
	.uleb128 .LVU2
	.uleb128 .LVU4
	.uleb128 .LVU4
	.uleb128 0
.LLST2:
	.byte	0x4
	.uleb128 .LVL0-.Ltext0
	.uleb128 .LVL1-.Ltext0
	.uleb128 0x2
	.byte	0x71
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL1-.Ltext0
	.uleb128 .LVL2-.Ltext0
	.uleb128 0x2
	.byte	0x70
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL2-.Ltext0
	.uleb128 .LFE0-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x51
	.byte	0
.LVUS3:
	.uleb128 0
	.uleb128 .LVU7
	.uleb128 .LVU7
	.uleb128 .LVU31
	.uleb128 .LVU31
	.uleb128 .LVU35
	.uleb128 .LVU35
	.uleb128 .LVU39
	.uleb128 .LVU39
	.uleb128 .LVU65
	.uleb128 .LVU65
	.uleb128 .LVU68
	.uleb128 .LVU68
	.uleb128 .LVU74
	.uleb128 .LVU74
	.uleb128 .LVU79
	.uleb128 .LVU79
	.uleb128 .LVU86
	.uleb128 .LVU86
	.uleb128 .LVU87
	.uleb128 .LVU87
	.uleb128 0
.LLST3:
	.byte	0x4
	.uleb128 .LVL0-.Ltext0
	.uleb128 .LVL4-.Ltext0
	.uleb128 0x2
	.byte	0x72
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL4-.Ltext0
	.uleb128 .LVL5-.Ltext0
	.uleb128 0x2
	.byte	0x71
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL5-.Ltext0
	.uleb128 .LVL6-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x52
	.byte	0x4
	.uleb128 .LVL6-.Ltext0
	.uleb128 .LVL7-.Ltext0
	.uleb128 0x2
	.byte	0x71
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL7-.Ltext0
	.uleb128 .LVL16-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x52
	.byte	0x4
	.uleb128 .LVL16-.Ltext0
	.uleb128 .LVL17-.Ltext0
	.uleb128 0x2
	.byte	0x71
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL17-.Ltext0
	.uleb128 .LVL19-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x52
	.byte	0x4
	.uleb128 .LVL19-.Ltext0
	.uleb128 .LVL20-.Ltext0
	.uleb128 0x2
	.byte	0x71
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL20-.Ltext0
	.uleb128 .LVL26-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x52
	.byte	0x4
	.uleb128 .LVL26-.Ltext0
	.uleb128 .LVL27-.Ltext0
	.uleb128 0x2
	.byte	0x71
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL27-.Ltext0
	.uleb128 .LFE0-.Ltext0
	.uleb128 0x3
	.byte	0xa3
	.uleb128 0x1
	.byte	0x52
	.byte	0
.LVUS4:
	.uleb128 0
	.uleb128 .LVU39
	.uleb128 .LVU39
	.uleb128 .LVU53
	.uleb128 .LVU53
	.uleb128 .LVU58
	.uleb128 .LVU58
	.uleb128 .LVU60
	.uleb128 .LVU60
	.uleb128 .LVU85
	.uleb128 .LVU85
	.uleb128 .LVU86
	.uleb128 .LVU86
	.uleb128 .LVU87
	.uleb128 .LVU87
	.uleb128 .LVU89
	.uleb128 .LVU89
	.uleb128 .LVU94
	.uleb128 .LVU94
	.uleb128 .LVU97
	.uleb128 .LVU97
	.uleb128 0
.LLST4:
	.byte	0x4
	.uleb128 .LVL0-.Ltext0
	.uleb128 .LVL7-.Ltext0
	.uleb128 0x2
	.byte	0x78
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL7-.Ltext0
	.uleb128 .LVL10-.Ltext0
	.uleb128 0x2
	.byte	0x79
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL10-.Ltext0
	.uleb128 .LVL12-.Ltext0
	.uleb128 0x2
	.byte	0x78
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL12-.Ltext0
	.uleb128 .LVL14-.Ltext0
	.uleb128 0x2
	.byte	0x79
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL14-.Ltext0
	.uleb128 .LVL25-.Ltext0
	.uleb128 0x2
	.byte	0x78
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL25-.Ltext0
	.uleb128 .LVL26-.Ltext0
	.uleb128 0x2
	.byte	0x79
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL26-.Ltext0
	.uleb128 .LVL27-.Ltext0
	.uleb128 0x2
	.byte	0x78
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL27-.Ltext0
	.uleb128 .LVL29-.Ltext0
	.uleb128 0x2
	.byte	0x79
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL29-.Ltext0
	.uleb128 .LVL33-.Ltext0
	.uleb128 0x2
	.byte	0x78
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL33-.Ltext0
	.uleb128 .LVL36-.Ltext0
	.uleb128 0x2
	.byte	0x79
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL36-.Ltext0
	.uleb128 .LFE0-.Ltext0
	.uleb128 0x2
	.byte	0x78
	.sleb128 0
	.byte	0
.LVUS5:
	.uleb128 0
	.uleb128 .LVU39
	.uleb128 .LVU39
	.uleb128 .LVU52
	.uleb128 .LVU52
	.uleb128 .LVU54
	.uleb128 .LVU54
	.uleb128 .LVU58
	.uleb128 .LVU58
	.uleb128 .LVU59
	.uleb128 .LVU59
	.uleb128 .LVU65
	.uleb128 .LVU65
	.uleb128 .LVU84
	.uleb128 .LVU84
	.uleb128 .LVU86
	.uleb128 .LVU86
	.uleb128 .LVU87
	.uleb128 .LVU87
	.uleb128 .LVU88
	.uleb128 .LVU88
	.uleb128 .LVU94
	.uleb128 .LVU94
	.uleb128 .LVU96
	.uleb128 .LVU96
	.uleb128 .LVU100
	.uleb128 .LVU100
	.uleb128 0
.LLST5:
	.byte	0x4
	.uleb128 .LVL0-.Ltext0
	.uleb128 .LVL7-.Ltext0
	.uleb128 0x2
	.byte	0x79
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL7-.Ltext0
	.uleb128 .LVL9-.Ltext0
	.uleb128 0x2
	.byte	0x78
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL9-.Ltext0
	.uleb128 .LVL11-.Ltext0
	.uleb128 0x2
	.byte	0x7b
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL11-.Ltext0
	.uleb128 .LVL12-.Ltext0
	.uleb128 0x2
	.byte	0x79
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL12-.Ltext0
	.uleb128 .LVL13-.Ltext0
	.uleb128 0x2
	.byte	0x78
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL13-.Ltext0
	.uleb128 .LVL16-.Ltext0
	.uleb128 0x2
	.byte	0x70
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL16-.Ltext0
	.uleb128 .LVL24-.Ltext0
	.uleb128 0x2
	.byte	0x79
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL24-.Ltext0
	.uleb128 .LVL26-.Ltext0
	.uleb128 0x2
	.byte	0x74
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL26-.Ltext0
	.uleb128 .LVL27-.Ltext0
	.uleb128 0x2
	.byte	0x79
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL27-.Ltext0
	.uleb128 .LVL28-.Ltext0
	.uleb128 0x2
	.byte	0x78
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL28-.Ltext0
	.uleb128 .LVL33-.Ltext0
	.uleb128 0x2
	.byte	0x73
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL33-.Ltext0
	.uleb128 .LVL35-.Ltext0
	.uleb128 0x2
	.byte	0x78
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL35-.Ltext0
	.uleb128 .LVL38-.Ltext0
	.uleb128 0x2
	.byte	0x70
	.sleb128 0
	.byte	0x4
	.uleb128 .LVL38-.Ltext0
	.uleb128 .LFE0-.Ltext0
	.uleb128 0x2
	.byte	0x79
	.sleb128 0
	.byte	0
.LVUS6:
	.uleb128 0
	.uleb128 .LVU73
	.uleb128 .LVU73
	.uleb128 .LVU74
	.uleb128 .LVU74
	.uleb128 0
.LLST6:
	.byte	0x4
	.uleb128 .LVL0-.Ltext0
	.uleb128 .LVL18-.Ltext0
	.uleb128 0x3
	.byte	0x91
	.sleb128 8
	.byte	0x6
	.byte	0x4
	.uleb128 .LVL18-.Ltext0
	.uleb128 .LVL19-.Ltext0
	.uleb128 0x3
	.byte	0x77
	.sleb128 16
	.byte	0x6
	.byte	0x4
	.uleb128 .LVL19-.Ltext0
	.uleb128 .LFE0-.Ltext0
	.uleb128 0x3
	.byte	0x91
	.sleb128 8
	.byte	0x6
	.byte	0
.LVUS7:
	.uleb128 0
	.uleb128 .LVU73
	.uleb128 .LVU73
	.uleb128 .LVU74
	.uleb128 .LVU74
	.uleb128 0
.LLST7:
	.byte	0x4
	.uleb128 .LVL0-.Ltext0
	.uleb128 .LVL18-.Ltext0
	.uleb128 0x3
	.byte	0x91
	.sleb128 16
	.byte	0x6
	.byte	0x4
	.uleb128 .LVL18-.Ltext0
	.uleb128 .LVL19-.Ltext0
	.uleb128 0x3
	.byte	0x77
	.sleb128 24
	.byte	0x6
	.byte	0x4
	.uleb128 .LVL19-.Ltext0
	.uleb128 .LFE0-.Ltext0
	.uleb128 0x3
	.byte	0x91
	.sleb128 16
	.byte	0x6
	.byte	0
.LVUS8:
	.uleb128 0
	.uleb128 .LVU73
	.uleb128 .LVU73
	.uleb128 .LVU74
	.uleb128 .LVU74
	.uleb128 0
.LLST8:
	.byte	0x4
	.uleb128 .LVL0-.Ltext0
	.uleb128 .LVL18-.Ltext0
	.uleb128 0x3
	.byte	0x91
	.sleb128 24
	.byte	0x6
	.byte	0x4
	.uleb128 .LVL18-.Ltext0
	.uleb128 .LVL19-.Ltext0
	.uleb128 0x3
	.byte	0x77
	.sleb128 32
	.byte	0x6
	.byte	0x4
	.uleb128 .LVL19-.Ltext0
	.uleb128 .LFE0-.Ltext0
	.uleb128 0x3
	.byte	0x91
	.sleb128 24
	.byte	0x6
	.byte	0
.LVUS9:
	.uleb128 0
	.uleb128 .LVU73
	.uleb128 .LVU73
	.uleb128 .LVU74
	.uleb128 .LVU74
	.uleb128 0
.LLST9:
	.byte	0x4
	.uleb128 .LVL0-.Ltext0
	.uleb128 .LVL18-.Ltext0
	.uleb128 0x3
	.byte	0x91
	.sleb128 32
	.byte	0x6
	.byte	0x4
	.uleb128 .LVL18-.Ltext0
	.uleb128 .LVL19-.Ltext0
	.uleb128 0x3
	.byte	0x77
	.sleb128 40
	.byte	0x6
	.byte	0x4
	.uleb128 .LVL19-.Ltext0
	.uleb128 .LFE0-.Ltext0
	.uleb128 0x3
	.byte	0x91
	.sleb128 32
	.byte	0x6
	.byte	0
.LVUS10:
	.uleb128 .LVU5
	.uleb128 .LVU31
	.uleb128 .LVU35
	.uleb128 .LVU39
	.uleb128 .LVU65
	.uleb128 .LVU68
	.uleb128 .LVU74
	.uleb128 .LVU81
	.uleb128 .LVU86
	.uleb128 .LVU87
.LLST10:
	.byte	0x4
	.uleb128 .LVL3-.Ltext0
	.uleb128 .LVL5-.Ltext0
	.uleb128 0x1
	.byte	0x5b
	.byte	0x4
	.uleb128 .LVL6-.Ltext0
	.uleb128 .LVL7-.Ltext0
	.uleb128 0x1
	.byte	0x5b
	.byte	0x4
	.uleb128 .LVL16-.Ltext0
	.uleb128 .LVL17-.Ltext0
	.uleb128 0x1
	.byte	0x5b
	.byte	0x4
	.uleb128 .LVL19-.Ltext0
	.uleb128 .LVL21-.Ltext0
	.uleb128 0x1
	.byte	0x5b
	.byte	0x4
	.uleb128 .LVL26-.Ltext0
	.uleb128 .LVL27-.Ltext0
	.uleb128 0x1
	.byte	0x5b
	.byte	0
.Ldebug_loc3:
	.section	.debug_aranges,"",@progbits
	.long	0x2c
	.value	0x2
	.long	.Ldebug_info0
	.byte	0x8
	.byte	0
	.value	0
	.value	0
	.quad	.Ltext0
	.quad	.Letext0-.Ltext0
	.quad	0
	.quad	0
	.section	.debug_line,"",@progbits
.Ldebug_line0:
	.section	.debug_str,"MS",@progbits,1
.LASF3:
	.string	"real(kind=4)"
.LASF2:
	.string	"ynew"
.LASF4:
	.string	"integer(kind=8)"
.LASF7:
	.string	"trouble"
.LASF5:
	.string	"integer(kind=4)"
.LASF6:
	.ascii	"GNU Fortran2008 16.2.1 20261122 -ffixed-form -mfpmath=sse -m"
	.ascii	"arch=x86-64 -g -O1 -std=legacy -ffp-contract=off -fno-fast-m"
	.ascii	"a"
	.string	"th -fno-tree-vectorize -fno-automatic -finit-local-zero -ffixed-line-length-none -frecord-marker=4 -fno-omit-frame-pointer -fPIC -fintrinsic-modules-path /usr/lib/gcc/x86_64-pc-linux-gnu/16/finclude -fpre-include=/usr/include/finclude/math-vector-fortran.h"
.LASF8:
	.string	"trouble_"
	.section	.debug_line_str,"MS",@progbits,1
.LASF1:
	.string	"/home/dangling/Documents/PrivateRepos/SPARC-to-x86-assembly"
.LASF0:
	.string	"/tmp/fresh/trouble_sub.f"
	.ident	"GCC: (GNU) 16.2.1 20261122"
	.section	.note.GNU-stack,"",@progbits
