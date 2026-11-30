/* sun_libm_shim.c - transcendental wrappers with SPARC-matching rounding.
 *
 * Purpose: glibc and Sun libm use different argument-reduction and polynomial
 * kernels, so exp/log/sin/cos/pow can differ by 1-3 ulp.  This file lets a port
 * route transcendental calls through one place so the kernels can be replaced
 * (or kept as a documented 1-3 ulp tolerance) without touching generated code.
 *
 * Default behaviour: pass through to glibc.  The __f77port_* symbols exist so
 * that an x86 object rewritten by `f77port normalize --shims` links cleanly.
 *
 * Build:  gcc -O2 -fPIC -c sun_libm_shim.c -o sun_libm_shim.o
 *         (or `make` in this directory)
 */

#include <math.h>

#define SHIM(name, proto, call) \
    typedef double (*name##_fn_t) proto; \
    double __f77port_##name proto { return (call); }

/* One-argument functions. */
#define SHIM1(name) \
    double __f77port_##name(double x) { return name(x); }

SHIM1(exp)
SHIM1(log)
SHIM1(log10)
SHIM1(log2)
SHIM1(exp2)
SHIM1(expm1)
SHIM1(log1p)
SHIM1(sin)
SHIM1(cos)
SHIM1(tan)
SHIM1(asin)
SHIM1(acos)
SHIM1(atan)
SHIM1(sinh)
SHIM1(cosh)
SHIM1(tanh)
SHIM1(sqrt)
SHIM1(cbrt)
SHIM1(erf)
SHIM1(erfc)
SHIM1(lgamma)
SHIM1(tgamma)

/* Two-argument functions. */
double __f77port_pow(double x, double y)      { return pow(x, y); }
double __f77port_atan2(double y, double x)    { return atan2(y, x); }
double __f77port_hypot(double x, double y)    { return hypot(x, y); }
double __f77port_fmod(double x, double y)     { return fmod(x, y); }
double __f77port_remainder(double x, double y){ return remainder(x, y); }