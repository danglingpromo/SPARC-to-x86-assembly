C*****A caller of TROUBLE that keeps its globals in the shared include.
C*****The include is the real one from the target tree: a COMMON block with a
C*****continuation line, a comment, and a REAL*4 declaration.
      SUBROUTINE USEGLOB( X, XT, N, K, A, B, C, D, Y, YP, IE )
      INCLUDE 'trouble_sub.inc'
      DIMENSION A(N), B(N), C(N), D(N), XT(N)
      OKAY123 = X
      OKAY234 = XT(1)
      OKAY345(1) = Y
      CALL TROUBLE( X, XT, N, K, A, B, C, D, Y, YP, IE )
      RETURN
      END
