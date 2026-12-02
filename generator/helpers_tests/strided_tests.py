"""
Tests of the accesses with a constant stride (loadu_strided, storeu_strided): the lane i of the register is the
element i * s0 of the memory.

The generic test builder cannot generate them: the memory spans N * s0 elements, not N. As for the other functions,
the result is compared with the scalar reference (mipp_scalar_* in C, mipp::ISA::SCALAR in C++), for every datatype,
LMUL and half-vector (d2), in the three APIs, with a stride drawn in [0, 5] for the loads and in [1, 5] for the
stores (a stride of 0 is undefined behavior for a store: every lane to the same element); the scalar
reference itself is compared with the definition:

  loadu_strided: the register, read from an unaligned pointer, is stored and compared;
  storeu_strided: the 5 N + 2 elements of the memory, the written ones and the ones between and after them, which
      must be unchanged.
"""
from typing import List, Optional

from . import obj_isa

import registry
from tools import obj_func_name

STRIDED_FUNCS = ("loadu_strided", "storeu_strided")

_C_STD = ("#include <exception>", "#include <algorithm>", "#include <random>", "#include <cstdio>", "#include <cmath>",
          "#include <cstdlib>", "#include <cstring>", "#ifndef N_ITER", "#define N_ITER {N_ITER}", "#endif",
          '#include "utils/random.hpp"')


def _is_load(func: str) -> bool:
    return func.startswith("loadu")


def _scalar_includes(func: str, ext: str) -> List[str]:
    return [f"#include <mipp/{'c' if ext == 'h' else 'cpp'}/scalar/fun/{fn}.{ext}>" for fn in ("load", "store", func)]


def _indent(lines: List[str], n: int) -> List[str]:
    return [("\t" * n + l) if l else l for l in lines]


def _common(func: str) -> List[str]:
    """
    Declarations and random inputs: the stride `s`, `mem` (loadu_strided: read from mem + 1), the register `f`
    (storeu_strided: the stored values), `res_r` / `res_s` (loadu_strided: the N lanes; storeu_strided: the memory,
    written from res + 1).
    """
    lo = 0 if _is_load(func) else 1
    lines = [f"const int32_t s = rnd::uniform<int32_t>(seed, {lo}, 5);",
             "alignas(64) T res_r[5 * N + 2];", "alignas(64) T res_s[5 * N + 2];"]
    if _is_load(func):
        return lines + ["alignas(64) T mem[5 * N + 2];", "for (size_t i = 0; i < 5 * N + 2; i++)", "{",
                        "\tmem[i] = rnd::uniform<T>(seed);", "\tres_r[i] = res_s[i] = 0;", "}"]
    return lines + ["alignas(64) T f[N];", "for (size_t i = 0; i < 5 * N + 2; i++)",
                    "\tres_r[i] = res_s[i] = rnd::uniform<T>(seed);",
                    "for (size_t i = 0; i < N; i++)", "\tf[i] = rnd::uniform<T>(seed);"]


def _compare(func: str) -> List[str]:
    if _is_load(func):
        return ["for (size_t i = 0; i < N; i++)", "{", "\tREQUIRE(res_r[i] == res_s[i]);",
                "\tREQUIRE(res_s[i] == mem[1 + i * (size_t)s]);", "}"]
    # the whole memory: the written elements and the other ones, unchanged
    return ["for (size_t i = 0; i < 5 * N + 2; i++)", "\tREQUIRE(res_r[i] == res_s[i]);",
            "for (size_t i = 0; i < N; i++)", "\tREQUIRE(res_s[1 + i * (size_t)s] == f[i]);"]


# --------------------------------------------------------------------------------------------------
# C API
# --------------------------------------------------------------------------------------------------

def _c_test(func: str, dt: str, sfx: str, lmul: int) -> List[str]:
    sfx_u = f"_{sfx}" if sfx and sfx != "m0" else ""
    mult = f" * {lmul}" if lmul > 0 else (f" / {-lmul}" if lmul < 0 else "")
    b = [f"constexpr size_t N = MIPP_N_{dt.upper()}{mult};"] + _common(func) + [""]
    for prefix, res, p in (("", "res_r", "r"), ("scalar_", "res_s", "s")):
        r_t = f"vd_{prefix}{dt}{sfx_u}_t"
        call = f"mipp_{prefix}{func}_{dt}{sfx_u}"
        if _is_load(func):
            b += [f"const {r_t} {p}0 = {call}(mem + 1, s);", f"mipp_{prefix}store_{dt}{sfx_u}({res}, {p}0);"]
        else:
            b += [f"const {r_t} {p}0 = mipp_{prefix}load_{dt}{sfx_u}(f);", f"{call}({res} + 1, {p}0, s);"]
        b += [""]
    b += _compare(func)
    return ([f"static void test_mipp_c_{func}_{dt}_{sfx}()", "{", f"\tusing T = {dt}_t;",
             "\tstd::mt19937 seed(Catch::getSeed());", "\tfor (unsigned n = 0; n < get_n_iter(); n++)", "\t{"]
            + _indent(b, 2) + ["\t}", "}", ""])


def build_c(func: str, dts: List[str], sfx: str, mkind: str, lmul: int, N: int) -> str:
    lines = [l.replace("{N_ITER}", str(N)) for l in _C_STD]
    lines += _scalar_includes(func, "h")
    lines += ["#include <mipp.h>", "", "#include <catch2/catch_test_macros.hpp>",
              "#include <catch2/catch_get_random_seed.hpp>", ""]
    if mkind:
        return "\n".join(lines + ["// unmasked only"])
    if lmul < 0:
        lines.append("#if defined(MIPP_LDIV_2)")
    for dt in dts:
        lines += _c_test(func, dt, sfx, lmul)
    lines += [f'TEST_CASE("{func} - c tests [unmasked, {sfx}]", "[{func}]")', "{"]
    for dt in dts:
        lines += [f'\tSECTION("datatype = {dt}")', "\t{", "\t\ttry {", f"\t\t\ttest_mipp_c_{func}_{dt}_{sfx}();",
                  "\t\t} catch (const mipp::stub_exception& e) {", "\t\t\tWARN(e.what());", "\t\t}", "\t}"]
    lines.append("}")
    if lmul < 0:
        lines += ["", "#endif // MIPP_LDIV_2"]
    return "\n".join(lines)


# --------------------------------------------------------------------------------------------------
# C++ Functional and Object APIs
# --------------------------------------------------------------------------------------------------

def _cpp_test(func: str, dialect: str) -> List[str]:
    b: List[str] = [
        "constexpr size_t N = (LMUL > 0) ? (mipp::N<T>() * static_cast<size_t>(LMUL)) : (mipp::N<T>() / static_cast<size_t>(-LMUL));",
    ] + _common(func) + [""]
    for scalar in (False, True):
        p, res = ("s", "res_s") if scalar else ("r", "res_r")
        # the reference is on the scalar ISA: its registers in the Functional API, its classes in the Object API
        obj = dialect == "obj"
        isa = ", mipp::ISA::SCALAR" if scalar else ""
        if _is_load(func):
            if obj:
                # the function of the Object API (`_obj` suffix), not the C++ Functional one of the same name
                obj_func = obj_func_name(func, registry.interfaces[func])
                b += [f"const mipp::Vd<T, LMUL{isa}> {p}0 = mipp::{obj_func}<T, LMUL{isa}>(mem + 1, s);",
                      "for (size_t i = 0; i < N; i++)", f"\t{res}[i] = {p}0[i];"]
            else:
                b += [f"const auto {p}0 = mipp::{func}<T, LMUL{isa}>(mem + 1, s);", f"mipp::store({res}, {p}0);"]
        else:
            if obj:
                b += [f"const mipp::Vd<T, LMUL{isa}> {p}0(f);"]
            else:
                b += [f"const auto {p}0 = mipp::load<T, LMUL{isa}>(f);"]
            b += [f"mipp::{func}({res} + 1, {p}0, s);"]
        b += [""]
    b += _compare(func)
    head = ["template <typename T = double, int LMUL = 1>", f"static void test_mipp_{dialect}_{func}()", "{",
            "\tstd::mt19937 seed(Catch::getSeed());", "\tfor (unsigned n = 0; n < get_n_iter(); n++)", "\t{"]
    return head + _indent(b, 2) + ["\t}", "}", ""]


def build_cpp(dialect: str, func: str, dts: List[str], lmul_list: Optional[List[int]],
              ldiv_list: Optional[List[int]], N: int, cpp_type=None) -> str:
    lines = [l.replace("{N_ITER}", str(N)) for l in _C_STD]
    if dialect == "cpp":
        lines += _scalar_includes(func, "hpp")
    lines += ["#include <mipp.hpp>"]
    if dialect == "obj":
        lines += ["#include <mipp_obj.hpp>"] + obj_isa.scalar_object_includes()
    lines += ["", "#include <catch2/catch_test_macros.hpp>", "#include <catch2/catch_get_random_seed.hpp>", ""]
    lines += _cpp_test(func, dialect)
    lmuls = [1, 2, 4, 8]
    if lmul_list is not None:
        want = set(lmul_list)
        if 0 in want:
            want.add(1)
        lmuls = [l for l in lmuls if l in want]
    cpp_type = cpp_type or (lambda d: d)
    lines += [f'TEST_CASE("{func} - {dialect} tests", "[{func}]")', "{"]
    for dt in dts:
        lines += [f'\tSECTION("datatype = {cpp_type(dt)}")', "\t{"]
        calls = [(f"LMUL = {l}", l) for l in lmuls]
        if ldiv_list is None or 2 in ldiv_list:
            calls.append(("LDIV = 2", -2))
        for lab, l in calls:
            if l < 0:
                lines.append("#if defined(MIPP_LDIV_2)")
            lines += [f'\t\tSECTION("{lab}")', "\t\t{", "\t\t\ttry {",
                      f"\t\t\t\ttest_mipp_{dialect}_{func}<{cpp_type(dt)}, {l}>();",
                      "\t\t\t} catch (const mipp::stub_exception& e) {", "\t\t\t\tWARN(e.what());", "\t\t\t}", "\t\t}"]
            if l < 0:
                lines.append("#endif // MIPP_LDIV_2")
        lines.append("\t}")
    lines.append("}")
    return "\n".join(lines)
