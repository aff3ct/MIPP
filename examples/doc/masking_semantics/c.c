#include <stdint.h>
#include <string.h>
#include <mipp.h>

#include "doc_check.h"

DOC_ALIGNED static float A[DOC_BUF];
DOC_ALIGNED static float B[DOC_BUF];
DOC_ALIGNED static float C[DOC_BUF];
DOC_ALIGNED static float SRC[DOC_BUF];
DOC_ALIGNED static float OUT[DOC_BUF];

static void fill(void)
{
    for (int i = 0; i < DOC_BUF; i++) {
        A[i] = (float)(i % 7) - 3.f;
        B[i] = (float)(i % 5) - 2.f;
        C[i] = (float)(i % 3) - 1.f;
        SRC[i] = 100.f + (float)i;
    }
}

/* Lane i of a float32 mask, as 0 or 1. */
static void lanes(vm_float32_t m, int32_t* out)
{
    vd_float32_t r = mipp_select_float32(m, mipp_set1_float32(1.f), mipp_set0_float32());
    mipp_storeu_float32(OUT, r);
    for (int i = 0; i < MIPP_N_FLOAT32; i++)
        out[i] = OUT[i] != 0.f;
}

/* §2.1: the four variants */
static void variants(void)
{
    vd_float32_t va = mipp_load_float32(A);
    vd_float32_t vb = mipp_load_float32(B);
    vd_float32_t vsrc = mipp_load_float32(SRC);
    /* --8<-- [start:variants] */
    // Mask generation via comparison:
    vm_float32_t m = mipp_cmplt_float32(va, vb);

    // 1. Unmasked:
    vd_float32_t res_u = mipp_add_float32(va, vb);

    // 2. Merge-Masked: inactive lanes keep va
    vd_float32_t res_m = mipp_add_float32_maskm(m, va, vb);

    // 3. Zero-Masked: inactive lanes set to 0
    vd_float32_t res_z = mipp_add_float32_maskz(m, va, vb);

    // 4. Source-Masked: inactive lanes taken from vsrc
    vd_float32_t res_s = mipp_add_float32_masks(m, vsrc, va, vb);
    /* --8<-- [end:variants] */
    float u[DOC_BUF], mm[DOC_BUF], z[DOC_BUF], s[DOC_BUF];
    mipp_storeu_float32(u, res_u);
    mipp_storeu_float32(mm, res_m);
    mipp_storeu_float32(z, res_z);
    mipp_storeu_float32(s, res_s);
    for (int i = 0; i < MIPP_N_FLOAT32; i++) {
        const int act = A[i] < B[i];
        DOC_CHECK(u[i] == A[i] + B[i]);
        DOC_CHECK(mm[i] == (act ? A[i] + B[i] : A[i]));
        DOC_CHECK(z[i] == (act ? A[i] + B[i] : 0.f));
        DOC_CHECK(s[i] == (act ? A[i] + B[i] : SRC[i]));
    }
}

/* §5: mask boolean algebra */
static void mask_algebra(void)
{
    vd_float32_t va = mipp_load_float32(A);
    vd_float32_t vb = mipp_load_float32(B);
    vd_float32_t vc = mipp_load_float32(C);
    /* --8<-- [start:mask_algebra] */
    vm_float32_t vm1 = mipp_cmplt_float32(va, vb);
    vm_float32_t vm2 = mipp_cmpgt_float32(va, vc);

    // Logical AND (vm1 AND vm2):
    vm_float32_t m_and = mipp_andb_k_float32(vm1, vm2);

    // Logical OR (vm1 OR vm2):
    vm_float32_t m_or  = mipp_orb_k_float32(vm1, vm2);

    // Logical XOR (vm1 XOR vm2):
    vm_float32_t m_xor = mipp_xorb_k_float32(vm1, vm2);

    // Logical NOT (~vm1):
    vm_float32_t m_not = mipp_notb_k_float32(vm1);

    // Logical AND-NOT ((NOT vm1) AND vm2):
    vm_float32_t m_andn = mipp_andnb_k_float32(vm1, vm2);
    /* --8<-- [end:mask_algebra] */
    int32_t l_and[DOC_BUF], l_or[DOC_BUF], l_xor[DOC_BUF], l_not[DOC_BUF], l_andn[DOC_BUF];
    lanes(m_and, l_and);
    lanes(m_or, l_or);
    lanes(m_xor, l_xor);
    lanes(m_not, l_not);
    lanes(m_andn, l_andn);
    for (int i = 0; i < MIPP_N_FLOAT32; i++) {
        const int a = A[i] < B[i], b = A[i] > C[i];
        DOC_CHECK(l_and[i] == (a && b));
        DOC_CHECK(l_or[i] == (a || b));
        DOC_CHECK(l_xor[i] == (a != b));
        DOC_CHECK(l_not[i] == !a);
        DOC_CHECK(l_andn[i] == (!a && b));
    }
}

/* §6.1: cast_k */
static void cast_k(void)
{
    vd_float32_t va = mipp_load_float32(A);
    vd_float32_t vb = mipp_load_float32(B);
    /* --8<-- [start:cast_k] */
    vm_float32_t m_float = mipp_cmplt_float32(va, vb);
    vm_int32_t   m_int   = mipp_cast_k_float32_int32(m_float);
    /* --8<-- [end:cast_k] */
    int32_t r[DOC_BUF];
    mipp_storeu_int32(r, mipp_select_int32(m_int, mipp_set1_int32(1), mipp_set0_int32()));
    for (int i = 0; i < MIPP_N_INT32; i++)
        DOC_CHECK(r[i] == (A[i] < B[i]));
}

/* §6.2: tovm */
static void tovm(void)
{
    const float* ptr = A;
    /* --8<-- [start:tovm] */
    vd_float32_t raw_vector = mipp_load_float32(ptr);
    vm_float32_t m = mipp_tovm_float32(raw_vector);
    /* --8<-- [end:tovm] */
    int32_t act[DOC_BUF];
    lanes(m, act);
    for (int i = 0; i < MIPP_N_FLOAT32; i++)
        DOC_CHECK(act[i] == (A[i] != 0.f)); /* +0.0f is the only inactive value of A */
}

/* §6.3: tovd */
static void tovd(void)
{
    vd_float32_t va = mipp_load_float32(A);
    vd_float32_t vb = mipp_load_float32(B);
    /* --8<-- [start:tovd] */
    vm_float32_t m = mipp_cmpeq_float32(va, vb);
    vd_float32_t mask_vector = mipp_tovd_float32(m);
    /* --8<-- [end:tovd] */
    uint32_t bits[DOC_BUF];
    mipp_storeu_float32(OUT, mask_vector);
    memcpy(bits, OUT, sizeof(bits));
    for (int i = 0; i < MIPP_N_FLOAT32; i++)
        DOC_CHECK(bits[i] == (A[i] == B[i] ? 0xFFFFFFFFu : 0u));
}

/* §6.4: select */
static void select_example(void)
{
    vd_float32_t if_true = mipp_load_float32(A);
    vd_float32_t if_false = mipp_load_float32(B);
    vm_float32_t m = mipp_cmplt_float32(if_true, if_false);
    /* --8<-- [start:select] */
    // Arguments: mask, if_true, if_false
    vd_float32_t chosen = mipp_select_float32(m, if_true, if_false);
    /* --8<-- [end:select] */
    mipp_storeu_float32(OUT, chosen);
    for (int i = 0; i < MIPP_N_FLOAT32; i++)
        DOC_CHECK(OUT[i] == (A[i] < B[i] ? A[i] : B[i]));
}

/* §7.2: set_k */
static void set_k(void)
{
    /* --8<-- [start:set_k] */
    // Array of int32_t, one value per lane
    int32_t mask_values[MIPP_N_FLOAT32];
    for (uint32_t i = 0; i < MIPP_N_FLOAT32; i++)
        mask_values[i] = (i % 3 == 0) ? 1 : 0; // lanes 0, 3, 6, ... active
    vm_float32_t m = mipp_set_k_float32(mask_values);
    /* --8<-- [end:set_k] */
    int32_t act[DOC_BUF];
    lanes(m, act);
    for (int i = 0; i < MIPP_N_FLOAT32; i++)
        DOC_CHECK(act[i] == (i % 3 == 0));
}

/* §8.1: masks with LMUL = 2 */
static void lmul2(void)
{
    const float* ptr_a = A;
    const float* ptr_b = B;
    /* --8<-- [start:lmul2] */
    vd_float32_m2_t va  = mipp_load_float32_m2(ptr_a);
    vd_float32_m2_t vb  = mipp_load_float32_m2(ptr_b);
    vm_float32_m2_t m   = mipp_cmplt_float32_m2(va, vb);
    vd_float32_m2_t res = mipp_add_float32_maskm_m2(m, va, vb);
    /* --8<-- [end:lmul2] */
    mipp_storeu_float32_m2(OUT, res);
    for (int i = 0; i < MIPP_N_FLOAT32_M2; i++)
        DOC_CHECK(OUT[i] == (A[i] < B[i] ? A[i] + B[i] : A[i]));
}

int main(void)
{
    fill();
    variants();
    mask_algebra();
    cast_k();
    tovm();
    tovd();
    select_example();
    set_k();
    lmul2();
    return doc_status();
}
