# Accuracy of the Math Functions (ulp)

`ulp.cpp` measures the error, in ulp, of every floating-point math function of MIPP on the target it is
compiled for, and of the C library on the same inputs. Its JSON output feeds the tables of the page
*Math Accuracy* of the User Guide (`docs/user/math_accuracy.md`, rendered by
`generator/helpers_docs/math_accuracy.py` from `tests/ulp/results/*.json`).

## Build

Generate the headers first (`cd generator && ./gen_mipp_headers.py`), then compile with the flags of the
target and, when it is installed, MPFR:

```bash
g++ -O2 -march=native -I../../include ulp.cpp -o ulp -pthread -lmpfr -lgmp
```

Without the header `mpfr.h` (or with `-DULP_NO_MPFR`), the `float64` reference is the `long double` functions
of the C library: 64-bit significand on x86, 113 bits on AArch64 and RISC-V Linux. Where `long double` is
`double` (ARMv7, macOS), the `float64` measurements are skipped.

`-DULP_FLAGS='"<flags>"'` and `-DULP_COMMIT='"<commit>"'` record the compilation flags and the commit of MIPP
in the JSON file.

## Run

```bash
./ulp --machine "AMD Ryzen 9 7945HX" --json results/avx2fma.json
```

| Option | Default | Meaning |
| :--- | :--- | :--- |
| `--functions f1,f2` | all | functions to measure (`--list` prints them) |
| `--types f32,f64` | both | types to measure |
| `--threads N` | all the cores | threads |
| `--f32-stride S` | 1 | `float32`, one argument: one input out of `S` (every binade is still covered) |
| `--f64-samples N` | 2^24 | `float64` samples per function |
| `--f2-samples N` | 2^26 | `float32` samples for the functions of two arguments |
| `--no-libm` | | do not measure the C library |
| `--machine NAME` | `unknown` | name of the machine, shown in the documentation |
| `--json FILE` | | write the results |

On a recent x86 or Apple M1 core, every input in `float32` takes about 10 seconds per function on 10 to
32 threads, and the whole run a few minutes. Use `--f32-stride` on the slow targets (16 on the SpacemiT K3,
128 on the Odroid XU4).

## Output

Per function and type: the maximum error (`max_ulp`), the maximum on the normal results (`max_ulp_normal`,
which leaves out the subnormal results flushed to zero by NEON of ARMv7), the mean, a histogram (0.5, 1, 2,
4 ulp), the worst input, and the mismatches with the C library on NaN, infinities and the sign of zero, with
examples. The same statistics for the C library are under `libm`.

## Results of the documentation

`results/` holds one file per target, named after the column of the tables (`sse2`, `sse42`, `avx2fma`,
`avx512`, `neon-m1-clang`, `neon-m1-gcc`, `armv7`, `sve2`, `rvv`). Measure again when a math function
changes, then regenerate the documentation (`./gen_mipp_docs.py --only includes`).
