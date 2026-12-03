# Header Layout

This page describes the tree that `gen_mipp_headers.py` writes in `include/`, and how the `IncludeManager` (`generator/helpers_headers/include_gen.py`) decides which file receives each function and which headers it includes. The user side of the same tree (which header to include, compile times) is described in [Headers & Compile Time](../../user/headers_and_compile_time.md).

---

## 1. Tree

```text
include/
├── mipp.h, mipp.hpp, mipp_obj.hpp     # Global headers: C, C++ Functional, C++ Object
└── mipp/
    ├── c/   {cat,fun}/, utils.h        # Public headers of the C API
    ├── cpp/ {cat,fun}/, utils.hpp      # Public headers of the C++ Functional API
    ├── obj/ {cat,fun}/, utils.hpp      # Public headers of the C++ Object API
    └── internal/
        ├── interfaces/
        │   ├── c/                      # C API: dispatch to the selected ISA
        │   ├── cpp/                    # C++ Functional API: dispatch to the selected ISA
        │   └── obj/                    # C++ Object API: Vd, Vm (common.hpp) and dispatch to the selected ISA
        ├── templates/cpp/              # Declarations of the C++ function templates
        └── simd_ext/<isa>/
            ├── c/                      # Resolved implementations of one ISA
            │   ├── common.h            # Register types and ISA macros
            │   ├── mipp_<isa>.h        # Includes every function of the ISA
            │   └── functions/<category>/...
            ├── cpp/                    # C++ overloads of one ISA (mipp::vd<T,LMUL,ISA>)
            └── obj/                    # C++ Object functions of one ISA (mipp::Vd<T,LMUL,ISA>)
```

The public headers contain nothing but `#include` lines to `mipp/internal/`: `mipp/cpp/fun/add.hpp` includes `mipp/internal/interfaces/cpp/functions/arithmetic/add.hpp`. Users never include `mipp/internal/` directly. The `utils.h(pp)` headers are the exception: they hold the hand-written utilities of each API (aligned allocation, printing, `reduce`), rendered by `utils_generator.py` from `generator/helpers_headers/templates/mipp_utils.tpl.h`, `mipp_utils.tpl.hpp` and `mipp_obj_utils.tpl.hpp`, on top of the generated functions; the global headers include them. So do `mipp/cpp/patterns.hpp` and `mipp/obj/patterns.hpp` (`mipp_patterns.tpl.hpp`, `mipp_obj_patterns.tpl.hpp`): the permutations whose pattern is known at compile time, `permute<P>` and `permute2<P>`, under `#if __cplusplus >= 201703L` (C++17 extras of a C++11 API). They pull about 20 functions (15 of them rearrangements), so only `mipp.hpp` and `mipp_obj.hpp` include them, not the `utils.hpp` headers; with fine-grained headers, they include the unmasked granules only (`mipp/cpp/fun/u/<function>.hpp`, found with `__has_include`). `mipp/c/transpose.h`, `mipp/cpp/transpose.hpp` and `mipp/obj/transpose.hpp` (`mipp_transpose.tpl.h`, `mipp_transpose.tpl.hpp`, `mipp_obj_transpose.tpl.hpp`) are included the same way, by the three global headers: `transpose` and `transpose_b128`, steps of `ziplo` / `ziphi` on an array of registers (one C function per datatype and LMUL).

**Headers of one ISA.** `mipp/{c,cpp,obj}/<isa>/{cat,fun}/...` is the same tree for the functions of one ISA, whatever the target (`generate_isa_public_headers()` in `gen_mipp_headers.py`): `mipp/cpp/avx/fun/u/m1/add.hpp` includes `mipp/internal/simd_ext/avx/cpp/functions/arithmetic/u/m1/add.hpp`. The headers of the scalar ISA (`mipp/{c,cpp,obj}/scalar/`) are always written: the generated tests take them as reference. The ones of the other ISAs are only written with `gen_mipp_headers.py --multi-isa-headers`, which also defines `MIPP_MULTI_ISA_HEADERS` in `mipp/internal/interfaces/c/common.h`, so that a program can test whether they are there. The tree mirrors the headers that the layer of the ISA wrote, so a function or an LMUL that the ISA does not have has no header. Each header first includes `mipp/internal/interfaces/c/require_<isa>.h`, which stops the compilation unless the ISA is the scalar one, the target, or an ISA that the target is built on (the chain of the `sub_isa` keys of the [ISA Descriptors](../reference/registries/isa.md)). The headers of the target never include them.

**Half-vectors on a sub-ISA.** When the half-vector of an ISA is the register of its sub-ISA (`"sw_ldiv_type": "sub_isa"`: AVX-512 on AVX, AVX on SSE), the C++ overloads of both ISAs have the same argument types. The unmasked `u/d2` atom of the ISA then defines nothing: it includes the `u/m1` atom of the sub-ISA (`_d2_is_sub_isa_m1()` in `cpp_generator.py`; the template specializations, which have the ISA in their arguments, stay). An overload of the sub-ISA that takes registers of LMUL 1 and returns a register of LMUL 2 (`combine`, `wcvt`, `wmul`, and `gather` with indices half as wide as the data) would only differ by its return type from the overload of the ISA above on its half-vectors: it is compiled out when the target is an ISA above, and its header includes the header of that ISA instead (`_yields_to_upper_isa()`).

---

## 2. Layers

The `IncludeManager` handles one **layer** per output directory of the generated functions. A function is written once per layer:

| Layer | Directory (in `include/mipp/internal/`) | Written by |
| :--- | :--- | :--- |
| `<isa>` | `simd_ext/<isa>/c/` | `c_generator.py` ([Code Generation](code_generation.md)), `simd_ext/scalar/scalar_gen.py` |
| `<isa>_cpp` | `simd_ext/<isa>/cpp/` | `cpp_generator.py` |
| `c` | `interfaces/c/` | `ci_generator.py` |
| `cpp` | `interfaces/cpp/` | `cpp_generator.py` |
| `<isa>_obj` | `simd_ext/<isa>/obj/` | `obj_generator.py` |
| `obj` | `interfaces/obj/` | `obj_generator.py` |
| `templates` | `templates/cpp/` | `cpp_generator.py` |

For these layers, the generators do not open the function headers themselves: they ask the manager for a file object with `get_fd(layer, function, variant, lmul)`, and the manager chooses the path according to the granularity. The other files are written directly, outside the `IncludeManager`:

- the global headers `mipp.h` and `mipp.hpp` (`generate_mipp_h()` in `include_gen.py`, `cpp_generator.py`), `mipp_obj.hpp` (`obj_generator.py`) and `templates/cpp/common.hpp` (`cpp_generator.py`);
- the public headers of `mipp/{c,cpp,obj}/` (`generate_public_headers()` in `gen_mipp_headers.py`);
- the public headers of each ISA, `mipp/{c,cpp,obj}/<isa>/`, and their guards `interfaces/c/require_<isa>.h` (`generate_isa_public_headers()` in `gen_mipp_headers.py`);
- the utilities, patterns and transpositions (`utils_generator.py`).

---

## 3. Coarse Granularity

With `--granularity coarse`, each layer has one header per function, `functions/<category>/<function>.h` (`.hpp` for the C++ layers). This header contains every datatype, mask variant and LMUL of the function. Its includes are computed after the layer is generated, from the dependencies recorded during the resolution (`resolve_all_dependencies()`), plus:

- the scalar header of the function, for the <span class="mipp-isa-badge lvl-3">L3</span> fallbacks (and the scalar `tovd` / `tovm` headers when the fallback converts hardware masks);
- the header of the `sub_isa` for the ISAs whose half-vectors are built on it (`"sw_ldiv_type": "sub_isa"`);
- the headers of the functions called by the code that the resolution does not see (the half-vector templates, the software LMUL bodies of the functions that change the LMUL), recorded with `add_call_dependency()`.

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

The public headers follow the same scheme: `mipp/cpp/fun/m/m2/add.hpp` includes one atom, `mipp/cpp/fun/add.hpp` the whole function. The coarse public headers therefore exist with both granularities.

---

## 5. ISA Dispatch

The interface layers select the ISA at compile time:

1. `interfaces/c/common.h` tests the compiler macros and defines one `MIPP_<ISA>` macro (`__AVX512F__` → `MIPP_AVX512`, `__AVX__` → `MIPP_AVX`, ...), unless `MIPP_SCALAR` is already defined. The detection block of each ISA comes from its descriptor (`define`, `mipp_definitions`).
2. Each interface header includes the implementation of the selected ISA:

```c
// interfaces/c/functions/arithmetic/u/m1/add.h
#if defined(MIPP_SSE)
#include "mipp/internal/simd_ext/sse/c/functions/arithmetic/u/m1/add.h"
#elif defined(MIPP_AVX)
#include "mipp/internal/simd_ext/avx/c/functions/arithmetic/u/m1/add.h"
...
#endif
```

3. The `_m1` functions of the C interface (`mipp_add_float32_m1`) call the ISA functions (`mipp_avx_add_float32_m1`) under the same `#if` chain, and the names without suffix (`mipp_add_float32`) are their aliases; the C++ overloads of `simd_ext/<isa>/cpp/` wrap them for `mipp::vd<T, LMUL, ISA>`.

Only the ISAs selected with `--simd-ext` appear in these chains. The C++ `mipp::ISA` enum lists every directory of `simd_ext/`, whatever the selection.

---

## 6. Category Headers

`--header-type category_header` writes one header per category instead of one per function. This mode is experimental: the code marks it as work in progress, and it is not tested by the CI. Use the default `function_header`.
