	.file	"s.f"
	.text
.Ltext0:
	.file 0 "/home/dangling/Documents/PrivateRepos/SPARC-to-x86-assembly" "/tmp/pytest-of-dangling/pytest-84/test_compiled_asm_is_kept_for_0/s.f"
	.globl	s_
	.type	s_, @function
s_:
.LVL0:
.LFB0:
	.file 1 "/tmp/pytest-of-dangling/pytest-84/test_compiled_asm_is_kept_for_0/s.f"
	.loc 1 1 7 view -0
	.cfi_startproc
	.loc 1 3 17 view .LVU1
	stmxcsr	-8(%rsp)
	movl	-8(%rsp), %eax
	andl	$-57409, %eax
	movl	%eax, -4(%rsp)
	ldmxcsr	-4(%rsp)
	movss	(%rdi), %xmm0
	addss	%xmm0, %xmm0
	movss	%xmm0, (%rsi)
	.loc 1 4 9 view .LVU2
	ldmxcsr	-8(%rsp)
	ret
	.cfi_endproc
.LFE0:
	.size	s_, .-s_
.Letext0:
	.section	.debug_info,"",@progbits
.Ldebug_info0:
	.long	0x67
	.value	0x5
	.byte	0x1
	.byte	0x8
	.long	.Ldebug_abbrev0
	.uleb128 0x2
	.long	.LASF2
	.byte	0x23
	.byte	0x2
	.long	.LASF0
	.long	.LASF1
	.quad	.Ltext0
	.quad	.Letext0-.Ltext0
	.long	.Ldebug_line0
	.uleb128 0x3
	.string	"s"
	.byte	0x1
	.byte	0x1
	.byte	0x7
	.string	"s_"
	.quad	.LFB0
	.quad	.LFE0-.LFB0
	.uleb128 0x1
	.byte	0x9c
	.long	0x63
	.uleb128 0x1
	.string	"a"
	.long	0x63
	.uleb128 0x2
	.byte	0x75
	.sleb128 0
	.uleb128 0x1
	.string	"b"
	.long	0x63
	.uleb128 0x2
	.byte	0x74
	.sleb128 0
	.byte	0
	.uleb128 0x4
	.byte	0x4
	.byte	0x4
	.long	.LASF3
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
	.sleb128 1
	.uleb128 0x39
	.uleb128 0x21
	.sleb128 7
	.uleb128 0x49
	.uleb128 0x13
	.uleb128 0x2
	.uleb128 0x18
	.byte	0
	.byte	0
	.uleb128 0x2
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
	.uleb128 0x3
	.uleb128 0x2e
	.byte	0x1
	.uleb128 0x3f
	.uleb128 0x19
	.uleb128 0x3
	.uleb128 0x8
	.uleb128 0x3a
	.uleb128 0xb
	.uleb128 0x3b
	.uleb128 0xb
	.uleb128 0x39
	.uleb128 0xb
	.uleb128 0x6e
	.uleb128 0x8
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
	.uleb128 0x4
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
	.byte	0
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
.LASF2:
	.ascii	"GNU Fortran2008 16.2.1 20261122 -ffixed-form -mfpmath=sse -m"
	.ascii	"arch=x86-64 -g -O1 -std=legacy -ffp-contract=off -fno-fast-m"
	.ascii	"a"
	.string	"th -fno-tree-vectorize -fno-automatic -finit-local-zero -ffixed-line-length-none -frecord-marker=4 -fno-omit-frame-pointer -fPIC -fintrinsic-modules-path /usr/lib/gcc/x86_64-pc-linux-gnu/16/finclude -fpre-include=/usr/include/finclude/math-vector-fortran.h"
.LASF3:
	.string	"real(kind=4)"
	.section	.debug_line_str,"MS",@progbits,1
.LASF1:
	.string	"/home/dangling/Documents/PrivateRepos/SPARC-to-x86-assembly"
.LASF0:
	.string	"/tmp/pytest-of-dangling/pytest-84/test_compiled_asm_is_kept_for_0/s.f"
	.ident	"GCC: (GNU) 16.2.1 20261122"
	.section	.note.GNU-stack,"",@progbits
