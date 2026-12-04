# Getting Started with MIPP

## 1. Installation

MIPP is a **header-only** library: no separate compilation, no pre-built shared/static library, and no runtime dependency. The headers are **generated** from a declarative database by a Python tool and are **not versioned** in the Git repository (cloning the repository alone does not provide an `include/` directory).

There are two ways to obtain them.

### Option A: Download a Release Archive (Recommended)

Each tagged release on [GitHub Releases](https://github.com/aff3ct/MIPP/releases) ships pre-generated headers as `mipp-<version>-headers.zip` and `mipp-<version>-headers.tar.gz`. Extract the archive and add the resulting `include/` directory to your compiler's include search path:

```bash
tar -xzf mipp-<version>-headers.tar.gz
g++ -std=c++11 -O3 -mavx2 -mfma -I/path/to/include main.cpp -o app
```

### Option B: Generate the Headers from Source

Generating the headers requires Python 3 and the packages listed in `generator/requirements.txt`:

```bash
git clone -b develop https://github.com/aff3ct/MIPP.git # MIPPv2 is on develop (master is MIPPv1)
cd MIPP/generator
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./gen_mipp_headers.py                            # Default (fine-grained) headers, emitted into ../include/
# or: ./gen_mipp_headers.py --granularity coarse # Only the coarse headers (one per function and per category)
# add --multi-isa-headers for the public headers of each ISA (<mipp/cpp/avx/...>), see Headers & Compile Time
```

The generated `include/` directory at the root of the repository is then ready to use.

### Which Header to Include

One umbrella header brings every MIPP function into scope, `<mipp.h>` for the C API and `<mipp.hpp>` for the two C++ APIs:

| Header File | API | Description |
| :--- | :--- | :--- |
| `<mipp.h>` | **C API** | C11 function prototypes with explicit type suffixes (e.g., `mipp_add_float32(vd0, vd1)`). |
| `<mipp.hpp>` | **C++ Functional API** | Overloaded functions under namespace `mipp::` (e.g., `mipp::add(vd0, vd1)`). |
| `<mipp.hpp>` | **C++ Object API** | Expressive `mipp::Vd<T, LMUL>` and `mipp::Vm<T, LMUL>` classes with operator overloading (`+`, `-`, `*`, `==`, ...) and free functions. |

This is the simplest way to start. For larger projects, you can include only the functions you use (`<mipp/cpp/fun/add.hpp>`), or even a single masking variant and LMUL (`<mipp/cpp/fun/m/m2/add.hpp>`), which makes compilation 2× to 4× faster: see [Headers & Compile Time](headers_and_compile_time.md).

Every public name starts with `mipp` (`mipp_add_float32`, `mipp::add`, `MIPP_N_FLOAT32`), except the C register types (`vd_float32_t`, `vm_float32_t`) and the C typedefs `float32_t` and `float64_t`. In C++, a shorter prefix is a namespace alias in your own code: with `namespace mi = mipp;`, write `mi::add(a, b)` or `mi::Vd<float>`. MIPP does not shorten its prefix itself, since a two-letter prefix would collide with other libraries in C (`mi_` is the one of mimalloc): see [Naming Conventions](../developer/reference/naming.md).

---

## 2. Compiler Flags & Target Architecture Selection

MIPP automatically detects the target instruction set architecture (ISA) at compile time based on standard compiler architecture flags.

### 2.1. Compilation Flags Matrix

| Target Architecture | Compiler Flags (GCC / Clang / ICX) | Detected MIPP Macro | Vector Bitwidth |
| :--- | :--- | :--- | :--- |
| **x86 SSE** | `-msse4.2` (SSE2, the x86-64 default, is enough) | `MIPP_SSE` | 128 bits |
| **x86 AVX** | `-mavx` | `MIPP_AVX` | 256 bits |
| **x86 AVX2 + FMA** | `-mavx2 -mfma` | `MIPP_AVX` (with `MIPP_AVX2`, `MIPP_BW`, `MIPP_FMA`) | 256 bits |
| **x86 AVX-512** | `-mavx512f -mavx512bw -mavx512dq` | `MIPP_AVX512` | 512 bits |
| **ARM NEON (v8-A)** | `-march=armv8-a+simd` | `MIPP_NEON` | 128 bits |
| **ARM SVE** | `-march=armv8-a+sve -msve-vector-bits=256` | `MIPP_SVE` | Fixed at compile time (256 bits in the given compiler flags) |
| **RISC-V Vector 1.0** | `-march=rv64gcv_zvl256b -mrvv-vector-bits=zvl` | `MIPP_RVV` | Fixed at compile time ($\ge 128\text{ bits}$, 256 bits in the given compiler flags) |
| **Scalar Target** | `-DMIPP_SCALAR [-DMIPP_SCALAR_SIZE=bits]` | `MIPP_SCALAR` | Configurable width |

!!! tip "Recommended Optimization Flags for MIPP"
    To ensure proper inlining and vector code generation, compile with:
    
    ```bash
    g++ -O3 -march=native -funroll-loops -finline-functions -I/path/to/mipp/include main.cpp -o app
    ```

---

## 3. Real-World Tutorial: Vectorizing a Loop & Handling Tail Loops

In real applications, data arrays rarely have a size that is an exact multiple of the hardware vector register length ($N = \text{mipp::N<T>()}$). 

Here is the standard, battle-tested pattern to vectorize any loop over an arbitrary array size $S$ with MIPP:

1. **Vector Main Loop**: Process contiguous chunks of $N$ elements with SIMD.
2. **Tail Loop (Remainder)**: Handle remaining $S \pmod N$ elements.

### Complete Working Example (Leaky ReLU with Tail Loop)

The Leaky ReLU activation keeps the positive elements and scales the others: `y[i] = x[i] > 0 ? x[i] : alpha * x[i]`. In the vector loop, the comparison returns a mask (one boolean per lane), and `select` takes, lane by lane, `x` where the mask is set and `alpha * x` elsewhere: there is no branch.

The three programs are also in the repository (`examples/doc/getting_started/c.c`, `fun.cpp` and `obj.cpp`), where they are compiled and run by the documentation checks.

=== "C API"

    ```c
    --8<-- "examples/doc/getting_started/c.c"
    ```

    Compile and run (with the code saved as `leaky_relu.c`):
    ```bash
    gcc -std=c11 -O3 -mavx2 -I/path/to/mipp/include leaky_relu.c -o leaky_relu
    ./leaky_relu
    ```

=== "C++ Functional API"

    ```cpp
    --8<-- "examples/doc/getting_started/fun.cpp"
    ```

    Compile and run (with the code saved as `leaky_relu.cpp`):
    ```bash
    g++ -std=c++11 -O3 -mavx2 -I/path/to/mipp/include leaky_relu.cpp -o leaky_relu
    ./leaky_relu
    ```

=== "C++ Object API"

    ```cpp
    --8<-- "examples/doc/getting_started/obj.cpp"
    ```

    Compile and run (with the code saved as `leaky_relu.cpp`):
    ```bash
    g++ -std=c++11 -O3 -mavx2 -I/path/to/mipp/include leaky_relu.cpp -o leaky_relu
    ./leaky_relu
    ```

---

## 4. Architecture Introspection (`mipp_info`)

You can call `mipp_info()` at runtime to print the detected OS, compiler, active SIMD extension, and vector register bitwidth to `stdout` (`mipp::info()` in the C++ APIs, from `mipp.hpp`):

```c
--8<-- "examples/doc/getting_started/c_info.c"
```
