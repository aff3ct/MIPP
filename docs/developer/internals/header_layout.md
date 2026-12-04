# Header Layout

This page describes the tree that `gen_mipp_headers.py` writes in `include/`, and how the `IncludeManager` (`generator/helpers_headers/include_gen.py`) decides which file receives each function and which headers it includes. The user side of the same tree (which header to include, compile times) is described in [Headers & Compile Time](../../user/headers_and_compile_time.md).

---

## 1. Tree

The final tree, in fine granularity (default) and without `--multi-isa-headers`:

```text
include/
├── mipp.h                          # C API: every function
├── mipp.hpp                        # C++ Functional (vd, vm) and C++ Object (Vd, Vm) APIs: every function
└── mipp/
    ├── c/
    │   ├── common.h                # ISA detection (MIPP_<ISA> macros), C register types
    │   ├── require_scalar.h        # Guard of the public headers of the scalar ISA
    │   ├── fun/[<v>/][<l>/]<function>.h     # Dispatch to the target
    │   ├── cat/[<v>/][<l>/]<category>.h     # The functions of a category
    │   ├── scalar/                 # Layer of the scalar ISA: common.h, mipp_scalar.h, fun/, cat/
    │   └── utils.h, transpose.h
    ├── cpp/
    │   ├── common.hpp              # vd, vm, then the Vd and Vm classes of the Object API
    │   ├── fun/[<v>/][<l>/]<function>.hpp   # The C++ functions of every ISA, one block per ISA
    │   ├── cat/                    # The functions of a category, as in c/
    │   ├── scalar/                 # Layer of the scalar ISA: common.hpp, fun/, cat/
    │   └── utils.hpp, patterns.hpp, transpose.hpp
    └── internal/
        ├── templates/cpp/          # Declarations of the C++ Functional function templates
        │   ├── common.hpp
        │   └── functions/<category>/<function>.hpp
        └── simd_ext/<isa>/         # The ISAs other than scalar (sse, avx, avx512, neon, sve, rvv)
            ├── c/                  # Resolved implementations of one ISA
            │   ├── common.h        # Register types and ISA macros
            │   └── functions/<category>/<v>/<l>/<function>.h
            └── cpp/common.hpp      # The C++ register types of one ISA (its functions are in mipp/cpp/fun/)
```

`<v>` is the mask variant and `<l>` the LMUL ([§4](#4-fine-granularity)). With `--multi-isa-headers`, `mipp/c/` and `mipp/cpp/` also have one directory per ISA, `<isa>/{cat,fun}/`, with its guard `mipp/c/require_<isa>.h`, and `simd_ext/<isa>/c/` also has the umbrella headers and the glue header `mipp_<isa>.h` ([§4](#4-fine-granularity)).

The headers of `mipp/c/fun/` are the dispatch headers themselves, not forwarding headers: `mipp/c/fun/u/m1/add.h` includes the C atom of the target (`#if defined(MIPP_<ISA>)`, [§5](#5-isa-dispatch)) and defines the C functions `mipp_add_float32_m1` on top of `mipp_<isa>_add_float32_m1`. The headers of `mipp/cpp/fun/` hold the C++ functions themselves: one block per ISA, compiled when it is the target, with the C++ overloads of the ISA (thin wrappers of its C functions, which stay in `mipp/internal/simd_ext/<isa>/c/`). Users never include `mipp/internal/` directly.

The C++ Object API has no header of its own: each C++ block of an ISA holds the C++ Functional overloads followed by the C++ Object functions and operators (after a `// C++ Object API` comment), and `mipp/cpp/common.hpp` holds `vd` and `vm` followed by `Vd` and `Vm`. So `<mipp.hpp>`, `<mipp/cpp/fun/add.hpp>` or `<mipp/cpp/scalar/fun/add.hpp>` give both C++ APIs: a C++ Functional program also parses the Object part of the headers it includes.

The `utils.h(pp)` headers hold the hand-written utilities of each API (aligned allocation, printing, `reduce`), rendered by `utils_generator.py` from `generator/helpers_headers/templates/mipp_utils.tpl.h`, `mipp_utils.tpl.hpp` and `mipp_obj_utils.tpl.hpp` (appended to `mipp/cpp/utils.hpp`), on top of the generated functions; the global headers include them. So does `mipp.hpp` with `mipp/cpp/patterns.hpp` (`mipp_patterns.tpl.hpp`, then `mipp_obj_patterns.tpl.hpp`): the permutations whose pattern is known at compile time, `permute<P>` and `permute2<P>`, under `#if __cplusplus >= 201703L` (C++17 extras of a C++11 API). They pull about 20 functions (15 of them rearrangements), so only `mipp.hpp` includes them, not `utils.hpp`; with fine-grained headers, they include the unmasked granules only (`mipp/cpp/fun/u/<function>.hpp`, found with `__has_include`). `mipp/c/transpose.h` and `mipp/cpp/transpose.hpp` (`mipp_transpose.tpl.h`, `mipp_transpose.tpl.hpp`, then `mipp_obj_transpose.tpl.hpp`) are included the same way, by the two global headers: `transpose` and `transpose_b128`, steps of `ziplo` / `ziphi` on an array of registers (one C function per datatype and LMUL).

**Headers of one ISA.** `mipp/{c,cpp}/<isa>/{cat,fun}/...` is the same tree as `mipp/{c,cpp}/{cat,fun}/...` for the functions of one ISA, whatever the target (`generate_isa_public_headers()` in `gen_mipp_headers.py`). The headers of the scalar ISA (`mipp/{c,cpp}/scalar/`) are always there: the generated tests take them as reference. They are the headers of the scalar layer themselves: `mipp/cpp/scalar/fun/u/m1/add.hpp` is the atom of the scalar ISA, and `mipp/cpp/scalar/fun/add.hpp` its umbrella. The ones of the other ISAs are only written with `gen_mipp_headers.py --multi-isa-headers`, which also defines `MIPP_MULTI_ISA_HEADERS` in `mipp/c/common.h`, so that a program can test whether they are there. In C they are forwarding headers: `mipp/c/avx/fun/u/m1/add.h` includes `mipp/c/require_avx.h` and `mipp/internal/simd_ext/avx/c/functions/arithmetic/u/m1/add.h`. In C++ they hold the code of the ISA: `mipp/cpp/avx/fun/u/m1/add.hpp` has the C++ functions of AVX, and the AVX block of `mipp/cpp/fun/u/m1/add.hpp` includes it ([§5](#5-isa-dispatch)). The tree mirrors the headers that the layer of the ISA wrote, so a function or an LMUL that the ISA does not have has no header. Each header first includes `mipp/c/require_<isa>.h`, which stops the compilation unless the ISA is the scalar one, the target, or an ISA that the target is built on (the chain of the `sub_isa` keys of the [ISA Descriptors](../reference/registries/isa.md)). The headers of the target never include them.

**Half-vectors on a sub-ISA.** When the half-vector of an ISA is the register of its sub-ISA (`"sw_ldiv_type": "sub_isa"`: AVX-512 on AVX, AVX on SSE), the C++ overloads of both ISAs have the same argument types. The unmasked `u/d2` atom of the ISA then defines nothing: it includes the `u/m1` atom of the sub-ISA (`_d2_is_sub_isa_m1()` in `cpp_generator.py`; the template specializations, which have the ISA in their arguments, stay). An overload of the sub-ISA that takes registers of LMUL 1 and returns a register of LMUL 2 (`combine`, `wcvt`, `wmul`, and `gather` with indices half as wide as the data) would only differ by its return type from the overload of the ISA above on its half-vectors: it is compiled out when the target is an ISA above, and its header includes the header of that ISA instead (`_yields_to_upper_isa()`).

---

## 2. Internal Layout and Publication

The generators write the headers in an **internal layout**, then a last pass, `publish_headers()` in `gen_mipp_headers.py`, gives the tree of [§1](#1-tree). It runs once every header is written, also after a partial generation (`--layers` with `--no-clean`).

The `IncludeManager` handles one **layer** per output directory of the generated functions. A function is written once per layer:

| Layer | Written to (in `include/mipp/internal/`) | Final location | Written by |
| :--- | :--- | :--- | :--- |
| `<isa>` | `simd_ext/<isa>/c/` | the same, `mipp/c/scalar/` for the scalar ISA | `c_generator.py` ([Code Generation](code_generation.md)), `generator/simd_ext/scalar/scalar_gen.py` |
| `<isa>_cpp` | `simd_ext/<isa>/cpp/` | the blocks of `mipp/cpp/fun/` (`mipp/cpp/<isa>/fun/` with `--multi-isa-headers`), `mipp/cpp/scalar/` for the scalar ISA | `cpp_generator.py` |
| `<isa>_obj` | `simd_ext/<isa>/obj/` | appended to the `<isa>_cpp` header of the same path | `obj_generator.py` |
| `c` | `interfaces/c/` | `mipp/c/fun/`, `mipp/c/common.h` | `ci_generator.py` |
| `cpp` | `interfaces/cpp/` | `mipp/cpp/fun/`, `mipp/cpp/common.hpp` | `cpp_generator.py` |
| `templates` | `templates/cpp/` | the same | `cpp_generator.py` |

For these layers, the generators do not open the function headers themselves: they ask the manager for a file object with `get_fd(layer, function, variant, lmul)`, and the manager chooses the path according to the granularity. The other files are written directly, outside the `IncludeManager`:

- the global headers `mipp.h` and `mipp.hpp` (`generate_mipp_h()` in `include_gen.py`, `cpp_generator.py`), `interfaces/obj/common.hpp` (`Vd` and `Vm`, `obj_generator.py`) and `templates/cpp/common.hpp` (`cpp_generator.py`);
- the public headers of `mipp/{c,cpp}/{cat,fun}/` (`generate_public_headers()` in `gen_mipp_headers.py`): the category headers, and in `fun/` forwarding headers that the interface headers of the same path replace;
- the public headers of each ISA, `mipp/{c,cpp}/<isa>/`, and their guards `mipp/c/require_<isa>.h` (`generate_isa_public_headers()` in `gen_mipp_headers.py`): only `cat/` for the scalar ISA, whose `fun/` is its layer;
- the utilities, patterns and transpositions (`utils_generator.py`), the ones of the Object API in `mipp/obj/{utils,patterns,transpose}.hpp`.

`publish_headers()` then:

1. merges the Object API into the C++ headers (`_merge_object_layer()`): each header of `simd_ext/<isa>/obj/` is appended to the header of `simd_ext/<isa>/cpp/` of the same path, with its own includes, after a `// C++ Object API` comment; the headers that only include other headers (the umbrellas) are dropped, as their C++ twins include the same functions. `interfaces/obj/common.hpp` is appended to `interfaces/cpp/common.hpp`, and `mipp/obj/{utils,patterns,transpose}.hpp` to `mipp/cpp/`;
2. moves the headers that are public without forwarding header (table below); a moved header keeps the other includes of the forwarding header it replaces;
3. pastes the C++ headers of the ISAs other than the scalar one in the dispatch headers of `mipp/cpp/fun/` (`_inline_isa_layers()`, [§5](#5-isa-dispatch)); with `--multi-isa-headers`, they are written in `mipp/cpp/<isa>/fun/` instead, and the blocks include them;
4. rewrites the includes of the whole tree: an include of an Object header becomes the one of the C++ header that has its content, an include of a moved header its new path, and an include of the file itself is removed.

The moves of step 2 (the level `<category>/` is removed from the paths of `fun/`):

| Internal path (in `mipp/internal/`) | Final path |
| :--- | :--- |
| `interfaces/{c,cpp}/functions/<category>/[<v>/][<l>/]<function>` | `mipp/{c,cpp}/fun/[<v>/][<l>/]<function>` |
| `interfaces/{c,cpp}/common.h(pp)` | `mipp/{c,cpp}/common.h(pp)` |
| `simd_ext/scalar/{c,cpp}/functions/<category>/[<v>/][<l>/]<function>` | `mipp/{c,cpp}/scalar/fun/[<v>/][<l>/]<function>`, which first includes the guard `mipp/c/require_scalar.h` |
| `simd_ext/scalar/{c,cpp}/` (`common.h(pp)`, the glue header `c/mipp_scalar.h`) | `mipp/{c,cpp}/scalar/` |

The final tree has no `mipp/obj/`, no `mipp_obj.hpp`, no `mipp/internal/interfaces/` and no `mipp/internal/simd_ext/scalar/`; `mipp/internal/simd_ext/<isa>/cpp/` only keeps `common.hpp`. The generator code uses the internal paths (`IncludeManager._get_layer_dir()`), and so do [§3](#3-coarse-granularity) and [§4](#4-fine-granularity) (`functions/<category>/...`, relative to the directory of a layer).

---

## 3. Coarse Granularity

With `--granularity coarse`, each layer has one header per function, `functions/<category>/<function>.h` (`.hpp` for the C++ layers). This header contains every datatype, mask variant and LMUL of the function. Its includes are computed after the layer is generated, from the dependencies recorded during the resolution (`resolve_all_dependencies()`), plus:

- the scalar header of the function, for the <span class="mipp-isa-badge lvl-3">L3</span> fallbacks (and the scalar `tovd` / `tovm` headers when the fallback converts hardware masks);
- the header of the `sub_isa` for the ISAs whose half-vectors are built on it (`"sw_ldiv_type": "sub_isa"`);
- the headers of the functions called by the code that the resolution does not see (the half-vector templates, the software LMUL bodies of the functions that change the LMUL), recorded with `add_call_dependency()`.

The C layer of every ISA also has its glue header, `mipp_<isa>.h`, which includes every function of the ISA.

---

## 4. Fine Granularity

With `--granularity fine` (default), the functions are split into **atoms**, one per function, mask variant and LMUL (the `templates` layer stays coarse):

```text
functions/<category>/<v>/<l>/<function>.h

<v>: u (unmasked), m (Merge-Masked), z (Zero-Masked), s (Source-Masked)
<l>: m1 (LMUL 0 and 1), m2, m4, m8, d2
```

Each atom includes exactly what its functions call: the atoms of its dependencies (same ISA), the scalar atoms for the <span class="mipp-isa-badge lvl-3">L3</span> fallbacks, the atom of half the LMUL for the software LMUL wrappers, the `sub_isa` atom for the half-vectors, the scalar `d2` atom for the lane-crossing half-vectors by mask, the atoms recorded with `add_call_dependency()` (in the atom of the caller's LMUL: `m1` for `ncvtsrshiftround`, whose argument is `m1` and result `d2`), and the atoms whose functions appear in the emitted body. The atoms are written to memory first and flushed with their includes at the end of the layer; an atom left empty (no `wcvt` from `m8`, no `lo` from `d2`) is not written, and the umbrellas do not include it.

**Umbrella** headers group the atoms (`generate_umbrella_headers()`):

| Umbrella | Includes |
| :--- | :--- |
| `functions/<category>/<v>/<function>.h` | the atoms of one mask variant, every LMUL |
| `functions/<category>/<l>/<function>.h` | the atoms of one LMUL, every mask variant |
| `functions/<category>/<function>.h` | the whole function (same path as the coarse header) |

The interface layers (`c`, `cpp`) always have their umbrellas: they become the public headers `mipp/{c,cpp}/fun/[<v>/][<l>/]<function>`, so `mipp/cpp/fun/m/m2/add.hpp` is one atom and `mipp/cpp/fun/add.hpp` the whole function. The coarse public headers therefore exist with both granularities.

The layers of an ISA have their umbrellas and their glue header `mipp_<isa>.h` only when a public header includes them (`_isa_umbrellas_unused()` in `include_gen.py`):

| ISA | Umbrellas and `mipp_<isa>.h` | Included by |
| :--- | :--- | :--- |
| `scalar` | always | its public headers: the umbrellas are moved to `mipp/{c,cpp}/scalar/fun/`, and `mipp/{c,cpp}/scalar/cat/` includes them |
| other ISAs, `--multi-isa-headers` | written | the public headers of the ISA, `mipp/{c,cpp}/<isa>/{fun,cat}/` |
| other ISAs, default | not written | nobody: the dispatch headers include the atoms of the target |

---

## 5. ISA Dispatch

The interface layers select the ISA at compile time:

1. `mipp/c/common.h` (written as `interfaces/c/common.h`) tests the compiler macros and defines one `MIPP_<ISA>` macro (`__AVX512F__` → `MIPP_AVX512`, `__AVX__` → `MIPP_AVX`, ...), unless `MIPP_SCALAR` is already defined. The detection block of each ISA comes from its descriptor (`define`, `mipp_definitions`).
2. Each C dispatch header, `mipp/c/fun/...` (written in `interfaces/c/functions/`), includes the implementation of the selected ISA:

```c
// mipp/c/fun/u/m1/add.h
#include "mipp/c/common.h"

#if defined(MIPP_SSE)
#include "mipp/internal/simd_ext/sse/c/functions/arithmetic/u/m1/add.h"
#elif defined(MIPP_AVX)
#include "mipp/internal/simd_ext/avx/c/functions/arithmetic/u/m1/add.h"
...
#elif defined(MIPP_SCALAR)
#include "mipp/c/scalar/fun/u/m1/add.h"
...
#endif
```

3. The `_m1` functions of the C interface (`mipp_add_float32_m1`), in the same header, call the ISA functions (`mipp_avx_add_float32_m1`) under the same `#if` chain, and the names without suffix (`mipp_add_float32`) are their aliases.
4. Each C++ header, `mipp/cpp/fun/...`, holds the C++ functions of every ISA, one block per ISA (`_inline_isa_layers()` in `gen_mipp_headers.py` pastes the headers that `cpp_generator.py` and `obj_generator.py` write in `simd_ext/<isa>/cpp/functions/`): the C++ overloads that wrap the ISA functions for `mipp::vd<T, LMUL, ISA>`, then the Object functions that wrap them for `mipp::Vd<T, LMUL, ISA>`:

```cpp
// mipp/cpp/fun/u/m1/add.hpp
#include "mipp/cpp/common.hpp"

#if defined(MIPP_SSE) // MIPP block: sse
#include "mipp/internal/simd_ext/sse/cpp/common.hpp"
#include "mipp/c/fun/u/m1/add.h"
namespace mipp { inline vd<float32_t,1,SSE> add(...) { return mipp_sse_add_float32_m1(...); } ... }
#endif // MIPP block: sse
#if defined(MIPP_AVX) // MIPP block: avx
...
#endif // MIPP block: avx
...
#if defined(MIPP_SCALAR)
#include "mipp/cpp/scalar/fun/u/m1/add.hpp"
#endif
```

A block is compiled when its ISA is the target. The blocks whose functions another ISA calls (AVX-512 calls AVX on its half-vectors, AVX calls SSE; and, the other way, `combine`, `wcvt`, `wmul` and `gather` of SSE yield to AVX, [§1](#1-tree)), and the blocks that these functions call, are also compiled when the target is an ISA built on theirs: `#if defined(MIPP_SSE) || defined(MIPP_AVX) || defined(MIPP_AVX512)`. A function is therefore defined once, in its block, whatever the header that includes it first. With `--multi-isa-headers`, the C++ functions of each ISA are in its public headers, `mipp/cpp/<isa>/fun/...` (after the guard `mipp/c/require_<isa>.h`), and each block includes the header of its ISA.

Only the ISAs selected with `--simd-ext` appear in these chains and blocks. The C++ `mipp::ISA` enum lists every directory of `simd_ext/`, whatever the selection.

---

## 6. Category Headers

`--header-type category_header` writes one header per category instead of one per function. This mode is experimental: the code marks it as work in progress, and it is not tested by the CI. Use the default `function_header`.
