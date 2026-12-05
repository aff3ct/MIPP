# Docker Images Generation

The images of the targets contain GCC 14 and Clang 20. The ARM and RISC-V targets (ARMv7, SVE, RVV) are cross-compiled on the x86_64 runners, in two more x86_64 images, and only run on the boards, in the image of their target:

- `linux/x86_64/cross_gcc-14_clang-20` (Ubuntu 24.04): the GCC 14 cross compilers for `aarch64-linux-gnu`, `riscv64-linux-gnu` and `arm-linux-gnueabihf`, Clang 20, and Catch2 built for each target (`/opt/catch2/<triple>`);
- `linux/x86_64/cross_gcc-15` (Ubuntu 26.04): the GCC 15 cross compiler for `aarch64-linux-gnu` and its Catch2, for the `gcc-14` jobs of SVE (GCC 14 stops with an internal compiler error on the SVE code).

See [Continuous Integration](../../docs/developer/process/ci.md#12-cross-compilation).

Build images:
```bash
cd linux/x86_64/gcc-14_clang-20
docker build --platform linux/amd64 -t linux_x86_64_gcc-14_clang-20 .

cd ../../..
cd linux/armhf/gcc-14_clang-20
docker build --platform linux/armhf -t linux_armhf_gcc-14_clang-20 .

cd ../../..
cd linux/arm64/gcc-14_clang-20
docker build --platform linux/arm64 -t linux_arm64_gcc-14_clang-20 .

cd ../../..
cd linux/riscv64/gcc-14_clang-20
docker build --platform linux/riscv64 -t linux_riscv64_gcc-14_clang-20 .

cd ../../..
cd linux/x86_64/cross_gcc-14_clang-20
docker build --platform linux/amd64 -t linux_x86_64_cross_gcc-14_clang-20 .

cd ../../..
cd linux/x86_64/cross_gcc-15
docker build --platform linux/amd64 -t linux_x86_64_cross_gcc-15 .
```

Create images aliases:
```bash
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:latest

docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_sse2
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_sse3
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_ssse3
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_sse4.1
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_sse4.2
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx2
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx2-fma
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx512f
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx512bw
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx512dq
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_x86-scalar

docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_sse2
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_sse3
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_ssse3
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_sse4.1
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_sse4.2
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx2
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx2-fma
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx512f
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx512bw
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx512dq
docker tag linux_x86_64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_x86-scalar

docker tag linux_armhf_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_armv7-neon
docker tag linux_armhf_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_armv7-neon-fma
docker tag linux_armhf_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_armv7-neon
docker tag linux_armhf_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_armv7-neon-fma

docker tag linux_arm64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_armv8-neon
docker tag linux_arm64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_armv8-neon
docker tag linux_arm64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_armv9-sve
docker tag linux_arm64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_armv9-sve
docker tag linux_arm64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_armv9-sve2
docker tag linux_arm64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_armv9-sve2

docker tag linux_riscv64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_riscv64-rvv1.0
docker tag linux_riscv64_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_riscv64-rvv1.0

docker tag linux_x86_64_cross_gcc-14_clang-20 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:cross_gcc-14_clang-20
docker tag linux_x86_64_cross_gcc-15 registry.gitlab.com/aff3ct/aff3ct/mipp_linux:cross_gcc-15
```

Login to Gitlab.com registry:
```bash
docker login registry.gitlab.com -u {user_name} -p {password_or_token}
```

Push images to Gitlab.com:
```bash
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:latest

docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_sse2
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_sse3
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_ssse3
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_sse4.1
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_sse4.2
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx2
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx2-fma
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx512f
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx512bw
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_avx512dq
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_x86-scalar

docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_sse2
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_sse3
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_ssse3
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_sse4.1
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_sse4.2
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx2
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx2-fma
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx512f
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx512bw
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_avx512dq
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_x86-scalar

docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_armv7-neon
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_armv7-neon-fma
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_armv7-neon
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_armv7-neon-fma

docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_armv8-neon
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_armv8-neon
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_armv9-sve
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_armv9-sve
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_armv9-sve2
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_armv9-sve2

docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:gcc-14_riscv64-rvv1.0
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:clang-20_riscv64-rvv1.0

docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:cross_gcc-14_clang-20
docker push registry.gitlab.com/aff3ct/aff3ct/mipp_linux:cross_gcc-15
```
