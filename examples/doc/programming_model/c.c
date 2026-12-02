/* --8<-- [start:includes] */
#include <stddef.h>
#include <stdint.h>
#include <mipp.h>
/* --8<-- [end:includes] */
/* --8<-- [start:scalar_isa_includes] */
#include <mipp/c/scalar/fun/add.h>
#include <mipp/c/scalar/fun/loadu.h>
#include <mipp/c/scalar/fun/storeu.h>
/* --8<-- [end:scalar_isa_includes] */

#include "doc_check.h"

/* §5: remainder handled with masked memory accesses */
/* --8<-- [start:masked_tail] */
// y[i] = x[i] > 0 ? x[i] : alpha * x[i]
void leaky_relu(size_t n, float alpha, const float* x, float* y)
{
    const size_t N = MIPP_N_FLOAT32;
    const vd_float32_t vzero  = mipp_set1_float32(0.f);
    const vd_float32_t valpha = mipp_set1_float32(alpha);

    size_t i = 0;
    for (; i + N <= n; i += N) {
        vd_float32_t vx  = mipp_loadu_float32(x + i);
        vm_float32_t pos = mipp_cmpgt_float32(vx, vzero);
        mipp_storeu_float32(y + i, mipp_select_float32(pos, vx, mipp_mul_float32(vx, valpha)));
    }

    if (i < n) { // fewer than N elements left
        vm_float32_t m   = mipp_firstn_float32((int32_t)(n - i)); // lane j active iff i + j < n
        vd_float32_t vx  = mipp_loadu_float32_maskz(m, x + i);    // inactive lanes are not read (set to 0)
        vm_float32_t pos = mipp_cmpgt_float32(vx, vzero);
        mipp_storeu_float32_maskm(m, y + i, mipp_select_float32(pos, vx, mipp_mul_float32(vx, valpha))); // inactive lanes are not written
    }
}
/* --8<-- [end:masked_tail] */

static void masked_tail(void)
{
    const int N = MIPP_N_FLOAT32;
    for (int n = 0; n <= 3 * N + 1 && n + 1 < DOC_BUF; n++) {
        float x[DOC_BUF], y[DOC_BUF];
        for (int i = 0; i < DOC_BUF; i++) { x[i] = (i % 2) ? 2.f : -2.f; y[i] = 99.f; }
        leaky_relu((size_t)n, 0.1f, x, y);
        for (int i = 0; i < n; i++)
            DOC_CHECK(y[i] == ((i % 2) ? 2.f : -0.2f));
        DOC_CHECK(y[n] == 99.f); /* the element after the end is not written */
    }
}

/* §2.4: functions of the scalar ISA, whatever the target */
static void scalar_isa(void)
{
    float in_a[DOC_BUF], in_b[DOC_BUF], out[DOC_BUF];
    for (int i = 0; i < DOC_BUF; i++) {
        in_a[i] = (float)(i % 7) - 3.f;
        in_b[i] = (float)(i % 5) - 2.f;
    }
    const float* ptr_a = in_a;
    const float* ptr_b = in_b;
    float* ptr_out = out;
    /* --8<-- [start:scalar_isa] */
    // Registers and functions of the scalar ISA: their names carry the ISA
    vd_scalar_float32_m1_t a = mipp_scalar_loadu_float32_m1(ptr_a);
    vd_scalar_float32_m1_t b = mipp_scalar_loadu_float32_m1(ptr_b);
    mipp_scalar_storeu_float32_m1(ptr_out, mipp_scalar_add_float32_m1(a, b));
    /* --8<-- [end:scalar_isa] */
    for (int i = 0; i < MIPP_SCALAR_N_FLOAT32; i++)
        DOC_CHECK(out[i] == in_a[i] + in_b[i]);
}

int main(void)
{
    masked_tail();
    scalar_isa();
    return doc_status();
}
