"""
Tests of the functions on arrays of structures of 2 to 4 fields (loadu_unzip2, loadu_unzip3, loadu_unzip4,
storeu_zip2, storeu_zip3, storeu_zip4): one register per field.

The generic test builder cannot generate them: loadu_unzip2/3/4 write several registers (pointers in C, references
in C++), and the memory of storeu_zip2/3/4 holds 2 to 4 registers. Their tests are written here. As for the other
functions, the result is compared with the scalar reference (mipp_scalar_* in C, mipp::ISA::SCALAR in C++), for
every datatype, LMUL and half-vector (d2), in the three APIs; the scalar reference itself is compared with the
definition (field k of the structure i: element `n i + k` of the memory, lane i of the register k):

  loadu_unzip2/3/4: the n registers, read from an unaligned pointer, are stored one after the other and compared;
  storeu_zip2/3/4: the n N written elements (unaligned pointer) and one element before and after them, which must
      be unchanged.
"""
from typing import List, Optional

from . import obj_isa

INTERLEAVED_FUNCS = ("loadu_unzip2", "loadu_unzip3", "loadu_unzip4", "storeu_zip2", "storeu_zip3", "storeu_zip4")

_C_STD = ("#include <exception>", "#include <algorithm>", "#include <random>", "#include <cstdio>", "#include <cmath>",
          "#include <cstdlib>", "#include <cstring>", "#ifndef N_ITER", "#define N_ITER {N_ITER}", "#endif",
          '#include "utils/random.hpp"')


def _fields(func: str) -> int:
    return int(func[-1])


def _is_load(func: str) -> bool:
    return func.startswith("loadu")


def _scalar_includes(func: str, ext: str) -> List[str]:
    return [f"#include <mipp/{'c' if ext == 'h' else 'cpp'}/scalar/fun/{fn}.{ext}>" for fn in ("load", "store", func)]


def _indent(lines: List[str], n: int) -> List[str]:
    return [("\t" * n + l) if l else l for l in lines]


def _common(func: str) -> List[str]:
    """
    Declarations and random inputs: `mem` (loadu_unzip: n N elements read from mem + 1), the fields `f<k>`
    (storeu_zip: the registers stored), `res_r` / `res_s` (the n N results, from res + 1 for storeu_zip).
    """
    n = _fields(func)
    lines = [f"alignas(64) T res_r[{n} * N + 2];", f"alignas(64) T res_s[{n} * N + 2];"]
    if _is_load(func):
        lines += [f"alignas(64) T mem[{n} * N + 2];", f"for (size_t i = 0; i < {n} * N + 2; i++)", "{",
                  "\tmem[i] = rnd::uniform<T>(seed);", "\tres_r[i] = res_s[i] = 0;", "}"]
        return lines
    lines += [f"alignas(64) T f{k}[N];" for k in range(n)]
    lines += [f"for (size_t i = 0; i < {n} * N + 2; i++)", "\tres_r[i] = res_s[i] = rnd::uniform<T>(seed);",
              "for (size_t i = 0; i < N; i++)", "{"]
    lines += [f"\tf{k}[i] = rnd::uniform<T>(seed);" for k in range(n)]
    lines += ["}"]
    return lines


def _compare(func: str) -> List[str]:
    n = _fields(func)
    if _is_load(func):
        # the registers stored one after the other: res[k N + i] is the field k of the structure i
        return [f"for (size_t i = 0; i < {n} * N; i++)", "\tREQUIRE(res_r[i] == res_s[i]);",
                "for (size_t i = 0; i < N; i++)", f"\tfor (size_t k = 0; k < {n}; k++)",
                f"\t\tREQUIRE(res_s[k * N + i] == mem[1 + {n} * i + k]);"]
    # the written elements res[1 .. n N], and the elements before and after them, unchanged
    lines = [f"for (size_t i = 0; i < {n} * N + 2; i++)", "\tREQUIRE(res_r[i] == res_s[i]);",
             "for (size_t i = 0; i < N; i++)", "{"]
    lines += [f"\tREQUIRE(res_s[1 + {n} * i + {k}] == f{k}[i]);" for k in range(n)]
    return lines + ["}"]


# --------------------------------------------------------------------------------------------------
# C API
# --------------------------------------------------------------------------------------------------

def _c_test(func: str, dt: str, sfx: str, lmul: int) -> List[str]:
    n = _fields(func)
    sfx_u = f"_{sfx}" if sfx and sfx != "m0" else ""
    mult = f" * {lmul}" if lmul > 0 else (f" / {-lmul}" if lmul < 0 else "")
    b = [f"constexpr size_t N = MIPP_N_{dt.upper()}{mult};"] + _common(func) + [""]
    for prefix, res, p in (("", "res_r", "r"), ("scalar_", "res_s", "s")):
        r_t = f"vd_{prefix}{dt}{sfx_u}_t"
        call = f"mipp_{prefix}{func}_{dt}{sfx_u}"
        if _is_load(func):
            b += [f"{r_t} {', '.join(f'{p}{k}' for k in range(n))};",
                  f"{call}(mem + 1, {', '.join(f'&{p}{k}' for k in range(n))});"]
            b += [f"mipp_{prefix}store_{dt}{sfx_u}({res} + {k} * N, {p}{k});" for k in range(n)]
        else:
            b += [f"const {r_t} {p}{k} = mipp_{prefix}load_{dt}{sfx_u}(f{k});" for k in range(n)]
            b += [f"{call}({res} + 1, {', '.join(f'{p}{k}' for k in range(n))});"]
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
    n = _fields(func)
    b: List[str] = [
        "constexpr size_t N = (LMUL > 0) ? (mipp::N<T>() * static_cast<size_t>(LMUL)) : (mipp::N<T>() / static_cast<size_t>(-LMUL));",
    ] + _common(func) + [""]
    for scalar in (False, True):
        p, res = ("s", "res_s") if scalar else ("r", "res_r")
        # the reference is on the scalar ISA: its registers in the Functional API, its classes in the Object API
        obj = dialect == "obj"
        isa = ", mipp::ISA::SCALAR" if scalar else ""
        reg_t = f"mipp::{'Vd' if obj else 'vd'}<T, LMUL{isa}>"
        if _is_load(func):
            b += [f"{reg_t} {', '.join(f'{p}{k}' for k in range(n))};",
                  f"mipp::{func}(mem + 1, {', '.join(f'{p}{k}' for k in range(n))});"]
            if obj:
                b += [f"for (size_t i = 0; i < N; i++)", "{"]
                b += [f"\t{res}[{k} * N + i] = {p}{k}[i];" for k in range(n)]
                b += ["}"]
            else:
                b += [f"mipp::store({res} + {k} * N, {p}{k});" for k in range(n)]
        else:
            if obj:
                b += [f"const {reg_t} {p}{k}(f{k});" for k in range(n)]
            else:
                b += [f"const auto {p}{k} = mipp::load<T, LMUL{isa}>(f{k});" for k in range(n)]
            b += [f"mipp::{func}({res} + 1, {', '.join(f'{p}{k}' for k in range(n))});"]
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
