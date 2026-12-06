#include <stdio.h>
#include <string.h>
#include <stdint.h>
extern double loop_sum(const double*, int, double);
extern double with_tc(double);
extern double leaf(double);
int main(void) {
    double x[4] = {1,2,3,4};
    printf("%.17g\n", loop_sum(x,4,0.5));
    printf("%.17g\n", leaf(3.0));
    printf("%.17g\n", with_tc(1.0));
    /* Compare by bits: main() runs with the default MXCSR, but a floating
       comparison of a denormal against 0.0 is the thing under test. */
    volatile double t = 1e-310;
    double d[1] = {t};
    double den = loop_sum(d,1,1.0);
    uint64_t bits; memcpy(&bits, &den, sizeof bits);
    int is_den = ((bits >> 52) & 0x7ff) == 0 && (bits & ((1ULL<<52)-1)) != 0;
    printf("%d\n", is_den);
    return 0;
}
