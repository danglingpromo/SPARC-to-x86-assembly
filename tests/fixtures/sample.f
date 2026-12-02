! sample.f - synthetic SAXPY-style test loop resembling the kind of F77 code
! whose deltas we are chasing.  A = A + X*S
      SUBROUTINE SAXPY(N, S, X, A)
      INTEGER N, I
      DOUBLE PRECISION S, X(*), A(*)
      DO 10 I = 1, N
        A(I) = A(I) + X(I)*S
   10 CONTINUE
      RETURN
      END