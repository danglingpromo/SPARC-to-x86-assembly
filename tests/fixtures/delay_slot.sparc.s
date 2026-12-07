
main:
        fmuld   %f8, %f12, %f8
.L2:
        fmuld   %f8, %f12, %f8
        addcc   %g1, -1, %g1
        bne,pt  %icc, .L2
         faddd  %f8, %f10, %f8
        ret
        nop
