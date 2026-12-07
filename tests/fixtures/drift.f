      SUBROUTINE ACCUM(N, X, S)
C     single-precision accumulation: the classic drift case
      INTEGER N, I
      REAL X(*), S
      S = 0.0
      DO 10 I = 1, N
        S = S + X(I)
   10 CONTINUE
      RETURN
      END

      DOUBLE PRECISION FUNCTION ITERMAP(N, A, B, X0)
C     x <- x*a + b : multiplies then adds, contracts to FMA, compounds
      INTEGER N, I
      DOUBLE PRECISION A, B, X, X0
      X = X0
      DO 10 I = 1, N
        X = X*A + B
   10 CONTINUE
      ITERMAP = X
      END

      DOUBLE PRECISION FUNCTION VERLET(N, D0, DT)
C     x <- x - d*dt : subtractive, no FMA, should agree everywhere
      INTEGER N, I
      DOUBLE PRECISION D0, DT, X
      X = 1.0D0
      DO 10 I = 1, N
        X = X - D0*DT
   10 CONTINUE
      VERLET = X
      END
