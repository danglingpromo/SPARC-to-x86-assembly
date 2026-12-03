C*****This came from a SPARC machine
C*
      SUBROUTINE TROUBLE( X, XT, N, K, A, B, C, D, Y, YP, IE )
C*****
      DIMENSION A(N), B(N), C(N), D(N), XT(N)
      DATA I / 1 /
      IF(I.GT.N) I=N/2
      IF ( K ) 10, 10, 160
  10  IF ( X - XT(1) ) 20, 50, 60
  20  IF ( ABS( (X-XT(1)) / (X+XT(1)) ) - 1.E-5 ) 50, 50, 30
   30 CONTINUE
  40  FORMAT (/,42H INDEPENDENT VARIABLE X OUT OF RANGE.  X =,E15.6,//,9
     1H  X TABLE,/,(E15.6))
      IE = 1
      GO TO 310
  50  I = 1
      GO TO 240
  60  IF ( X - XT(N) ) 90, 80, 70
  70  IF ( ABS( (X-XT(N)) / (X+XT(N)) ) - 1.E-5 ) 80, 80, 320
  80  I = N - 1
      GO TO 273
  90  IE= 1
      JL = 1
      JR = N
 100  IF ( X - XT(I) ) 110, 240, 140
 110  JR = I - IE
      IF ( X - XT(JR) ) 120, 130, 260
 120  I = ( JR + JL ) / 2
      GO TO 100
 130  I = JR
      GO TO 240
 140  JL = I + IE
      IF ( X - XT(JL) ) 270, 150, 120
 150  I = JL
      GO TO 240
 160  IF ( X - XT(1) ) 170, 50, 20
 170  IF ( X - XT(N) ) 70, 80, 180
 180  IE = -1
      JR = 1
      JL = N
      GO TO 100
 240  Y = A(I)
      YP = B(I)
      GO TO 275
 260  I = JR - K
      GO TO 273
 270  I = I - K
 273  YP = X - XT(I)
      Y = (( D(I)*YP + C(I) ) * YP + B(I) ) * YP + A(I)
      YP = ( (D(I) + D(I) + D(I) ) * YP + C(I) + C(I) ) * YP +B(I)
 275  IE = 0
 280  RETURN
  310 Y=B(1)*(X-XT(1))+A(1)
      YP=B(1)
      RETURN
  320 DX=XT(N)-XT(N-1)
      YP=B(N-1)+2.*C(N-1)*DX+D(N-1)*3.*DX*DX
      YNEW=(( D(N-1)*DX+C(N-1) )*DX+B(N-1) )*DX+A(N-1)
      Y=YP*(X-XT(N))+YNEW
      IE = 2
      RETURN
      END