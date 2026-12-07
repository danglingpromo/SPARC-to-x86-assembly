/* Driver for drift.f. The loop count comes from argv so the test decides it,
   not this file. Prints the raw bits of each result, then the values. */
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern void accum_(int *, float *, float *);
extern double itermap_(int *, double *, double *, double *);
extern double verlet_(int *, double *, double *);

static uint64_t bits(double d)
{
    uint64_t u;
    memcpy(&u, &d, 8);
    return u;
}

int main(int argc, char **argv)
{
    int n = argc > 1 ? atoi(argv[1]) : 1;
    if (n < 1) {
        fprintf(stderr, "loop count must be positive\n");
        return 2;
    }

    float *x = malloc((size_t)n * sizeof *x);
    if (x == NULL) {
        fprintf(stderr, "out of memory\n");
        return 2;
    }
    for (int i = 0; i < n; i++)
        x[i] = 1.0f / (float)(i + 1);

    float s = 0.0f;
    accum_(&n, x, &s);

    double a = 0.9999, b = 0.5001, x0 = 0.3;
    double im = itermap_(&n, &a, &b, &x0);

    double d0 = 0.25, dt = 0.25;
    double v = verlet_(&n, &d0, &dt);

    printf("%016llx %016llx %016llx\n",
           (unsigned long long)bits((double)s),
           (unsigned long long)bits(im),
           (unsigned long long)bits(v));
    printf("%.17g %.17g %.17g\n", (double)s, im, v);

    free(x);
    return 0;
}
