# Continuous Integration

MIPP has two pipelines. The **GitLab CI** (`.gitlab-ci.yml`, on the development repository) is the verification pipeline: it builds and runs the tests on every target. **GitHub Actions** (`.github/workflows/ci.yml`, on the public repository) only generates, and publishes the documentation and the release archives on version tags.

To reproduce a job on your machine (compiler flags, Docker images, emulation), see [Testing Other Targets](../setup.md#5-testing-other-targets).

---

## 1. GitLab CI

Every push runs the whole pipeline.

| Stage | Job | What it does |
| :--- | :--- | :--- |
| `generation` | `generation-headers` | `./gen_mipp_headers.py --simd-ext sse avx avx512 rvv neon scalar sve --granularity fine` (the granularity comes from the `MIPP_GRANULARITY` variable), then `tar -czf include.tar.gz include`: the artifact is this archive, that the jobs which need the headers extract in their `before_script`. GitLab zips the artifacts file by file, and the tree of small headers is then too large to upload. |
| | `generation-tests` | `./gen_mipp_tests.py obj --lmul 0 8 --ldiv 2 --mask-kind unmasked maskm maskz masks`: the C++ Object tests, for the base registers, LMUL 8 and the half-vectors. |
| | `generation-docs` | `./gen_mipp_headers.py --granularity fine`, then `./gen_mipp_docs.py` (the headers are read by the Algorithm modal of the API Explorer), with a wasi-sdk (cached, in `WASI_SDK_PATH`) for the scalar simulator of the API Explorer. |
| `analysis` | `analysis-cppcheck` | `ci/analysis-cppcheck.sh` on the generated headers, each one checked alone (no `-I`), except the public headers of the ISAs other than the scalar one (`mipp/{c,cpp}/<isa>/`, only `#include` lines, written with `--multi-isa-headers` only). `missingInclude` is suppressed (cppcheck does not end with one such message per include of hundreds of thousands of headers), as the `#error` of the guards `require_<isa>.h`; the job fails beyond 6 errors. |
| `build` | `build-test-examples` | Compiles the programs of `examples/` with `-Werror`, for each target of the matrix. In fine granularity, also checks that `mipp_fine_grained.cpp` includes atomic headers only. Checks that each public header per function compiles when it is included alone (`scripts/check_standalone_headers.sh`, see [Headers Included Alone](../setup.md#43-headers-included-alone)). Then compiles the code examples of the documentation (`scripts/check_doc_snippets.sh --build-only`, see [Code Examples of the User Guide](../setup.md#61-code-examples-of-the-user-guide)). |
| | `build-test-unit` | Configures and builds the unit tests (`tests/`) for each target of the matrix, with `-Wall -Wno-unused-function -Werror -funroll-loops -finline-functions` and the flags of the target, linked with `-static -static-libgcc -static-libstdc++` (the cross-compiled targets: [§1.2](#12-cross-compilation)). |
| `test` | `test-unit` | Runs `run-tests` on each target. |
| | `test-examples` | Runs the examples and the code examples of the documentation (`--run-only`) on each target. |
| `deploy` | `deploy-docs-html` | `mkdocs build` (without `--strict`); the site is kept as an artifact. |

**Matrix.** The `build` and `test` jobs run for two compilers (`gcc-14`, `clang-20`) and the 18 targets of [§1.1](#11-targets-and-flags): the 13 targets of `.matrix-linux-common` in the jobs above, the 5 cross-compiled ones of `.matrix-linux-cross` in the `-cross` jobs ([§1.2](#12-cross-compilation)). Each job runs in the image `registry.gitlab.com/aff3ct/aff3ct/mipp_linux:<compiler>_<target>`, on a runner tagged with the target name, except the `build-test-examples-cross` and `build-test-unit-cross` jobs.

**Threads.** The `before_script` of `.build-common` prints the memory and the disk of the runner, then sets `THREADS` (the parallel compilers of the build) to the number of threads, capped by one compiler per `MEM_PER_COMPILER_GIB` of the smallest of the available memory of the machine and of the memory limit of the container: 4 GiB with unity build (a unity batch takes up to 3.3 GB with gcc-14: the batch of the manual tests; the others less than 2.3 GB), 3 GiB without unity build (`armv9-sve`, `armv9-sve2`, `riscv64-rvv1.0`: one test file takes up to 1 GB with clang-20, `immediates.cpp`). A `THREADS` variable of the job takes precedence over the computation.

### 1.1. Targets and Flags

The matrix is the `ARCH` list of `.matrix-linux-common`; the flags of each target are set in `.build-common` (`SIMD_EXT`) and passed in `CMAKE_CXX_FLAGS` and to the examples:

| Target | Flags |
| :--- | :--- |
| `sse2`, `sse3`, `ssse3`, `sse4.1`, `sse4.2` | `-msse2`, `-msse3`, `-mssse3`, `-msse4.1`, `-msse4.2` |
| `avx`, `avx2`, `avx2-fma` | `-mavx`, `-mavx2`, `-mavx2 -mfma` |
| `avx512f`, `avx512bw`, `avx512dq` | `-mavx512f`, then `-mavx512bw`, then `-mavx512dq`, cumulatively |
| `armv7-neon`, `armv7-neon-fma` | `-march=armv7-a -mfpu=neon`, `-march=armv7-a -mfpu=neon-vfpv4` |
| `armv8-neon` | `-march=armv8.1-a+simd` |
| `armv9-sve`, `armv9-sve2` | `-march=armv9-a+sve -msve-vector-bits=128`, `-march=armv9-a+sve2 -msve-vector-bits=128` |
| `riscv64-rvv1.0` | `-march=rv64gv1_zve32f_zvl256b -mrvv-vector-bits=zvl` |
| `x86-scalar` | `-DMIPP_SCALAR -DMIPP_SCALAR_SIZE=1024` |

**RVV.** The C examples (the C code examples of the documentation, and the C headers of the check of the headers included alone) are skipped on `riscv64-rvv1.0`, and the unit tests are built without unity build and precompiled headers (`-DCMAKE_UNITY_BUILD=OFF -DMIPP_PRECOMPILED_HEADERS=OFF`).

**SVE.** On `armv9-sve` and `armv9-sve2`, the unit tests are also built without unity build and precompiled headers. GCC 14 stops with an internal compiler error on the SVE code, so the `gcc-14` jobs of these two targets are built with GCC 15 (the job names keep `gcc-14`), in the image `cross_gcc-15` ([§1.2](#12-cross-compilation)).

**ARMv7.** The test `patterns - permute<P> and permute2<P>` (`tests/src/manual/patterns.cpp`) skips the `float64` half-vectors on ARMv7, which has no `float64` register (`mipp_neon_loadu_float64_d2` is not implemented). For the same reason, the code examples of `vector_types_and_lmul` skip their sections that convert between `float32` and `float64` (`wcvt`, `ncvt`), under `DOC_FLOAT64_CVT` (`examples/doc/doc_check.h`). The division of ARMv7 is a reciprocal estimate refined by two Newton-Raphson steps, not an IEEE division (up to 4 ulp measured, a relative error of 2.4e-7 in `float32`): the examples of `rearrangements` compare its results with a tolerance, and the unit tests of the division (`div`, `div_sv`, `div_vs`) with a tolerance relative to the reference, `1e-5 + 1e-6 * |ref|` (the quotient of an input by a small divisor is large: an absolute tolerance does not hold).

### 1.2. Cross Compilation

The boards of the ARM and RISC-V targets are slow (and the SVE and RVV ones stopped responding while compiling): `armv7-neon`, `armv7-neon-fma`, `armv9-sve`, `armv9-sve2` and `riscv64-rvv1.0` have their own matrix, `.matrix-linux-cross`, with the image of the build in the matrix (`CROSS_IMAGE`). The `build-test-examples-cross` and `build-test-unit-cross` jobs (`.build-cross`: same `before_script` as `.build-common`) run on the x86_64 runners (tags `linux`, `x86_64`, `docker`), in the image `mipp_linux:${CROSS_IMAGE}`, and the `test-unit-cross` and `test-examples-cross` jobs only run the binaries on the boards, in the usual image of the target. The scripts of the jobs are shared (`.build-test-examples`, `.build-test-unit`, `.test-unit`, `.test-examples`). The tags of a job cannot come from a variable set by its `rules` (GitLab does not expand it there), hence the separate jobs.

| Image (`registry.gitlab.com/aff3ct/aff3ct/mipp_linux:...`) | Dockerfile (`ci/docker/linux/x86_64/`) | Compilers | Jobs |
| :--- | :--- | :--- | :--- |
| `cross_gcc-14_clang-20` | `cross_gcc-14_clang-20/` (Ubuntu 24.04) | `<triple>-g++-14` for `aarch64-linux-gnu`, `riscv64-linux-gnu`, `arm-linux-gnueabihf`; `clang++-20 --target=<triple>` | ARMv7, RVV, and the `clang-20` jobs of SVE |
| `cross_gcc-15` | `cross_gcc-15/` (Ubuntu 26.04: the GCC 15.2 of Ubuntu 25.10 also stops with the internal compiler error) | `aarch64-linux-gnu-g++-15` | the `gcc-14` jobs of SVE |

Both images have Catch2 built for each target in `/opt/catch2/<triple>`. The `before_script` of `.build-common` sets the compilers (`COMPILER_C`, `COMPILER_CPP`), the CMake options of the unit tests (`TEST_CMAKE_FLAGS`: compiler, `CMAKE_SYSTEM_NAME`, `CMAKE_SYSTEM_PROCESSOR`, `CMAKE_PREFIX_PATH` of Catch2) and the link flags (`TEST_LDFLAGS`, `EXTRA_LDFLAGS` and `EXTRA_C_LDFLAGS` for the C++ and C examples and code examples of the documentation, through the `LDFLAGS` and `C_LDFLAGS` of `check_doc_snippets.sh`):

- AArch64 and RISC-V: `-static` (the glibc of `cross_gcc-15` is newer than the one of the boards);
- ARMv7: `-static-libstdc++ -static-libgcc` for the C++ programs (nothing for the C ones), the glibc linked dynamically (`cross_gcc-14_clang-20` and the image of the board are both Ubuntu 24.04): a fully static link of the test suite hangs at startup, because GNU ld writes the `IRELATIVE` target of `memcpy` without the Thumb bit.

The check of the headers included alone only compiles (`-fsyntax-only`): it also runs on the x86_64 runner.

---

## 2. GitHub Actions

The workflow runs on pushes and pull requests to `develop`, on `v*` tags, and manually.

| Job | When | What it does |
| :--- | :--- | :--- |
| `generation` | always | Same generation as GitLab: headers (`--simd-ext sse avx avx512 rvv neon scalar sve --granularity fine`), C++ Object tests and documentation pages (with a cached wasi-sdk for the scalar simulator), with Python 3.14. The outputs are uploaded as artifacts (`mipp-headers`, `mipp-tests`, `mipp-docs`), kept 7 days. |
| `deploy-docs` | `v*` tags | Downloads `mipp-docs`, runs `mkdocs build --clean --strict` and deploys the site to GitHub Pages. |
| `release` | `v*` tags | Downloads `mipp-headers`, packs `include/` into `mipp-<tag>-headers.zip` and `.tar.gz`, and creates the GitHub release ([Release](release.md)). |

GitHub Actions does not build the library, the tests or the examples (it only compiles the scalar references of the simulator of the API Explorer to WebAssembly): a change is only built and tested by the GitLab CI.

---

## 3. Differences Between the Pipelines

| | GitLab CI | GitHub Actions |
| :--- | :--- | :--- |
| Static analysis | cppcheck | none |
| Builds and tests | 2 compilers × 16 targets | none |
| Site build | `mkdocs build` | `mkdocs build --strict`, tags only |
| Publication | none | GitHub Pages and release, tags only |

Since the GitHub site build is strict and only runs on tags, a broken link is first detected at release time. Run `mkdocs build --strict` locally before tagging ([Release](release.md)).

---

## 4. Changing the CI

- **New ISA**: add it to the `--simd-ext` lists and to the matrix, as described in [Add an ISA](../tutorials/add_isa.md#step-6-test-and-add-to-the-ci).
- **New generated documentation page**: add its path to the docs artifact of both files ([Docs & API Explorer](../internals/docs_and_explorer.md#7-adding-a-generated-part)).
- **Generator options**: the generation commands are duplicated in the two files; keep them in sync.

The audits only print warnings and never fail a job; the validation checks stop the generation job ([Audits & Validation](../reference/audits.md)).
