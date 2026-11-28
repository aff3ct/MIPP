#include <stdint.h>
#include <mipp.h>

#include "doc_check.h"

#define SENTINEL (-1000.f)
#define LIMIT 150u /* masked gather / scatter: lanes with an index below LIMIT */

DOC_ALIGNED static float A[DOC_BUF];
DOC_ALIGNED static float SRC[DOC_BUF];
DOC_ALIGNED static float OUT[DOC_BUF];
DOC_ALIGNED static float OUT2[DOC_BUF];
DOC_ALIGNED static float TABLE[DOC_BUF];
DOC_ALIGNED static uint32_t IDX[DOC_BUF];

static void fill(void)
{
    for (int i = 0; i < DOC_BUF; i++) {
        A[i] = (float)(i % 7) - 3.f;
        SRC[i] = 100.f + (float)i;
        TABLE[i] = 0.5f * (float)i;
        IDX[i] = (uint32_t)((i * 7) % 300); /* distinct for the first 300 lanes */
        OUT[i] = OUT2[i] = SENTINEL;
    }
}

/* §2.1: aligned and unaligned accesses */
static void load_store(void)
{
    const float* ptr = A;      /* aligned */
    const float* uptr = A + 1; /* unaligned */
    float* out_ptr = OUT;      /* aligned */
    float* uout = OUT2 + 1;    /* unaligned */
    /* --8<-- [start:load_store] */
    vd_float32_t a = mipp_load_float32(ptr);    // ptr aligned on MIPP_RVD_SIZE_BYTE
    vd_float32_t b = mipp_loadu_float32(uptr); // any address

    mipp_store_float32(out_ptr, a);
    mipp_storeu_float32(uout, b);
    /* --8<-- [end:load_store] */
    for (int i = 0; i < MIPP_N_FLOAT32; i++) {
        DOC_CHECK(out_ptr[i] == A[i]);
        DOC_CHECK(uout[i] == A[i + 1]);
    }
}

/* §2.2: masked loads and stores */
static void masked(void)
{
    const float* ptr = A;
    const float* uptr = A + 1;
    float* out_ptr = OUT;
    float* uout = OUT2 + 1;
    for (int i = 0; i < DOC_BUF; i++) OUT[i] = OUT2[i] = SENTINEL;
    vd_float32_t va = mipp_load_float32(A);
    vd_float32_t vlimit = mipp_set1_float32(0.5f);
    vd_float32_t v_src = mipp_load_float32(SRC);
    vd_float32_m2_t wa = mipp_load_float32_m2(A);
    vd_float32_m2_t wlimit = mipp_set1_float32_m2(0.5f);
    /* --8<-- [start:masked] */
    vm_float32_t m = mipp_cmplt_float32(va, vlimit);

    vd_float32_t v_z = mipp_load_float32_maskz(m, ptr);         // inactive lanes: 0
    vd_float32_t v_s = mipp_load_float32_masks(m, v_src, ptr); // inactive lanes: v_src
    mipp_store_float32_mask(m, out_ptr, v_z);                   // inactive lanes: memory unchanged

    // LMUL = 2:
    vm_float32_m2_t vm2  = mipp_cmplt_float32_m2(wa, wlimit);
    vd_float32_m2_t w_z = mipp_loadu_float32_maskz_m2(vm2, uptr);
    mipp_storeu_float32_mask_m2(vm2, uout, w_z);
    /* --8<-- [end:masked] */
    float s[DOC_BUF];
    mipp_storeu_float32(s, v_s);
    for (int i = 0; i < MIPP_N_FLOAT32; i++) {
        const int act = A[i] < 0.5f;
        DOC_CHECK(out_ptr[i] == (act ? A[i] : SENTINEL));
        DOC_CHECK(s[i] == (act ? A[i] : SRC[i]));
    }
    for (int i = 0; i < MIPP_N_FLOAT32_M2; i++)
        DOC_CHECK(uout[i] == (A[i] < 0.5f ? A[i + 1] : SENTINEL));
}

/* §3.1: gather */
static void gather(void)
{
    const uint32_t* idx_ptr = IDX;
    const float* table = TABLE;
    vd_uint32_t vmax_idx = mipp_set1_uint32(LIMIT);
    /* --8<-- [start:gather] */
    vd_uint32_t indices = mipp_load_uint32(idx_ptr);
    vd_float32_t res = mipp_gather_float32_uint32(table, indices);

    vm_float32_t m = mipp_cast_k_uint32_float32(mipp_cmplt_uint32(indices, vmax_idx)); /* mask of the data */
    vd_float32_t res_z = mipp_gather_float32_uint32_maskz(m, table, indices);
    /* --8<-- [end:gather] */
    float r[DOC_BUF], z[DOC_BUF];
    mipp_storeu_float32(r, res);
    mipp_storeu_float32(z, res_z);
    for (int i = 0; i < MIPP_N_FLOAT32; i++) {
        DOC_CHECK(r[i] == TABLE[IDX[i]]);
        DOC_CHECK(z[i] == (IDX[i] < LIMIT ? TABLE[IDX[i]] : 0.f));
    }
}

/* §3.2: scatter */
static void scatter(void)
{
    const uint32_t* idx_ptr = IDX;
    float* out_table = OUT;
    for (int i = 0; i < DOC_BUF; i++) OUT[i] = SENTINEL;
    vd_float32_t values = mipp_load_float32(A);
    vd_uint32_t vmax_idx = mipp_set1_uint32(LIMIT);
    /* --8<-- [start:scatter] */
    vd_uint32_t indices = mipp_load_uint32(idx_ptr);
    mipp_scatter_float32_uint32(out_table, indices, values);

    vm_float32_t m = mipp_cast_k_uint32_float32(mipp_cmplt_uint32(indices, vmax_idx)); /* mask of the data */
    mipp_scatter_float32_uint32_mask(m, out_table, indices, values);
    /* --8<-- [end:scatter] */
    for (int i = 0; i < MIPP_N_FLOAT32; i++)
        DOC_CHECK(out_table[IDX[i]] == A[i]);
}

/* §4: element extraction */
static void extract(void)
{
    const float* ptr = A;
    /* --8<-- [start:extract] */
    vd_float32_t v = mipp_load_float32(ptr);
    float32_t first_val = mipp_getfirst_float32(v);
    float32_t third_val = mipp_get_float32(v, 2);

    // LMUL = 2: idx goes up to MIPP_N_FLOAT32_M2 - 1
    vd_float32_m2_t w = mipp_load_float32_m2(ptr);
    float32_t w_first = mipp_getfirst_float32_m2(w);
    float32_t w_last  = mipp_get_float32_m2(w, MIPP_N_FLOAT32_M2 - 1);
    /* --8<-- [end:extract] */
    DOC_CHECK(first_val == A[0]);
    DOC_CHECK(third_val == A[2]);
    DOC_CHECK(w_first == A[0]);
    DOC_CHECK(w_last == A[MIPP_N_FLOAT32_M2 - 1]);
}

/* §2.3: non-temporal stores and prefetch */
static void streaming(void)
{
    const float* src = A;
    float* dst = OUT;
    const int n = DOC_BUF;
    /* --8<-- [start:streaming] */
    const int N = MIPP_N_FLOAT32;
    for (int i = 0; i + N <= n; i += N) {
        if (i + 16 * N < n)
            mipp_prefetch(src + i + 16 * N); // 16 registers ahead
        vd_float32_t v = mipp_load_float32(src + i);
        mipp_storent_float32(dst + i, mipp_mul_float32(v, mipp_set1_float32(2.f))); // dst aligned, not cached
    }
    mipp_storent_fence(); // before another thread reads dst
    /* --8<-- [end:streaming] */
    for (int i = 0; i < n; i++)
        DOC_CHECK(dst[i] == 2.f * A[i]);
}

int main(void)
{
    fill();
    load_store();
    masked();
    gather();
    scatter();
    extract();
    streaming();
    return doc_status();
}
