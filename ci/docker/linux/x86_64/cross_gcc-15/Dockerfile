# Cross-compilation image of the CI (x86_64 host) for the gcc-14 jobs of the SVE targets (armv9-sve, armv9-sve2):
# GCC 14 stops with an internal compiler error on the SVE code ('gimple_expand_vec_cond_expr', fixed in GCC 15), and
# the GCC 15 aarch64 cross compiler is not in Ubuntu 24.04. Ubuntu 26.04: the GCC 15.2 of Ubuntu 25.10
# (15.2.0-4ubuntu4) also stops with this internal compiler error on the Object tests (LMUL 8), the one of 26.04
# (15.2.0-16ubuntu1) does not. Its glibc is newer than the one of the boards, so the binaries built here are linked
# statically (-static).
#   - GCC 15 cross compiler: aarch64-linux-gnu
#   - Catch2 built for aarch64: /opt/catch2/aarch64-linux-gnu
FROM ubuntu:26.04

ENV TZ=Europe/Paris
ENV DEBIAN_FRONTEND=noninteractive
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates git make cmake \
        g++-15-aarch64-linux-gnu \
    && rm -rf /var/lib/apt/lists/*

ARG CATCH2_VERSION=v3.8.1
RUN git clone --depth 1 --branch ${CATCH2_VERSION} https://github.com/catchorg/Catch2.git /tmp/catch2 \
    && cmake -S /tmp/catch2 -B /tmp/catch2_build \
             -DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=aarch64 \
             -DCMAKE_C_COMPILER=aarch64-linux-gnu-gcc-15 -DCMAKE_CXX_COMPILER=aarch64-linux-gnu-g++-15 \
             -DCMAKE_CXX_STANDARD=20 -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF \
             -DCMAKE_INSTALL_PREFIX=/opt/catch2/aarch64-linux-gnu \
    && cmake --build /tmp/catch2_build -j$(nproc) \
    && cmake --install /tmp/catch2_build \
    && rm -rf /tmp/catch2 /tmp/catch2_build

CMD [""]
