# Rearrangements

The rearrangements move lanes inside a register, or between two registers: reverse the lanes, interleave two registers, extract a window, broadcast a lane...

---

## 1. Whole Register, Whole Group

A rearrangement works on the **whole register**, and on the **whole group** of N × LMUL lanes for an LMUL above 1: `reverse` of a `float32` register of LMUL 2 reverses its 2N lanes, the lanes of the second register coming first. This is the only semantics that does not depend on the size of the registers (SVE and RVV) and on the way an ISA builds the LMUL groups (one register of RVV, several registers elsewhere).

Most functions also have a variant **by block of 128 bits**, suffix `_b128`: the operation is applied in each block of 128 bits of the register, independently. It is the native semantics of many x86 instructions (`unpcklps`, `shufps`, `palignr`), and the right one for data made of small fixed blocks (4 × `float32` coordinates, pairs of `float64` complex numbers). When the register is not larger than 128 bits (SSE, NEON, the half-vectors of SSE, NEON and AVX), `f_b128` is `f`.

| Function | Result | `_b128` |
| :--- | :--- | :---: |
| `reverse(a)` | `a[N-1], ..., a[0]` | yes |
| `swap2(a)` | `a1, a0, a3, a2, ...` | (pairs) |
| `dupeven(a)` / `dupodd(a)` | `a0, a0, a2, a2, ...` / `a1, a1, a3, a3, ...` | (pairs) |
| `ziplo(a, b)` / `ziphi(a, b)` | `a0, b0, a1, b1, ...` from the lower / upper halves | yes |
| `unziplo(a, b)` / `unziphi(a, b)` | even / odd lanes of `a` then `b` | yes |
| `zip(a)` / `unzip(a)` | planar to interleaved layout and back, in one register | — |
| `slide(a, b, n)` | window of N lanes at `n` in `a` then `b` (0 ≤ n ≤ N) | yes |
| `slideup(a, n)` / `slidedown(a, n)` | lanes moved up / down by `n`, zeros entering | yes |
| `rotate(a, n)` | lane i receives `a[(i + n) mod N]` (0 ≤ n < N) | yes |
| `bcast(a, k)` | `a[k]` in every lane (0 ≤ k < N) | yes |
| `insert(a, x, k)` | `a` with the lane `k` replaced by the scalar `x` (0 ≤ k < N), the inverse of `get` | — |
| `loadu_unzip(p)` / `storeu_zip(p, a)` | `unzip(loadu(p))` / `storeu(p, zip(a))` | — |
| `loadu_unzip2(p, a, b)` / `storeu_zip2(p, a, b)` | the same with one register per field: N structures of 2 fields separated into `a`, `b` / stored from them | — |
| `loadu_unzip3(p, a, b, c)` / `storeu_zip3(p, a, b, c)` | N structures of 3 fields separated into `a`, `b`, `c` / stored from them (also `4`: 4 fields) | — |
| `permute(a, idx)` | `a[idx[0]], a[idx[1]], ...` (indices < N) | yes |
| `permute2(a, b, idx)` | the same in `a` then `b` (indices < 2N) | — |
| `compress(a, m)` / `expand(a, m)` | active lanes packed first, zeros after / the inverse | — |
| `storeu_compress(p, a, m)` / `storeuf_compress(p, a, m)` | active lanes stored, their count returned | — |
| `loadu_expand(p, m)` | `count(m)` elements loaded into the active lanes | — |

`swap2`, `dupeven` and `dupodd` work on pairs of lanes, which never straddle two blocks: they have no `_b128` variant. The numbers of lanes (`n`, `k`) are counted in the whole group, or in a block for the `_b128` variants; a value out of the range is undefined behavior. They are ordinary `int32_t` arguments: a constant or a variable (see [§3.1](#31-constant-counts) for the constants).

The [mask variants](masking_semantics.md) apply the mask after the rearrangement (the merge masking keeps the lanes of the first register).

The names describe what happens to the lanes, not the instructions of one ISA ([Naming Conventions](../developer/reference/naming.md#names-that-differ-from-the-intrinsics)). The closest instructions, for the names that differ:

| MIPP | x86 | ARM | RVV |
| :--- | :--- | :--- | :--- |
| `slide(a, b, n)` | `alignr` | `ext` | `vslidedown` + `vslideup` |
| `slideup` / `slidedown` | `slli_si128` / `srli_si128` (bytes) | `ext` with zeros | `vslideup` / `vslidedown` |
| `bcast(a, k)` | `shuffle` / `permutexvar` | `dup` (element) | `vrgather` |
| `ziplo` / `ziphi` | `unpacklo` / `unpackhi` | `zip1` / `zip2` | — |
| `unziplo` / `unziphi` | `shuffle` | `uzp1` / `uzp2` | — |
| `dupeven` / `dupodd` | `moveldup` / `movehdup` | `trn1(a, a)` / `trn2(a, a)` | — |
| `swap2` | `shuffle` | `rev64` | — |
| `loadu_unzip` / `storeu_zip`, `loadu_unzip2` / `storeu_zip2` | — | `vld2` / `vst2` | `vlseg2` / `vsseg2` |
| `loadu_unzip3` / `storeu_zip3` | — | `vld3` / `vst3` | `vlseg3` / `vsseg3` |
| `loadu_unzip4` / `storeu_zip4` | — | `vld4` / `vst4` | `vlseg4` / `vsseg4` |
| `compress` | `vcompressps` (AVX-512) | `svcompact` (SVE) | `vcompress` |

---

## 2. Named Rearrangements

Two registers interleaved, then separated again. The interleaving of two registers of LMUL 1 is a register of LMUL 2: `combine(ziplo(a, b), ziphi(a, b))`, whose halves `lo` and `hi` give back `a` and `b` with `unziplo` and `unziphi`.

=== "C API"

    ```c
    --8<-- "examples/doc/rearrangements/c.c:named"
    ```

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/rearrangements/fun.cpp:named"
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/rearrangements/obj.cpp:named"
    ```

---

## 3. Windows and Broadcasts

`slide(a, b, n)` is the `alignr` of x86 and the `ext` of ARM; `rotate(a, n)` is `slide(a, a, n)`, and `slidedown(a, n)` is `slide(a, 0, n)`.

=== "C API"

    ```c
    --8<-- "examples/doc/rearrangements/c.c:slide"
    ```

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/rearrangements/fun.cpp:slide"
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/rearrangements/obj.cpp:slide"
    ```

### 3.1. Constant Counts

The number of lanes of `slide`, `slideup`, `slidedown`, `rotate`, `bcast` (and their `_b128` variants), the lane of `get` and `insert` and the count of `lshift` / `rshift` / `rshiftl` / `rshiftround` / `rotl` / `rotr` (`lshift_vs` ... `rotr_vs` in C) are often constants. Many instructions only exist with a constant encoded in them, an **immediate**: `palignr`, `pshufd`, `pextrd`, `pinsrd`, `insertps` on x86, `ext`, `dup` (element), `umov`, `ins` (`vsetq_lane`), `shl` / `sshr` / `srshr` on NEON. The same function serves both cases:

- with a **variable**, the function runs its dynamic body: `slide` through `permute2` and indices `i + n` (`pshufb`, `vpermps`, `vpermt2ps`, `tbl`), `svsplice` on SVE, `vslidedown` / `vslideup` on RVV;
- with a **constant**, once the function is inlined (any optimization level but `-O0`), the immediate instruction: the function tests `__builtin_constant_p(n)` and selects it at compile time, at no run-time cost. These functions are declared `MIPP_FORCE_INLINE` (`always_inline` with GCC and Clang, `__forceinline` with MSVC), so that the constant always reaches the test, even in large translation units; define `MIPP_FORCE_INLINE` as `inline` before including MIPP to let the compiler choose. `get` needs no such test: its dynamic body (store, then read of the lane) already becomes an extraction (`pextrd`, `vextracti128`, `umov`...) when the lane is a constant, with GCC as with Clang.

The C++ APIs also have a **template version**, `mipp::slide<2>(a, b)`, `mipp::get<3>(r)`, `mipp::insert<3>(r, x)`, `mipp::lshift<4>(r)`: the value must be a constant, and a value out of the range is a compilation error (`static_assert`). It calls the same function with the constant.

=== "C API"

    ```c
    --8<-- "examples/doc/rearrangements/c.c:immediates"
    ```

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/rearrangements/fun.cpp:immediates"
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/rearrangements/obj.cpp:immediates"
    ```

The immediate instructions are written for the unmasked functions of LMUL 1 on SSE, AVX (most of them need AVX2), AVX-512 and NEON (AArch64; `insert` on ARMv7 too), where the instruction exists for the type. The masked variants call them; with an LMUL above 1, `slide` (and `rotate`, `slideup`, `slidedown`) slides the registers of the groups two by two with the LMUL 1 function when the count is a constant, and the other functions work register by register: the constant reaches the immediate instructions through the inlining. With `-O0`, or when the compiler does not inline the function, the dynamic body runs: the result is the same.

---

## 4. Interleaved Data

`loadu_unzip` loads N elements and separates the even and the odd ones: with LMUL 2, the two registers of LMUL 1 are the even and the odd elements of 2N elements, as ARM `vld2`. Below, the real and imaginary parts of N complex numbers.

=== "C API"

    ```c
    --8<-- "examples/doc/rearrangements/c.c:interleaved"
    ```

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/rearrangements/fun.cpp:interleaved"
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/rearrangements/obj.cpp:interleaved"
    ```

`loadu_unzip2(p, a, b)` and `storeu_zip2(p, a, b)` do the same with one register per field: `a` receives the N even elements and `b` the N odd ones, as the two halves of the LMUL 2 register of `loadu_unzip`, without the LMUL 2 register.

The structures of 3 or 4 fields (RGB or RGBA pixels, xyz points...) have functions of the same form, which give one register per field: `loadu_unzip3(p, a, b, c)` loads N structures, 3N elements, and writes the field 0 of the N structures in `a`, the field 1 in `b` and the field 2 in `c` (the lane i of `a` is `p[3i]`); `storeu_zip3(p, a, b, c)` stores them back as N structures. `loadu_unzip4` and `storeu_zip4` do the same with 4 fields. The registers are written through pointers in C and through references in C++, where their type gives the datatype and the LMUL: with LMUL 2, the registers hold 2N structures. They are native on NEON (`vld3` / `vld4`), SVE (`svld3` / `svld4`) and RVV (`vlseg3` / `vlseg4`, and a strided load per field when LMUL × fields > 8, where the segment loads do not exist: from LMUL 4 with 3 or 4 fields, at LMUL 8 with 2); the other ISAs use a gather per field. Below, N pixels (r, g, b) stored as (b, g, r).

=== "C API"

    ```c
    --8<-- "examples/doc/rearrangements/c.c:structures"
    ```

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/rearrangements/fun.cpp:structures"
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/rearrangements/obj.cpp:structures"
    ```

---

## 5. Permutations

`permute(a, idx)` gives `a[idx[i]]` in the lane i. The indices are a register of unsigned integers of the width of the elements (`uint32_t` for `float32`), below N, the number of lanes of the whole group (2N for `permute2`, the number of lanes of a block for `permute_b128`); other values are undefined behavior. The indices of the 8-bit types cannot reach the lanes from 256.

=== "C API"

    ```c
    --8<-- "examples/doc/rearrangements/c.c:permute"
    ```

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/rearrangements/fun.cpp:permute"
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/rearrangements/obj.cpp:permute"
    ```

---

## 6. Compress and Expand

`compress(a, m)` packs the active lanes of `a` at the beginning of the register, in order, and zeroes the other lanes; `expand(a, m)` is the inverse. `count(m)` is the number of active lanes. To store the result:

- `storeu_compress(p, a, m)` writes **exactly** the `count(m)` active lanes and returns this count;
- `storeuf_compress(p, a, m)` writes a **whole register** (the lanes after the count are unspecified) and returns the count: faster on the ISAs without a native masked store (SSE, AVX2, NEON). The memory of N elements from `p` must be writable: in a filter loop, each call overwrites the extra elements of the previous one, and the output needs N elements of margin.

`loadu_expand(p, m)` reads exactly `count(m)` elements. These functions have no half-vector (`d2`) version.

=== "C API"

    ```c
    --8<-- "examples/doc/rearrangements/c.c:filter"
    ```

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/rearrangements/fun.cpp:filter"
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/rearrangements/obj.cpp:filter"
    ```

---

## 7. Transpositions

`mipp::transpose<T>(t)` transposes a square matrix held in registers, in place: `t` is an array of N registers (N = `N<T, LMUL>()`), the rows of the matrix, and `t[i]` then holds its column `i` (the lane `j` of `t[i]` is the former lane `i` of `t[j]`).

`mipp::transpose_b128<T>(t)` takes K = 16 / `sizeof(T)` registers (4 for `float32`, 8 for `int16`, 16 for `int8`) and transposes the K × K matrix of each block of 128 bits, independently: an AVX register holds two such matrices side by side. When the registers have 128 bits (SSE, NEON), it is `transpose`. Its usual use is the passage from an array of small structures (points x, y, z, w) to one register per field, and back. With registers of more than 128 bits, the points are not in the order of the memory in the registers of the fields, which does not matter to the operations lane by lane: the second transposition puts them back.

In C, there is a function per datatype and LMUL: `mipp_transpose_float32(t)`, `mipp_transpose_b128_int8_m2(t)`... (no `_d2` version of `transpose_b128` when the registers have 128 bits). In C++, the number of registers is part of the type of the array: a wrong number does not compile (in C, an array parameter is a pointer). The Object API deduces `T` and `LMUL` (`mipp::transpose(t)`); the Functional API needs them, as `mipp::dump`.

=== "C API"

    ```c
    --8<-- "examples/doc/rearrangements/c.c:transpose"
    --8<-- "examples/doc/rearrangements/c.c:transpose_b128"
    ```

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/rearrangements/fun.cpp:transpose"
    --8<-- "examples/doc/rearrangements/fun.cpp:transpose_b128"
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/rearrangements/obj.cpp:transpose"
    --8<-- "examples/doc/rearrangements/obj.cpp:transpose_b128"
    ```

Both are log2(K) steps of K / 2 `ziplo` / `ziphi` (`_b128` for `transpose_b128`), K log2(K) rearrangements: the usual transpositions of SSE, NEON, SVE and AVX-512 (8 `unpcklps` / `zip1`... for 4 × 4 `float32`). On AVX, where `ziplo` crosses the two blocks of 128 bits, `transpose` applies `transpose_b128` to each half of the rows, then exchanges the halves of the registers (`lo`, `hi`, `combine`): 24 rearrangements for 8 × 8 `float32` with AVX2 and Clang (`unpcklps`, `unpckhps`, `vperm2f128`, `vinsertf128`), as MIPPv1, against 48 with `ziplo` and `ziphi`. The arrays grow with the number of lanes: from 32 registers or so (`int8` on AVX2, `int16` on AVX-512), they do not fit in the register file and live in memory.

The transpositions are written once, on top of the generated functions: they are in `mipp/c/transpose.h`, `mipp/cpp/transpose.hpp` and `mipp/obj/transpose.hpp`, included by `mipp.h`, `mipp.hpp` and `mipp_obj.hpp` but not by the [per-function headers](headers_and_compile_time.md).

---

## 8. Patterns Known at Compile Time (C++17)

With C++17, `mipp::permute<P>(a)` and `mipp::permute2<P>(a, b)` take the indices from a **pattern** `P`: a type with a function `static constexpr int get(int i, int n)` that gives the source lane of the lane `i` of the result, `n` being the number of lanes of the whole group (`[0, n)` for `permute`, `[0, 2n)` for `permute2`), or `-1` for a zero. The registers can be of any LMUL, half-vectors included. The number of lanes is a constant of the compilation on every ISA (SVE and RVV with a fixed register size), so the indices are known by the compiler:

- a pattern of a named rearrangement is replaced by its function: `reverse`, `rotate`, `bcast`, `slideup`, `slidedown`, `swap2`, `dupeven`, `dupodd` for one register; `slide`, `ziplo`, `ziphi`, `unziplo`, `unziphi` for two registers (and `permute` when all the indices of `permute2` are in one register);
- the other patterns are a `permute` / `permute2` with a constant table of indices, then a `select` for the zeros; with 8-bit elements and more than 256 lanes (or 128 for `permute2`), through memory.

An index out of `[-1, n)` (`[-1, 2n)` for `permute2`) is a compilation error. The patterns are an option of C++17: the C++11 API has the functions with indices in a register ([§5](#5-permutations)). They are in `mipp/cpp/patterns.hpp` and `mipp/obj/patterns.hpp`, included by `mipp.hpp` and `mipp_obj.hpp` but not by the [per-function headers](headers_and_compile_time.md): they pull about twenty functions, fifteen of them rearrangements.

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/patterns/fun.cpp:patterns"
    --8<-- "examples/doc/patterns/fun.cpp:calls"
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/patterns/obj.cpp:patterns"
    --8<-- "examples/doc/patterns/obj.cpp:calls"
    ```

---

## 9. Implementation Levels

The rearrangements are native on most ISAs: `svrev`, `svzip1`, `svuzp1`, `svsplice`, `svdup_lane`, `svtbl`, `svcompact` on SVE; `vzip1q`, `vuzp1q`, `vtrn1q`, `vrev64q`, `vqtbl1q` on NEON (AArch64); `unpcklps`, `shufps`, `vpermps`, `vpermt2ps`, `pshufb`, `vcompressps` on x86; `vrgather`, `vcompress`, `viota`, `vslideup` / `vslidedown` on RVV. `permute` of SSE and NEON computes the byte indices of the lanes for `pshufb` / `vqtbl1q`, and `compress` of SSE, AVX2 and NEON (32 and 64-bit elements) reads the shuffle of the mask in a small table of the headers. The others are generic (a slide through memory, `get` and `set1` for a broadcast) or, for some types and ISAs, written lane by lane (Level 3); the levels of each function are in its [reference page](../funcs_support/index.md).

With a software LMUL (every ISA but RVV), the LMUL > 1 versions combine the LMUL 1 functions on the registers of the group (`reverse` of LMUL 2: the two registers swapped and reversed). The half-vectors of SSE, NEON and SVE (a register of which only the lower half is used) go through the scalar functions.
