#include <stdint.h>
#include <string.h>
#include <mipp.h>

#include "doc_check.h"

DOC_ALIGNED static float A[DOC_BUF];
DOC_ALIGNED static float B[DOC_BUF];
DOC_ALIGNED static float OUT[DOC_BUF];
DOC_ALIGNED static float P[DOC_BUF];

static void fill(void)
{
    for (int i = 0; i < DOC_BUF; i++) {
        A[i] = (float)(i % 7) - 3.f;
        B[i] = (float)(i % 5) - 2.f;
        P[i] = -2.7f + 1.3f * (float)i; /* -2.7, -1.4, -0.1, 1.2, ... */
        OUT[i] = 0.f;
    }
}

/* §2.2: element capacity */
static void capacity(void)
{
    /* --8<-- [start:capacity] */
    const int n_f32_m1 = MIPP_N_FLOAT32;    // 8 on AVX2 (256-bit / 32-bit * 1)
    const int n_f32_m4 = MIPP_N_FLOAT32_M4; // 32 on AVX2 (8 * 4)
    /* --8<-- [end:capacity] */
    DOC_CHECK(n_f32_m4 == 4 * n_f32_m1);
    DOC_CHECK((size_t)n_f32_m1 * sizeof(float) == (size_t)MIPP_VD_SIZE_BYTE);
}

/* §4: the same loop on half-vectors */
static void d2_loop(void)
{
    const float* in_a = A;
    const float* in_b = B;
    float* out = OUT;
    const size_t n = 100;
    /* --8<-- [start:d2_loop] */
#ifdef MIPP_LDIV_2
const size_t n_half = MIPP_N_FLOAT32_D2;
for (size_t i = 0; i + n_half <= n; i += n_half) {
    vd_float32_d2_t a = mipp_loadu_float32_d2(in_a + i);
    vd_float32_d2_t b = mipp_loadu_float32_d2(in_b + i);
    vd_float32_d2_t c = mipp_add_float32_d2(a, b);
    mipp_storeu_float32_d2(out + i, c);
}
#endif
    /* --8<-- [end:d2_loop] */
#ifdef MIPP_LDIV_2
    for (size_t i = 0; i < (n / MIPP_N_FLOAT32_D2) * MIPP_N_FLOAT32_D2; i++)
        DOC_CHECK(out[i] == A[i] + B[i]);
#else
    (void)in_a; (void)in_b; (void)out; (void)n;
#endif
}

/* §4.1: availability guard */
static void d2_guard(void)
{
    /* --8<-- [start:d2_guard] */
#ifdef MIPP_LDIV_2
    vd_float32_d2_t h = mipp_set0_float32_d2();
#endif
    /* --8<-- [end:d2_guard] */
#ifdef MIPP_LDIV_2
    mipp_storeu_float32_d2(OUT, h);
    for (int i = 0; i < MIPP_N_FLOAT32_D2; i++)
        DOC_CHECK(OUT[i] == 0.f);
#endif
}

/* §5: type conversions */
static void conversions(void)
{
    const float* ptr = P;
    int16_t q[DOC_BUF]; /* 300, -300, 100, 300, ... */
    for (int i = 0; i < DOC_BUF; i++)
        q[i] = (int16_t)(i % 3 == 0 ? 300 : i % 3 == 1 ? -300 : 100);
    const int16_t* ptr16 = q;
    /* --8<-- [start:conversions] */
    vd_float32_t v  = mipp_loadu_float32(ptr);         // {-2.7, -1.4, -0.1, 1.2, ...}
    vd_int32_t   vb = mipp_cast_float32_int32(v);      // {0xC02CCCCD, ...}: IEEE-754 bit patterns
    vd_int32_t   vi = mipp_cvt_float32_int32(v);       // {-2, -1, 0, 1, ...}: truncation
    vd_float64_m2_t vw = mipp_wcvt_float32_float64(v); // {-2.7, -1.4, ...}: every element, in a register of LMUL 2
    vd_int16_m2_t v16 = mipp_loadu_int16_m2(ptr16);    // {300, -300, 100, ...} in a register of LMUL 2
    vd_int8_t    vn = mipp_ncvt_int16_int8_m2(v16);    // {44, -44, 100, ...}: truncation, in a register of LMUL 1
    vd_int8_t    vs = mipp_ncvts_int16_int8_m2(v16);   // {127, -128, 100, ...}: saturation to the range of int8
    /* --8<-- [end:conversions] */
    int32_t b[DOC_BUF], t[DOC_BUF];
    double w[DOC_BUF];
    mipp_storeu_int32(b, vb);
    mipp_storeu_int32(t, vi);
    mipp_storeu_float64_m2(w, vw);
    DOC_CHECK((uint32_t)b[0] == 0xC02CCCCDu);
    for (int i = 0; i < MIPP_N_FLOAT32; i++) {
        int32_t bits;
        memcpy(&bits, &P[i], sizeof(bits));
        DOC_CHECK(b[i] == bits);
        DOC_CHECK(t[i] == (int32_t)P[i]);
    }
    DOC_CHECK(t[0] == -2 && t[1] == -1 && t[2] == 0 && t[3] == 1);
    for (int i = 0; i < MIPP_N_FLOAT32; i++)
        DOC_CHECK(w[i] == (double)P[i]);
    int8_t n8[DOC_BUF], s8[DOC_BUF];
    mipp_storeu_int8(n8, vn);
    mipp_storeu_int8(s8, vs);
    DOC_CHECK(n8[0] == 44 && n8[1] == -44 && n8[2] == 100);
    DOC_CHECK(s8[0] == 127 && s8[1] == -128 && s8[2] == 100);
    for (int i = 0; i < MIPP_N_INT8; i++) {
        DOC_CHECK(n8[i] == (int8_t)q[i]);
        DOC_CHECK(s8[i] == (q[i] > 127 ? 127 : q[i] < -128 ? -128 : q[i]));
    }
}

/* §5.4: changing the LMUL */
static void changing_lmul(void)
{
    const float* ptr = P;
    /* --8<-- [start:changing_lmul] */
    vd_float32_t    a  = mipp_loadu_float32(ptr);
    vd_float32_t    b  = mipp_loadu_float32(ptr + MIPP_N_FLOAT32);
    vd_float32_m2_t ab = mipp_combine_float32(a, b);       // {a, b}: twice as many elements
    vd_float32_t    lo = mipp_lo_float32_m2(ab);           // == a
    vd_float32_t    hi = mipp_hi_float32_m2(ab);           // == b
    vd_float64_m2_t vw = mipp_wcvt_float32_float64(a);     // a as double, in a register of LMUL 2
    vd_float32_t    vn = mipp_ncvt_float64_float32_m2(vw); // and back to float: == a
    /* --8<-- [end:changing_lmul] */
    float t[DOC_BUF], l[DOC_BUF], h[DOC_BUF], n[DOC_BUF];
    mipp_storeu_float32_m2(t, ab);
    mipp_storeu_float32(l, lo);
    mipp_storeu_float32(h, hi);
    mipp_storeu_float32(n, vn);
    for (int i = 0; i < MIPP_N_FLOAT32; i++) {
        DOC_CHECK(t[i] == P[i] && t[i + MIPP_N_FLOAT32] == P[i + MIPP_N_FLOAT32]);
        DOC_CHECK(l[i] == P[i] && h[i] == P[i + MIPP_N_FLOAT32]);
        DOC_CHECK(n[i] == P[i]);
    }
}

int main(void)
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
