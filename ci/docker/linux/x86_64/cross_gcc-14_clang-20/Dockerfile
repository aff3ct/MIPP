# Cross-compilation image of the CI (x86_64 host): the unit tests and the examples of the ARM and RISC-V targets are
# built on the fast x86_64 runners, then only run on the boards (test-unit, test-examples). Ubuntu 24.04, as the
# images of the boards: the ARMv7 binaries link the glibc dynamically (a fully static link of the test suite hangs at
# startup on ARMv7), so the glibc of this image must not be newer than the one of the boards.
#   - GCC 14 cross compilers: aarch64-linux-gnu, riscv64-linux-gnu, arm-linux-gnueabihf (GCC 14 stops with an internal
#     compiler error on the SVE code: the gcc-14 SVE jobs use the cross_gcc-15 image)
#   - Clang 20 (--target=<triple>, with the sysroots and the libstdc++ of the GCC 14 cross compilers)
#   - Catch2 built for each target: /opt/catch2/<triple>
FROM ubuntu:24.04

ENV TZ=Europe/Paris
ENV DEBIAN_FRONTEND=noninteractive
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates git make cmake \
        clang-20 \
        g++-14-aarch64-linux-gnu \
        g++-14-riscv64-linux-gnu \
        g++-14-arm-linux-gnueabihf \
    && rm -rf /var/lib/apt/lists/*

ARG CATCH2_VERSION=v3.8.1
RUN git clone --depth 1 --branch ${CATCH2_VERSION} https://github.com/catchorg/Catch2.git /tmp/catch2 \
    && for target in aarch64-linux-gnu:aarch64 riscv64-linux-gnu:riscv64 arm-linux-gnueabihf:arm; do \
         triple=${target%%:*}; processor=${target##*:}; \
         cmake -S /tmp/catch2 -B /tmp/catch2_build_$processor \
               -DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=$processor \
               -DCMAKE_C_COMPILER=$triple-gcc-14 -DCMAKE_CXX_COMPILER=$triple-g++-14 \
               -DCMAKE_CXX_STANDARD=20 -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF \
               -DCMAKE_INSTALL_PREFIX=/opt/catch2/$triple \
         && cmake --build /tmp/catch2_build_$processor -j$(nproc) \
         && cmake --install /tmp/catch2_build_$processor || exit 1; \
       done \
    && rm -rf /tmp/catch2 /tmp/catch2_build_*

CMD [""]
