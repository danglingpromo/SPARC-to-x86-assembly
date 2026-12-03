.disassembly
.section .text
sample_:
0x00000000:       9de3bfa0   save       %sp, -112, %sp
0x00000004:       c2002008   ld         [%fp + 8], %f0
0x00000008:       c400200c   ld         [%fp + 12], %f2
0x0000000c:       a18c0001   fmuls      %f0, %f2, %f2
0x00000010:       a58c0002   fadds      %f2, %f4, %f2
0x00000014:       40bffffc   b          0x00000004
0x00000018:       01000000   nop
0x0000001c:       81c7e008   ret
0x00000020:       91e82000   restore    %sp, %g0, %sp
