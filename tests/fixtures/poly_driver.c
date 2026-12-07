/* Calls poly_ with two doubles that differ by one ulp, so a contracted
   multiply-add is visible in the printed result. */
#include <stdio.h>
#include <string.h>

extern double poly_(double *, double *, double *);

int main(void)
{
    unsigned long long ab = 0x3FF0000000000001ULL; /* 1 + 2^-52 */
    unsigned long long bb = 0x3FEFFFFFFFFFFFFFULL; /* 1 - 2^-52 */
    double a, b, c = -1.0;

    memcpy(&a, &ab, 8);
    memcpy(&b, &bb, 8);
    printf("%.20g\n", poly_(&a, &b, &c));
    return 0;
}
