// Measures the error, in ulp, of the floating-point math functions of MIPP on the target it is compiled for.
//
// - float32: every one of the 2^32 inputs (or one input out of --f32-stride) for the functions of one argument,
//   compared with the function computed in double precision (the double result is not rounded to float: the error
//   of a correctly rounded float result is at most 0.5 ulp).
// - float64: a sample of the inputs (random bit patterns, so every binade, plus uniform values in the core range of
//   the function, plus the special values), compared with MPFR at 192 bits.
// - Functions of two arguments (atan2, hypot, pow, copysign, xorsign, ldexp): samples in both types.
//
// The same inputs are given to the C library (libm) of the platform, to compare, and to its vectorized version when the
// platform has one (libmvec of glibc, vForce of Accelerate on macOS), for the approximated functions it provides.
//
// With --speed, the program measures instead the time per element of the approximated functions, on one thread: MIPP,
// a scalar loop on the C library, and the vectorized C library when the platform has one (libmvec of glibc, vForce of
// Accelerate on macOS).
// See tests/ulp/README.md for the build and the output.

#include <mipp/cpp/fun/loadu.hpp>
#include <mipp/cpp/fun/storeu.hpp>

#include <mipp/cpp/fun/abs.hpp>
#include <mipp/cpp/fun/acos.hpp>
#include <mipp/cpp/fun/acosh.hpp>
#include <mipp/cpp/fun/asin.hpp>
#include <mipp/cpp/fun/asinh.hpp>
#include <mipp/cpp/fun/atan.hpp>
#include <mipp/cpp/fun/atan2.hpp>
#include <mipp/cpp/fun/atanh.hpp>
#include <mipp/cpp/fun/cbrt.hpp>
#include <mipp/cpp/fun/ceil.hpp>
#include <mipp/cpp/fun/copysign.hpp>
#include <mipp/cpp/fun/cos.hpp>
#include <mipp/cpp/fun/cosh.hpp>
#include <mipp/cpp/fun/erf.hpp>
#include <mipp/cpp/fun/exp.hpp>
#include <mipp/cpp/fun/expm1.hpp>
#include <mipp/cpp/fun/floor.hpp>
#include <mipp/cpp/fun/frexp.hpp>
#include <mipp/cpp/fun/getexp.hpp>
#include <mipp/cpp/fun/hypot.hpp>
#include <mipp/cpp/fun/ldexp.hpp>
#include <mipp/cpp/fun/log.hpp>
#include <mipp/cpp/fun/log10.hpp>
#include <mipp/cpp/fun/log1p.hpp>
#include <mipp/cpp/fun/log2.hpp>
#include <mipp/cpp/fun/neg.hpp>
#include <mipp/cpp/fun/pow.hpp>
#include <mipp/cpp/fun/pow2.hpp>
#include <mipp/cpp/fun/rcp.hpp>
#include <mipp/cpp/fun/round.hpp>
#include <mipp/cpp/fun/roundeven.hpp>
#include <mipp/cpp/fun/rsqrt.hpp>
#include <mipp/cpp/fun/sin.hpp>
#include <mipp/cpp/fun/sinh.hpp>
#include <mipp/cpp/fun/sqrt.hpp>
#include <mipp/cpp/fun/tan.hpp>
#include <mipp/cpp/fun/tanh.hpp>
#include <mipp/cpp/fun/trunc.hpp>
#include <mipp/cpp/fun/xorsign.hpp>
#include <mipp/cpp/fun/mul.hpp>

// float64 reference: MPFR when its header is found (or ULP_NO_MPFR is not defined), otherwise the long double functions
// of the C library (64-bit significand on x86, 113 bits on AArch64 and RISC-V Linux; no float64 when long double is double)
#if !defined(ULP_NO_MPFR) && defined(__has_include)
#if __has_include(<mpfr.h>)
#define ULP_MPFR 1
#include <mpfr.h>
#endif
#endif

// Vectorized C library (--speed): looked up at run time, so that a function missing from the installed version is
// only skipped. ULP_NO_VECLIB leaves it out.
#if !defined(ULP_NO_VECLIB) && defined(__GLIBC__) && (defined(__x86_64__) || defined(__aarch64__))
#define ULP_LIBMVEC 1
#include <dlfcn.h>
#include <gnu/libc-version.h>
#if defined(__ARM_FEATURE_SVE)
#include <arm_sve.h>
#endif
#elif !defined(ULP_NO_VECLIB) && defined(__APPLE__)
#define ULP_VFORCE 1
#include <dlfcn.h>
#endif

#include <algorithm>
#include <atomic>
#include <cfloat>
#include <chrono>
#include <cinttypes>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <limits>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#ifndef ULP_COMMIT
#define ULP_COMMIT "unknown"
#endif
#ifndef ULP_FLAGS
#define ULP_FLAGS "unknown"
#endif

namespace {

constexpr size_t CHUNK = 4096; // inputs per work item, a multiple of every register size
#if defined(ULP_MPFR)
constexpr mpfr_prec_t PREC = 192;
#endif
constexpr int MAX_EXAMPLES = 6;

// ------------------------------------------------------------------------------------------------------------------
// Bits
// ------------------------------------------------------------------------------------------------------------------

template <class T> struct Bits;
template <> struct Bits<float>  { using U = uint32_t; using I = int32_t; };
template <> struct Bits<double> { using U = uint64_t; using I = int64_t; };

template <class T> T from_bits(typename Bits<T>::U u) { T x; std::memcpy(&x, &u, sizeof(x)); return x; }
template <class T> typename Bits<T>::U to_bits(T x) { typename Bits<T>::U u; std::memcpy(&u, &x, sizeof(u)); return u; }

struct Rng { // splitmix64: one deterministic stream per work item
    uint64_t s;
    explicit Rng(uint64_t seed) : s(seed * 0x9E3779B97F4A7C15ull + 0x632BE59BD9B4E019ull) {}
    uint64_t next() { uint64_t z = (s += 0x9E3779B97F4A7C15ull); z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull;
                      z = (z ^ (z >> 27)) * 0x94D049BB133111EBull; return z ^ (z >> 31); }
    double uniform(double lo, double hi) { return lo + (hi - lo) * ((next() >> 11) * 0x1p-53); }
};

// ------------------------------------------------------------------------------------------------------------------
// References: float32 in double precision (namespace R), float64 with MPFR (namespace M)
// ------------------------------------------------------------------------------------------------------------------

namespace R {
#define ULP_STD1(NAME, FN) inline float NAME(float x) { return std::FN(x); } inline double NAME(double x) { return std::FN(x); }
ULP_STD1(abs, fabs) ULP_STD1(acos, acos) ULP_STD1(acosh, acosh) ULP_STD1(asin, asin) ULP_STD1(asinh, asinh)
ULP_STD1(atan, atan) ULP_STD1(atanh, atanh) ULP_STD1(cbrt, cbrt) ULP_STD1(ceil, ceil) ULP_STD1(cos, cos)
ULP_STD1(cosh, cosh) ULP_STD1(erf, erf) ULP_STD1(exp, exp) ULP_STD1(expm1, expm1) ULP_STD1(floor, floor)
ULP_STD1(getexp, logb) ULP_STD1(log, log) ULP_STD1(log10, log10) ULP_STD1(log1p, log1p) ULP_STD1(log2, log2)
ULP_STD1(pow2, exp2) ULP_STD1(round, round) ULP_STD1(roundeven, nearbyint) ULP_STD1(sin, sin) ULP_STD1(sinh, sinh)
ULP_STD1(sqrt, sqrt) ULP_STD1(tan, tan) ULP_STD1(tanh, tanh) ULP_STD1(trunc, trunc)
#undef ULP_STD1
inline float  neg(float x)  { return -x; }
inline double neg(double x) { return -x; }
inline float  rcp(float x)  { return 1.f / x; }
inline double rcp(double x) { return 1.0 / x; }
inline float  rsqrt(float x)  { return 1.f / std::sqrt(x); }
inline double rsqrt(double x) { return 1.0 / std::sqrt(x); }
#define ULP_STD2(NAME, FN) inline float NAME(float x, float y) { return std::FN(x, y); } \
                           inline double NAME(double x, double y) { return std::FN(x, y); }
ULP_STD2(atan2, atan2) ULP_STD2(hypot, hypot) ULP_STD2(pow, pow) ULP_STD2(copysign, copysign)
#undef ULP_STD2
template <class T> T xorsign(T x, T y) { // x with its sign flipped where y is negative
    return from_bits<T>(to_bits(x) ^ (to_bits(y) & ((typename Bits<T>::U)1 << (sizeof(T) * 8 - 1))));
}
} // namespace R

#if defined(ULP_MPFR)
namespace M {
using F1 = int (*)(mpfr_ptr, mpfr_srcptr);
using F2 = int (*)(mpfr_ptr, mpfr_srcptr, mpfr_srcptr);
#define ULP_MP1(NAME, FN) inline int NAME(mpfr_ptr r, mpfr_srcptr x) { return FN(r, x, MPFR_RNDN); }
ULP_MP1(abs, mpfr_abs) ULP_MP1(acos, mpfr_acos) ULP_MP1(acosh, mpfr_acosh) ULP_MP1(asin, mpfr_asin)
ULP_MP1(asinh, mpfr_asinh) ULP_MP1(atan, mpfr_atan) ULP_MP1(atanh, mpfr_atanh) ULP_MP1(cbrt, mpfr_cbrt)
ULP_MP1(cos, mpfr_cos) ULP_MP1(cosh, mpfr_cosh) ULP_MP1(erf, mpfr_erf) ULP_MP1(exp, mpfr_exp)
ULP_MP1(expm1, mpfr_expm1) ULP_MP1(log, mpfr_log) ULP_MP1(log10, mpfr_log10) ULP_MP1(log1p, mpfr_log1p)
ULP_MP1(log2, mpfr_log2) ULP_MP1(neg, mpfr_neg) ULP_MP1(pow2, mpfr_exp2)
ULP_MP1(sin, mpfr_sin) ULP_MP1(sinh, mpfr_sinh) ULP_MP1(sqrt, mpfr_sqrt) ULP_MP1(tan, mpfr_tan)
ULP_MP1(tanh, mpfr_tanh)
#undef ULP_MP1
inline int ceil(mpfr_ptr r, mpfr_srcptr x)      { return mpfr_ceil(r, x); }
inline int floor(mpfr_ptr r, mpfr_srcptr x)     { return mpfr_floor(r, x); }
inline int round(mpfr_ptr r, mpfr_srcptr x)     { return mpfr_round(r, x); }
inline int roundeven(mpfr_ptr r, mpfr_srcptr x) { return mpfr_rint(r, x, MPFR_RNDN); }
inline int trunc(mpfr_ptr r, mpfr_srcptr x)     { return mpfr_trunc(r, x); }
inline int rcp(mpfr_ptr r, mpfr_srcptr x)       { return mpfr_ui_div(r, 1, x, MPFR_RNDN); }
inline int rsqrt(mpfr_ptr r, mpfr_srcptr x) { // IEEE 754: rSqrt(+-0) = +-inf (MPFR gives +inf for -0)
    if (mpfr_zero_p(x)) { mpfr_set_inf(r, mpfr_signbit(x) ? -1 : 1); return 0; }
    return mpfr_rec_sqrt(r, x, MPFR_RNDN);
}
inline int getexp(mpfr_ptr r, mpfr_srcptr x)    { return mpfr_set_d(r, std::logb(mpfr_get_d(x, MPFR_RNDN)), MPFR_RNDN); }
inline int atan2(mpfr_ptr r, mpfr_srcptr y, mpfr_srcptr x)    { return mpfr_atan2(r, y, x, MPFR_RNDN); }
inline int hypot(mpfr_ptr r, mpfr_srcptr x, mpfr_srcptr y)    { return mpfr_hypot(r, x, y, MPFR_RNDN); }
inline int pow(mpfr_ptr r, mpfr_srcptr x, mpfr_srcptr y)      { return mpfr_pow(r, x, y, MPFR_RNDN); }
inline int copysign(mpfr_ptr r, mpfr_srcptr x, mpfr_srcptr y) { return mpfr_copysign(r, x, y, MPFR_RNDN); }
inline int xorsign(mpfr_ptr r, mpfr_srcptr x, mpfr_srcptr y) {
    return mpfr_set_d(r, R::xorsign(mpfr_get_d(x, MPFR_RNDN), mpfr_get_d(y, MPFR_RNDN)), MPFR_RNDN);
}
} // namespace M
#define ULP_MP(F) M::F
#else
namespace M { using F1 = void*; using F2 = void*; }
#define ULP_MP(F) nullptr
#endif

namespace RL { // float64 reference without MPFR
using LD = long double;
#define ULP_LD1(NAME, FN) inline LD NAME(LD x) { return std::FN(x); }
ULP_LD1(abs, fabs) ULP_LD1(acos, acos) ULP_LD1(acosh, acosh) ULP_LD1(asin, asin) ULP_LD1(asinh, asinh)
ULP_LD1(atan, atan) ULP_LD1(atanh, atanh) ULP_LD1(cbrt, cbrt) ULP_LD1(ceil, ceil) ULP_LD1(cos, cos)
ULP_LD1(cosh, cosh) ULP_LD1(erf, erf) ULP_LD1(exp, exp) ULP_LD1(expm1, expm1) ULP_LD1(floor, floor)
ULP_LD1(getexp, logb) ULP_LD1(log, log) ULP_LD1(log10, log10) ULP_LD1(log1p, log1p) ULP_LD1(log2, log2)
ULP_LD1(pow2, exp2) ULP_LD1(round, round) ULP_LD1(roundeven, nearbyint) ULP_LD1(sin, sin) ULP_LD1(sinh, sinh)
ULP_LD1(sqrt, sqrt) ULP_LD1(tan, tan) ULP_LD1(tanh, tanh) ULP_LD1(trunc, trunc)
#undef ULP_LD1
inline LD neg(LD x) { return -x; }
inline LD rcp(LD x) { return 1.0L / x; }
inline LD rsqrt(LD x) { return 1.0L / std::sqrt(x); }
#define ULP_LD2(NAME, FN) inline LD NAME(LD x, LD y) { return std::FN(x, y); }
ULP_LD2(atan2, atan2) ULP_LD2(hypot, hypot) ULP_LD2(pow, pow) ULP_LD2(copysign, copysign)
#undef ULP_LD2
inline LD xorsign(LD x, LD y) { return (LD)R::xorsign((double)x, (double)y); }
} // namespace RL

// ------------------------------------------------------------------------------------------------------------------
// MIPP kernels (LMUL = 1, unmasked)
// ------------------------------------------------------------------------------------------------------------------

#define ULP_K1(NAME) template <class T> void k_##NAME(const T* x, const T*, T* y, size_t n) { \
    const size_t N = mipp::N<T>(); \
    for (size_t i = 0; i < n; i += N) mipp::storeu(y + i, mipp::NAME(mipp::loadu<T>(x + i))); }
#define ULP_K2(NAME) template <class T> void k_##NAME(const T* x, const T* x2, T* y, size_t n) { \
    const size_t N = mipp::N<T>(); \
    for (size_t i = 0; i < n; i += N) mipp::storeu(y + i, mipp::NAME(mipp::loadu<T>(x + i), mipp::loadu<T>(x2 + i))); }
ULP_K1(abs) ULP_K1(acos) ULP_K1(acosh) ULP_K1(asin) ULP_K1(asinh) ULP_K1(atan) ULP_K1(atanh) ULP_K1(cbrt) ULP_K1(ceil)
ULP_K1(cos) ULP_K1(cosh) ULP_K1(erf) ULP_K1(exp) ULP_K1(expm1) ULP_K1(floor) ULP_K1(getexp) ULP_K1(log) ULP_K1(log10)
ULP_K1(log1p) ULP_K1(log2) ULP_K1(neg) ULP_K1(pow2) ULP_K1(rcp) ULP_K1(round) ULP_K1(roundeven) ULP_K1(rsqrt)
ULP_K1(sin) ULP_K1(sinh) ULP_K1(sqrt) ULP_K1(tan) ULP_K1(tanh) ULP_K1(trunc)
ULP_K2(atan2) ULP_K2(hypot) ULP_K2(pow) ULP_K2(copysign) ULP_K2(xorsign)
#undef ULP_K1
#undef ULP_K2

// ldexp: the second operand is an integer register; x2 holds the exponents, stored as T
template <class T> void k_ldexp(const T* x, const T* x2, T* y, size_t n) {
    using I = typename Bits<T>::I;
    const size_t N = mipp::N<T>();
    std::vector<I> e(N);
    for (size_t i = 0; i < n; i += N) {
        for (size_t j = 0; j < N; j++) e[j] = (I)x2[i + j];
        mipp::storeu(y + i, mipp::ldexp(mipp::loadu<T>(x + i), mipp::loadu<I>(e.data())));
    }
}
template <class T> T libm_ldexp(T x, T e) { return std::ldexp(x, (int)e); }

// frexp: checked separately (two outputs, compared bit for bit)
template <class T> void k_frexp(const T* x, T* m, typename Bits<T>::I* e, size_t n) {
    using I = typename Bits<T>::I;
    const size_t N = mipp::N<T>();
    for (size_t i = 0; i < n; i += N) {
        mipp::vd<I> ve;
        mipp::storeu(m + i, mipp::frexp(mipp::loadu<T>(x + i), ve));
        mipp::storeu(e + i, ve);
    }
}

// ------------------------------------------------------------------------------------------------------------------
// Speed: scalar loops on the C library, one call per element (the compiler must not vectorize them)
// ------------------------------------------------------------------------------------------------------------------

#if defined(__clang__)
#define ULP_NOVEC_FN
#define ULP_NOVEC_LOOP _Pragma("clang loop vectorize(disable) interleave(disable)")
#elif defined(__GNUC__)
#define ULP_NOVEC_FN __attribute__((optimize("no-tree-vectorize")))
#define ULP_NOVEC_LOOP
#else
#define ULP_NOVEC_FN
#define ULP_NOVEC_LOOP
#endif

#define ULP_L1(NAME) template <class T> ULP_NOVEC_FN void l_##NAME(const T* x, const T*, T* y, size_t n) { \
    ULP_NOVEC_LOOP for (size_t i = 0; i < n; i++) y[i] = R::NAME(x[i]); }
#define ULP_L2(NAME) template <class T> ULP_NOVEC_FN void l_##NAME(const T* x, const T* x2, T* y, size_t n) { \
    ULP_NOVEC_LOOP for (size_t i = 0; i < n; i++) y[i] = R::NAME(x[i], x2[i]); }
ULP_L1(abs) ULP_L1(acos) ULP_L1(acosh) ULP_L1(asin) ULP_L1(asinh) ULP_L1(atan) ULP_L1(atanh) ULP_L1(cbrt) ULP_L1(ceil)
ULP_L1(cos) ULP_L1(cosh) ULP_L1(erf) ULP_L1(exp) ULP_L1(expm1) ULP_L1(floor) ULP_L1(getexp) ULP_L1(log) ULP_L1(log10)
ULP_L1(log1p) ULP_L1(log2) ULP_L1(neg) ULP_L1(pow2) ULP_L1(rcp) ULP_L1(round) ULP_L1(roundeven) ULP_L1(rsqrt)
ULP_L1(sin) ULP_L1(sinh) ULP_L1(sqrt) ULP_L1(tan) ULP_L1(tanh) ULP_L1(trunc)
ULP_L2(atan2) ULP_L2(hypot) ULP_L2(pow) ULP_L2(copysign) ULP_L2(xorsign)
#undef ULP_L1
#undef ULP_L2

// ------------------------------------------------------------------------------------------------------------------
// Speed: vectorized C library, with registers of the size of the registers of MIPP
// ------------------------------------------------------------------------------------------------------------------

#if defined(ULP_LIBMVEC) || defined(ULP_VFORCE)
// Name of the function in the C library
std::string c_name(const char* name) { return std::strcmp(name, "pow2") == 0 ? "exp2" : name; }
#endif

#if defined(ULP_LIBMVEC)
// libmvec: one function per ISA and register size, named by the vector function ABI (_ZGV<isa>N<lanes>v_<name>, or
// _ZGVsMxv_<name> for SVE, which takes the predicate as last argument)
std::string veclib_name() { return std::string("libmvec (glibc ") + gnu_get_libc_version() + ")"; }
void* veclib_handle() { static void* h = dlopen("libmvec.so.1", RTLD_NOW); return h; }

#if defined(__ARM_FEATURE_SVE)
std::string veclib_symbol(const char* name, int arity, bool f32) {
    return std::string("_ZGVsMx") + (arity == 1 ? "v_" : "vv_") + c_name(name) + (f32 ? "f" : "");
}
inline svbool_t sve_all(float)  { return svptrue_b32(); }
inline svbool_t sve_all(double) { return svptrue_b64(); }
template <class T> void veclib_call(void* sym, const char*, int arity, const T* x, const T* x2, T* y, size_t n) {
    const svbool_t pg = sve_all(T());
    const size_t N = sizeof(T) == 4 ? svcntw() : svcntd();
    using V = decltype(svld1(pg, x));
    if (arity == 1) {
        const auto f = reinterpret_cast<V (*)(V, svbool_t)>(sym);
        for (size_t i = 0; i < n; i += N) svst1(pg, y + i, f(svld1(pg, x + i), pg));
    } else {
        const auto f = reinterpret_cast<V (*)(V, V, svbool_t)>(sym);
        for (size_t i = 0; i < n; i += N) svst1(pg, y + i, f(svld1(pg, x + i), svld1(pg, x2 + i), pg));
    }
}
#else
#if defined(__AVX512F__)
#define ULP_VBYTES 64
#define ULP_VISA "e"
#elif defined(__AVX2__)
#define ULP_VBYTES 32
#define ULP_VISA "d"
#elif defined(__AVX__)
#define ULP_VBYTES 32
#define ULP_VISA "c"
#elif defined(__x86_64__)
#define ULP_VBYTES 16
#define ULP_VISA "b"
#else // AArch64, Advanced SIMD
#define ULP_VBYTES 16
#define ULP_VISA "n"
#endif
std::string veclib_symbol(const char* name, int arity, bool f32) {
    return std::string("_ZGV" ULP_VISA "N") + std::to_string(ULP_VBYTES / (f32 ? 4 : 8)) + (arity == 1 ? "v_" : "vv_") +
           c_name(name) + (f32 ? "f" : "");
}
// vectors of the compiler: passed in the registers as the types of the intrinsics
template <class T> struct VecOf;
template <> struct VecOf<float>  { typedef float  V __attribute__((vector_size(ULP_VBYTES))); };
template <> struct VecOf<double> { typedef double V __attribute__((vector_size(ULP_VBYTES))); };
template <class T> void veclib_call(void* sym, const char*, int arity, const T* x, const T* x2, T* y, size_t n) {
    using V = typename VecOf<T>::V;
    const size_t N = sizeof(V) / sizeof(T);
    if (arity == 1) {
        const auto f = reinterpret_cast<V (*)(V)>(sym);
        for (size_t i = 0; i < n; i += N) { V a; std::memcpy(&a, x + i, sizeof(V)); a = f(a); std::memcpy(y + i, &a, sizeof(V)); }
    } else {
        const auto f = reinterpret_cast<V (*)(V, V)>(sym);
        for (size_t i = 0; i < n; i += N) {
            V a, b; std::memcpy(&a, x + i, sizeof(V)); std::memcpy(&b, x2 + i, sizeof(V));
            a = f(a, b); std::memcpy(y + i, &a, sizeof(V));
        }
    }
}
#endif

#elif defined(ULP_VFORCE)
// vForce: functions on arrays, vv<name>(y, x, &n); the functions of two arguments take the second operand first
// (vvpow(z, y, x, &n) is x^y), except atan2
std::string veclib_name() { return "vForce (Accelerate)"; }
void* veclib_handle() {
    static void* h = dlopen("/System/Library/Frameworks/Accelerate.framework/Accelerate", RTLD_NOW);
    return h;
}
std::string veclib_symbol(const char* name, int, bool f32) { return "vv" + c_name(name) + (f32 ? "f" : ""); }
template <class T> void veclib_call(void* sym, const char* name, int arity, const T* x, const T* x2, T* y, size_t n) {
    const int ni = (int)n;
    if (arity == 1) reinterpret_cast<void (*)(T*, const T*, const int*)>(sym)(y, x, &ni);
    else if (std::strcmp(name, "atan2") == 0) reinterpret_cast<void (*)(T*, const T*, const T*, const int*)>(sym)(y, x, x2, &ni);
    else reinterpret_cast<void (*)(T*, const T*, const T*, const int*)>(sym)(y, x2, x, &ni);
}

#else
std::string veclib_name() { return ""; }
template <class T> void veclib_call(void*, const char*, int, const T*, const T*, T*, size_t) {}
#endif

// The function of the vectorized C library, or nullptr
void* veclib_lookup(const char* name, int arity, bool f32) {
#if defined(ULP_LIBMVEC) || defined(ULP_VFORCE)
    return veclib_handle() ? dlsym(veclib_handle(), veclib_symbol(name, arity, f32).c_str()) : nullptr;
#else
    (void)name; (void)arity; (void)f32;
    return nullptr;
#endif
}

// ------------------------------------------------------------------------------------------------------------------
// Error of one result
// ------------------------------------------------------------------------------------------------------------------

enum class Cls { OK, NAN_MISMATCH, INF_MISMATCH, ZERO_SIGN };

struct Err { double ulp; Cls cls; bool normal; };

// Reference in double for a float32 result
Err err_f32(float got, double r) {
    if (std::isnan(r)) return {0, std::isnan(got) ? Cls::OK : Cls::NAN_MISMATCH, true};
    if (std::isnan(got)) return {0, Cls::NAN_MISMATCH, true};
    const float rf = (float)r;
    if (std::isinf(rf) || std::isinf(got)) return {0, got == rf ? Cls::OK : Cls::INF_MISMATCH, true};
    if (r == 0 && got == 0) return {0, std::signbit(r) == std::signbit(got) ? Cls::OK : Cls::ZERO_SIGN, true};
    const bool normal = std::fabs(r) >= FLT_MIN;
    const double u = normal ? std::ldexp(1.0, std::ilogb(r) - 23) : 0x1p-149;
    return {std::fabs((double)got - r) / u, Cls::OK, normal};
}

#if !defined(ULP_MPFR)
// Reference in long double for a float64 result
Err err_f64_ld(double got, long double r) {
    if (std::isnan(r)) return {0, std::isnan(got) ? Cls::OK : Cls::NAN_MISMATCH, true};
    if (std::isnan(got)) return {0, Cls::NAN_MISMATCH, true};
    const double rd = (double)r;
    if (std::isinf(rd) || std::isinf(got)) return {0, got == rd ? Cls::OK : Cls::INF_MISMATCH, true};
    if (r == 0 && got == 0) return {0, std::signbit(r) == std::signbit(got) ? Cls::OK : Cls::ZERO_SIGN, true};
    const bool normal = std::fabs(r) >= (long double)DBL_MIN;
    const long double u = normal ? std::ldexp(1.0L, std::ilogb(r) - 52) : 0x1p-1074L;
    return {(double)(std::fabs((long double)got - r) / u), Cls::OK, normal};
}
#endif

#if defined(ULP_MPFR)
// Reference in MPFR for a float64 result; d is a scratch variable
Err err_f64(double got, mpfr_srcptr r, mpfr_ptr d) {
    if (mpfr_nan_p(r)) return {0, std::isnan(got) ? Cls::OK : Cls::NAN_MISMATCH, true};
    if (std::isnan(got)) return {0, Cls::NAN_MISMATCH, true};
    const double rd = mpfr_get_d(r, MPFR_RNDN);
    if (std::isinf(rd) || std::isinf(got)) return {0, got == rd ? Cls::OK : Cls::INF_MISMATCH, true};
    if (mpfr_zero_p(r) && got == 0) return {0, mpfr_signbit(r) == std::signbit(got) ? Cls::OK : Cls::ZERO_SIGN, true};
    long e = mpfr_zero_p(r) ? -1074 : (long)mpfr_get_exp(r) - 1 - 52; // |r| in [2^(exp-1), 2^exp)
    const bool normal = e >= -1022 - 52;
    if (e < -1074) e = -1074;
    mpfr_set_d(d, got, MPFR_RNDN);
    mpfr_sub(d, d, r, MPFR_RNDN);
    mpfr_abs(d, d, MPFR_RNDN);
    mpfr_mul_2si(d, d, -e, MPFR_RNDN);
    return {mpfr_get_d(d, MPFR_RNDN), Cls::OK, normal};
}
#endif

// ------------------------------------------------------------------------------------------------------------------
// Statistics
// ------------------------------------------------------------------------------------------------------------------

struct Example { double x, x2, got, ref; double ulp; };

struct Stats {
    uint64_t n = 0;
    double max_ulp = 0, max_ulp_normal = 0, sum_ulp = 0;
    uint64_t hist[5] = {}; // <= 0.5, <= 1, <= 2, <= 4, > 4
    uint64_t nan_mismatch = 0, inf_mismatch = 0, zero_sign = 0;
    uint64_t subnormal_input = 0, subnormal_mismatch = 0; // inputs with a subnormal (flushed to zero by NEON of ARMv7)
    Example worst{0, 0, 0, 0, -1};
    Example worst_normal{0, 0, 0, 0, -1};
    std::vector<Example> special; // first mismatches on NaN, infinity or the sign of zero

    // sub_in: an input is subnormal; its errors are left out of max_ulp_normal and its mismatches counted apart
    void add(Err e, double x, double x2, double got, double ref, bool sub_in = false) {
        n++;
        if (sub_in) {
            subnormal_input++;
            e.normal = false;
            if (e.cls != Cls::OK) { subnormal_mismatch++; return; }
        }
        switch (e.cls) {
            case Cls::NAN_MISMATCH: nan_mismatch++; break;
            case Cls::INF_MISMATCH: inf_mismatch++; break;
            case Cls::ZERO_SIGN:    zero_sign++;    break;
            case Cls::OK: break;
        }
        if (e.cls != Cls::OK) {
            if ((int)special.size() < MAX_EXAMPLES) special.push_back({x, x2, got, ref, 0});
            return;
        }
        sum_ulp += e.ulp;
        hist[e.ulp <= 0.5 ? 0 : e.ulp <= 1 ? 1 : e.ulp <= 2 ? 2 : e.ulp <= 4 ? 3 : 4]++;
        if (e.normal && e.ulp > max_ulp_normal) { max_ulp_normal = e.ulp; worst_normal = {x, x2, got, ref, e.ulp}; }
        if (e.ulp > max_ulp) { max_ulp = e.ulp; worst = {x, x2, got, ref, e.ulp}; }
    }
    void merge(const Stats& o) {
        n += o.n; sum_ulp += o.sum_ulp;
        for (int i = 0; i < 5; i++) hist[i] += o.hist[i];
        nan_mismatch += o.nan_mismatch; inf_mismatch += o.inf_mismatch; zero_sign += o.zero_sign;
        subnormal_input += o.subnormal_input; subnormal_mismatch += o.subnormal_mismatch;
        if (o.max_ulp_normal > max_ulp_normal) { max_ulp_normal = o.max_ulp_normal; worst_normal = o.worst_normal; }
        if (o.max_ulp > max_ulp || worst.ulp < 0) { max_ulp = std::max(max_ulp, o.max_ulp); if (o.worst.ulp >= worst.ulp) worst = o.worst; }
        for (const auto& s : o.special) if ((int)special.size() < MAX_EXAMPLES) special.push_back(s);
    }
    uint64_t mismatches() const { return nan_mismatch + inf_mismatch + zero_sign; }
};

// ------------------------------------------------------------------------------------------------------------------
// Functions
// ------------------------------------------------------------------------------------------------------------------

template <class T> using Kernel = void (*)(const T*, const T*, T*, size_t);

enum class Kind { APPROX, EXACT, ESTIMATE }; // ESTIMATE: rcp / rsqrt, approximate by design

struct Func {
    const char* name;
    int arity;
    Kind kind;
    Kernel<float> k32; Kernel<double> k64;
    float (*libm1_32)(float);     double (*libm1_64)(double);
    float (*libm2_32)(float, float); double (*libm2_64)(double, double);
    M::F1 mp1; M::F2 mp2;
    long double (*ld1)(long double); long double (*ld2)(long double, long double);
    double lo, hi;   // core range of the first argument (uniform samples)
    double lo2, hi2; // core range of the second argument
    Kernel<float> l32; Kernel<double> l64; // scalar loops on the C library (speed)
};

#define F1(NAME, KIND, LO, HI) { #NAME, 1, Kind::KIND, k_##NAME<float>, k_##NAME<double>, \
    [](float x) { return R::NAME(x); }, [](double x) { return R::NAME(x); }, nullptr, nullptr, ULP_MP(NAME), nullptr, \
    [](long double x) { return RL::NAME(x); }, nullptr, LO, HI, 0, 0, l_##NAME<float>, l_##NAME<double> }
#define F2(NAME, KIND, LO, HI, LO2, HI2) { #NAME, 2, Kind::KIND, k_##NAME<float>, k_##NAME<double>, nullptr, nullptr, \
    [](float x, float y) { return R::NAME(x, y); }, [](double x, double y) { return R::NAME(x, y); }, \
    nullptr, ULP_MP(NAME), nullptr, [](long double x, long double y) { return RL::NAME(x, y); }, LO, HI, LO2, HI2, \
    l_##NAME<float>, l_##NAME<double> }

const Func FUNCS[] = {
    F1(exp,       APPROX,   -745,   710),
    F1(expm1,     APPROX,    -40,   710),
    F1(pow2,      APPROX,  -1075,  1024),
    F1(log,       APPROX,      0,    10),
    F1(log2,      APPROX,      0,    10),
    F1(log10,     APPROX,      0,    10),
    F1(log1p,     APPROX,     -1,    10),
    F1(sin,       APPROX,    -10,    10),
    F1(cos,       APPROX,    -10,    10),
    F1(tan,       APPROX,    -10,    10),
    F1(asin,      APPROX,     -1,     1),
    F1(acos,      APPROX,     -1,     1),
    F1(atan,      APPROX,    -10,    10),
    F1(sinh,      APPROX,    -20,    20),
    F1(cosh,      APPROX,    -20,    20),
    F1(tanh,      APPROX,    -20,    20),
    F1(asinh,     APPROX,    -10,    10),
    F1(acosh,     APPROX,      1,    10),
    F1(atanh,     APPROX,     -1,     1),
    F1(cbrt,      APPROX,    -10,    10),
    F1(erf,       APPROX,     -6,     6),
    F1(sqrt,      APPROX,      0,    10),
    F1(rcp,       ESTIMATE,  -10,    10),
    F1(rsqrt,     ESTIMATE,    0,    10),
    F1(abs,       EXACT,     -10,    10),
    F1(neg,       EXACT,     -10,    10),
    F1(floor,     EXACT,     -10,    10),
    F1(ceil,      EXACT,     -10,    10),
    F1(trunc,     EXACT,     -10,    10),
    F1(round,     EXACT,     -10,    10),
    F1(roundeven, EXACT,     -10,    10),
    F1(getexp,    EXACT,     -10,    10),
    F2(atan2,     APPROX,    -10,    10,   -10,  10),
    F2(hypot,     APPROX,    -10,    10,   -10,  10),
    F2(pow,       APPROX,      0,    10,   -50,  50),
    F2(copysign,  EXACT,     -10,    10,   -10,  10),
    F2(xorsign,   EXACT,     -10,    10,   -10,  10),
    {"ldexp", 2, Kind::EXACT, k_ldexp<float>, k_ldexp<double>, nullptr, nullptr, libm_ldexp<float>, libm_ldexp<double>,
     nullptr,
#if defined(ULP_MPFR)
     [](mpfr_ptr r, mpfr_srcptr x, mpfr_srcptr e) { return mpfr_mul_2si(r, x, mpfr_get_si(e, MPFR_RNDN), MPFR_RNDN); },
#else
     nullptr,
#endif
     nullptr, [](long double x, long double e) { return std::ldexp(x, (int)e); }, -10, 10, -2200, 2200, nullptr, nullptr},
};
#undef F1
#undef F2

// ------------------------------------------------------------------------------------------------------------------
// Inputs
// ------------------------------------------------------------------------------------------------------------------

template <class T> std::vector<T> special_values() {
    using L = std::numeric_limits<T>;
    const T base[] = {0, L::denorm_min(), L::min() - L::denorm_min(), L::min(), L::max(), L::infinity(),
                      (T)0.5, 1, (T)1.5, 2, 3, (T)M_PI_2, (T)M_PI, (T)(2 * M_PI), 10, 100, (T)1e4, (T)1e10, (T)1e30,
                      (T)88.72, (T)89.0, (T)709.78, (T)710.0, (T)-87.33, (T)-103.97, (T)-745.13,
                      L::epsilon(), 1 - L::epsilon() / 2, 1 + L::epsilon()};
    std::vector<T> v;
    for (T x : base) { v.push_back(x); v.push_back(-x); }
    v.push_back(L::quiet_NaN());
    return v;
}

// Exponents for ldexp, as T
template <class T> T random_exponent(Rng& r) {
    const int lim = sizeof(T) == 4 ? 320 : 2200;
    return (T)((int64_t)(r.next() % (2 * lim + 1)) - lim);
}

// ------------------------------------------------------------------------------------------------------------------
// Runner
// ------------------------------------------------------------------------------------------------------------------

struct Options {
    unsigned threads = std::max(1u, std::thread::hardware_concurrency());
    uint64_t f32_stride = 1;            // float32, one argument: one input out of f32_stride
    uint64_t f64_samples = 1ull << 24;  // float64 samples per function
    uint64_t f2_samples = 1ull << 26;   // float32 samples for the functions of two arguments
    bool libm = true;
    bool veclib = true;                 // measure the vectorized C library too
    bool speed = false;                 // measure the speed instead of the accuracy
    std::vector<std::string> only;
    std::vector<std::string> types{"f32", "f64"};
    std::string json;
    std::string machine = "unknown";
};

struct Result {
    const Func* f; std::string type; std::string domain; Stats mipp, libm; double seconds;
    Stats veclib = {}; bool has_veclib = false; // the vectorized C library has the function
};

// The function of the vectorized C library to measure with f, or nullptr
void* veclib_of(const Func& f, const Options& o, bool f32) {
    return o.veclib && f.kind == Kind::APPROX ? veclib_lookup(f.name, f.arity, f32) : nullptr;
}

// Splits [0, chunks) between the threads; work(chunk, thread_stats_mipp, thread_stats_libm, thread_stats_veclib)
template <class W> void parallel(uint64_t chunks, unsigned threads, Stats& sm, Stats& sl, Stats& sv, W work) {
    std::atomic<uint64_t> next{0};
    std::mutex mtx;
    std::vector<std::thread> pool;
    for (unsigned t = 0; t < threads; t++)
        pool.emplace_back([&] {
            Stats lm, ll, lv;
            for (uint64_t c; (c = next.fetch_add(1)) < chunks;) work(c, lm, ll, lv);
            std::lock_guard<std::mutex> g(mtx);
            sm.merge(lm); sl.merge(ll); sv.merge(lv);
        });
    for (auto& th : pool) th.join();
}

template <class T> bool subnormal(T x) { return x != 0 && std::fabs(x) < std::numeric_limits<T>::min(); }

// float32 references and errors for one chunk; yv: the results of the vectorized C library, or nullptr
void check_f32(const Func& f, const Options& o, const float* x, const float* x2, const float* y, const float* yv, size_t n,
               Stats& sm, Stats& sl, Stats& sv) {
    const bool sign_only = std::strcmp(f.name, "copysign") == 0 || std::strcmp(f.name, "xorsign") == 0;
    for (size_t i = 0; i < n; i++) {
        double r;
        float l;
        if (f.arity == 1) { r = f.libm1_64((double)x[i]); l = o.libm ? f.libm1_32(x[i]) : 0; }
        // exact in float32: the conversion of a NaN to double may lose its sign (RISC-V gives the canonical NaN)
        else if (sign_only) { r = (double)f.libm2_32(x[i], x2[i]); l = o.libm ? f.libm2_32(x[i], x2[i]) : 0; }
        else              { r = f.libm2_64((double)x[i], (double)x2[i]); l = o.libm ? f.libm2_32(x[i], x2[i]) : 0; }
        const double a2 = f.arity == 2 ? (double)x2[i] : 0;
        const bool sub = subnormal(x[i]) || (f.arity == 2 && subnormal(x2[i]));
        sm.add(err_f32(y[i], r), x[i], a2, y[i], r, sub);
        if (o.libm) sl.add(err_f32(l, r), x[i], a2, l, r, sub);
        if (yv) sv.add(err_f32(yv[i], r), x[i], a2, yv[i], r, sub);
    }
}

Result run_f32(const Func& f, const Options& o) {
    Result res{&f, "float32", "", {}, {}, 0};
    const auto t0 = std::chrono::steady_clock::now();
    const std::vector<float> sp = special_values<float>();
    void* const vsym = veclib_of(f, o, true);
    res.has_veclib = vsym != nullptr;
    if (f.arity == 1) {
        // every bit pattern (or one out of f32_stride), consecutive patterns in a chunk
        const uint64_t total = ((1ull << 32) + o.f32_stride - 1) / o.f32_stride;
        const uint64_t chunks = (total + CHUNK - 1) / CHUNK;
        parallel(chunks, o.threads, res.mipp, res.libm, res.veclib, [&](uint64_t c, Stats& sm, Stats& sl, Stats& sv) {
            std::vector<float> x(CHUNK), y(CHUNK), yv(vsym ? CHUNK : 0);
            for (size_t i = 0; i < CHUNK; i++) {
                const uint64_t k = std::min(c * CHUNK + i, total - 1);
                x[i] = from_bits<float>((uint32_t)(k * o.f32_stride));
            }
            f.k32(x.data(), nullptr, y.data(), CHUNK);
            if (vsym) veclib_call<float>(vsym, f.name, 1, x.data(), nullptr, yv.data(), CHUNK);
            const size_t n = std::min<uint64_t>(CHUNK, total - c * CHUNK);
            check_f32(f, o, x.data(), nullptr, y.data(), vsym ? yv.data() : nullptr, n, sm, sl, sv);
        });
        res.domain = o.f32_stride == 1 ? "all 2^32 inputs"
                                       : "1 input out of " + std::to_string(o.f32_stride) + " (all binades)";
    } else {
        // samples: specials x specials, then random bit patterns, then uniform values in the core ranges
        const uint64_t chunks = (o.f2_samples + CHUNK - 1) / CHUNK;
        parallel(chunks, o.threads, res.mipp, res.libm, res.veclib, [&](uint64_t c, Stats& sm, Stats& sl, Stats& sv) {
            std::vector<float> x(CHUNK), x2(CHUNK), y(CHUNK), yv(vsym ? CHUNK : 0);
            Rng r(c + 1);
            const bool ld = std::strcmp(f.name, "ldexp") == 0;
            for (size_t i = 0; i < CHUNK; i++) {
                const uint64_t k = c * CHUNK + i;
                if (k < sp.size() * sp.size()) { x[i] = sp[k / sp.size()]; x2[i] = sp[k % sp.size()]; }
                else if (i % 2) { x[i] = from_bits<float>((uint32_t)r.next()); x2[i] = from_bits<float>((uint32_t)r.next()); }
                else { x[i] = (float)r.uniform(f.lo, f.hi); x2[i] = (float)r.uniform(f.lo2, f.hi2); }
                if (ld) x2[i] = (k < sp.size() * sp.size()) ? (float)((int)(k % 41) * 16 - 320) : random_exponent<float>(r);
                if (std::strcmp(f.name, "pow") == 0 && i % 4 == 2) x2[i] = std::round(x2[i]); // integer exponents
            }
            f.k32(x.data(), x2.data(), y.data(), CHUNK);
            if (vsym) veclib_call<float>(vsym, f.name, 2, x.data(), x2.data(), yv.data(), CHUNK);
            check_f32(f, o, x.data(), x2.data(), y.data(), vsym ? yv.data() : nullptr, CHUNK, sm, sl, sv);
        });
        res.domain = std::to_string(chunks * CHUNK) + " samples (special values, random bits, core range)";
    }
    res.seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    return res;
}

Result run_f64(const Func& f, const Options& o) {
    Result res{&f, "float64", "", {}, {}, 0};
    const auto t0 = std::chrono::steady_clock::now();
    const std::vector<double> sp = special_values<double>();
    const uint64_t chunks = (o.f64_samples + CHUNK - 1) / CHUNK;
    void* const vsym = veclib_of(f, o, false);
    res.has_veclib = vsym != nullptr;
    parallel(chunks, o.threads, res.mipp, res.libm, res.veclib, [&](uint64_t c, Stats& sm, Stats& sl, Stats& sv) {
        std::vector<double> x(CHUNK), x2(CHUNK), y(CHUNK), yv(vsym ? CHUNK : 0);
        Rng r(c + 0x5EED);
        const bool ld = std::strcmp(f.name, "ldexp") == 0;
        const bool sign_only = std::strcmp(f.name, "copysign") == 0 || std::strcmp(f.name, "xorsign") == 0;
        const uint64_t nsp = f.arity == 1 ? sp.size() : sp.size() * sp.size();
        for (size_t i = 0; i < CHUNK; i++) {
            const uint64_t k = c * CHUNK + i;
            if (k < nsp) {
                x[i] = f.arity == 1 ? sp[k] : sp[k / sp.size()];
                x2[i] = f.arity == 1 ? 0 : sp[k % sp.size()];
            } else if (i % 2) {
                x[i] = from_bits<double>(r.next()); x2[i] = from_bits<double>(r.next());
            } else {
                x[i] = r.uniform(f.lo, f.hi); x2[i] = r.uniform(f.lo2, f.hi2);
            }
            if (ld) x2[i] = (k < nsp) ? (double)((int)(k % 41) * 110 - 2200) : random_exponent<double>(r);
            if (std::strcmp(f.name, "pow") == 0 && i % 4 == 2) x2[i] = std::round(x2[i]);
        }
        f.k64(x.data(), x2.data(), y.data(), CHUNK);
        if (vsym) veclib_call<double>(vsym, f.name, f.arity, x.data(), x2.data(), yv.data(), CHUNK);
#if defined(ULP_MPFR)
        mpfr_t mx, mx2, mr, md;
        mpfr_inits2(PREC, mx, mx2, mr, md, (mpfr_ptr)nullptr);
        for (size_t i = 0; i < CHUNK; i++) {
            mpfr_set_d(mx, x[i], MPFR_RNDN);
            if (f.arity == 1) f.mp1(mr, mx);
            else if (sign_only) mpfr_set_d(mr, f.libm2_64(x[i], x2[i]), MPFR_RNDN); // exact, keeps the sign of NaN
            else { mpfr_set_d(mx2, x2[i], MPFR_RNDN); f.mp2(mr, mx, mx2); }
            const double ref = mpfr_get_d(mr, MPFR_RNDN);
            const bool sub = subnormal(x[i]) || (f.arity == 2 && subnormal(x2[i]));
            sm.add(err_f64(y[i], mr, md), x[i], x2[i], y[i], ref, sub);
            if (o.libm) {
                const double l = f.arity == 1 ? f.libm1_64(x[i]) : f.libm2_64(x[i], x2[i]);
                sl.add(err_f64(l, mr, md), x[i], x2[i], l, ref, sub);
            }
            if (vsym) sv.add(err_f64(yv[i], mr, md), x[i], x2[i], yv[i], ref, sub);
        }
        mpfr_clears(mx, mx2, mr, md, (mpfr_ptr)nullptr);
#else
        for (size_t i = 0; i < CHUNK; i++) {
            long double r;
            if (f.arity == 1) r = f.ld1((long double)x[i]);
            else if (sign_only) r = (long double)f.libm2_64(x[i], x2[i]);
            else r = f.ld2((long double)x[i], (long double)x2[i]);
            const bool sub = subnormal(x[i]) || (f.arity == 2 && subnormal(x2[i]));
            sm.add(err_f64_ld(y[i], r), x[i], x2[i], y[i], (double)r, sub);
            if (o.libm) {
                const double l = f.arity == 1 ? f.libm1_64(x[i]) : f.libm2_64(x[i], x2[i]);
                sl.add(err_f64_ld(l, r), x[i], x2[i], l, (double)r, sub);
            }
            if (vsym) sv.add(err_f64_ld(yv[i], r), x[i], x2[i], yv[i], (double)r, sub);
        }
#endif
    });
    res.domain = std::to_string(chunks * CHUNK) + " samples (special values, random bits, core range)";
    res.seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    return res;
}

// frexp: mantissa and exponent compared with the C library, bit for bit (exponent ignored for inf / NaN)
template <class T> Result run_frexp(const Func& f, const Options& o) {
    using U = typename Bits<T>::U; using I = typename Bits<T>::I;
    Result res{&f, sizeof(T) == 4 ? "float32" : "float64", "", {}, {}, 0};
    const auto t0 = std::chrono::steady_clock::now();
    const bool all = sizeof(T) == 4;
    const uint64_t total = all ? ((1ull << 32) + o.f32_stride - 1) / o.f32_stride : o.f64_samples;
    const uint64_t chunks = (total + CHUNK - 1) / CHUNK;
    const std::vector<T> sp = special_values<T>();
    Stats dummy, dummy2;
    parallel(chunks, o.threads, res.mipp, dummy, dummy2, [&](uint64_t c, Stats& sm, Stats&, Stats&) {
        std::vector<T> x(CHUNK), m(CHUNK);
        std::vector<I> e(CHUNK);
        Rng r(c + 7);
        for (size_t i = 0; i < CHUNK; i++) {
            const uint64_t k = std::min(c * CHUNK + i, total - 1);
            if (all) x[i] = from_bits<T>((U)(k * o.f32_stride));
            else x[i] = k < sp.size() ? sp[k] : from_bits<T>((U)r.next());
        }
        k_frexp<T>(x.data(), m.data(), e.data(), CHUNK);
        const size_t n = std::min<uint64_t>(CHUNK, total - c * CHUNK);
        for (size_t i = 0; i < n; i++) {
            int re;
            const T rm = std::frexp(x[i], &re);
            const bool same_m = std::isnan(rm) ? std::isnan(m[i]) : to_bits(rm) == to_bits(m[i]);
            const bool same_e = !std::isfinite(x[i]) || (I)re == e[i];
            sm.n++;
            const bool sub = subnormal(x[i]);
            if (sub) sm.subnormal_input++;
            if (same_m && same_e) { sm.hist[0]++; continue; }
            if (sub) { sm.subnormal_mismatch++; continue; }
            sm.nan_mismatch++; // counted as a mismatch of the exact result
            if ((int)sm.special.size() < MAX_EXAMPLES) sm.special.push_back({(double)x[i], (double)e[i], (double)m[i], (double)rm, 0});
        }
    });
    res.domain = all ? (o.f32_stride == 1 ? "all 2^32 inputs" : "1 input out of " + std::to_string(o.f32_stride))
                     : std::to_string(chunks * CHUNK) + " samples (special values, random bits)";
    res.seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    return res;
}

// ------------------------------------------------------------------------------------------------------------------
// Speed
// ------------------------------------------------------------------------------------------------------------------

constexpr size_t SPEED_N = 1024; // elements per call: the arrays stay in the L1 cache

struct Speed {
    const Func* f; std::string type, range;
    double mipp_ns, libm_ns, veclib_ns; // per element; veclib_ns < 0: the vectorized C library does not have the function
};

// Smallest time of call(), which computes SPEED_N elements, in ns per element: the calls are repeated to last 20 ms,
// and the repetitions timed 9 times
template <class C> double best_ns(C call) {
    using clock = std::chrono::steady_clock;
    const auto run = [&](uint64_t reps) {
        const auto t0 = clock::now();
        for (uint64_t r = 0; r < reps; r++) call();
        return std::chrono::duration<double>(clock::now() - t0).count();
    };
    uint64_t reps = 1;
    while (run(reps) < 0.02) reps *= 2;
    double best = run(reps);
    for (int k = 1; k < 9; k++) best = std::min(best, run(reps));
    return best / (double)(reps * SPEED_N) * 1e9;
}

inline Kernel<float>  mipp_kernel(const Func& f, float)  { return f.k32; }
inline Kernel<double> mipp_kernel(const Func& f, double) { return f.k64; }
inline Kernel<float>  libm_kernel(const Func& f, float)  { return f.l32; }
inline Kernel<double> libm_kernel(const Func& f, double) { return f.l64; }

std::string range_str(double lo, double hi) {
    char b[64]; std::snprintf(b, sizeof(b), "[%g, %g]", lo, hi); return b;
}

// One thread, uniform inputs in the usual range of the function, registers of LMUL = 1
template <class T> Speed run_speed(const Func& f) {
    const auto is = [&](const char* n) { return std::strcmp(f.name, n) == 0; };
    double lo = f.lo, hi = f.hi, lo2 = f.lo2, hi2 = f.hi2;
    // no overflow nor underflow of the result: the C library has slower paths for them
    if (is("exp") || is("expm1") || is("pow2")) { lo = -10; hi = 10; }
    if (is("pow")) { lo2 = -10; hi2 = 10; }
    std::vector<T> x(SPEED_N), x2(SPEED_N), y(SPEED_N);
    Rng r(42);
    for (size_t i = 0; i < SPEED_N; i++) { x[i] = (T)r.uniform(lo, hi); x2[i] = (T)r.uniform(lo2, hi2); }
    Speed s{&f, sizeof(T) == 4 ? "float32" : "float64", range_str(lo, hi) + (f.arity == 2 ? " x " + range_str(lo2, hi2) : ""),
            0, 0, -1};
    const Kernel<T> km = mipp_kernel(f, T()), kl = libm_kernel(f, T());
    s.mipp_ns = best_ns([&] { km(x.data(), x2.data(), y.data(), SPEED_N); });
    s.libm_ns = best_ns([&] { kl(x.data(), x2.data(), y.data(), SPEED_N); });
    if (void* sym = veclib_lookup(f.name, f.arity, sizeof(T) == 4)) {
        s.veclib_ns = best_ns([&] { veclib_call<T>(sym, f.name, f.arity, x.data(), x2.data(), y.data(), SPEED_N); });
        // the function found is the expected one, called with its arguments in the right order
        std::vector<T> yl(SPEED_N);
        kl(x.data(), x2.data(), yl.data(), SPEED_N);
        for (size_t i = 0; i < SPEED_N; i++)
            if (std::isfinite(yl[i]) && !(std::fabs(y[i] - yl[i]) <= (T)1e-3 * std::fabs(yl[i]) + (T)1e-6)) {
                std::fprintf(stderr, "%s %s: the vectorized C library gives %g for %g, not measured\n", f.name, s.type.c_str(),
                             (double)y[i], (double)yl[i]);
                s.veclib_ns = -1;
                break;
            }
    }
    return s;
}

void print_speed(const Speed& s) {
    std::printf("%-10s %-7s  MIPP %7.2f ns  libm %7.2f ns (x%.2f)", s.f->name, s.type.c_str(), s.mipp_ns, s.libm_ns,
                s.libm_ns / s.mipp_ns);
    if (s.veclib_ns >= 0) std::printf("  veclib %7.2f ns (x%.2f)", s.veclib_ns, s.veclib_ns / s.mipp_ns);
    std::printf("  %s\n", s.range.c_str());
    std::fflush(stdout);
}

// ------------------------------------------------------------------------------------------------------------------
// Output
// ------------------------------------------------------------------------------------------------------------------

// True when the target flushes the subnormal numbers to zero (NEON of ARMv7): FLT_MIN * 0.5 gives 0
bool flushes_subnormals() {
    std::vector<float> a(mipp::N<float>(), FLT_MIN), b(mipp::N<float>(), 0.5f), r(mipp::N<float>());
    mipp::storeu(r.data(), mipp::mul(mipp::loadu<float>(a.data()), mipp::loadu<float>(b.data())));
    return r[0] == 0.f;
}

const char* isa_name() {
    switch (mipp::DEFAULT_ISA) {
        case mipp::SCALAR: return "SCALAR"; case mipp::SSE: return "SSE"; case mipp::AVX: return "AVX";
        case mipp::AVX512: return "AVX512"; case mipp::NEON: return "NEON"; case mipp::SVE: return "SVE";
        case mipp::RVV: return "RVV";
    }
    return "UNKNOWN";
}

std::string compiler() {
#if defined(__clang__)
    return std::string("clang ") + __clang_version__;
#elif defined(__GNUC__)
    return std::string("gcc ") + __VERSION__;
#else
    return "unknown";
#endif
}

std::string f64_reference() {
#if defined(ULP_MPFR)
    return std::string("MPFR ") + mpfr_get_version() + " (" + std::to_string((int)PREC) + " bits)";
#else
    return "long double (" + std::to_string(LDBL_MANT_DIG) + "-bit significand)";
#endif
}
bool f64_available() {
#if defined(ULP_MPFR)
    return true;
#else
    return LDBL_MANT_DIG >= 64;
#endif
}

std::string json_num(double v) {
    if (std::isnan(v)) return "\"nan\"";
    if (std::isinf(v)) return v > 0 ? "\"inf\"" : "\"-inf\"";
    char b[64]; std::snprintf(b, sizeof(b), "%.17g", v); return b;
}
std::string json_str(const std::string& s) {
    std::string r = "\"";
    for (char c : s) { if (c == '"' || c == '\\') r += '\\'; if ((unsigned char)c >= 0x20) r += c; }
    return r + "\"";
}

std::string stats_json(const Stats& s, const Func& f) {
    std::string j = "{\"tested\": " + std::to_string(s.n);
    j += ", \"max_ulp\": " + json_num(s.max_ulp) + ", \"max_ulp_normal\": " + json_num(s.max_ulp_normal);
    j += ", \"mean_ulp\": " + json_num(s.n ? s.sum_ulp / (double)s.n : 0);
    j += ", \"histogram\": {\"le_0.5\": " + std::to_string(s.hist[0]) + ", \"le_1\": " + std::to_string(s.hist[1]) +
         ", \"le_2\": " + std::to_string(s.hist[2]) + ", \"le_4\": " + std::to_string(s.hist[3]) +
         ", \"gt_4\": " + std::to_string(s.hist[4]) + "}";
    j += ", \"mismatches\": {\"nan\": " + std::to_string(s.nan_mismatch) + ", \"inf\": " + std::to_string(s.inf_mismatch) +
         ", \"zero_sign\": " + std::to_string(s.zero_sign) + "}";
    j += ", \"subnormal_input\": {\"tested\": " + std::to_string(s.subnormal_input) +
         ", \"mismatches\": " + std::to_string(s.subnormal_mismatch) + "}";
    auto ex = [&](const Example& e) {
        std::string r = "{\"x\": " + json_num(e.x);
        if (f.arity == 2) r += ", \"y\": " + json_num(e.x2);
        return r + ", \"got\": " + json_num(e.got) + ", \"expected\": " + json_num(e.ref) + "}";
    };
    if (s.worst.ulp >= 0 && s.max_ulp > 0) j += ", \"worst\": " + ex(s.worst);
    if (s.worst_normal.ulp >= 0 && s.max_ulp_normal > 0) j += ", \"worst_normal\": " + ex(s.worst_normal);
    j += ", \"mismatch_examples\": [";
    for (size_t i = 0; i < s.special.size(); i++) j += (i ? ", " : "") + ex(s.special[i]);
    return j + "]}";
}

// Opens the file and writes the description of the target
std::FILE* open_json(const std::string& path, const Options& o, const char* date) {
    std::FILE* fp = std::fopen(path.c_str(), "w");
    if (!fp) { std::perror(path.c_str()); std::exit(EXIT_FAILURE); }
    std::fprintf(fp, "{\n  \"target\": {\"isa\": %s, \"vector_bits\": %u, \"fma\": %s, \"compiler\": %s, \"flags\": %s,\n",
                 json_str(isa_name()).c_str(), (unsigned)(mipp::N<float>() * 32),
#if defined(MIPP_FMA)
                 "true",
#else
                 "false",
#endif
                 json_str(compiler()).c_str(), json_str(ULP_FLAGS).c_str());
    std::fprintf(fp, "             \"machine\": %s, \"ftz\": %s,\n", json_str(o.machine).c_str(),
                 flushes_subnormals() ? "true" : "false");
    std::fprintf(fp, "             \"mipp_commit\": %s, \"date\": %s, \"f64_reference\": %s},\n", json_str(ULP_COMMIT).c_str(),
                 json_str(date).c_str(), json_str(f64_reference()).c_str());
    return fp;
}

void write_json(const std::string& path, const Options& o, const std::vector<Result>& res, const char* date) {
    std::FILE* fp = open_json(path, o, date);
    const std::string vl = o.veclib ? veclib_name() : "";
    std::fprintf(fp, "  \"options\": {\"f32_stride\": %" PRIu64 ", \"f64_samples\": %" PRIu64 ", \"f2_samples\": %" PRIu64 ", \"veclib\": %s},\n",
                 o.f32_stride, o.f64_samples, o.f2_samples, vl.empty() ? "null" : json_str(vl).c_str());
    std::fprintf(fp, "  \"results\": [\n");
    for (size_t i = 0; i < res.size(); i++) {
        const Result& r = res[i];
        const char* kind = r.f->kind == Kind::EXACT ? "exact" : r.f->kind == Kind::ESTIMATE ? "estimate" : "approx";
        std::fprintf(fp, "    {\"function\": %s, \"type\": %s, \"kind\": \"%s\", \"domain\": %s, \"seconds\": %.1f,\n",
                     json_str(r.f->name).c_str(), json_str(r.type).c_str(), kind, json_str(r.domain).c_str(), r.seconds);
        std::fprintf(fp, "     \"mipp\": %s", stats_json(r.mipp, *r.f).c_str());
        if (o.libm && std::strcmp(r.f->name, "frexp") != 0) std::fprintf(fp, ",\n     \"libm\": %s", stats_json(r.libm, *r.f).c_str());
        if (r.has_veclib) std::fprintf(fp, ",\n     \"veclib\": %s", stats_json(r.veclib, *r.f).c_str());
        std::fprintf(fp, "}%s\n", i + 1 < res.size() ? "," : "");
    }
    std::fprintf(fp, "  ]\n}\n");
    std::fclose(fp);
}

void write_speed_json(const std::string& path, const Options& o, const std::vector<Speed>& res, const char* date) {
    std::FILE* fp = open_json(path, o, date);
    const std::string vl = veclib_name();
    std::fprintf(fp, "  \"speed\": {\"elements\": %zu, \"veclib\": %s},\n", SPEED_N, vl.empty() ? "null" : json_str(vl).c_str());
    std::fprintf(fp, "  \"results\": [\n");
    for (size_t i = 0; i < res.size(); i++) {
        const Speed& s = res[i];
        std::fprintf(fp, "    {\"function\": %s, \"type\": %s, \"range\": %s, \"mipp_ns\": %.4g, \"libm_ns\": %.4g, \"veclib_ns\": ",
                     json_str(s.f->name).c_str(), json_str(s.type).c_str(), json_str(s.range).c_str(), s.mipp_ns, s.libm_ns);
        if (s.veclib_ns >= 0) std::fprintf(fp, "%.4g", s.veclib_ns); else std::fprintf(fp, "null");
        std::fprintf(fp, "}%s\n", i + 1 < res.size() ? "," : "");
    }
    std::fprintf(fp, "  ]\n}\n");
    std::fclose(fp);
}

void print_line(const Result& r, const Options& o) {
    const Stats& s = r.mipp;
    std::printf("%-10s %-7s  max %9.3g ulp (normal %9.3g)  mean %8.3g  >1ulp %10" PRIu64 "  mismatch nan/inf/0 %" PRIu64 "/%" PRIu64 "/%" PRIu64,
                r.f->name, r.type.c_str(), s.max_ulp, s.max_ulp_normal, s.n ? s.sum_ulp / (double)s.n : 0,
                s.hist[2] + s.hist[3] + s.hist[4], s.nan_mismatch, s.inf_mismatch, s.zero_sign);
    if (o.libm && std::strcmp(r.f->name, "frexp") != 0) std::printf("  | libm max %7.3g", r.libm.max_ulp);
    if (r.has_veclib) std::printf("  | veclib max %7.3g", r.veclib.max_ulp);
    if (s.max_ulp > 0) {
        std::printf("  | worst x=%a", s.worst.x);
        if (r.f->arity == 2) std::printf(" y=%a", s.worst.x2);
        std::printf(" got=%a expected=%a", s.worst.got, s.worst.ref);
    }
    std::printf("  (%.1fs)\n", r.seconds);
    std::fflush(stdout);
}

std::vector<std::string> split(const std::string& s) {
    std::vector<std::string> v; size_t p = 0;
    while (p <= s.size()) { size_t q = s.find(',', p); if (q == std::string::npos) q = s.size(); if (q > p) v.push_back(s.substr(p, q - p)); p = q + 1; }
    return v;
}

void usage(const char* p) {
    std::printf("Usage: %s [--functions f1,f2,...] [--types f32,f64] [--threads N] [--f32-stride S]\n"
                "          [--f64-samples N] [--f2-samples N] [--no-libm] [--no-veclib] [--speed] [--json FILE] [--machine NAME] [--list]\n", p);
}

} // namespace

int main(int argc, char** argv) {
    Options o;
    for (int i = 1; i < argc; i++) {
        const std::string a = argv[i];
        auto val = [&]() -> std::string { if (i + 1 >= argc) { usage(argv[0]); std::exit(EXIT_FAILURE); } return argv[++i]; };
        if (a == "--functions") o.only = split(val());
        else if (a == "--types") o.types = split(val());
        else if (a == "--threads") o.threads = (unsigned)std::stoul(val());
        else if (a == "--f32-stride") o.f32_stride = std::max<uint64_t>(1, std::stoull(val()));
        else if (a == "--f64-samples") o.f64_samples = std::stoull(val());
        else if (a == "--f2-samples") o.f2_samples = std::stoull(val());
        else if (a == "--no-libm") o.libm = false;
        else if (a == "--no-veclib") o.veclib = false;
        else if (a == "--speed") o.speed = true;
        else if (a == "--json") o.json = val();
        else if (a == "--machine") o.machine = val();
        else if (a == "--list") { for (const Func& f : FUNCS) std::printf("%s\n", f.name); std::printf("frexp\n"); return 0; }
        else { usage(argv[0]); return a == "--help" || a == "-h" ? EXIT_SUCCESS : EXIT_FAILURE; }
    }
    auto wanted = [&](const char* n) { return o.only.empty() || std::find(o.only.begin(), o.only.end(), n) != o.only.end(); };
    auto has_type = [&](const char* t) { return std::find(o.types.begin(), o.types.end(), t) != o.types.end(); };

    char date[32]; const std::time_t now = std::time(nullptr); std::strftime(date, sizeof(date), "%Y-%m-%d", std::gmtime(&now));
    std::printf("MIPP ulp: %s, %u-bit, FMA %s, %s, %u threads\n", isa_name(), (unsigned)(mipp::N<float>() * 32),
#if defined(MIPP_FMA)
                "yes",
#else
                "no",
#endif
                compiler().c_str(), o.speed ? 1 : o.threads);

    if (o.speed) {
        const std::string vl = veclib_name();
        std::printf("speed: ns per element, one thread, %zu elements per call; vectorized C library: %s\n", SPEED_N,
                    vl.empty() ? "none" : vl.c_str());
        std::vector<Speed> speeds;
        for (const Func& f : FUNCS) {
            if (!wanted(f.name) || f.kind != Kind::APPROX) continue;
            if (has_type("f32")) { speeds.push_back(run_speed<float>(f)); print_speed(speeds.back()); }
#if defined(MIPP_64BIT)
            if (has_type("f64")) { speeds.push_back(run_speed<double>(f)); print_speed(speeds.back()); }
#endif
        }
        if (!o.json.empty()) write_speed_json(o.json, o, speeds, date);
        return EXIT_SUCCESS;
    }

    std::printf("float64 reference: %s%s\n", f64_reference().c_str(), f64_available() ? "" : ": too short, float64 skipped");
    if (flushes_subnormals()) std::printf("the target flushes the subnormal numbers to zero\n");
    std::vector<Result> results;
    for (const Func& f : FUNCS) {
        if (!wanted(f.name)) continue;
        if (has_type("f32")) { results.push_back(run_f32(f, o)); print_line(results.back(), o); }
        if (has_type("f64") && f64_available()) { results.push_back(run_f64(f, o)); print_line(results.back(), o); }
    }
    if (wanted("frexp")) {
        static const Func FREXP{"frexp", 1, Kind::EXACT, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, 0, 0, 0, 0, nullptr, nullptr};
        if (has_type("f32")) { results.push_back(run_frexp<float>(FREXP, o)); print_line(results.back(), o); }
        if (has_type("f64")) { results.push_back(run_frexp<double>(FREXP, o)); print_line(results.back(), o); }
    }
    if (!o.json.empty()) write_json(o.json, o, results, date);
    return EXIT_SUCCESS;
}
