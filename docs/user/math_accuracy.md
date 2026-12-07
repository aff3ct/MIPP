# Math Accuracy

The floating-point math functions of MIPP (`exp`, `log`, `sin`, `pow`, `erf`...) are approximations written with MIPP primitives: no target has an instruction for them. This page answers two questions, with measurements made on each target:

- **how accurate** is each function, compared with the exact result;
- **how fast** is it, compared with the functions of the C library of the same machine.

!!! info "In short"

    --8<-- "docs/includes/generated/math_summary.md"

    A *measure* is one function on one target. The medians are over the functions and the targets of [§3](#3-targets); the details are in the tables below.

---

## 1. Three Codes Compared

Every measurement puts MIPP next to the two codes that a C or C++ program would use instead on the same machine:

| Code | What it is | How it computes an array |
| :--- | :--- | :--- |
| **MIPP** | The functions of this library: one algorithm per function, written with MIPP primitives, the same on every target. | One register at a time: 4, 8 or 16 `float32` lanes. |
| **C library** | `expf`, `exp`... of `<math.h>`: glibc on Linux, the system library on macOS. | One element at a time. It is the most accurate of the three: most of its functions are correctly rounded, or close to it. |
| **Vectorized C library** | The vector functions shipped with the C library: `libmvec` of glibc (x86-64 and AArch64), vForce of Accelerate (macOS). There is none on ARMv7 and RISC-V. | One register (`libmvec`) or one array (vForce) at a time, with code written for each ISA. |

`libmvec` is the library that GCC and Clang call when they vectorize a loop containing `exp(x[i])` under `-ffast-math` (or an OpenMP `simd` directive). The option only allows the compiler to make the call: the accuracy is the one of the library, specified within 4 ulp. The program calls it directly, with registers of the size of the registers of MIPP.

## 2. Unit: ulp

The error of a result is given in **ulp** (*unit in the last place*): the distance between the result and the exact value, divided by the distance between two consecutive floating-point numbers around the exact value.

For example, $e = 2.718281828...$ falls between two consecutive `float32` numbers, $2^{-22}$ apart. The error of `exp(1.0f)` depends on the number returned:

| Returned `float32` | Distance to $e$ | Error |
| :--- | ---: | :--- |
| 2.71828151 | $3.2 \times 10^{-7}$ | 1.35 ulp |
| **2.71828175** | $0.8 \times 10^{-7}$ | **0.35 ulp**: the closest, the *correctly rounded* result |
| 2.71828198 | $1.6 \times 10^{-7}$ | 0.65 ulp: the other neighbor of $e$ |
| 2.71828222 | $3.9 \times 10^{-7}$ | 1.65 ulp |

Some marks to read the tables:

- **up to 0.5 ulp**: correctly rounded, the best possible result;
- **below 1 ulp**: one of the two neighbors of the exact value;
- **a few ulp**: the last one or two bits of the significand are wrong. 1 ulp is a relative error of about $1.2 \times 10^{-7}$ in `float32` (7 significant digits) and $2.2 \times 10^{-16}$ in `float64` (16 digits): an error of 3 ulp still gives 6 and 15 correct digits.

## 3. Targets

Each column of the tables is one build of the program `tests/ulp/ulp.cpp` on one machine:

--8<-- "docs/includes/generated/math_targets.md"

The functions are measured with LMUL = 1 and unmasked: the other variants and LMUL run the same code.

## 4. Accuracy

**How the error is measured**

- **`float32`, functions of one argument**: on every one of the $2^{32}$ inputs (or one input out of a few on the slow machines), against the function computed in `double` and not rounded to `float`.
- **`float64`**: on millions of samples: random bit patterns (every binade), uniform values in the usual range of the function, and the special values. The reference is [MPFR](https://www.mpfr.org/) at 192 bits, or the `long double` functions of the C library where MPFR is missing.
- **Functions of two arguments** (`pow`, `atan2`, `hypot`, `copysign`, `xorsign`, `ldexp`): on samples in both types, the special values crossed with each other.

The table gives the **largest error of MIPP**, in ulp, for each function and target. The errors of the C library and of its vectorized version on the same inputs are in [§6](#6-details-per-target).

<div class="mipp-dense" markdown>

--8<-- "docs/includes/generated/math_accuracy.md"

</div>

!!! note "Reading the table"

    - In `float64`, the value is the maximum over the samples, not a proven bound.
    - <sup>z</sup>: NEON of ARMv7 flushes the subnormal numbers to zero, so a subnormal result is 0 (and a subnormal input counts as 0): the value given is the error on the normal results.
    - ⚠: some NaN, infinities or signs of zero differ from the ones of the C library (the title of the mark and the JSON file give the count).
    - *estimate*: `rcp` and `rsqrt` are estimates by design, with the precision of the instruction of the target, given on their pages ([`rcp`](../funcs_support/math/rcp.md), [`rsqrt`](../funcs_support/math/rsqrt.md)). Use `div` and `sqrt` for the correctly rounded results (except on NEON of ARMv7, see [§7](#7-what-changes-from-one-target-to-another)).
    - *exact*: the result is the exact value (within 0.5 ulp for `ldexp` when it rounds to a subnormal).

## 5. Speed

**How the time is measured**

The same program, with `--speed`, measures the time per element of each function on one thread, on arrays of 1024 elements (in the L1 cache), with uniform inputs in the usual range of the function (no overflow, no underflow, no special value):

- **MIPP**: a loop on the registers (`loadu`, the function, `storeu`);
- **C library**: a scalar loop, one call per element, that the compiler does not vectorize;
- **Vectorized C library**: a loop on the registers (`libmvec`) or one call on the array (vForce).

The tables give the **speed-up of MIPP**: the time of the other code divided by the time of MIPP. Above 1 (in bold), MIPP is faster; below 1, it is slower. The times in nanoseconds are in [§6](#6-details-per-target).

<div class="mipp-dense" markdown>

--8<-- "docs/includes/generated/math_speed.md"

</div>

!!! note "Reading the tables"

    - **Over the C library**, the speed-up grows with the number of lanes of a register: 4 `float32` on SSE and NEON, 8 on AVX2, 16 on AVX-512, and half as many in `float64`.
    - **Over the vectorized C library**, MIPP is close on x86 and on NEON with Clang (ahead on about one function out of three, a few percent behind on the median), and further behind on NEON with GCC and on SVE. These libraries are written for one ISA each, with lookup tables and instructions that MIPP does not have on every target; MIPP runs one algorithm, without tables, on all of them. In return they are often less accurate than MIPP ([§6](#6-details-per-target)).
    - —: the function is missing from the vectorized C library of the machine (it depends on the version of glibc).
    - `libmvec` selects its implementation at run time from the processor: on the SSE2 column, it runs its SSE4 code.
    - **Fast paths**: most functions first test whether every lane of the register is an ordinary argument (a normal number in the usual range of the function), and then skip the code of the subnormal numbers, of the infinities, of the NaN and of the huge arguments. The inputs of the measurement take this path; a register with one lane that is not ordinary takes the general path, slower, for the same results.
    - `sinh` and `cosh` are measured on $[-20, 20]$: their short path holds below 10 in `float32` (22 in `float64`).
    - The times are the best of 9 runs on a quiet machine, on its fastest core: they vary by a few percent from one run to another.

## 6. Details per Target

One tab per target, with the three codes side by side: the largest error (in ulp, on the inputs of [§4](#4-accuracy)), the time per element (in nanoseconds, measured as in [§5](#5-speed)), and the speed-up of MIPP over the two others.

<div class="mipp-dense" markdown>

--8<-- "docs/includes/generated/math_details.md"

</div>

## 7. What Changes from One Target to Another

The algorithms are the same on every target, but the error depends on:

- **the FMA**: SSE, AVX without FMA and NEON of ARMv7 round `a * b + c` twice. The functions that need the exact error of a product (`pow`) compute it with a fused multiply-add where the target has one, and by splitting the significands otherwise: both are exact, so that the result does not depend on it;
- **the division and the square root of ARMv7**: NEON of ARMv7 has neither, they are computed from an estimate refined by Newton steps (up to about 4 ulp for `tan`, `tanh` and `asin`);
- **the subnormal numbers on ARMv7**, flushed to zero;
- **the compiler**: GCC contracts `a * b + c` into an FMA where the target has one, Clang less often;
- **the C library**, for the large arguments of `sin`, `cos` and `tan`: the lanes beyond $|x| = 8192$ in `float32` ($2^{50}$ in `float64`, $2^{46}$ for `tan`) are computed by the C library, as the infinities and NaN. The scalar target calls the C library for every math function.

## 8. Reproducing the Measurements

The measurements are made on the machines, not during the build of the documentation: the program writes one JSON file per target in `tests/ulp/results/` (accuracy) and in `tests/ulp/results/speed/` (speed), read by the documentation generator. See [`tests/ulp/README.md`](https://github.com/aff3ct/mipp/blob/develop/tests/ulp/README.md) to build and run it on a new target.
