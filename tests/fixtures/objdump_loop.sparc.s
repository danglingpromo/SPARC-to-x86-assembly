00000000 <f_>:
   0:   9d e3 bf a0     save  %sp, -96, %sp
   4:   91 a3 09 48     fmuld  %f12, %f8, %f8
   8:   91 a2 88 48     faddd  %f10, %f8, %f8
   c:   12 4f ff fe     bne  %icc, 4 <f_+0x4>
  10:   82 00 60 08     add  %g1, 8, %g1
  14:   81 cf e0 08     return  %i7 + 8
