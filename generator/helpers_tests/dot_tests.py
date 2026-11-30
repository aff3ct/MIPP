"""
Tests of the functions whose registers have different types: the dot products (dot2, dot4, dot4us: an accumulator of
32-bit lanes and two registers of 16 / 8-bit lanes of the same size) and the widening multiplication (wmul: two
registers, a result of the type twice as wide and the LMUL above).

The generic test builder gives every register argument the type of the parameter: their tests are written here. As
for the other functions, the result is compared with the scalar reference (mipp_scalar_* in C, mipp::ISA::SCALAR in
C++), for every pair of datatypes, LMUL and half-vector (d2), in the three APIs; the scalar reference itself is
compared with the definition, computed in the test:

  dot2 / dot4 / dot4us: res_i = acc_i + sum_k a_{g i + k} b_{g i + k} modulo 2^32 (g = 2 or 4);
  wmul: res_i = (wide) a_i * (wide) b_i, exact.

The masked variants of the dot products (M, Z, S) take a mask of the type of the accumulator (one lane of the mask per
lane of the result): an inactive lane is acc_i (M), 0 (Z) or src_i (S).
"""
from typing import List, Optional

# C suffix of the mask variants: the internal id "mask" (Merge-Masked) is spelled "_maskm" in C
_C_MASK_SUFFIX = {"mask": "maskm"}

DOT_FUNCS = ("dot2", "dot4", "dot4us", "wmul")

_C_STD = ("#include <exception>", "#include <algorithm>", "#include <random>", "#include <cstdio>", "#include <cmath>",
          "#include <cstdlib>", "#include <cstring>", "#ifndef N_ITER", "#define N_ITER {N_ITER}", "#endif",
          '#include "utils/random.hpp"')

_CPP_T = {"float32": "float", "float64": "double"}


def _cpp_t(dt: str) -> str:
    return _CPP_T.get(dt, dt + "_t")


def _types(func: str, pair: str):
    """(type of a, type of b, type of the result) of the pair "par,ret"."""
    a, r = pair.split(",")
    return a, ("int8" if func == "dot4us" else a), r


def _group(func: str) -> int:
    return {"dot2": 2, "dot4": 4, "dot4us": 4}.get(func, 1)


def _lmul_up(lmul: int) -> int:
    return 1 if lmul == -2 else (2 if lmul == 0 else lmul * 2)


def _sfx(lmul: int) -> str:
    """Suffix of the C names at the LMUL `lmul` (0: none)."""
    return "" if lmul == 0 else (f"_d{-lmul}" if lmul < 0 else f"_m{lmul}")


def _indent(lines: List[str], n: int) -> List[str]:
    return [("\t" * n + l) if l else l for l in lines]


_MK_LETTER = {"mask": "M", "maskz": "Z", "masks": "S"}
_MK_LABEL = {"": "unmasked (U)", "mask": "mask (M)", "maskz": "maskz (Z)", "masks": "masks (S)"}


def _common(func: str, pair: str, na: str, nr: str, mk: str = "") -> List[str]:
    """Random inputs `a`, `b` (and the accumulator `c` of the dot products, the mask `m` and the source `src` of the
    masked variants), the results `res_r` / `res_s` and the definition `ref`."""
    a, b, r = _types(func, pair)
    A, B, R = _cpp_t(a), _cpp_t(b), _cpp_t(r)
    lines = [f"alignas(64) {A} a[{na}];", f"alignas(64) {B} b[{na}];",
             f"alignas(64) {R} res_r[{nr}];", f"alignas(64) {R} res_s[{nr}];", f"alignas(64) {R} ref[{nr}];",
             f"for (size_t i = 0; i < {na}; i++)", "{", f"\ta[i] = rnd::uniform<{A}>(seed);",
             f"\tb[i] = rnd::uniform<{B}>(seed);", "}"]
    if func != "wmul":
        lines += [f"alignas(64) {R} c[{nr}];", f"for (size_t i = 0; i < {nr}; i++)", f"\tc[i] = rnd::uniform<{R}>(seed);"]
    if mk:
        # the mask: one lane per lane of the accumulator
        lines += [f"int32_t m[{nr}];", f"for (size_t i = 0; i < {nr}; i++)", "\tm[i] = rnd::uniform_bool(seed) ? -1 : 0;"]
    if mk == "masks":
        lines += [f"alignas(64) {R} src[{nr}];", f"for (size_t i = 0; i < {nr}; i++)", f"\tsrc[i] = rnd::uniform<{R}>(seed);"]
    g = _group(func)
    if func == "wmul":
        lines += [f"for (size_t i = 0; i < {nr}; i++)", f"\tref[i] = ({R})(({R})a[i] * ({R})b[i]);"]
    else:
        # modulo 2^32: the bits of the products of the sign-extended elements
        lines += [f"for (size_t i = 0; i < {nr}; i++)", "{", "\tuint32_t s = (uint32_t)c[i];",
                  f"\tfor (size_t k = 0; k < {g}; k++)",
                  f"\t\ts += (uint32_t)({R})a[{g} * i + k] * (uint32_t)({R})b[{g} * i + k];"]
        other = {"": None, "mask": "c[i]", "maskz": f"({R})0", "masks": "src[i]"}[mk]
        lines += [f"\tref[i] = ({R})s;" if other is None else f"\tref[i] = m[i] ? ({R})s : {other};", "}"]
    return lines


def _compare(nr: str) -> List[str]:
    return [f"for (size_t i = 0; i < {nr}; i++)", "{", "\tREQUIRE(res_r[i] == res_s[i]);",
            "\tREQUIRE(res_s[i] == ref[i]);", "}"]


def _scalar_includes(func: str, ext: str) -> List[str]:
    api = "c" if ext == "h" else "cpp"
    return [f"#include <mipp/internal/simd_ext/scalar/{api}/functions/{cat}/{fn}.{ext}>"
            for cat, fn in (("load", "load"), ("load", "set_k"), ("store", "store"), ("arithmetic", func))]


# --------------------------------------------------------------------------------------------------
# C API
# --------------------------------------------------------------------------------------------------

def _c_test(func: str, pair: str, sfx: str, lmul: int, mk: str = "") -> List[str]:
    a, b, r = _types(func, pair)
    lr = _lmul_up(lmul) if func == "wmul" else lmul
    mult = lambda l: f" * {l}" if l > 0 else (f" / {-l}" if l < 0 else "")
    na, nr = f"MIPP_N_{a.upper()}{mult(lmul)}", f"MIPP_N_{r.upper()}{mult(lr)}"
    lines = [f"constexpr size_t NA = {na};", f"constexpr size_t NR = {nr};"] + _common(func, pair, "NA", "NR", mk) + [""]
    for prefix, res in (("", "res_r"), ("scalar_", "res_s")):
        p = prefix[0] if prefix else "r"
        lines += [f"const vd_{prefix}{a}{_sfx(lmul)}_t {p}a = mipp_{prefix}load_{a}{_sfx(lmul)}(a);",
                  f"const vd_{prefix}{b}{_sfx(lmul)}_t {p}b = mipp_{prefix}load_{b}{_sfx(lmul)}(b);"]
        if func == "wmul":
            call = f"mipp_{prefix}{func}_{a}_{r}{_sfx(lmul)}({p}a, {p}b)"
        else:
            lines += [f"const vd_{prefix}{r}{_sfx(lmul)}_t {p}c = mipp_{prefix}load_{r}{_sfx(lmul)}(c);"]
            margs = ""
            if mk:
                lines += [f"const vm_{prefix}{r}{_sfx(lmul)}_t {p}m = mipp_{prefix}set_k_{r}{_sfx(lmul)}(m);"]
                margs = f"{p}m, "
            if mk == "masks":
                lines += [f"const vd_{prefix}{r}{_sfx(lmul)}_t {p}src = mipp_{prefix}load_{r}{_sfx(lmul)}(src);"]
                margs += f"{p}src, "
            msfx = f"_{_C_MASK_SUFFIX.get(mk, mk)}" if mk else ""
            call = f"mipp_{prefix}{func}_{a}_{r}{msfx}{_sfx(lmul)}({margs}{p}c, {p}a, {p}b)"
        lines += [f"mipp_{prefix}store_{r}{_sfx(lr)}({res}, {call});", ""]
    lines += _compare("NR")
    name = f"test_mipp_c_{func}_{a}_{r}{'_' + mk if mk else ''}_{sfx}"
    return ([f"static void {name}()", "{", "\tstd::mt19937 seed(Catch::getSeed());",
             "\tfor (unsigned n = 0; n < get_n_iter(); n++)", "\t{"] + _indent(lines, 2) + ["\t}", "}", ""])


def build_c(func: str, dts: List[str], sfx: str, mkind: str, lmul: int, N: int) -> str:
    lines = [l.replace("{N_ITER}", str(N)) for l in _C_STD]
    lines += _scalar_includes(func, "h")
    lines += ["#include <mipp.h>", "", "#include <catch2/catch_test_macros.hpp>",
              "#include <catch2/catch_get_random_seed.hpp>", ""]
    mk = mkind or ""
    if mk and func == "wmul":
        return "\n".join(lines + ["// unmasked only"])
    if lmul < 0:
        lines.append("#if defined(MIPP_LDIV_2)")
    for pair in dts:
        lines += _c_test(func, pair, sfx, lmul, mk)
    lines += [f'TEST_CASE("{func} - c tests [{mk or "unmasked"}, {sfx}]", "[{func}]")', "{"]
    for pair in dts:
        a, _, r = _types(func, pair)
        lines += [f'\tSECTION("datatypes = {a}, {r}")', "\t{", "\t\ttry {", f"\t\t\ttest_mipp_c_{func}_{a}_{r}{'_' + mk if mk else ''}_{sfx}();",
                  "\t\t} catch (const mipp::stub_exception& e) {", "\t\t\tWARN(e.what());", "\t\t}", "\t}"]
    lines.append("}")
    if lmul < 0:
        lines += ["", "#endif // MIPP_LDIV_2"]
    return "\n".join(lines)


# --------------------------------------------------------------------------------------------------
# C++ Functional and Object APIs
# --------------------------------------------------------------------------------------------------

def _cpp_test(func: str, pair: str, dialect: str, mk: str = "") -> List[str]:
    a, b, r = _types(func, pair)
    A, B, R = _cpp_t(a), _cpp_t(b), _cpp_t(r)
    n = lambda T, l: f"((({l}) > 0) ? (mipp::N<{T}>() * static_cast<size_t>({l})) : (mipp::N<{T}>() / static_cast<size_t>(-({l}))))"
    lr = "(LMUL == -2 ? 1 : LMUL * 2)" if func == "wmul" else "LMUL"
    lines = [f"constexpr size_t NA = {n(A, 'LMUL')};", f"constexpr size_t NR = {n(R, lr)};"]
    lines += _common(func, pair, "NA", "NR", mk)
    if mk:
        # the C++ masks are built from booleans
        lines += ["bool mb[NR];", "for (size_t i = 0; i < NR; i++)", "\tmb[i] = m[i] != 0;"]
    lines += [""]
    for scalar in (False, True):
        p, res = ("s", "res_s") if scalar else ("r", "res_r")
        obj = dialect == "obj" and not scalar
        isa = ", mipp::ISA::SCALAR" if scalar else ""
        if obj:
            lines += [f"const mipp::Vd<{A}, LMUL> {p}a(a);", f"const mipp::Vd<{B}, LMUL> {p}b(b);"]
            if func != "wmul":
                lines += [f"const mipp::Vd<{R}, LMUL> {p}c(c);"]
            margs, tpl = "", ""
            if mk:
                lines += [f"const mipp::Vm<{R}, LMUL> {p}m(mb);"]
                margs, tpl = f"{p}m, ", f"<mipp::{_MK_LETTER[mk]}>"
            if mk == "masks":
                lines += [f"const mipp::Vd<{R}, LMUL> {p}src(src);"]
                margs += f"{p}src, "
            call = f"mipp::{func}({p}a, {p}b)" if func == "wmul" else f"mipp::{func}{tpl}({margs}{p}c, {p}a, {p}b)"
            lines += [f"const auto {p}res = {call};", "for (size_t i = 0; i < NR; i++)", f"\t{res}[i] = {p}res[i];"]
        else:
            lines += [f"const auto {p}a = mipp::load<{A}, LMUL{isa}>(a);", f"const auto {p}b = mipp::load<{B}, LMUL{isa}>(b);"]
            if func == "wmul":
                call = f"mipp::{func}_{r}({p}a, {p}b)"
            else:
                lines += [f"const auto {p}c = mipp::load<{R}, LMUL{isa}>(c);"]
                margs, tpl = "", ""
                if mk:
                    lines += [f"const auto {p}m = mipp::set_k<{R}, LMUL{isa}>(mb);"]
                    margs, tpl = f"{p}m, ", f"<mipp::{_MK_LETTER[mk]}, {A}, LMUL{isa}>"
                if mk == "masks":
                    lines += [f"const auto {p}src = mipp::load<{R}, LMUL{isa}>(src);"]
                    margs += f"{p}src, "
                call = f"mipp::{func}_{r}{tpl}({margs}{p}c, {p}a, {p}b)"
            lines += [f"mipp::store({res}, {call});"]
        lines += [""]
    lines += _compare("NR")
    head = ["template <int LMUL = 1>", f"static void test_mipp_{dialect}_{func}_{a}_{r}{'_' + mk if mk else ''}()", "{",
            "\tstd::mt19937 seed(Catch::getSeed());", "\tfor (unsigned n = 0; n < get_n_iter(); n++)", "\t{"]
    return head + _indent(lines, 2) + ["\t}", "}", ""]


def build_cpp(dialect: str, func: str, dts: List[str], lmul_list: Optional[List[int]],
              ldiv_list: Optional[List[int]], N: int, mkinds: Optional[List[str]] = None) -> str:
    """`mkinds`: the variants to test ("" for the unmasked one, "mask", "maskz", "masks"); wmul: unmasked only."""
    mkinds = [""] if (mkinds is None or func == "wmul") else mkinds
    lines = [l.replace("{N_ITER}", str(N)) for l in _C_STD]
    lines += _scalar_includes(func, "hpp")
    lines += ["#include <mipp.hpp>"]
    if dialect == "obj":
        lines += ["#include <mipp_obj.hpp>"]
    lines += ["", "#include <catch2/catch_test_macros.hpp>", "#include <catch2/catch_get_random_seed.hpp>", ""]
    for mk in mkinds:
        for pair in dts:
            lines += _cpp_test(func, pair, dialect, mk)
    # wmul: no LMUL 8 (no LMUL 16 for the result)
    lmuls = [1, 2, 4] if func == "wmul" else [1, 2, 4, 8]
    if lmul_list is not None:
        want = set(lmul_list)
        if 0 in want:
            want.add(1)
        lmuls = [l for l in lmuls if l in want]
    lines += [f'TEST_CASE("{func} - {dialect} tests", "[{func}]")', "{"]
    for mk in mkinds:
        lines += [f'\tSECTION("{_MK_LABEL[mk]}")', "\t{"]
        for pair in dts:
            a, _, r = _types(func, pair)
            lines += [f'\t\tSECTION("datatypes = {a}, {r}")', "\t\t{"]
            calls = [(f"LMUL = {l}", l) for l in lmuls]
            if ldiv_list is None or 2 in ldiv_list:
                calls.append(("LDIV = 2", -2))
            for lab, l in calls:
                if l < 0:
                    lines.append("#if defined(MIPP_LDIV_2)")
                lines += [f'\t\t\tSECTION("{lab}")', "\t\t\t{", "\t\t\t\ttry {",
                          f"\t\t\t\t\ttest_mipp_{dialect}_{func}_{a}_{r}{'_' + mk if mk else ''}<{l}>();",
                          "\t\t\t\t} catch (const mipp::stub_exception& e) {", "\t\t\t\t\tWARN(e.what());", "\t\t\t\t}", "\t\t\t}"]
                if l < 0:
                    lines.append("#endif // MIPP_LDIV_2")
            lines.append("\t\t}")
        lines.append("\t}")
    lines.append("}")
    return "\n".join(lines)
