#include <math.h>
#include <stdint.h>
#include <mipp.h>

#include "doc_check.h"

DOC_ALIGNED static float A[DOC_BUF];
DOC_ALIGNED static float B[DOC_BUF];
DOC_ALIGNED static float X[DOC_BUF];
DOC_ALIGNED static float O1[DOC_BUF];
DOC_ALIGNED static float O2[DOC_BUF];
DOC_ALIGNED static uint32_t IDX[DOC_BUF];
DOC_ALIGNED static float OUT[DOC_BUF + 64]; /* the filter of §6 writes up to one register past the count */

static void fill(void)
{
    for (int i = 0; i < DOC_BUF; i++) {
        A[i] = (float)i;
        B[i] = 100.f + (float)i;
        X[i] = (float)(i % 7) - 3.f;
        IDX[i] = (uint32_t)((i * 3 + 1) % (int)MIPP_N_FLOAT32);
    }
}

/* §2: named rearrangements */
static void named(void)
{
    // --8<-- [start:named]
    vd_float32_t a = mipp_load_float32(A);
    vd_float32_t b = mipp_load_float32(B);
    vd_float32_t r = mipp_reverse_float32(a);                                                     // a[N-1] ... a[0]
    vd_float32_m2_t z = mipp_combine_float32(mipp_ziplo_float32(a, b), mipp_ziphi_float32(a, b)); // a0 b0 a1 b1 ...
    vd_float32_t e = mipp_unziplo_float32(mipp_lo_float32_m2(z), mipp_hi_float32_m2(z));          // a again
    vd_float32_t o = mipp_unziphi_float32(mipp_lo_float32_m2(z), mipp_hi_float32_m2(z));          // b again
    // --8<-- [end:named]
    const int n = (int)MIPP_N_FLOAT32;
    mipp_store_float32(O1, r);
    for (int i = 0; i < n; i++) DOC_CHECK(O1[i] == A[n - 1 - i]);
    mipp_storeu_float32_m2(O1, z);
    for (int i = 0; i < 2 * n; i++) DOC_CHECK(O1[i] == ((i % 2) ? B[i / 2] : A[i / 2]));
    mipp_store_float32(O1, e);
    mipp_store_float32(O2, o);
    for (int i = 0; i < n; i++) DOC_CHECK(O1[i] == A[i] && O2[i] == B[i]);
}

/* §3: lanes moved by a number of lanes */
static void slide(void)
{
    vd_float32_t a = mipp_load_float32(A);
    vd_float32_t b = mipp_load_float32(B);
    // --8<-- [start:slide]
    vd_float32_t s = mipp_slide_float32(a, b, 1); // a1 ... a[N-1] b0
    vd_float32_t t = mipp_rotate_float32(a, 1);   // a1 ... a[N-1] a0
    vd_float32_t u = mipp_bcast_float32(a, 2);    // a2 a2 ... a2
    // --8<-- [end:slide]
    const int n = (int)MIPP_N_FLOAT32;
    mipp_store_float32(O1, s);
    for (int i = 0; i < n; i++) DOC_CHECK(O1[i] == (i + 1 < n ? A[i + 1] : B[0]));
    mipp_store_float32(O1, t);
    for (int i = 0; i < n; i++) DOC_CHECK(O1[i] == A[(i + 1) % n]);
    mipp_store_float32(O1, u);
    for (int i = 0; i < n; i++) DOC_CHECK(O1[i] == A[2]);
    // --8<-- [start:immediates]
    int32_t k = n / 2;                            // a variable: the dynamic body
    vd_float32_t v = mipp_slide_float32(a, b, k);
    vd_float32_t w = mipp_slide_float32(a, b, 2); // a constant: palignr, ext...
    // --8<-- [end:immediates]
    mipp_store_float32(O1, v);
    for (int i = 0; i < n; i++) DOC_CHECK(O1[i] == (i + k < n ? A[i + k] : B[i + k - n]));
    mipp_store_float32(O1, w);
    for (int i = 0; i < n; i++) DOC_CHECK(O1[i] == (i + 2 < n ? A[i + 2] : B[i + 2 - n]));
}

/* §4: interleaved data */
static void interleaved(void)
{
    // --8<-- [start:interleaved]
    // N pairs (re, im): the real parts in the lower half of the LMUL 2 register, the imaginary ones in the upper half
    vd_float32_m2_t c = mipp_loadu_unzip_float32_m2(X);
    vd_float32_t re = mipp_lo_float32_m2(c);
    vd_float32_t im = mipp_hi_float32_m2(c);
    vd_float32_t mag2 = mipp_fmadd_float32(re, re, mipp_mul_float32(im, im)); // re^2 + im^2
    // --8<-- [end:interleaved]
    const int n = (int)MIPP_N_FLOAT32;
    mipp_store_float32(O1, mag2);
    for (int i = 0; i < n; i++) DOC_CHECK(O1[i] == X[2 * i] * X[2 * i] + X[2 * i + 1] * X[2 * i + 1]);
}

/* §4: structures of 3 fields */
static void structures(void)
{
    // --8<-- [start:structures]
    // N pixels (r, g, b) one after the other in X, stored as (b, g, r) in O1
    vd_float32_t r, g, b;
    mipp_loadu_unzip3_float32(X, &r, &g, &b); // r: the red of the N pixels, g: the green, b: the blue
    mipp_storeu_zip3_float32(O1, b, g, r);
    // --8<-- [end:structures]
    const int n = (int)MIPP_N_FLOAT32;
    for (int i = 0; i < n; i++)
        for (int c = 0; c < 3; c++) DOC_CHECK(O1[3 * i + c] == X[3 * i + 2 - c]);
}

/* §5: permutations */
static void permutations(void)
{
    // --8<-- [start:permute]
    vd_float32_t a = mipp_load_float32(A);
    vd_uint32_t idx = mipp_load_uint32(IDX);       // indices < N
    vd_float32_t p = mipp_permute_float32(a, idx); // a[idx[0]], a[idx[1]], ...
    // --8<-- [end:permute]
    const int n = (int)MIPP_N_FLOAT32;
    mipp_store_float32(O1, p);
    for (int i = 0; i < n; i++) DOC_CHECK(O1[i] == A[IDX[i]]);
}

/* §6: compress */
static void filter(void)
{
    const size_t n = DOC_BUF;
    // --8<-- [start:filter]
    // keeps the positive elements of X: OUT needs one register of margin (storeuf_compress)
    float* out = OUT;
    for (size_t i = 0; i < n; i += MIPP_N_FLOAT32) {
        vd_float32_t v = mipp_loadu_float32(X + i);
        vm_float32_t m = mipp_cmpgt_float32(v, mipp_set0_float32());
        out += mipp_storeuf_compress_float32(out, v, m);
    }
    // --8<-- [end:filter]
    size_t k = 0;
    for (size_t i = 0; i < n; i++)
        if (X[i] > 0.f) DOC_CHECK(OUT[k++] == X[i]);
    DOC_CHECK(out == OUT + k);
}

/* §7: transpositions */
static float M[MIPP_N_FLOAT32 * MIPP_N_FLOAT32], MT[MIPP_N_FLOAT32 * MIPP_N_FLOAT32];
static float PTS[4 * MIPP_N_FLOAT32], REF[4 * MIPP_N_FLOAT32];

static void transpositions(void)
{
    const size_t n = MIPP_N_FLOAT32;
    for (size_t i = 0; i < n * n; i++) M[i] = (float)i;
    // --8<-- [start:transpose]
    // M: a matrix of n x n floats (n = MIPP_N_FLOAT32), row-major; MT: its transpose
    vd_float32_t rows[MIPP_N_FLOAT32];
    for (size_t i = 0; i < n; i++) rows[i] = mipp_loadu_float32(&M[i * n]);
    mipp_transpose_float32(rows); // rows[i]: the column i of M
    for (size_t i = 0; i < n; i++) mipp_storeu_float32(&MT[i * n], rows[i]);
    // --8<-- [end:transpose]
    for (size_t i = 0; i < n; i++)
        for (size_t j = 0; j < n; j++) DOC_CHECK(MT[i * n + j] == M[j * n + i]);

    for (size_t i = 0; i < 4 * n; i++) PTS[i] = REF[i] = (float)(i % 5) + 1.f;
    // --8<-- [start:transpose_b128]
    // n points (x, y, z, w), one after the other in memory: x, y and z divided by w
    vd_float32_t v[4];
    for (size_t i = 0; i < 4; i++) v[i] = mipp_loadu_float32(&PTS[i * n]);
    mipp_transpose_b128_float32(v); // v[0]: x of n points, v[1]: y, v[2]: z, v[3]: w
    for (size_t c = 0; c < 3; c++) v[c] = mipp_div_float32(v[c], v[3]);
    mipp_transpose_b128_float32(v); // back to (x, y, z, w)
    for (size_t i = 0; i < 4; i++) mipp_storeu_float32(&PTS[i * n], v[i]);
    // --8<-- [end:transpose_b128]
    for (size_t p = 0; p < n; p++)
        for (size_t c = 0; c < 4; c++) {
            const float r = c < 3 ? REF[4 * p + c] / REF[4 * p + 3] : REF[4 * p + 3];
            DOC_CHECK(fabsf(PTS[4 * p + c] - r) <= 1e-6f * r); /* ARMv7: the division is not an IEEE one */
        }
}

int main(void)
{
    fill();
    named();
    slide();
    interleaved();
    structures();
    permutations();
    filter();
    transpositions();
    return doc_status();
}
