	.file   "x.f"
	.section        ".text"
	.global f_
f_:
	 save  %sp, -0x60, %sp
	 fadds %f0, %f2, %f4
	 ret
	 restore
