#include <cstddef>
#include <cstdint>
#include <cstring>
#include <mipp.hpp>

#include "doc_check.h"

DOC_ALIGNED static float A[DOC_BUF];
DOC_ALIGNED static float B[DOC_BUF];
DOC_ALIGNED static float OUT[DOC_BUF];
DOC_ALIGNED static float P[DOC_BUF];

static void fill()
{
    for (int i = 0; i < DOC_BUF; i++) {
        A[i] = (float)(i % 7) - 3.f;
        B[i] = (float)(i % 5) - 2.f;
        P[i] = -2.7f + 1.3f * (float)i; // -2.7, -1.4, -0.1, 1.2, ...
        OUT[i] = 0.f;
    }
}

// §2.2: element capacity
static void capacity()
{
    // --8<-- [start:capacity]
    constexpr int n_f32_m1 = mipp::Vd<float, 1>::N(); // 8 on AVX2 (256-bit / 32-bit * 1)
    constexpr int n_f32_m4 = mipp::Vd<float, 4>::N(); // 32 on AVX2 (8 * 4)
    // --8<-- [end:capacity]
    DOC_CHECK(n_f32_m4 == 4 * n_f32_m1);
    DOC_CHECK(n_f32_m1 * sizeof(float) == mipp::req_alignment());
}

// §4: the same loop on half-vectors
static void d2_loop()
{
    const float* in_a = A;
    const float* in_b = B;
    float* out = OUT;
    const size_t n = 100;
    // --8<-- [start:d2_loop]
#ifdef MIPP_LDIV_2
constexpr size_t n_half = mipp::N<float, -2>();
for (size_t i = 0; i + n_half <= n; i += n_half) {
    mipp::Vd<float, -2> a = mipp::loadu_obj<float, -2>(in_a + i);
    mipp::Vd<float, -2> b = mipp::loadu_obj<float, -2>(in_b + i);
    mipp::Vd<float, -2> c = a + b;
    mipp::storeu(out + i, c);
}
#endif
    // --8<-- [end:d2_loop]
#ifdef MIPP_LDIV_2
    for (size_t i = 0; i < (n / n_half) * n_half; i++)
        DOC_CHECK(out[i] == A[i] + B[i]);
#else
    (void)in_a; (void)in_b; (void)out; (void)n;
#endif
}

// §4.1: availability guard
static void d2_guard()
{
    // --8<-- [start:d2_guard]
#ifdef MIPP_LDIV_2
    mipp::Vd<float, -2> h = mipp::set0_obj<float, -2>();
#endif
    // --8<-- [end:d2_guard]
#ifdef MIPP_LDIV_2
    for (int i = 0; i < mipp::Vd<float, -2>::N(); i++)
        DOC_CHECK(h[i] == 0.f);
#endif
}

// §5: type conversions
static void conversions()
{
    const float* ptr = P;
    int16_t q[DOC_BUF]; // 300, -300, 100, 300, ...
    for (int i = 0; i < DOC_BUF; i++)
        q[i] = (int16_t)(i % 3 == 0 ? 300 : i % 3 == 1 ? -300 : 100);
    const int16_t* ptr16 = q;
    // --8<-- [start:conversions]
    mipp::Vd<float>   v  = mipp::loadu_obj<float>(ptr);            // {-2.7, -1.4, -0.1, 1.2, ...}
    mipp::Vd<int32_t> vb = mipp::cast<int32_t>(v);                 // {0xC02CCCCD, ...}: IEEE-754 bit patterns
    mipp::Vd<int32_t> vi = mipp::cvt<int32_t>(v);                  // {-2, -1, 0, 1, ...}: truncation
    mipp::Vd<double, 2> vw = mipp::wcvt<double>(v);                // {-2.7, -1.4, ...}: every element, in a register of LMUL 2
    mipp::Vd<int16_t, 2> v16 = mipp::loadu_obj<int16_t, 2>(ptr16); // {300, -300, 100, ...} in a register of LMUL 2
    mipp::Vd<int8_t>  vn = mipp::ncvt<int8_t>(v16);                // {44, -44, 100, ...}: truncation, in a register of LMUL 1
    mipp::Vd<int8_t>  vs = mipp::ncvts<int8_t>(v16);               // {127, -128, 100, ...}: saturation to the range of int8
    // --8<-- [end:conversions]
    DOC_CHECK((uint32_t)vb[0] == 0xC02CCCCDu);
    for (int i = 0; i < mipp::Vd<float>::N(); i++) {
        int32_t bits;
        std::memcpy(&bits, &P[i], sizeof(bits));
        DOC_CHECK(vb[i] == bits);
        DOC_CHECK(vi[i] == (int32_t)P[i]);
    }
    DOC_CHECK(vi[0] == -2 && vi[1] == -1 && vi[2] == 0 && vi[3] == 1);
    for (int i = 0; i < mipp::Vd<float>::N(); i++)
        DOC_CHECK(vw[i] == (double)P[i]);
    DOC_CHECK(vn[0] == 44 && vn[1] == -44 && vn[2] == 100);
    DOC_CHECK(vs[0] == 127 && vs[1] == -128 && vs[2] == 100);
    for (int i = 0; i < mipp::Vd<int8_t>::N(); i++) {
        DOC_CHECK(vn[i] == (int8_t)q[i]);
        DOC_CHECK(vs[i] == (q[i] > 127 ? 127 : q[i] < -128 ? -128 : q[i]));
    }
}

// §5.4: changing the LMUL
static void changing_lmul()
{
    const float* ptr = P;
    // --8<-- [start:changing_lmul]
    mipp::Vd<float>     a  = mipp::loadu_obj<float>(ptr);
    mipp::Vd<float>     b  = mipp::loadu_obj<float>(ptr + mipp::Vd<float>::N());
    mipp::Vd<float, 2>  ab = mipp::combine(a, b);   // {a, b}: twice as many elements
    mipp::Vd<float>     lo = mipp::lo(ab);          // == a
    mipp::Vd<float>     hi = mipp::hi(ab);          // == b
    mipp::Vd<double, 2> vw = mipp::wcvt<double>(a); // a as double, in a register of LMUL 2
    mipp::Vd<float>     vn = mipp::ncvt<float>(vw); // and back to float: == a
    // --8<-- [end:changing_lmul]
    const int N = mipp::Vd<float>::N();
    for (int i = 0; i < N; i++) {
        DOC_CHECK(ab[i] == P[i] && ab[i + N] == P[i + N]);
        DOC_CHECK(lo[i] == P[i] && hi[i] == P[i + N]);
        DOC_CHECK(vn[i] == P[i]);
    }
}

int main()
{
    fill();
    capacity();
    d2_loop();
    d2_guard();
#if DOC_FLOAT64_CVT
    conversions();
    changing_lmul();
#else
    (void)conversions; /* ARMv7: wcvt and ncvt between float32 and float64 are not implemented */
    (void)changing_lmul;
#endif
    return doc_status();
}
