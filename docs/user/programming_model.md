# Programming Model & APIs

MIPP provides three distinct API layers built on top of a unified code generation engine:

1. **C API** (`<mipp.h>`): Explicit type-suffixed functions and plain C structs.
2. **C++ Functional API** (`<mipp.hpp>`): Type-parameterized template functions under namespace `mipp::`.
3. **C++ Object API** (`<mipp.hpp>`, with the C++ Functional API): Class wrappers (`mipp::Vd<T, LMUL, ISA_TYPE>`, `mipp::Vm<T, LMUL, ISA_TYPE>`) with arithmetic and relational operator overloading.

All three APIs share the same zero-overhead inlined execution path and map to identical machine instructions.

!!! tip "Shorter Namespace"
    MIPP does not define a shorter namespace, so as not to impose one on every program, but a C++ namespace alias gives one at no cost:

    ```cpp
    --8<-- "examples/doc/programming_model/fun.cpp:namespace_alias"
    ```

    The alias covers both C++ APIs (`mi::Vd<float>`, `mi::load_obj<float>(ptr)` in the Object API). This documentation keeps `mipp::`.

---

## 1. Headers

The C API has an umbrella header, `<mipp.h>`, and finer headers under `<mipp/c/>` that include a single category, function, masking variant or LMUL. The two C++ APIs share theirs: `<mipp.hpp>` and the headers of `<mipp/cpp/>` declare the functions on `mipp::vd` (C++ Functional) and on `mipp::Vd` (C++ Object), with the operators of the classes. The header tree, the available granularities and their effect on compile time are described in [Headers & Compile Time](headers_and_compile_time.md).

---

## 2. C API (`<mipp.h>`)

The C API provides explicit, type-safe C11 function identifiers and vector types for every supported `(operation, datatype, lmul, mask_variant)` combination (each operation lists its datatypes and masking variants in [Specifications](../funcs_support/index.md)).

### 2.1. Naming Convention
```text
mipp_[func]_[datatype][_mask_variant][_lmul]
```

When operating at standard vector length ($\text{LMUL}=1$), the `_m1` suffix is optional: functions without the suffix (e.g., `mipp_add_float32`) are direct aliases to their `_m1` counterparts (`mipp_add_float32_m1`).

- **Standard ($\text{LMUL}=1$, unmasked)**: `mipp_add_float32(vd0, vd1)` or `mipp_add_float32_m1(vd0, vd1)`
- **Multi-Register ($\text{LMUL}=2, 4, 8$)**: `mipp_add_float32_m2(vd0, vd1)`, `mipp_add_float32_m4(vd0, vd1)`
- **Merge-Masked ($\text{LMUL}=1$)**: `mipp_add_float32_maskm(vm0, vd0, vd1)` or `mipp_add_float32_maskm_m1(vm0, vd0, vd1)`
- **Zero-Masked**: `mipp_add_float32_maskz(vm0, vd0, vd1)` or `mipp_add_float32_maskz_m1(vm0, vd0, vd1)`
- **Source-Masked**: `mipp_add_float32_masks(vm0, vdsrc, vd0, vd1)` or `mipp_add_float32_masks_m1(vm0, vdsrc, vd0, vd1)`
- **Merge-Masked + Multi-Register**: `mipp_add_float32_maskm_m2(vm0, vd0, vd1)`
- **[Half-Vector](vector_types_and_lmul.md#half-vectors)**: `mipp_add_float32_d2(vd0, vd1)`, `mipp_add_float32_maskm_d2(vm0, vd0, vd1)`

### 2.2. Vector & Mask Datatypes (`vd` and `vm`)
MIPP defines distinct data register (`vd`) and mask register (`vm`) types for each of the 10 supported data types across all LMUL configurations:

| Category | Type Suffix / Format | Concrete Examples | Description |
| :--- | :--- | :--- | :--- |
| **Standard Data Vector** | `vd_[type]_t` / `vd_[type]_m1_t` | `vd_float32_t`, `vd_int32_m1_t` | Single hardware vector register ($\text{LMUL}=1$). |
| **Multi-Register Data** | `vd_[type]_m[2|4|8]_t` | `vd_float32_m2_t`, `vd_float32_m4_t` | Group of $2\times, 4\times, 8\times$ vector registers. |
| **Standard Mask Vector** | `vm_[type]_t` / `vm_[type]_m1_t` | `vm_float32_t`, `vm_int32_m1_t` | Single mask/predicate register ($\text{LMUL}=1$). |
| **Multi-Register Mask** | `vm_[type]_m[2|4|8]_t` | `vm_float32_m2_t`, `vm_float32_m4_t` | Group of $2\times, 4\times, 8\times$ mask registers. |
| **Half-Vector Data / Mask** | `vd_[type]_d2_t` / `vm_[type]_d2_t` | `vd_float32_d2_t`, `vm_float32_d2_t` | Half of a register ([half-vectors](vector_types_and_lmul.md#half-vectors)). |

Multi-register types (`m2`, `m4`, `m8`) map directly to native vector register groups on RVV 1.0, or to hierarchical zero-overhead structures on fixed-width ISAs. See [Vector Types & LMUL](vector_types_and_lmul.md) for full structural details and memory layouts.

### 2.3. Vector Capacity Macros
Predefined compile-time constants provide the number of elements per vector type:

- `MIPP_N_FLOAT32` or `MIPP_N_FLOAT32_M1`: Number of `float` elements in an $\text{LMUL}=1$ vector.
- `MIPP_N_FLOAT32_M2`, `MIPP_N_FLOAT32_M4`, `MIPP_N_FLOAT32_M8`: Multiplied element capacities.
- `MIPP_N_FLOAT32_D2`: Capacity of a half-vector (half of `MIPP_N_FLOAT32`).
- Equivalent macros exist for all 10 types (`MIPP_N_INT32`, `MIPP_N_FLOAT64`, `MIPP_N_UINT8`, etc.).

### 2.4. Explicit Architecture Selection
The names of sections 2.1 and 2.2 always refer to the active instruction set (the C counterpart of `mipp::DEFAULT_ISA`, see [section 3.3](#33-default_isa-selection-priority)): `mipp_add_float32_m1` forwards to the implementation of this ISA. The implementation of each ISA has its own names, with the ISA inserted after the `mipp_` / `vd_` / `vm_` prefix:

```text
mipp_[isa]_[func]_[datatype][_mask_variant][_lmul]
vd_[isa]_[datatype][_lmul]_t
vm_[isa]_[datatype][_lmul]_t
```

where `[isa]` is one of `scalar`, `sse`, `avx`, `avx512`, `neon`, `sve` or `rvv` (for example `mipp_sse_add_float32_m1` on `vd_sse_float32_m1_t`, or `mipp_scalar_add_float32_m1` on `vd_scalar_float32_m1_t`). This is the C equivalent of the `ISA_TYPE` template parameter of the C++ Functional API, with the same restrictions and the same headers, `<mipp/c/[isa]/...>` (see [section 3.4](#34-explicit-architecture-selection)). The scalar ISA, for instance, on any target:

```c
--8<-- "examples/doc/programming_model/c.c:scalar_isa_includes"

--8<-- "examples/doc/programming_model/c.c:scalar_isa"
```

---

## 3. C++ Functional API (`<mipp.hpp>`)

The C++ Functional API parameterizes operations over the element type `T`, an optional register multiplier `LMUL` (defaults to `1`), and an optional target instruction set `ISA_TYPE` (defaults to `mipp::DEFAULT_ISA`).

### 3.1. Template Parameter Domains

| Parameter | Domain / Supported Values | Description & Constraints |
| :--- | :--- | :--- |
| `typename T` | `float`, `double`, `int8_t`, `int16_t`, `int32_t`, `int64_t`, `uint8_t`, `uint16_t`, `uint32_t`, `uint64_t` | 10 standard numeric datatypes. Most operations support all of them; some only a subset (e.g. `sqrt` only the floating-point types, `neg` no unsigned type). |
| `int LMUL` | `1, 2, 4, 8` (integer multipliers) and `-2` for [half-vectors](vector_types_and_lmul.md#half-vectors) (`d2`, provided by every target today, see [§3.4](vector_types_and_lmul.md#34-representation-per-target)) | Vector length multiplier (register grouping, or half-vector). Defaults to `1`. See [Vector Types & LMUL](vector_types_and_lmul.md). |
| `mipp::ISA ISA_TYPE` | `mipp::ISA::SCALAR`, `mipp::ISA::SSE`, `mipp::ISA::AVX`, `mipp::ISA::AVX512`, `mipp::ISA::NEON`, `mipp::ISA::SVE`, `mipp::ISA::RVV` | Target instruction set architecture. Defaults to `mipp::DEFAULT_ISA`. |

### 3.2. Types & Function Signatures
- **Data Vector**: `mipp::vd<typename T, int LMUL = 1, mipp::ISA ISA_TYPE = mipp::DEFAULT_ISA>`
- **Mask Vector**: `mipp::vm<typename T, int LMUL = 1, mipp::ISA ISA_TYPE = mipp::DEFAULT_ISA>`
- **Capacity Query**: `mipp::N<typename T, int LMUL = 1, mipp::ISA ISA_TYPE = mipp::DEFAULT_ISA>()`
- **Memory Alignment Query**: `mipp::req_alignment<mipp::ISA ISA_TYPE = mipp::DEFAULT_ISA>()`

### 3.3. `DEFAULT_ISA` Selection Priority
At compile time, `mipp::DEFAULT_ISA` automatically resolves to the highest hardware instruction set extension enabled by compiler flags:

- **x86 / x86-64**: `AVX-512` > `AVX2 / AVX` > `SSE`
- **ARM**: `SVE` > `NEON`
- **RISC-V**: `RVV`
- **Scalar**: Configured as `DEFAULT_ISA` when compiling with `-DMIPP_SCALAR`. By default, scalar registers match the bitwidth of the highest detected host ISA (e.g. 256 bits on an AVX host, 128 bits on NEON/SSE). The bitwidth can be explicitly overridden at compile time via `-DMIPP_SCALAR_SIZE=[bits]` (e.g. `-DMIPP_SCALAR_SIZE=256`); the value must be a power of two greater than or equal to 128, so that the half-vectors (`d2`) of 64-bit types hold at least one element.

### 3.4. Explicit Architecture Selection
The third template parameter `ISA_TYPE` defaults to `mipp::DEFAULT_ISA`, which is the only value that should be used in portable code. The C API encodes the ISA in the function and type names instead (see [section 2.4](#24-explicit-architecture-selection)); the C++ Object API has the same parameter on its classes (see [section 4](#4-c-object-api-mipphpp)).

!!! warning "Portability Scope of `ISA_TYPE`"
    Explicitly hardcoding a specific hardware instruction set (such as `mipp::ISA::SSE`, `mipp::ISA::AVX`, `mipp::ISA::NEON`, or `mipp::ISA::RVV`) is **non-portable by design**: the code will only compile on toolchains and targets that provide that specific ISA's intrinsics and register sets. Always rely on the default `mipp::DEFAULT_ISA` in application code.

Selecting an ISA does not make its implementation available: `mipp.h`, `mipp.hpp` and the headers of `mipp/c/` and `mipp/cpp/` only include the implementation of the target. The functions of another ISA come from its own public headers, which have the layout of the [granular headers](headers_and_compile_time.md) with the name of the ISA after the API: `<mipp/cpp/scalar/fun/add.hpp>`, `<mipp/c/avx/fun/u/m1/add.h>`, `<mipp/cpp/sse/cat/arithmetic.hpp>`. Two kinds of ISA can be included this way, and any other one stops the compilation with an error:

- the scalar ISA (`scalar`), on every target: MIPP's unit tests compare each function to its scalar implementation this way;
- the ISAs that the target is built on: `sse` and `avx` on AVX-512, `sse` on AVX, `neon` on SVE. Their headers are only generated with `./gen_mipp_headers.py --multi-isa-headers`, which defines `MIPP_MULTI_ISA_HEADERS` ([Headers of Another ISA](headers_and_compile_time.md#22-headers-of-another-isa)).

On AVX-512 and AVX, the [half-vector](vector_types_and_lmul.md#half-vectors) is the register of the ISA below: `mipp::vd<float, -2>` is `mipp::vd<float, 1, mipp::ISA::AVX>` on AVX-512. The functions of the half-vectors are therefore the functions of that ISA, and a register moves from one to the other without a conversion (`mipp::lo(v)` is an AVX register). A function that returns the LMUL above gives a register of the target when it is called on registers of the ISA below: on AVX-512, `mipp::combine` of two AVX registers is an AVX-512 register, as are `mipp::wcvt_int64` of an AVX register and `mipp::gather` of 64-bit lanes with 32-bit indices in an AVX register. On SVE the half-vector is a type of its own, with no link to NEON.

The scalar ISA, on any target:

```cpp
--8<-- "examples/doc/programming_model/fun.cpp:scalar_isa_includes"

--8<-- "examples/doc/programming_model/fun.cpp:scalar_isa"
```

### 3.5. Template Deduction & `auto` Type Inference
When operations take vector arguments, the compiler automatically deduces `T`, `LMUL`, and `ISA_TYPE`. Using the `auto` keyword eliminates verbose vector type declarations:

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/programming_model/fun.cpp:auto_deduction"
    ```

For functions without vector arguments, explicit template parameters are supplied:

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/programming_model/fun.cpp:explicit_params"
    ```

### 3.6. Masked Operations
Masked operations take the variant as first template argument (`mipp::M`, `mipp::Z` or `mipp::S`). Because `mipp::vd<T, LMUL>` is an alias to an internal type trait, `T` cannot be deduced from a register or a mask and must be given explicitly (plus `LMUL` when it is not `1`), unless a pointer or a scalar argument gives it (`mipp::loadu<mipp::Z>(m, ptr)`):

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/programming_model/fun.cpp:masked"
    ```

The unmasked form is the call without a mask (`mipp::add(a, b)`). The masked signatures also accept `mipp::U`: the mask is then ignored and the call behaves like the unmasked one (`mipp::add<mipp::U, float>(m, a, b)` returns `mipp::add(a, b)`). This lets generic code take the variant as a template parameter, `U` included.

The four variants, their semantics and the syntax in each API are described in [Masking Semantics](masking_semantics.md).

---

## 4. C++ Object API (`<mipp.hpp>`)

The Object API encapsulates raw SIMD registers and predicates inside high-level C++ classes:

- `mipp::Vd<T, LMUL, ISA_TYPE>` for numeric data vectors.
- `mipp::Vm<T, LMUL, ISA_TYPE>` for boolean mask vectors.

`LMUL` defaults to `1` and `ISA_TYPE` to `mipp::DEFAULT_ISA`, as in the C++ Functional API: portable code writes `mipp::Vd<float>`. The registers of another ISA are distinct types (`mipp::Vd<float, 1, mipp::ISA::SCALAR>`), with the restrictions and the headers of [section 3.4](#34-explicit-architecture-selection): their functions come from `<mipp/cpp/[isa]/...>`, for instance `<mipp/cpp/scalar/fun/add.hpp>`, the headers of the C++ Functional API. The initializers without a register argument take the ISA as their last template argument: `mipp::loadu_obj<float, 1, mipp::ISA::SCALAR>(p)`. Two translation units compiled for different targets can be linked together: `mipp::Vd<float>` is a different type in each of them, and the utilities (`mipp::malloc`, `mipp::is_aligned`, `mipp::required_alignment`, `mipp::vector`, `mipp::info`...) take the ISA as a template parameter too, the target by default (`mipp::required_alignment<mipp::ISA::SCALAR>()`), so that each translation unit keeps its own.

```cpp
--8<-- "examples/doc/programming_model/obj.cpp:scalar_isa_includes"

--8<-- "examples/doc/programming_model/obj.cpp:scalar_isa"
```

On AVX-512 and AVX, the half-vector of the target and the register of the ISA below are two classes on the same register (`mipp::Vd<float, -2>` and `mipp::Vd<float, 1, mipp::ISA::AVX>` on AVX-512): one is built from the `vd` member of the other. As in the C++ Functional API, `combine`, `wcvt`, `wmul` and `gather` with indices half as wide as the data return a register of the target when they are called on registers of the ISA below.

### 4.1. Class Structure & Constructors

<!-- not-compiled: class synopsis (declarations only) -->

```cpp
template <typename T, int LMUL = 1, ISA ISA_TYPE = DEFAULT_ISA>
struct Vd {
    using value_type = T;
    static constexpr int lmul = LMUL;
    static constexpr ISA isa = ISA_TYPE;
    vd<T, LMUL, ISA_TYPE> vd; // Underlying low-level SIMD register

    static constexpr int N(); // Number of elements (mipp::N<T, LMUL, ISA_TYPE>())

    // Constructors
    Vd() = default;
    Vd(vd<T, LMUL, ISA_TYPE> vd0);  // Wraps a low-level vd register
    Vd(const T val);                // Broadcasts a scalar (mipp::set1)
    Vd(const T* p0);                // Loads from memory, no alignment requirement (mipp::loadu)
    Vd(std::initializer_list<T> l); // {l0, l1, ...}: the N() lanes in order; {val}: broadcast, as Vd(val)

    // Implicit conversion to the low-level register (interoperability with the C++ Functional API)
    operator vd<T, LMUL, ISA_TYPE>() const;

    Vd& operator=(const vd<T, LMUL, ISA_TYPE>& vd0); // Assignment
    Vd& operator=(const T val);                      // Broadcast

    T operator[](const size_t index) const; // Reads one element (mipp::get)

    // Change of LMUL (see Vector Types & LMUL, section 5.5)
    Vd<T, /* LMUL below */, ISA_TYPE> lo() const;                  // Lower half (mipp::lo)
    Vd<T, /* LMUL below */, ISA_TYPE> hi() const;                  // Upper half (mipp::hi)
    Vd<T, /* LMUL above */, ISA_TYPE> combine(const Vd& hi) const; // *this as lower half, hi as upper half (mipp::combine)
};

template <typename T, int LMUL = 1, ISA ISA_TYPE = DEFAULT_ISA>
struct Vm {
    using value_type = T;
    static constexpr int lmul = LMUL;
    static constexpr ISA isa = ISA_TYPE;
    vm<T, LMUL, ISA_TYPE> vm; // Underlying low-level mask register

    static constexpr int N(); // Number of elements (mipp::N<T, LMUL, ISA_TYPE>())

    // Constructors
    Vm() = default;
    Vm(vm<T, LMUL, ISA_TYPE> vm0);              // Wraps a low-level vm register
    Vm(const bool val);                         // All lanes active or inactive (mipp::set1_k)
    Vm(const bool vals[N()]);                   // Lane i active iff vals[i] (mipp::set_k)
    Vm(std::initializer_list<bool> l);          // {b0, b1, ...}: the N() lanes in order; {b}: broadcast
    Vm(const int32_t*) = delete;                // An int32_t array (C API) is rejected, see below

    // Implicit conversion to the low-level register (interoperability with the C++ Functional API)
    operator vm<T, LMUL, ISA_TYPE>() const;

    Vm& operator=(const vm<T, LMUL, ISA_TYPE>& vm0); // Assignment
    Vm& operator=(const bool val);                   // Broadcast
    Vm& operator=(const int32_t*) = delete;

    bool operator[](const size_t index) const; // Reads one lane: true if active

    // Change of LMUL, as for Vd (mipp::lo, mipp::hi, mipp::combine on masks)
    Vm<T, /* LMUL below */, ISA_TYPE> lo() const;
    Vm<T, /* LMUL below */, ISA_TYPE> hi() const;
    Vm<T, /* LMUL above */, ISA_TYPE> combine(const Vm& hi) const;
};
```

!!! warning "Per-lane initialization takes `bool`, not `int32_t`"
    Like `set_k` in the C++ APIs, the per-lane constructor takes a `bool` array, whatever `T` (the C API takes an `int32_t` array). An `int32_t` array is rejected at compile time: `Vm<float> m(int32_array)` would otherwise decay to a pointer, convert to `bool` and activate **all** lanes through `Vm(const bool)`, so the `const int32_t*` constructor and assignment are deleted.

Element access: `v[i]` and the free function `mipp::get(v, i)` return the element as `T`. On a mask, `m[i]` and `mipp::get(m, i)` return a `bool`: `get` taking a `Vm` is the C++ name of the C function `get_k` (see [Memory & Alignment](memory_and_alignment.md#4-scalar-element-extraction)).

### 4.2. Overloaded Operators Reference

The C++ Object API provides operator overloads for data vectors (`Vd`) and mask vectors (`Vm`). In the table, `T` is a scalar of the element type: it must be exactly `T`, since it takes part in template deduction (`a + 1.f` is valid for `Vd<float>`, `a + 1` is not).

| Operation Category | Supported Operators | Operands | Return Type |
| :--- | :--- | :--- | :--- |
| **Arithmetic** | `+`, `-`, `*`, `/` | `Vd<T>` and `Vd<T>`, `Vd<T>` and `T`, `T` and `Vd<T>` | `Vd<T>` |
| **Negation** | unary `-` | `Vd<T>` | `Vd<T>` |
| **Bitwise** | `&`, `|`, `^`, `~` | same as arithmetic / `Vd<T>` | `Vd<T>` |
| **Shifts** | `<<`, `>>` | `Vd<T>` and `int32_t` (same shift count for every lane), `Vd<T>` and `Vd<T>` (one count per lane) | `Vd<T>` |
| **Compound Assignment** | `+=`, `-=`, `*=`, `/=`, `&=`, `|=`, `^=` | `Vd<T>&` and `Vd<T>` or `T` | `Vd<T>&` |
| **Compound Shift** | `<<=`, `>>=` | `Vd<T>&` and `int32_t` or `Vd<T>` | `Vd<T>&` |
| **Relational / Comparison** | `==`, `!=`, `<`, `<=`, `>`, `>=` | same as arithmetic | `Vm<T>` *(Mask)* |
| **Mask Logic** | `&`, `|`, `^` | `Vm<T>` and `Vm<T>` or `bool` | `Vm<T>` |
| **Mask Inversion** | `~`, `!` | `Vm<T>` | `Vm<T>` |
| **Mask Compound Assignment** | `&=`, `|=`, `^=` | `Vm<T>&` and `Vm<T>` or `bool` | `Vm<T>&` |

Bitwise operators and the shifts by an `int32_t` are defined for every element type: on floating-point types they act on the bit pattern. The shifts by a `Vd<T>` (`a << b`, one count per lane) exist for the integer types. `>>` is `rshift`: arithmetic on the signed types (copies of the sign bit), logical on the unsigned ones; the logical shift of the signed types is `mipp::rshiftl(a, n)`, which has no operator.

### 4.3. Free Functions in Namespace `mipp::`

Every MIPP SIMD operation is exposed as a free function under `namespace mipp::` that directly accepts `Vd` and `Vm` instances:

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/programming_model/obj.cpp:free_functions"
    ```

The loads that take only a pointer (contiguous, strided or first-faulting), the `set` functions, `iota` and `firstn` build a register from memory or from scalars: without a `Vd` or `Vm` argument, they would have the same parameters as their C++ Functional API counterparts. In the Object API they have the `_obj` suffix (masked or not) and return a `Vd` or a `Vm`: `load_obj`, `loadu_obj`, `loadu_unzip_obj`, `loadu_strided_obj`, `loadu_ff_obj`, `set_obj`, `set0_obj`, `set1_obj`, `iota_obj`, `set_k_obj`, `set0_k_obj`, `set1_k_obj` and `firstn_obj` (e.g. `mipp::loadu_obj<float>(ptr)`, `mipp::firstn_obj<float>(n)`). The stores keep their names (`mipp::storeu(ptr, v)`), as the loads that write `Vd` arguments (`mipp::loadu_unzip2(ptr, a, b)`).

### 4.4. Masked Operations
With `Vm` and `Vd` objects, the compiler deduces `T` and `LMUL`: only the variant is needed. The variant also has a default: `mipp::M` for a call with the mask alone (`mipp::Z` for the functions without `M`, such as the loads, the comparisons and the reductions), and `mipp::S` for a call with a source register `vdsrc`. `mipp::add(m, a, b)` is then a merge-masked add. Writing the variant keeps the intent visible.

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/programming_model/obj.cpp:masked"
    ```

See [Masking Semantics](masking_semantics.md) for the four variants.

### 4.5. Printing and Generic Reductions

- `std::cout << v` prints the lanes of a `Vd` or of a `Vm` (`1` for an active lane): `[0, 1, 2, 3 | 4, 5, 6, 7]`, with a `|` between the 128-bit blocks. The C API has `mipp_dump[_k]_[type][_lmul](v)` and `mipp_fdump[_k]_[type][_lmul](FILE*, v)`, with `_k` for the masks and no LMUL suffix for LMUL = 1 (`mipp_dump_float32`, `mipp_dump_k_float32_m2`), the C++ Functional API `mipp::dump<T, LMUL>(v)` and `mipp::dump_k<T, LMUL>(m)`.
- `mipp::reduce(v, op)` reduces the lanes of a register, and `mipp::reduce<T, LMUL>(ptr, n, op)` the `n` elements of an array (`n` $\geq 1$), with an associative and commutative operation `op(Vd, Vd) -> Vd` that accepts every `LMUL`: one of `mipp::op::add`, `mul`, `min`, `max`, `andb`, `orb`, `xorb`, or a functor with a template `operator()`.
- Both also take the registers of another ISA (`mipp::Vd<T, LMUL, mipp::ISA::SCALAR>`), once its headers are included; the array form takes the ISA as a template parameter: `mipp::reduce<float, 1, mipp::ISA::SCALAR>(ptr, n, op)`.

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/programming_model/obj.cpp:utilities"
    ```


### 4.6. Idiomatic Coding Guidelines

1. **Prefer Operator Overloads**: When an operator exists (`a + b`, `a * b`, `a == b`, `m1 & m2`), use it over named function calls for maximum readability.
2. **Use Free Functions**: For non-operator routines (e.g. `mipp::fmadd`, `mipp::sqrt`, `mipp::min`, `mipp::store`), use free functions under `namespace mipp::`.
3. **Few Member Functions**: Apart from `N()`, `operator[]` and the LMUL changes `lo()`, `hi()` and `combine()`, operations are not exposed as member functions (there is no `a.add(b)`); use operators and free functions.

---

## 5. Example: Remainder Handled with Masked Memory Accesses

[Getting Started](getting_started.md#3-real-world-tutorial-vectorizing-a-loop-handling-tail-loops) shows the same Leaky ReLU loop in the three APIs, with a scalar loop for the last elements. MIPP can also process these last elements with SIMD code: a mask selects the valid lanes, `firstn(n - i)` (the first `n - i` lanes active), and masked loads and stores never access memory outside them.

=== "C API"

    ```c
    --8<-- "examples/doc/programming_model/c.c:includes"

    --8<-- "examples/doc/programming_model/c.c:masked_tail"
    ```

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/programming_model/fun.cpp:includes"

    --8<-- "examples/doc/programming_model/fun.cpp:masked_tail"
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/programming_model/obj.cpp:includes"

    --8<-- "examples/doc/programming_model/obj.cpp:masked_tail"
    ```

!!! note "Performance"
    The masked `loadu` / `storeu` of this example map to native instructions on RVV (masked `vle` / `vse`) and SVE (predicated `ld1` / `st1`) for every type, on AVX-512 for the 10 datatypes (8-bit and 16-bit types require AVX-512BW), and on AVX for the 32-bit and 64-bit types (`vmaskmov`, and `vpmaskmov` for the integer types, which require AVX2). On SSE and NEON, and on AVX for the 8-bit and 16-bit types, they are currently emulated element by element, so the masked remainder is not faster than a scalar loop: its benefit is a single code path, with no scalar copy of the loop body. The implementation level of each target and variant is given in [`loadu`](../funcs_support/load/loadu.md) and [`storeu`](../funcs_support/store/storeu.md).
