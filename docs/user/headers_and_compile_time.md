# Headers & Compile Time

MIPP is header-only, so every translation unit that includes it pays for parsing the headers it pulls in. MIPP lets you choose how much you include, from one umbrella header down to a single function for one masking variant and one LMUL.

---

## 1. Header Tree

```text
include/
├── mipp.h                         # C API: everything
├── mipp.hpp                       # C++ Functional and C++ Object APIs: everything
└── mipp/
    ├── c/                         # C API
    │   ├── cat/<category>.h       #   one category (e.g. arithmetic.h)
    │   ├── fun/<function>.h       #   one function (e.g. add.h)
    │   ├── utils.h                #   allocation, alignment, dump
    │   └── transpose.h            #   transpositions
    ├── cpp/                       # C++ Functional and C++ Object APIs (same layout, .hpp, plus patterns.hpp)
    └── internal/                  # implementation details: never include directly
```

The `cat/` and `fun/` directories exist for the C API and the C++ APIs. Categories are the ones listed in [Function Support](../funcs_support/index.md) (`arithmetic`, `comparison`, `load`, `store`, `math`, ...).

The two C++ APIs share their headers: `mipp/cpp/fun/add.hpp` declares `mipp::add` on `mipp::vd` (C++ Functional) and on `mipp::Vd` (C++ Object), with the operators of the classes (`+` for `add`). A program that uses only one of the two APIs also parses the other one, a small part of the header.

The umbrella headers also include `utils`, `utils_obj`, `transpose` and `patterns`, which the `cat/` and `fun/` headers do not include. With these headers, include them yourself when you use what they define:

- `utils.h` / `utils.hpp`: `mipp_malloc`, `mipp_free`, `mipp_is_aligned`, `MIPP_REQUIRED_ALIGNMENT`, `mipp_prefetch`, `mipp_prefetchw`, `mipp_storent_fence` (the fence after the [non-temporal stores](memory_and_alignment.md#23-non-temporal-stores-prefetch)), `mipp::malloc`, `mipp::vector`, the C++ names of the same functions (`mipp::is_aligned`, `mipp::prefetch`, `mipp::storent_fence`...), the dump functions (`mipp_dump_*`, `mipp::dump`);
- `utils_obj.hpp` (Object API): `operator<<` and `mipp::reduce`. It includes the whole functions `add`, `mul`, `min`, `max`, `andb`, `orb` and `xorb` (and the functions that `reduce` and `operator<<` call: `storeu`, `tovd`, `lo`, `hi`, `loadu`, `set1`, `get`), which is why it is not part of `utils.hpp`;
- `transpose.h` / `transpose.hpp`: the transpositions (see [Rearrangements](rearrangements.md#7-transpositions));
- `patterns.hpp` (C++17): `mipp::permute<P>` and `mipp::permute2<P>` with a compile-time pattern (see [Rearrangements](rearrangements.md#8-patterns-known-at-compile-time-c17)).

---

## 2. Three Inclusion Levels

| Level | Example | Contents | Available in |
| :--- | :--- | :--- | :--- |
| **Monolithic** | `#include <mipp.hpp>` | All functions, all masking variants, all LMULs | Every distribution |
| **Coarse** (per function or category) | `#include <mipp/cpp/fun/add.hpp>` | One function (or category), all variants, all LMULs | Every distribution |
| **Fine** (per variant and/or LMUL) | `#include <mipp/cpp/fun/m/m2/add.hpp>` | One function, one variant, one LMUL | Release archives, or headers generated with `--granularity fine` (the default) |

### 2.1. Fine-Grained Headers

Fine-grained headers split each function along two axes: the masking variant (`u`, `m`, `z`, `s`, see [Masking Semantics](masking_semantics.md)) and the LMUL (`m1`, `m2`, `m4`, `m8`, and `d2` where [half-vectors](vector_types_and_lmul.md#half-vectors) exist):

```text
include/mipp/cpp/fun/
├── add.hpp              # coarse: all variants, all LMULs
├── m/add.hpp            # variant umbrella: masked add, all LMULs
├── m2/add.hpp           # LMUL umbrella: add with LMUL = 2, all variants
└── m/m2/add.hpp         # atom: masked add with LMUL = 2 only
```

The same layout exists for categories (`cat/m/m2/arithmetic.hpp`) and for the C and C++ APIs (`mipp/c/fun/m/m2/add.h`).

!!! warning "Include what you call"
    With fine-grained headers, a call only builds if the matching granule is included: the compilation fails, or the link does when another masked granule of the function is included in the C++ Functional API (the function template is then declared, but not the variant). For example, `mipp::add<mipp::Z>(m, a, b)` requires the `z` granule (`z/add.hpp`, `z/m1/add.hpp`, or a coarser header). Several granules of the same function can be included in the same translation unit.

    The [scalar forms](scalar_forms.md) have their own headers, at every granularity: `mipp::add(a, 2.f)` needs `fun/add_vs.hpp`, `mipp::sub(2.f, a)` needs `fun/sub_sv.hpp`, `mipp::fmadd(a, 2.f, c)` needs `fun/fmadd_vsv.hpp`. `fun/add.hpp` does not provide them; the category headers (`cat/arithmetic.hpp`) and the umbrella headers do.

### 2.2. Headers of Another ISA

Every header above gives the functions of the target. The functions of another ISA have the same tree, with the name of the ISA after the API:

```text
include/mipp/cpp/
├── fun/add.hpp              # add for the target
├── avx/fun/add.hpp          # add on AVX registers: mipp::vd<T, LMUL, mipp::ISA::AVX>
├── avx/fun/u/m1/add.hpp     # the same granules as for the target
└── scalar/cat/arithmetic.hpp
```

The ISA is `scalar`, `sse`, `avx`, `avx512`, `neon`, `sve` or `rvv`, and the C and C++ APIs have these headers (`mipp/c/<isa>/`, `mipp/cpp/<isa>/`). A header compiles when its ISA is the scalar one, the target, or an ISA that the target is built on (`sse` and `avx` on AVX-512, `sse` on AVX, `neon` on SVE); otherwise it stops the compilation with an error. The headers of the target never include them: using another ISA costs nothing to the code that does not. See [Explicit Architecture Selection](programming_model.md#34-explicit-architecture-selection).

The headers of the scalar ISA (`mipp/c/scalar/`, `mipp/cpp/scalar/`) are always generated. The ones of the other ISAs are an option of the header generator, `./gen_mipp_headers.py --multi-isa-headers`: it adds one public tree per ISA, and defines the macro `MIPP_MULTI_ISA_HEADERS` in the MIPP headers, so that a program can test whether they are there:

<!-- not-compiled: needs headers generated with --multi-isa-headers -->
```cpp
#include <mipp.hpp>
#if defined(MIPP_MULTI_ISA_HEADERS) && defined(MIPP_AVX512)
#include <mipp/cpp/avx/fun/add.hpp> // add on AVX registers, in a program built for AVX-512
#endif
```

---

## 3. Measured Impact

Compile time (wall clock, median of 2 runs) and compiler peak memory (RSS) for a translation unit containing **128 SIMD kernels**:

| API | Inclusion | Clang: time | Clang: peak RSS | GCC: time | GCC: peak RSS |
| :--- | :--- | ---: | ---: | ---: | ---: |
| C | Monolithic | 0.87 s | 155 MB | 0.90 s | 308 MB |
| | Coarse | 0.43 s | 106 MB | 0.62 s | 173 MB |
| | Fine | **0.23 s** | **80 MB** | **0.48 s** | **94 MB** |
| C++ Functional | Monolithic | 2.03 s | 326 MB | 2.32 s | 492 MB |
| | Coarse | 1.11 s | 215 MB | 1.37 s | 328 MB |
| | Fine | **0.67 s** | **157 MB** | **0.81 s** | **187 MB** |
| C++ Object | Monolithic | 2.03 s | 326 MB | 2.35 s | 500 MB |
| | Coarse | 1.14 s | 216 MB | 1.42 s | 340 MB |
| | Fine | **0.79 s** | **157 MB** | **0.89 s** | **197 MB** |
| *Raw intrinsics (reference)* | — | 0.16 s | 65 MB | 0.35 s | 68 MB |

Going from monolithic to fine-grained headers makes compilation **2× to 4× faster** and divides peak memory by **2 to 3**.

!!! note "Measurement setup"
    Apple M1 Pro (ARM NEON, LMUL = 1), AppleClang 21 and GCC 16, `-O3`, `-std=c99` for the C API (the C API targets C11 for `mipp_malloc`, which calls `aligned_alloc`: the libc of macOS also declares it in C99) and `-std=c++20` for the C++ APIs, October 2026. Kernels cycle over `float`, `double`, `int32_t` and `int64_t`, half of them using masked operations.

---

## 4. Which Level Should I Use?

| Situation | Recommendation |
| :--- | :--- |
| Prototyping, tests, small programs | Monolithic: one `#include`, nothing to maintain |
| Libraries and applications with many translation units | Coarse: include each function you use |
| Large builds, CI time or memory constrained, highly parallel builds | Fine: include only the variants and LMULs you call |

Switching level never changes the generated code: only the amount of parsing work changes.
