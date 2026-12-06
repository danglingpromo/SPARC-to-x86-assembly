#include <math.h>
double loop_sum(const double *x, int n, double s) {
    double a = 0.0;
    for (int i = 0; i < n; i++) a = a + x[i]*s;
    return a;
}
double with_tc(double v) { return exp(v) + sin(v); }
double leaf(double a) { return a * 2.0 + 1.0; }
