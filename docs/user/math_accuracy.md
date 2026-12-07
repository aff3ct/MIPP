# Math Accuracy

The floating-point math functions of MIPP (`exp`, `log`, `sin`, `pow`, `erf`...) are approximations written with MIPP primitives: no target has an instruction for them. This page gives their accuracy, measured on each target, next to the accuracy of the C library of the same machine, then their speed, next to the speed of the C library and of its vectorized version.

---

## 1. Unit: ulp

The error of a result is given in **ulp** (*unit in the last place*): the distance between the result and the exact value, divided by the distance between two consecutive floating-point numbers around the exact value. A correctly rounded result is within 0.5 ulp; 1 ulp is a relative error of about $1.2 \times 10^{-7}$ in `float32` and $2.2 \times 10^{-16}$ in `float64`.

## 2. Method

The program `tests/ulp/ulp.cpp` measures every function on the target it is compiled for (LMUL = 1, unmasked: the other variants and LMUL run the same code):

- **`float32`, functions of one argument**: every one of the $2^{32}$ inputs (or one input out of a few on the slow targets), compared with the function computed in `double` and not rounded to `float`.
- **`float64`**: millions of samples: random bit patterns (every binade), uniform values in the usual range of the function, and the special values. The reference is [MPFR](https://www.mpfr.org/) at 192 bits, or the `long double` functions of the C library (64-bit significand on x86, 113 bits on AArch64 and RISC-V Linux) where MPFR is missing.
- **Functions of two arguments** (`pow`, `atan2`, `hypot`, `copysign`, `xorsign`, `ldexp`): samples in both types, the special values crossed with each other.

The same inputs are given to the C library of the machine (glibc on Linux, the C library of macOS), whose error is shown in parentheses.

The NaN, the infinities and the sign of the zeros are compared with the C library too: ⚠ marks a target where some of them differ (the details are in the title of the mark and in the JSON files).

## 3. Results

--8<-- "docs/includes/generated/math_accuracy.md"

**Reading the tables**

- Each value is the **largest error observed**, in ulp. In `float64`, it is the maximum over the samples, not a proven bound.
- <sup>z</sup>: NEON of ARMv7 flushes the subnormal numbers to zero, so a subnormal result is 0 (and a subnormal input counts as 0): the value given is the error on the normal results.
- `rcp` and `rsqrt` are estimates by design, with the precision of the instruction of the target, given on their pages ([`rcp`](../funcs_support/math/rcp.md), [`rsqrt`](../funcs_support/math/rsqrt.md)): use `div` and `sqrt` for the correctly rounded results (except on NEON of ARMv7, see below).
- *exact*: the result is the exact value (within 0.5 ulp for `ldexp` when it rounds to a subnormal).

## 4. What Changes from One Target to Another

The algorithms are the same on every target, but the error depends on:

- **the FMA**: SSE, AVX without FMA and NEON of ARMv7 round `a * b + c` twice. The functions that need the exact error of a product (`pow`) compute it with a fused multiply-add where the target has one, and by splitting the significands otherwise: both are exact, so that the result does not depend on it;
- **the division and the square root of ARMv7**: NEON of ARMv7 has neither, they are computed from an estimate refined by Newton steps (up to about 4 ulp for `tan`, `tanh` and `asin`);
- **the subnormal numbers on ARMv7**, flushed to zero;
- **the compiler**: GCC contracts `a * b + c` into an FMA where the target has one, Clang less often;
- **the C library**, for the large arguments of `sin`, `cos` and `tan`: the lanes beyond $|x| = 8192$ in `float32` ($2^{50}$ in `float64`, $2^{46}$ for `tan`) are computed by the C library, as the infinities and NaN. The scalar target calls the C library for every math function.

## 5. Speed

The same program, with `--speed`, measures the time per element of each approximated function on one thread, on arrays of 1024 elements (in the L1 cache), with uniform inputs in the usual range of the function (no overflow, no underflow, no special value). It compares three codes:

- **MIPP**: a loop on the registers (LMUL = 1, `loadu`, the function, `storeu`);
- **the C library**: a scalar loop, one call of `expf` / `exp`... per element, that the compiler does not vectorize;
- **the vectorized C library**, where the platform has one: `libmvec` of glibc on x86-64 and AArch64 (the functions that a compiler calls when it vectorizes a loop with `-ffast-math`), called with registers of the size of the registers of MIPP, and vForce of Accelerate on macOS. ARMv7 and RISC-V have none.

Each cell gives the **speed-up of MIPP over the C library** and, in parentheses, **over the vectorized C library**: a value above 1 means that MIPP is faster, below 1 that it is slower. The title of a cell (shown when the pointer is on it) gives the three times, in nanoseconds per element.

--8<-- "docs/includes/generated/math_speed.md"

**Reading the tables**

- The vectorized C libraries are written for one ISA each, with lookup tables and code tuned for its instructions; MIPP runs the same algorithm, written with its primitives, on every target. `libmvec` allows errors up to 4 ulp, and a compiler only calls it when it vectorizes a loop under `-ffast-math` (or an OpenMP `simd` directive).
- A function missing from the vectorized C library of the machine has no value in parentheses (it depends on the version of glibc).
- `libmvec` selects its implementation at run time from the processor: on the SSE2 column, it runs its SSE4 code.
- `sinh` and `cosh` are measured on $[-20, 20]$. A register whose lanes are all below 10 in `float32` (22 in `float64`) takes a shorter path, without the exponential of the large values: about 1.5 times faster (measured on the Apple M1).
- The speed-up over the C library grows with the size of the registers: 4 `float32` lanes on SSE and NEON, 8 on AVX2, 16 on AVX-512.
- The times are the best of 9 runs on a quiet machine, on its fastest core: they vary by a few percent from one run to another.

## 6. Reproducing the Measurements

The measurements are made on the machines, not during the build of the documentation: the program writes one JSON file per target in `tests/ulp/results/` (accuracy) and in `tests/ulp/results/speed/` (speed), read by the documentation generator. See [`tests/ulp/README.md`](https://github.com/aff3ct/mipp/blob/develop/tests/ulp/README.md) to build and run it on a new target.
