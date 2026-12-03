! SPARC reference, captured as objdump -d output.
!
! NOTE: the target machine cannot produce this format -- Solaris has no objdump.
! The real reference there comes from `dis`, which prints `0x00000000: 9de3bfa0
! mnemonic operands` instead. See fixtures/dis.sparc.s for that, and test_dis.py
! for the end-to-end path. This file is kept because objdump output is what the
! development machine can generate from sparc64-linux-gnu-gfortran, and the
! parser must handle both.
!
! Format the parser must handle: address, raw instruction bytes, mnemonic.
!
!     0:   9d e3 bf a0     save  %sp, -96, %sp
!
! and it must not confuse the address "0:" with a numeric label, nor the first
! byte "9d" with the mnemonic.

s.o:     file format elf32-sparc


Disassembly of section .text:

00000000 <saxpy_>:
   0:   9d e3 bf a0     save  %sp, -96, %sp
   4:   2f 00 00 00     sethi  %hi(0), %l7
   8:   40 00 00 00     call  8 <saxpy_+0x8>
   c:   ae 05 e0 00     add  %l7, 0, %l7        ! 0 <saxpy_>
  10:   c8 06 00 00     ld  [ %i0 ], %g4
  14:   03 00 00 00     sethi  %hi(0), %g1
  18:   82 18 60 00     xor  %g1, 0, %g1
  1c:   c2 05 c0 01     ld  [ %l7 + %g1 ], %g1
  20:   84 10 20 01     mov  1, %g2
  24:   80 a1 20 00     cmp  %g4, 0
  28:   04 40 00 14     ble,pn   %icc, 78 <saxpy_+0x78>
  2c:   c4 20 40 00     st  %g2, [ %g1 ]
  30:   d9 1e 40 00     ldd  [ %i1 ], %f12
  34:   82 10 20 00     clr  %g1
  38:   84 10 20 00     clr  %g2
  3c:   d1 1e 80 01     ldd  [ %i2 + %g1 ], %f8
  40:   91 a3 09 48     fmuld  %f12, %f8, %f8
  44:   d5 1e c0 01     ldd  [ %i3 + %g1 ], %f10
  48:   91 a2 88 48     faddd  %f10, %f8, %f8
  4c:   d1 3e c0 01     std  %f8, [ %i3 + %g1 ]
  50:   86 10 00 02     mov  %g2, %g3
  54:   84 00 a0 01     inc  %g2
  58:   80 a0 80 04     cmp  %g2, %g4
  5c:   12 4f ff f8     bne  %icc, 3c <saxpy_+0x3c>
  60:   82 00 60 08     add  %g1, 8, %g1
  64:   03 00 00 00     sethi  %hi(0), %g1
  68:   82 18 60 00     xor  %g1, 0, %g1
  6c:   ee 05 c0 01     ld  [ %l7 + %g1 ], %l7
  70:   86 00 e0 02     add  %g3, 2, %g3
  74:   c6 25 c0 00     st  %g3, [ %l7 ]
  78:   81 cf e0 08     return  %i7 + 8
  7c:   01 00 00 00     nop

Disassembly of section .text.__sparc_get_pc_thunk.l7:

00000000 <__sparc_get_pc_thunk.l7>:
   0:   81 c3 e0 08     retl
   4:   ae 03 c0 17     add  %o7, %l7, %l7