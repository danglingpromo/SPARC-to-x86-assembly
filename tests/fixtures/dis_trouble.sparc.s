.disassembly
.text
trouble_:
0x00000000:       9de3bfa0   save       %sp, -96, %sp
0x00000004:       a10c2001   sll        %l0, 1, %l0
0x00000008:       c2000000   ld         [%o0], %f0
0x0000000c:       c4012000   ld         [%o4], %g2
0x00000010:       a18c2001   fadds      %f0, %f1, %f2
0x00000014:       81c7e008   ret
0x00000018:       91e82000   restore    %sp, %g0, %sp
