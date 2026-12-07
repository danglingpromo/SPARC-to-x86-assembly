
main:
        mulsd   %xmm2, %xmm0
.L2:
        mulsd   %xmm2, %xmm0
        addsd   %xmm1, %xmm0
        subl    $1, %eax
        jne     .L2
        ret
