---
hide:
  - navigation
---

# Why MIPPv2: Architecture & Technical Relevance

MIPPv2 provides portable, zero-overhead SIMD computing across x86, ARM, and RISC-V targets through an offline code generation pipeline, a deterministic fallback engine, and three APIs (C, C++ Functional, C++ Object) sharing the same implementation.

---

## 1. Motivation & Philosophy

Several mature SIMD wrappers exist today (see the [comparison](#simd-wrappers-comparison) below), and MIPP does not try to replace them. Its place is the one it has had since MIPPv1, in 2016: a wrapper born in an academic setting, made for teaching and research as much as for production code.

- **Made to be read.** Opening a function shows the instructions it runs. The [API Explorer](explorer/index.md) shows, for a function, a datatype and a target, the code that is compiled and what it is built from.
- **For beginners and experts.** The same library serves a first SIMD loop (`a + b` on two `mipp::Vd`) and fine control over masking, register groups and targets.
- **Made to follow the hardware.** Supporting a new SIMD extension means describing it, not rewriting the library ([Adding an ISA](developer/tutorials/add_isa.md)).
- **Not bound to one language.** The registry of the functions (names, prototypes, datatypes, mask variants) does not depend on a language: the generator writes each API from it. MIPPv2 generates C and C++ today; another language would be an extension to the generator.
- **Open source.** MIPP is released under the MIT license, and will remain so.

MIPPv2 was written with the help of generative AI, in a way its design keeps under control: see [Generative AI in MIPPv2](developer/generative_ai.md).

---

## 2. Key Architectural Principles

![MIPPv2 architecture: three APIs (C, C++ Functional, C++ Object) share one implementation that picks, per function, datatype and target, the first available level among L0 native, L1 dedicated emulation, L2 generic emulation and L3 scalar fallback; targets SSE, AVX, AVX-512, NEON, SVE, RVV and Scalar](assets/images/architecture.svg){ width="680" }

### 2.1. Three APIs
Three complementary interfaces mapping to the same inlined instructions:

- **C API (`<mipp.h>`, C11)**: Explicit type-suffixed functions (`mipp_add_float32`) for pure C codebases and embedded targets.
- **C++ Functional API (`<mipp.hpp>`, C++11)**: Overloaded functions under namespace `mipp::` (`mipp::add(a, b)`), with datatype and LMUL deduced from the register types.
- **C++ Object API (`<mipp_obj.hpp>`, C++11)**: Register classes (`mipp::Vd`, `mipp::Vm`) with complete operator overloading.

### 2.2. Deterministic 4-Level Fallback Hierarchy
Every function compiles on every target, for all its data types, and uses the best available level: **Level 0 (Native Hardware)**, **Level 1 (Dedicated Emulation)**, **Level 2 (Generic Emulation)** or **Level 3 (Scalar Fallback)**. A few functions are not implemented yet in two configurations (ARMv7 NEON, RVV without 64-bit elements): they compile but stop at run time. See [Implementation Levels](user/implementation_levels.md) and its [known limitations](user/implementation_levels.md#known-limitations).

### 2.3. Generalized Length Multiplier (LMUL)

Uniform vector register grouping ($\text{LMUL} \in \{1, 2, 4, 8\}$), plus half-vectors (`d2`, $\text{LMUL} = 1/2$):

- **Hardware (RVV 1.0)**: Native vector register grouping (`vfloat32m2_t`, `vfloat32m4_t`) and fractional registers (`vfloat32mf2_t`).
- **Software (x86, ARM)**: Binary register pairs unrolled at compile time.
- **Scalar target**: Flat arrays of $N \times \text{LMUL}$ elements.

See [Vector Types & LMUL](user/vector_types_and_lmul.md).

### 2.4. Explicit 4-Variant Masking Model

Standardized execution semantics across all operations:

- **Unmasked** (`U`, no suffix): Unconditional vector computation.
- **Merge-Masked** (`M`, `_maskm`): Inactive elements keep the first operand: $\text{res}_i = \begin{cases} f(a_i, b_i) & \text{if } m_i = 1 \\ a_i & \text{if } m_i = 0 \end{cases}$
- **Zero-Masked** (`Z`, `_maskz`): Zeroes inactive elements: $\text{res}_i = \begin{cases} f(a_i, b_i) & \text{if } m_i = 1 \\ 0 & \text{if } m_i = 0 \end{cases}$
- **Source-Masked** (`S`, `_masks`): Inactive elements take the values of a source vector: $\text{res}_i = \begin{cases} f(a_i, b_i) & \text{if } m_i = 1 \\ \text{src}_i & \text{if } m_i = 0 \end{cases}$

See [Masking Semantics](user/masking_semantics.md) for the complete reference.

---

<a id="simd-wrappers-comparison"></a>
<a id="3-comparison-with-existing-simd-solutions"></a>
## 3. Comparison with Existing SIMD Solutions

Choosing the right SIMD library depends on language requirements, compilation constraints, and portability goals. The tables below reflect the state of each project as of December 2026. To port a program written for MIPPv1, see [Migrating from MIPPv1](user/migrating_from_mippv1.md).

### Features

<div class="mipp-compare" markdown>

|  | [MIPPv2](https://github.com/aff3ct/mipp/tree/develop) | [MIPPv1](https://github.com/aff3ct/mipp/tree/master) | [Highway](https://github.com/google/highway) | [xsimd](https://github.com/xtensor-stack/xsimd) | [SIMDe](https://github.com/simd-everywhere/simde) | [Eve](https://github.com/jfalcou/eve) | [nSIMD](https://github.com/agenium-scale/nsimd) | [Vc](https://github.com/VcDevel/Vc) | [VCL](https://github.com/vectorclass/version2) | [std::simd](https://www.open-std.org/jtc1/sc22/wg21/docs/papers/2024/p1928r15.pdf) | Raw intrinsics | Auto-vectorization |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| C API | <span class="y">✓</span> <small>`<mipp.h>`</small> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> | <span class="y">✓</span> <small>Vendor intrinsic names</small> | <span class="n">—</span> | <span class="y">✓</span> <small>`nsimd.h`</small> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> | <span class="p">◐</span> <small>Vendor-specific</small> | <span class="na">n/a</span> |
| C++ operator overloading | <span class="y">✓</span> <small>`Vd`</small> | <span class="y">✓</span> <small>`Reg`</small> | <span class="p">◐</span> <small>Not on SVE / RVV</small> | <span class="y">✓</span> <small>`batch`</small> | <span class="n">—</span> | <span class="y">✓</span> <small>`wide`</small> | <span class="y">✓</span> <small>`pack`</small> | <span class="y">✓</span> <small>`Vector`</small> | <span class="y">✓</span> <small>`Vec…`</small> | <span class="y">✓</span> <small>`simd`</small> | <span class="n">—</span> | <span class="na">n/a</span> |
| Complete fallback | <span class="y">✓</span> <small>Levels 0–3 ([exceptions](user/implementation_levels.md#known-limitations))</small> | <span class="n">—</span> <small>Ad hoc</small> | <span class="y">✓</span> <small>`EMU128` / `SCALAR`</small> | <span class="p">◐</span> <small>Opt-in `emulated`</small> | <span class="y">✓</span> <small>Portable C fallbacks</small> | <span class="y">✓</span> <small>`emulated_` ABI</small> | <span class="y">✓</span> <small>CPU emulation</small> | <span class="y">✓</span> <small>Scalar implementation</small> | <span class="p">◐</span> <small>x86 only, down to SSE2</small> | <span class="y">✓</span> <small>Mandated by ISO</small> | <span class="n">—</span> <small>Compile error</small> | <span class="n">—</span> <small>Silent scalar code</small> |
| RISC-V Vector 1.0 | <span class="p">◐</span> <small>Fixed-width</small> | <span class="n">—</span> | <span class="y">✓</span> <small>Scalable & fixed</small> | <span class="p">◐</span> <small>Fixed-width</small> | <span class="p">◐</span> <small>Partial</small> | <span class="p">◐</span> <small>Fixed-width, unreleased</small> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> <small>GCC 16: x86 only</small> | <span class="p">◐</span> <small>Built-ins, VLA / fixed</small> | <span class="p">◐</span> <small>Unpredictable</small> |
| ARM SVE | <span class="p">◐</span> <small>Fixed-width</small> | <span class="n">—</span> | <span class="y">✓</span> <small>Scalable & fixed</small> | <span class="p">◐</span> <small>Fixed-width</small> | <span class="p">◐</span> <small>Partial</small> | <span class="p">◐</span> <small>Fixed-width</small> | <span class="y">✓</span> <small>Scalable & fixed</small> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> <small>GCC 16: x86 only</small> | <span class="p">◐</span> <small>ACLE, VLA / fixed</small> | <span class="p">◐</span> <small>Unpredictable</small> |
| Generalized LMUL ($1,2,4,8$) | <span class="y">✓</span> <small>Plus half-vectors</small> | <span class="n">—</span> | <span class="p">◐</span> <small>RVV only (`kPow2`)</small> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> <small>RVV only</small> | <span class="n">—</span> |
| Other architectures | <span class="n">—</span> | <span class="n">—</span> | <span class="y">✓</span> <small>PowerPC, WASM, LoongArch, IBM Z</small> | <span class="y">✓</span> <small>PowerPC, WASM, LoongArch, IBM Z</small> | <span class="y">✓</span> <small>PowerPC, WASM, LoongArch, IBM Z</small> | <span class="p">◐</span> <small>PowerPC</small> | <span class="p">◐</span> <small>PowerPC</small> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> | <span class="p">◐</span> <small>Vendor-specific</small> | <span class="y">✓</span> <small>Compiler targets</small> |
| Published math accuracy | <span class="n">—</span> <small>Not yet</small> | <span class="n">—</span> | <span class="y">✓</span> <small>Max ulp per function</small> | <span class="n">—</span> | <span class="n">—</span> | <span class="n">—</span> | <span class="y">✓</span> <small>SLEEF, 1 or 3.5 ulp</small> | <span class="n">—</span> | <span class="y">✓</span> <small>Typically < 2 ulp</small> | <span class="n">—</span> <small>Unspecified by ISO</small> | <span class="na">n/a</span> | <span class="na">n/a</span> |
| Dispatch | Static | Static | Static & dynamic | Static & dynamic | Static | Static | Static & dynamic | Static | Static <small>Manual dynamic</small> | Static | Static <small>Manual dynamic</small> | Static <small>Dynamic via `target_clones`</small> |
| Minimum standard | C11 / C++11 | C++11 | C++17 | C++17 | C99 | C++20 | C89 / C++98 | C++11 | C++17 | C++26 | C99 / C++11 | C99 / C++11 |
| Implementation | Generated <small>Python</small> | Handwritten <small>C++</small> | Handwritten <small>Templates</small> | Handwritten <small>Templates</small> | Handwritten <small>C</small> | Handwritten <small>C++20</small> | Generated <small>Python + macros</small> | Handwritten <small>Templates</small> | Handwritten <small>Classes</small> | Handwritten <small>Templates</small> | Manual | Compiler |

</div>

<p class="mipp-compare-legend"><span class="y">✓</span> Supported &nbsp;·&nbsp; <span class="p">◐</span> Partial &nbsp;·&nbsp; <span class="n">—</span> Not supported</p>

**Compile time.** One small kernel (loads, `fmadd`, `exp`, store and reduction on `float`), compiled for NEON with AppleClang 21 on an Apple M1 (`-O2`, best of 5 runs, December 2026): raw intrinsics 0.16 s (without `exp`), MIPPv2 fine-grained headers 0.62 s, MIPPv2 per-function headers 0.82 s, Highway 1.4.0 0.91 s, MIPPv2 umbrella header `<mipp.hpp>` 9.0 s. Highway is the only other library measured. See [Headers & Compile Time](user/headers_and_compile_time.md) for the inclusion levels.

### Project Status

<div class="mipp-compare mipp-compare--status" markdown>

| Project | Latest release | License | Stars | Commits / year | Contributors | Last commit |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
--8<-- "docs/includes/generated/mippv2_release_row.md"
| [MIPPv1](https://github.com/aff3ct/mipp/tree/master) | Untagged <small>`master`, 2026-04-15</small> | MIT | [![Stars](https://img.shields.io/github/stars/aff3ct/mipp?style=flat-square&label=&color=64748b)](https://github.com/aff3ct/mipp) | [![Commits per year](https://img.shields.io/github/commit-activity/y/aff3ct/mipp/master?style=flat-square&label=&color=64748b)](https://github.com/aff3ct/mipp/commits/master) | [![Contributors](https://img.shields.io/github/contributors/aff3ct/mipp?style=flat-square&label=&color=64748b)](https://github.com/aff3ct/mipp/graphs/contributors) | [![Last commit](https://img.shields.io/github/last-commit/aff3ct/mipp/master?style=flat-square&label=&color=64748b)](https://github.com/aff3ct/mipp/commits/master) |
| [Highway](https://github.com/google/highway) | 1.4.0 <small>2026-04-23</small> | Apache-2.0 / BSD-3-Clause | [![Stars](https://img.shields.io/github/stars/google/highway?style=flat-square&label=&color=64748b)](https://github.com/google/highway) | [![Commits per year](https://img.shields.io/github/commit-activity/y/google/highway?style=flat-square&label=&color=64748b)](https://github.com/google/highway/commits) | [![Contributors](https://img.shields.io/github/contributors/google/highway?style=flat-square&label=&color=64748b)](https://github.com/google/highway/graphs/contributors) | [![Last commit](https://img.shields.io/github/last-commit/google/highway?style=flat-square&label=&color=64748b)](https://github.com/google/highway/commits) |
| [xsimd](https://github.com/xtensor-stack/xsimd) | 14.3.0 <small>2026-07-15</small> | BSD-3-Clause | [![Stars](https://img.shields.io/github/stars/xtensor-stack/xsimd?style=flat-square&label=&color=64748b)](https://github.com/xtensor-stack/xsimd) | [![Commits per year](https://img.shields.io/github/commit-activity/y/xtensor-stack/xsimd?style=flat-square&label=&color=64748b)](https://github.com/xtensor-stack/xsimd/commits) | [![Contributors](https://img.shields.io/github/contributors/xtensor-stack/xsimd?style=flat-square&label=&color=64748b)](https://github.com/xtensor-stack/xsimd/graphs/contributors) | [![Last commit](https://img.shields.io/github/last-commit/xtensor-stack/xsimd?style=flat-square&label=&color=64748b)](https://github.com/xtensor-stack/xsimd/commits) |
| [SIMDe](https://github.com/simd-everywhere/simde) | v0.8.2 <small>2024-05-02; v0.8.4-rc3 pre-release, 2026-02-22</small> | MIT | [![Stars](https://img.shields.io/github/stars/simd-everywhere/simde?style=flat-square&label=&color=64748b)](https://github.com/simd-everywhere/simde) | [![Commits per year](https://img.shields.io/github/commit-activity/y/simd-everywhere/simde?style=flat-square&label=&color=64748b)](https://github.com/simd-everywhere/simde/commits) | [![Contributors](https://img.shields.io/github/contributors/simd-everywhere/simde?style=flat-square&label=&color=64748b)](https://github.com/simd-everywhere/simde/graphs/contributors) | [![Last commit](https://img.shields.io/github/last-commit/simd-everywhere/simde?style=flat-square&label=&color=64748b)](https://github.com/simd-everywhere/simde/commits) |
| [Eve](https://github.com/jfalcou/eve) | v2023.02.15 <small>2023-02-15, no release since, active development</small> | BSL-1.0 | [![Stars](https://img.shields.io/github/stars/jfalcou/eve?style=flat-square&label=&color=64748b)](https://github.com/jfalcou/eve) | [![Commits per year](https://img.shields.io/github/commit-activity/y/jfalcou/eve?style=flat-square&label=&color=64748b)](https://github.com/jfalcou/eve/commits) | [![Contributors](https://img.shields.io/github/contributors/jfalcou/eve?style=flat-square&label=&color=64748b)](https://github.com/jfalcou/eve/graphs/contributors) | [![Last commit](https://img.shields.io/github/last-commit/jfalcou/eve?style=flat-square&label=&color=64748b)](https://github.com/jfalcou/eve/commits) |
| [nSIMD](https://github.com/agenium-scale/nsimd) | v3.0.1 <small>2021-10-19, unmaintained since</small> | MIT | [![Stars](https://img.shields.io/github/stars/agenium-scale/nsimd?style=flat-square&label=&color=64748b)](https://github.com/agenium-scale/nsimd) | [![Commits per year](https://img.shields.io/github/commit-activity/y/agenium-scale/nsimd?style=flat-square&label=&color=64748b)](https://github.com/agenium-scale/nsimd/commits) | [![Contributors](https://img.shields.io/github/contributors/agenium-scale/nsimd?style=flat-square&label=&color=64748b)](https://github.com/agenium-scale/nsimd/graphs/contributors) | [![Last commit](https://img.shields.io/github/last-commit/agenium-scale/nsimd?style=flat-square&label=&color=64748b)](https://github.com/agenium-scale/nsimd/commits) |
| [Vc](https://github.com/VcDevel/Vc) | 1.4.5 <small>2024-06-06, maintenance mode</small> | BSD-3-Clause | [![Stars](https://img.shields.io/github/stars/VcDevel/Vc?style=flat-square&label=&color=64748b)](https://github.com/VcDevel/Vc) | [![Commits per year](https://img.shields.io/github/commit-activity/y/VcDevel/Vc?style=flat-square&label=&color=64748b)](https://github.com/VcDevel/Vc/commits) | [![Contributors](https://img.shields.io/github/contributors/VcDevel/Vc?style=flat-square&label=&color=64748b)](https://github.com/VcDevel/Vc/graphs/contributors) | [![Last commit](https://img.shields.io/github/last-commit/VcDevel/Vc?style=flat-square&label=&color=64748b)](https://github.com/VcDevel/Vc/commits) |
| [VCL](https://github.com/vectorclass/version2) | v2.02.03 <small>2026-04-14</small> | Apache-2.0 | [![Stars](https://img.shields.io/github/stars/vectorclass/version2?style=flat-square&label=&color=64748b)](https://github.com/vectorclass/version2) | [![Commits per year](https://img.shields.io/github/commit-activity/y/vectorclass/version2?style=flat-square&label=&color=64748b)](https://github.com/vectorclass/version2/commits) | [![Contributors](https://img.shields.io/github/contributors/vectorclass/version2?style=flat-square&label=&color=64748b)](https://github.com/vectorclass/version2/graphs/contributors) | [![Last commit](https://img.shields.io/github/last-commit/vectorclass/version2?style=flat-square&label=&color=64748b)](https://github.com/vectorclass/version2/commits) |
| [std::simd](https://www.open-std.org/jtc1/sc22/wg21/docs/papers/2024/p1928r15.pdf) | C++26 <small>P1928R15, 2024; experimental and x86 only in GCC 16.1, no `<simd>` header in libc++</small> | Compiler / standard library | <span class="na">n/a</span> | <span class="na">n/a</span> | <span class="na">n/a</span> | <span class="na">n/a</span> |

</div>

### Key Differentiators for MIPPv2

1. **Dual-Ecosystem (C & Modern C++)**: Most modern wrappers require C++17 or C++20. nSIMD, which also had a C API generated by Python, has not been maintained since 2021, and SIMDe exposes the vendor intrinsics rather than a portable abstraction. MIPPv2 has a C11 API next to its two C++11 APIs ([§2.1](#21-three-apis)).
2. **Expressive Syntax without Portability Sacrifices**: While Google Highway restricts operator overloading to fixed-width targets to accommodate sizeless SVE / RVV vectors, MIPPv2 retains natural operator expressions (`va + vb`) across all fixed-width targets.
3. **Deterministic 4-Level Fallback Guarantee**: Missing CPU instructions never cause compilation failures: every function compiles on every target, for every datatype it supports ([§2.2](#22-deterministic-4-level-fallback-hierarchy)). Compiling everywhere does not mean vectorized everywhere: Level 3 is a scalar loop, used by 5 % to 11 % of the (function, datatype) pairs depending on the ISA. The [API Explorer](explorer/index.md) shows the level of each one.
4. **Pragmatic Fixed-Width Design (RVV & SVE)**: Targeting compile-time vector widths (`-mrvv-vector-bits` / `-msve-vector-bits`) preserves compile-time constants (`MIPP_N_FLOAT32`, ...) and straightforward struct layouts. The price is one binary per vector width ([below](#when-highway-is-a-better-fit)).
5. **Predictable Assembly vs. Auto-Vectorization**: Compiler auto-vectorization (`-O3`) is fragile and can silently de-vectorize loops upon subtle code changes. MIPP guarantees explicit, deterministic SIMD instructions.
6. **Automated Offline Code Generation**: Shifting metaprogramming offline into a Python engine (`generator/`) yields three major engineering benefits:
    - **Fine-Grained Modular Headers**: Programmatic synthesis enables headers restricted to one function, one masking variant and one LMUL (e.g. `<mipp/obj/fun/m/m2/add.hpp>`). Including only what is needed makes compilation several times faster, and lighter in memory, than with the umbrella header (see the [measurement above](#features) and [Headers & Compile Time](user/headers_and_compile_time.md)).
    - **Declarative Single Source of Truth**: Opcode mappings, fallbacks, unit tests, and documentation are generated from central JSON registries, enabling rapid maintenance and eliminating documentation drift.
    - **Fast Builds with Zero Indirection**: Replaces deep C++ template instantiations and macro bloat with flat, strongly typed inlines where IDEs jump directly to native intrinsics. The umbrella header is the exception: it includes every function, variant and LMUL, and is slow to compile.

### When Highway Is a Better Fit

MIPPv2 is not the best choice for every project. [Google Highway](https://github.com/google/highway), the most complete of the libraries above, is ahead on points that can decide the choice:

1. **Dynamic Dispatch**: Highway compiles a function for several targets and picks the best one at run time (`HWY_DYNAMIC_DISPATCH`): a single binary runs AVX-512 code where the CPU has it and SSE code elsewhere. MIPPv2 targets one ISA per compilation: a program distributed as a binary has to be built once per target and choose the right build itself.
2. **Scalable Vectors**: On SVE and RVV, Highway also supports sizeless vectors: the same binary uses the full vector length of any hardware. A MIPPv2 binary is tied to the width chosen at compile time.
3. **More Architectures**: Highway also covers PowerPC (VSX), IBM Z, WebAssembly and LoongArch, and follows the newest x86 extensions (AVX10.2).
4. **Maturity**: Highway is used in production by large projects (JPEG XL, Chromium, Firefox, V8, TensorFlow, NumPy), has a stable API, many contributors, and ready-made algorithms (sorting, dot products, matrix-vector products). MIPPv2 is younger: its API can still change between versions.
5. **Documented Math Accuracy**: Highway publishes the maximum error, in ulp, of each of its math functions. MIPPv2 does not publish such bounds yet.

Highway is the better fit for binaries shipped to unknown machines, for a single binary that uses the full width of SVE or RVV hardware, and for the architectures above. MIPPv2 fits code compiled for known machines (HPC, research), C code bases, and projects that value readable SIMD code, explicit [implementation levels](user/implementation_levels.md) and register groups on every ISA.
