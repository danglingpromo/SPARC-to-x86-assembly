
L1:
	fmuld %f0, %f2, %f4
L2:
	faddd %f4, %f6, %f8
	ba L2
	nop
	ba L1
	nop
