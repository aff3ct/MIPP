#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <mipp.hpp>

#include "doc_check.h"

static const float SENTINEL = -1000.f;
static const uint32_t LIMIT = 150; // masked gather / scatter: lanes with an index below LIMIT

DOC_ALIGNED static float A[DOC_BUF];
DOC_ALIGNED static float SRC[DOC_BUF];
DOC_ALIGNED static float OUT[DOC_BUF];
DOC_ALIGNED static float OUT2[DOC_BUF];
DOC_ALIGNED static float TABLE[DOC_BUF];
DOC_ALIGNED static uint32_t IDX[DOC_BUF];

static void fill()
{
    for (int i = 0; i < DOC_BUF; i++) {
        A[i] = (float)(i % 7) - 3.f;
        SRC[i] = 100.f + (float)i;
        TABLE[i] = 0.5f * (float)i;
        IDX[i] = (uint32_t)((i * 7) % 300); // distinct for the first 300 lanes
        OUT[i] = OUT2[i] = SENTINEL;
    }
}

// §2.1: aligned and unaligned accesses
static void load_store()
{
    const float* ptr = A;      // aligned
    const float* uptr = A + 1; // unaligned
    float* out_ptr = OUT;      // aligned
    float* uout = OUT2 + 1;    // unaligned
    // --8<-- [start:load_store]
    mipp::vd<float> a = mipp::load<float>(ptr);   // ptr aligned on mipp::req_alignment()
    mipp::vd<float> b = mipp::loadu<float>(uptr); // any address

    mipp::store(out_ptr, a);
    mipp::storeu(uout, b);
    // --8<-- [end:load_store]
    for (int i = 0; i < (int)mipp::N<float>(); i++) {
        DOC_CHECK(out_ptr[i] == A[i]);
        DOC_CHECK(uout[i] == A[i + 1]);
    }
}

// §2.2: masked loads and stores
static void masked()
{
    const float* ptr = A;
    const float* uptr = A + 1;
    float* out_ptr = OUT;
    float* uout = OUT2 + 1;
    for (int i = 0; i < DOC_BUF; i++) OUT[i] = OUT2[i] = SENTINEL;
    mipp::vd<float> va = mipp::load<float>(A);
    mipp::vd<float> vlimit = mipp::set1<float>(0.5f);
    mipp::vd<float> v_src = mipp::load<float>(SRC);
    mipp::vd<float, 2> wa = mipp::load<float, 2>(A);
    mipp::vd<float, 2> wlimit = mipp::set1<float, 2>(0.5f);
    // --8<-- [start:masked]
    mipp::vm<float> m = mipp::cmplt(va, vlimit);

    mipp::vd<float> v_z = mipp::load<mipp::Z>(m, ptr);        // inactive lanes: 0
    mipp::vd<float> v_s = mipp::load<mipp::S>(m, v_src, ptr); // inactive lanes: v_src
    mipp::store<mipp::M>(m, out_ptr, v_z);                    // inactive lanes: memory unchanged

    // LMUL = 2:
    mipp::vm<float, 2> vm2  = mipp::cmplt(wa, wlimit);
    mipp::vd<float, 2> w_z = mipp::loadu<mipp::Z, float, 2>(vm2, uptr);
    mipp::storeu<mipp::M, float, 2>(vm2, uout, w_z);
    // --8<-- [end:masked]
    float s[DOC_BUF];
    mipp::storeu(s, v_s);
    for (int i = 0; i < (int)mipp::N<float>(); i++) {
        const bool act = A[i] < 0.5f;
        DOC_CHECK(out_ptr[i] == (act ? A[i] : SENTINEL));
        DOC_CHECK(s[i] == (act ? A[i] : SRC[i]));
    }
    for (int i = 0; i < (int)mipp::N<float, 2>(); i++)
        DOC_CHECK(uout[i] == (A[i] < 0.5f ? A[i + 1] : SENTINEL));
}

// §3.1: gather
static void gather()
{
    const uint32_t* idx_ptr = IDX;
    const float* table = TABLE;
    mipp::vd<uint32_t> vmax_idx = mipp::set1<uint32_t>(LIMIT);
    // --8<-- [start:gather]
    mipp::vd<uint32_t> indices = mipp::load<uint32_t>(idx_ptr);
    mipp::vd<float> res = mipp::gather(table, indices);

    mipp::vm<float> m = mipp::cast_float32(mipp::cmplt(indices, vmax_idx)); // mask of the data
    mipp::vd<float> res_z = mipp::gather<mipp::Z, float, uint32_t>(m, table, indices);
    // --8<-- [end:gather]
    float r[DOC_BUF], z[DOC_BUF];
    mipp::storeu(r, res);
    mipp::storeu(z, res_z);
    for (int i = 0; i < (int)mipp::N<float>(); i++) {
        DOC_CHECK(r[i] == TABLE[IDX[i]]);
        DOC_CHECK(z[i] == (IDX[i] < LIMIT ? TABLE[IDX[i]] : 0.f));
    }
}

// §3.2: scatter
static void scatter()
{
    const uint32_t* idx_ptr = IDX;
    float* out_table = OUT;
    for (int i = 0; i < DOC_BUF; i++) OUT[i] = SENTINEL;
    mipp::vd<float> values = mipp::load<float>(A);
    mipp::vd<uint32_t> vmax_idx = mipp::set1<uint32_t>(LIMIT);
    // --8<-- [start:scatter]
    mipp::vd<uint32_t> indices = mipp::load<uint32_t>(idx_ptr);
    mipp::scatter(out_table, indices, values);

    mipp::vm<float> m = mipp::cast_float32(mipp::cmplt(indices, vmax_idx)); // mask of the data
    mipp::scatter<mipp::M, float, uint32_t>(m, out_table, indices, values);
    // --8<-- [end:scatter]
    for (int i = 0; i < (int)mipp::N<float>(); i++)
        DOC_CHECK(out_table[IDX[i]] == A[i]);
}

// §4: element extraction
static void extract()
{
    const float* ptr = A;
    // --8<-- [start:extract]
    mipp::vd<float> v = mipp::load<float>(ptr);
    float first_val = mipp::getfirst(v);
    float third_val = mipp::get(v, 2);

    // LMUL = 2: idx goes up to mipp::N<float, 2>() - 1
    mipp::vd<float, 2> w = mipp::load<float, 2>(ptr);
    float w_first = mipp::getfirst(w);
    float w_last  = mipp::get(w, mipp::N<float, 2>() - 1);
    // --8<-- [end:extract]
    DOC_CHECK(first_val == A[0]);
    DOC_CHECK(third_val == A[2]);
    DOC_CHECK(w_first == A[0]);
    DOC_CHECK(w_last == A[mipp::N<float, 2>() - 1]);
}

// §2.3: non-temporal stores and prefetch
static void streaming()
{
    const float* src = A;
    float* dst = OUT;
    const int n = DOC_BUF;
    // --8<-- [start:streaming]
    const int N = (int)mipp::N<float>();
    for (int i = 0; i + N <= n; i += N) {
        if (i + 16 * N < n)
            mipp::prefetch(src + i + 16 * N); // 16 registers ahead
        mipp::vd<float> v = mipp::load<float>(src + i);
        mipp::storent(dst + i, mipp::mul(v, mipp::set1<float>(2.f))); // dst aligned, not cached
    }
    mipp::storent_fence(); // before another thread reads dst
    // --8<-- [end:streaming]
    for (int i = 0; i < n; i++)
        DOC_CHECK(dst[i] == 2.f * A[i]);
}

// §2.4: first-faulting load, the length of a string
// --8<-- [start:loadu_ff]
size_t strlen_simd(const char* str)
{
    const int8_t* p = reinterpret_cast<const int8_t*>(str);
    size_t len = 0;
    for (;;) {
        int32_t n;
        mipp::vd<int8_t> v = mipp::loadu_ff<int8_t>(p, &n);      // n >= 1 lanes, read without a fault
        mipp::vm<int8_t> z = mipp::andb(mipp::cmpeq(v, mipp::set0<int8_t>()), // the lanes equal to 0...
                                        mipp::firstn<int8_t>(n));             // ...among the n lanes read
        int32_t i = mipp::findfirst(z);
        if (i >= 0) return len + i; // the end, found in the data
        p += n;                     // no 0 in the n lanes: the string goes on, p + n is accessible
        len += n;
    }
}
// --8<-- [end:loadu_ff]

static void loadu_ff()
{
    // strings of several lengths (up to more than 2 pages) at several offsets in a page: they cross the page
    // boundaries at different positions, where the emulation of loadu_ff stops
    const size_t page = MIPP_PAGE_SIZE, max_len = 3 * page;
    char* buf = static_cast<char*>(std::malloc(max_len + 2 * page));
    char* base = buf + (page - reinterpret_cast<uintptr_t>(buf) % page); // aligned on a page
    for (size_t len : {(size_t)0, (size_t)1, (size_t)15, (size_t)16, (size_t)17, (size_t)63, (size_t)100, page - 1,
                       page, page + 1, 2 * page + 37}) {
        for (size_t off : {(size_t)0, (size_t)1, (size_t)7, page - 64, page - 3, page - 1}) {
            char* str = base + off;
            if (off + len + 1 > max_len + page) continue;
            std::memset(str, 'a', len);
            str[len] = 0;
            DOC_CHECK(strlen_simd(str) == len);
            DOC_CHECK(strlen_simd(str) == std::strlen(str));
        }
    }
    std::free(buf);
}

int main()
{
    fill();
    load_store();
    masked();
    gather();
    scatter();
    extract();
    streaming();
    loadu_ff();
    return doc_status();
}
