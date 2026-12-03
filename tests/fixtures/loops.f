C     Loop and GOTO heavy: the control-flow shapes an F77 routine actually has.
C     Written for the numeric probe, which must survive a back-edge and an
C     arithmetic IF without special-casing them.
C
C     The accumulation is deliberately order-dependent. Summing a decreasing
C     series in a loop is the classic case where an optimiser may reassociate
C     unless told not to, so a driver that calls this with the same inputs on
C     two machines is a real test of the flag set -- not just of the compiler.
C
      SUBROUTINE LOOPSUM(N, S, ACC, CNT, FLAG)
C     ACC = sum over i of S(i) * (1/i), accumulated in a GOTO loop.
      INTEGER N, I, CNT, FLAG
      REAL S(*), ACC, T
C
      ACC = 0.0
      CNT = 0
      FLAG = 0
      I = 1
C
C     A GOTO loop rather than DO: F77 code in the wild uses both, and a
C     back-edge written this way exercises the loop detector's branch path.
  10  IF (I .GT. N) GOTO 40
      T = S(I) * (1.0 / I)
      ACC = ACC + T
      CNT = CNT + 1
C     A contribution below the accumulator's ulp is silently lost. That is
C     correct IEEE behaviour and it is order-sensitive, which makes it a good
C     thing for the probe to reproduce exactly.
      IF (T .GT. 1.0E-7) FLAG = FLAG + 1
      I = I + 1
      GOTO 10
C
C     An arithmetic IF: three-way branch on the sign of the result.
  40  IF (ACC - 1.0) 50, 60, 70
  50  FLAG = -FLAG
      RETURN
  60  FLAG = FLAG * 2
      RETURN
  70  CONTINUE
      RETURN
      END

      SUBROUTINE HORNER(N, X, A, Y)
C     Polynomial evaluation: a single back-edge with one FP op per iteration.
C     This is the loop the assembly comparison nominally looks for.
      INTEGER N, I
      REAL X, A(*), Y
      Y = A(N)
      I = N - 1
  10  IF (I .LT. 1) GOTO 20
      Y = Y * X + A(I)
      I = I - 1
      GOTO 10
  20  CONTINUE
      RETURN
      END

      SUBROUTINE NEWTON(N, X0, R)
C     Newton iteration for a square root, with an early exit on convergence.
C     Two distinct back-edges, so it exercises the strict single-back-edge
C     rule rather than the heuristic fallback.
      INTEGER N, I
      REAL X0, R, PREV
      R = X0
      IF (R .LE. 0.0) RETURN
  10  CONTINUE
      PREV = R
      R = 0.5 * (R + X0 / R)
      IF (ABS(R - PREV) .LE. 1.0E-7) GOTO 20
      I = I + 1
      IF (I .LT. N) GOTO 10
  20  CONTINUE
      RETURN
      END