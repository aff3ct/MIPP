"""
Generator of the C++ Object API (`Vd<T, LMUL>` and `Vm<T, LMUL>`). Writes:

1. `include/mipp/internal/interfaces/obj/common.hpp`: the `Vd` and `Vm` classes;
2. `include/mipp/internal/interfaces/obj/functions/<cat>/<func>.hpp`: the free functions and the operators of
   each function (namespace `mipp`), and in fine granularity the atoms
   `functions/<cat>/<variant>/<lmul>/<func>.hpp` with their umbrella headers;
3. `include/mipp_obj.hpp`: the header of the whole API.

The public headers `include/mipp/obj/{cat, fun}/...` are written by `generate_public_headers()`
(gen_mipp_headers.py).
"""
import os
from dataclasses import dataclass
from typing import Optional

from registry import interfaces, categories
from name_builder import LMUL_DIRS
from tools import datatypes, operators_arithm, operators_binary, operators_order, is_defined_for_lmul, resolve_ret_lmul
from include_gen import _match_category


def generate_obj_common(output_dir="../include", fine=False):
    common_path = os.path.join(output_dir, "mipp", "internal", "interfaces", "obj", "common.hpp")
    os.makedirs(os.path.dirname(common_path), exist_ok=True)

    # Fine mode: Vd/Vm go through traits specialised by the obj atoms (no cpp function header pulled here).
    tpl_name = "mipp_obj_fine.tpl.hpp" if fine else "mipp_obj.tpl.hpp"
    tpl_path = os.path.join(os.path.dirname(__file__), "templates", tpl_name)
    with open(tpl_path, "r", encoding="utf-8") as f_tpl:
        content = f_tpl.read()

    with open(common_path, "w", encoding="utf-8") as f:
        f.write(content)


# Obj functions whose body historically pulls the obj body of their mask partner (`_k`)
# so that a single name (e.g. `cast`) works for both registers and masks.
_OBJ_PARTNERS = {
    "andb": "andb_k", "orb": "orb_k", "xorb": "xorb_k", "notb": "notb_k", "andnb": "andnb_k",
    "get": "get_k",
    "cast": "cast_k",
}

# Fine mode: the obj atom (variant u) of these functions also specialises, per LMUL, the trait that backs the
# matching Vd/Vm member (see templates/mipp_obj_fine.tpl.hpp).
# value: (trait, return type, parameters, call). `{L}` is replaced by the LMUL value of the granule.
_OBJ_MEMBER_OPS = {
    "loadu": ("vd_loadu_op", "vd<T, {L}>", "const T* p0", "mipp::loadu<T, {L}>(p0)"),
    "set1": ("vd_set1_op", "vd<T, {L}>", "const T s0", "mipp::set1<T, {L}>(s0)"),
    "get": ("vd_get_op", "T", "const vd<T, {L}>& vd0, const size_t idx", "mipp::get(vd0, idx)"),
    "set1_k": ("vm_set1_k_op", "vm<T, {L}>", "const bool s0", "mipp::set1_k<T, {L}>(s0)"),
    "set_k": ("vm_set_k_op", "vm<T, {L}>", "const bool* vals", "mipp::set_k<T, {L}>(vals)"),
    "get_k": ("vm_get_k_op", "bool", "const vm<T, {L}>& vm0, const size_t idx", "mipp::get(vm0, idx)"),
    # lo / hi / combine: `{D}` / `{U}` are the LMULs below / above `{L}`. The functions are called by their
    # (unqualified) name: the cpp granule of the LMUL is included before, and the register types of the ISAs are
    # not always in namespace mipp (so argument-dependent lookup cannot be relied on).
    "lo": ("vd_lo_op", "Vd<T, {D}>", "const vd<T, {L}>& vd0", "lo(vd0)"),
    "hi": ("vd_hi_op", "Vd<T, {D}>", "const vd<T, {L}>& vd0", "hi(vd0)"),
    "combine": ("vd_combine_op", "Vd<T, {U}>", "const vd<T, {L}>& vd0, const vd<T, {L}>& vd1", "combine(vd0, vd1)"),
    "lo_k": ("vm_lo_op", "Vm<T, {D}>", "const vm<T, {L}>& vm0", "lo(vm0)"),
    "hi_k": ("vm_hi_op", "Vm<T, {D}>", "const vm<T, {L}>& vm0", "hi(vm0)"),
    "combine_k": ("vm_combine_op", "Vm<T, {U}>", "const vm<T, {L}>& vm0, const vm<T, {L}>& vm1", "combine(vm0, vm1)"),
}


# Replaced, in the text of an overload, by the name of its helper structure (see Helper)
_HELPER = "$helper"


@dataclass
class Helper:
    """
    A `namespace details` block: a helper structure declared for one type parameter and specialized for each
    supported type, whose static member `apply` calls the C++ Functional function of that type.

    name    name of the structure (`cast_vd_helper`). In fine granularity each atom defines its own copy, with a
            suffix.
    tparam  template parameter of the primary template (`typename T_DST`)
    specs   one (type, template parameters, return type, parameters, body) per specialization: the type the
            structure is specialized for, then the description of `apply`
    """
    name: str
    tparam: str
    specs: list

    def lines(self, suffix=""):
        name = self.name + suffix
        res = ["namespace details", "{", f"template <{self.tparam}>", f"struct {name};", ""]
        for c_t, tparams, ret, params, body in self.specs:
            res += [
                f"template <> struct {name}<{c_t}> {{",
                f"\ttemplate <{tparams}>",
                f"\tstatic inline {ret} apply({params})",
                f"\t{{ {body} }}",
                "};",
            ]
        res.append("} // namespace details")
        return res


@dataclass
class Overload:
    """
    A free function or an operator of the Object API (one declaration of the generated headers):

        template <[VARIANT V = <variant>, ]<tparams>>
        inline <ret> <name>(<params>)[ -> <trailing>]
        { <body> }

    variant   None for an unmasked overload, else the default of its `VARIANT V` parameter (`M`, `Z` or `S`)
    tparams   template parameters after `VARIANT V`; the last one is the LMUL
    lmul      expression of the LMUL of the granule that hosts the overload in fine granularity (the LMUL of the
              data: not the template parameter when the overload is deduced from a register of indices)
    requires  Object functions whose atom of the same LMUL is included by the atom of this overload
    helper    helper structure named by `_HELPER` in `body` and `trailing`
    """
    ret: str
    name: str
    params: str
    body: str
    variant: Optional[str] = None
    tparams: tuple = ("typename T", "int LMUL = 1")
    trailing: Optional[str] = None
    lmul: str = "LMUL"
    requires: tuple = ()
    helper: Optional[Helper] = None

    def lines(self, constraint=None, helper_suffix=""):
        """Lines of the declaration. `constraint`: condition of an `enable_if` added to the template parameters."""
        tparams = ([f"VARIANT V = {self.variant}"] if self.variant else []) + list(self.tparams)
        if constraint:
            tparams.append(f"typename std::enable_if<{constraint}, int>::type = 0")
        signature = f"inline {self.ret} {self.name}({self.params})"
        if self.trailing:
            signature += f" -> {self.trailing}"
        res = [f"template <{', '.join(tparams)}>", signature, f"{{ {self.body} }}"]
        if self.helper:
            res = [line.replace(_HELPER, self.helper.name + helper_suffix) for line in res]
        return res


# Operators of the Object API: function of the registry -> symbols. The overloads are derived from the prototype of the
# function (see _operator_overloads).
_OBJ_OPERATORS = {fn: (op["operation"],)
                  for table in (operators_arithm, operators_binary, operators_order) for fn, op in table.items()}
_OBJ_OPERATORS.update({
    "lshift": ("<<",), "rshift": (">>",),        # count of each lane in a register: `r << n`
    "lshift_vs": ("<<",), "rshift_vs": (">>",),  # same count for every lane: `r << 3`
    "neg": ("-",),
    "notb": ("~",),
    "andb_k": ("&",), "orb_k": ("|",), "xorb_k": ("^",),
    "notb_k": ("~", "!"),
})

# Parameters whose C++ type is not the one of the prototype: (function, position) -> (parameter, argument of the call)
_OBJ_PARAMS = {
    ("get", 1): ("const size_t idx", "idx"),
    ("get_k", 1): ("const size_t idx", "idx"),
    # a bool per lane (the C functions take int32_t values)
    ("set1_k", 0): ("const bool s0", "s0"),
    ("set_k", 0): ("const bool vals[mipp::N<T, LMUL>()]", "vals"),
}

# Functions with a destination type different from the type of the arguments, where it is deduced from the arguments
# (`wmul(a, b)`) instead of being a template parameter (`wcvt<int64_t>(a)`)
_OBJ_DEDUCED_DST = ("wmul",)


def _cpp_type(dt):
    """C++ name of a datatype of the registry in the Object headers."""
    return {"float64": "double", "float32": "float"}.get(dt, f"{dt}_t")


def _dst_order(dt):
    """Order of the destination types in the helper structures: the floating-point types, then the integers from the
    widest to the narrowest (signed before unsigned)."""
    d = datatypes[dt]
    return (d["category"] != "float", -d["n_bits"], d["category"] == "uint")


def _proto_params(fn, p, elt="T", types=None):
    """
    Parameters of the Object overload of a prototype, as three lists: the typed parameters, the arguments of the call
    of the C++ Functional function, and the names.

    elt     element type of the registers and of the masks
    types   element type per value of `fixeddatatype`, for the functions with one overload per pair of types
    """
    typed, raw, names = [], [], []
    cnt = {"vd": 0, "vm": 0, "s": 0, "p": 0}

    def new_name(prefix):
        cnt[prefix] += 1
        return f"{prefix}{cnt[prefix] - 1}"

    for pos, a in enumerate(p["args"]):
        a_type, fdt = a["type"], a["fixeddatatype"]
        if (fn, pos) in _OBJ_PARAMS:
            param, name = _OBJ_PARAMS[(fn, pos)]
            arg = name
        elif a_type in ("reg", "regout"):
            if types is not None:
                reg_elt = types[fdt]
            elif not fdt:
                reg_elt = elt
            elif fdt in ("int", "uint"):  # integers of the width of T (indices, exponents)
                reg_elt = f"typename details::{fdt}_of<{elt}>::type"
            else:
                raise ValueError(f"{fn}: no Object parameter for a register of type '{fdt}'")
            name = new_name("vd")
            param = f"{'const ' if a_type == 'reg' else ''}Vd<{reg_elt}, LMUL>& {name}"
            arg = f"{name}.vd"
        elif a_type == "msk":
            name = new_name("vm")
            param = f"const Vm<{elt}, LMUL>& {name}"
            arg = f"{name}.vm"
        elif a_type in ("val", "valout"):
            # a count of lanes or of bits (int32_t), or a scalar of the type of the register
            if fdt not in (False, "int32"):
                raise ValueError(f"{fn}: no Object parameter for a value of type '{fdt}'")
            name = new_name("s")
            val_t = "int32_t" if fdt else elt
            param = f"const {val_t} {name}" if a_type == "val" else f"{val_t}* {name} = nullptr"
            arg = name
        elif a_type == "ptr":
            name = new_name("p")
            param = f"{'const ' if a['charac'] == 'RO' else ''}{elt}* {name}"
            arg = name
        elif a_type == "Nele":
            name = "vals"
            param = f"const {elt} vals[mipp::N<{elt}, LMUL>()]"
            arg = name
        else:
            raise ValueError(f"{fn}: no Object parameter for an argument of type '{a_type}'")
        typed.append(param)
        raw.append(arg)
        names.append(name)
    return typed, raw, names


def _ret_lmul(p):
    """LMUL of the returned register, as an expression of the LMUL of the arguments."""
    return {"up": "details::lmul_up(LMUL)", "down": "details::lmul_down(LMUL)"}.get(p["ret"].get("lmul"), "LMUL")


def _masked_variants(ms):
    """
    Masked overloads of a function: (default of VARIANT V, parameters added before the ones of the function, arguments
    added to the call). One overload serves the merge and the zero masking (V = M or Z, the default is the first
    variant of the function), another one the masking with a source register.
    """
    res = []
    if ms.is_maskable() or ms.is_maskzable():
        res.append(("M" if ms.is_maskable() else "Z", ["vm0"], ["vm0.vm"]))
    if ms.is_masksable():
        res.append(("S", ["vm0", "vdsrc"], ["vm0.vm", "vdsrc.vd"]))
    return res


def _function_overloads(fn):
    """Overloads of a function whose registers and masks all have the type T: derived from the prototype."""
    info = interfaces[fn]
    p = info["proto"]
    args = [a["type"] for a in p["args"]]
    cpp_fn = info.get("cpp_name", fn)
    typed, raw, _ = _proto_params(fn, p)

    # T and LMUL cannot be deduced without a register or a mask: explicit template arguments and `_obj` suffix
    deduced = any(a in ("reg", "regout", "msk") for a in args)
    name = cpp_fn if deduced else f"{cpp_fn}_obj"
    if not deduced:
        callee = f"mipp::{cpp_fn}<T, LMUL>"
    elif _ret_lmul(p) != "LMUL":
        callee = cpp_fn  # lo / hi / combine: unqualified call
    else:
        callee = f"mipp::{cpp_fn}"

    ret_type = p["ret"]["type"]
    if ret_type in ("reg", "msk"):
        ret = f"{'Vd' if ret_type == 'reg' else 'Vm'}<T, {_ret_lmul(p)}>"
        wrap = True
    elif ret_type == "val":
        ret = info.get("cpp_ret") or ("int32_t" if p["ret"]["fixeddatatype"] else "T")
        wrap = args == ["msk"]  # none, any, all, count, findfirst, findlast
    else:
        ret = "void"
        wrap = False
    # reductions of a register: the type of the result is the one of the C++ Functional function
    deduced_ret = info["main_category"] == "reduction" and args[0] == "reg"

    def overload(call, params, variant=None):
        if deduced_ret:
            return Overload("auto", name, params, f"return {call};", variant=variant, trailing=f"decltype({call})")
        if ret == "void":
            return Overload(ret, name, params, f"{call};", variant=variant)
        return Overload(ret, name, params, f"return {ret}({call});" if wrap else f"return {call};", variant=variant)

    res = [overload(f"{callee}({', '.join(raw)})", ", ".join(typed))]
    mask_params = {"vm0": "const Vm<T, LMUL>& vm0", "vdsrc": "const Vd<T, LMUL>& vdsrc"}
    for variant, m_names, m_raw in _masked_variants(info["variants"]):
        res.append(overload(f"mipp::{cpp_fn}<V, T, LMUL>({', '.join(m_raw + raw)})",
                            ", ".join([mask_params[n] for n in m_names] + typed), variant))
    return res


def _operator_overloads(fn):
    """Operators of a function of _OBJ_OPERATORS, derived from its prototype."""
    symbols = _OBJ_OPERATORS.get(fn)
    info = interfaces[fn]
    p = info["proto"]
    args = [a["type"] for a in p["args"]]
    if not symbols:
        return []
    cpp_fn = info.get("cpp_name", fn)
    cls, mem = ("Vm", "vm") if args[0] == "msk" else ("Vd", "vd")
    x = f"{cls}<T, LMUL>"
    ret = f"{'Vm' if p['ret']['type'] == 'msk' else 'Vd'}<T, LMUL>"
    res = []

    if len(args) == 1:  # -r, ~r, !m
        for op in symbols:
            res.append(Overload(ret, f"operator{op}", f"const {x}& {mem}0", f"return mipp::{cpp_fn}({mem}0);"))
        return res

    op, = symbols
    assign = ret == x  # no compound assignment for a comparison
    if args == ["reg", "val"]:  # r << 3: the scalar has the type of the prototype
        val_t = "int32_t" if p["args"][1]["fixeddatatype"] else "T"
        res.append(Overload(ret, f"operator{op}", f"const {x}& vd0, const {val_t} val",
                            f"return mipp::{cpp_fn}(vd0, val);"))
        res.append(Overload(f"{x}&", f"operator{op}=", f"{x}& vd0, const {val_t} val",
                            f"vd0 = vd0 {op} val; return vd0;"))
        return res

    if args not in (["reg", "reg"], ["msk", "msk"]):
        raise ValueError(f"{fn}: no Object operator '{op}' for the arguments {args}")
    res.append(Overload(ret, f"operator{op}", f"const {x}& {mem}0, const {x}& {mem}1",
                        f"return mipp::{cpp_fn}({mem}0, {mem}1);"))
    if assign:
        res.append(Overload(f"{x}&", f"operator{op}=", f"{x}& {mem}0, const {x}& {mem}1",
                            f"{mem}0 = {mem}0 {op} {mem}1; return {mem}0;"))
    # A scalar operand goes through Vd(T) / Vm(bool), backed by set1 / set1_k, unless another function gives the
    # operator its scalar operand (`r << 3` is lshift_vs, not lshift)
    scalar_owner = any(o != fn and op in _OBJ_OPERATORS[o]
                       and [a["type"] for a in interfaces[o]["proto"]["args"]] == ["reg", "val"]
                       for o in _OBJ_OPERATORS)
    if not scalar_owner:
        val_t, requires = ("bool", ("set1_k",)) if cls == "Vm" else ("T", ("set1",))
        res.append(Overload(ret, f"operator{op}", f"const {x}& {mem}0, const {val_t} val",
                            f"return {mem}0 {op} {x}(val);", requires=requires))
        res.append(Overload(ret, f"operator{op}", f"const {val_t} val, const {x}& {mem}1",
                            f"return {x}(val) {op} {mem}1;", requires=requires))
        if assign:
            res.append(Overload(f"{x}&", f"operator{op}=", f"{x}& {mem}0, const {val_t} val",
                                f"{mem}0 = {mem}0 {op} {x}(val); return {mem}0;", requires=requires))
    return res


def _dst_typed_declarations(fn):
    """
    Function whose destination type differs from the type of its arguments (`"par,ret"` datatypes): the C++ Functional
    function has one name per destination type (`mipp::cvt_int32`), a helper structure dispatches to it. The
    destination type is a template parameter (`cvt<int32_t>(r)`), or is deduced from the arguments (_OBJ_DEDUCED_DST).
    """
    info = interfaces[fn]
    p = info["proto"]
    cpp_fn = info.get("cpp_name", fn)
    cls, mem = ("Vm", "vm") if p["args"][0]["type"] == "msk" else ("Vd", "vd")
    lmul = _ret_lmul(p)
    pairs = [dt.split(",") for dt in info["datatypes"]]
    helper_name = f"{cpp_fn}_{mem}_helper"

    if fn in _OBJ_DEDUCED_DST:
        # a helper per type of the arguments calls mipp::<fn>_<dst>
        specs = []
        for src, dst in sorted(pairs, key=lambda pair: _dst_order(pair[1])):
            typed, raw, _ = _proto_params(fn, p, elt=_cpp_type(src))
            specs.append((_cpp_type(src), "int LMUL", f"{cls}<{_cpp_type(dst)}, {lmul}>", ", ".join(typed),
                          f"return {cls}<{_cpp_type(dst)}, {lmul}>(mipp::{cpp_fn}_{dst}({', '.join(raw)}));"))
        helper = Helper(helper_name, "typename T_SRC", specs)
        typed, _, names = _proto_params(fn, p)
        call = f"details::{_HELPER}<T>::apply({', '.join(names)})"
        # C++11: the type of the result is written (no deduction of the return type before C++14)
        return [helper, Overload("auto", cpp_fn, ", ".join(typed), f"return {call};",
                                 trailing=f"decltype({call})", helper=helper)]

    typed, raw, names = _proto_params(fn, p, elt="T_SRC")
    specs = [(_cpp_type(dst), "typename T_SRC, int LMUL", f"{cls}<{_cpp_type(dst)}, {lmul}>", ", ".join(typed),
              f"return {cls}<{_cpp_type(dst)}, {lmul}>(mipp::{cpp_fn}_{dst}({', '.join(raw)}));")
             for dst in sorted({dst for _, dst in pairs}, key=_dst_order)]
    helper = Helper(helper_name, "typename T_DST", specs)
    return [helper, Overload(f"{cls}<T_DST, {lmul}>", cpp_fn, ", ".join(typed),
                             f"return details::{_HELPER}<T_DST>::apply({', '.join(names)});",
                             tparams=("typename T_DST", "typename T_SRC", "int LMUL = 1"), helper=helper)]


def _accumulated_declarations(fn):
    """
    Function with an accumulator of the type of the result and registers of another type (dot2, dot4, dot4us): one
    overload per pair of types, the C++ Functional function is mipp::<fn>_<type of the accumulator>. The mask has the
    type of the accumulator (one lane of the mask per lane of the result).
    """
    info = interfaces[fn]
    p = info["proto"]
    res = []
    for par, acc in (dt.split(",") for dt in info["datatypes"]):
        signed = next(dt for dt, d in datatypes.items()
                      if d["category"] == "int" and d["n_bits"] == datatypes[par]["n_bits"])
        c_acc = _cpp_type(acc)
        typed, raw, _ = _proto_params(fn, p, types={"ret": c_acc, False: _cpp_type(par), "int": _cpp_type(signed)})
        mask_params = {"vm0": f"const Vm<{c_acc}, LMUL>& vm0", "vdsrc": f"const Vd<{c_acc}, LMUL>& vdsrc"}
        res.append(Overload(f"Vd<{c_acc}, LMUL>", fn, ", ".join(typed),
                            f"return Vd<{c_acc}, LMUL>(mipp::{fn}_{acc}({', '.join(raw)}));", tparams=("int LMUL = 1",)))
        for variant, m_names, m_raw in _masked_variants(info["variants"]):
            res.append(Overload(
                f"Vd<{c_acc}, LMUL>", fn, ", ".join([mask_params[n] for n in m_names] + typed),
                f"return Vd<{c_acc}, LMUL>(mipp::{fn}_{acc}<V, {_cpp_type(par)}, LMUL>({', '.join(m_raw + raw)}));",
                variant=variant, tparams=("int LMUL = 1",)))
    return res


def _indexed_declarations(fn):
    """
    gather / scatter: the index (T_IDX, unsigned) has one lane per lane of the data, so its own LMUL when its width
    differs from the one of the data (32-bit indices of 64-bit data at LMUL 1: LMUL_IDX = -2). The mask has the type
    and the LMUL of the data.
    """
    ms = interfaces[fn]["variants"]
    tparams = ("typename T", "typename T_IDX", "int LMUL = 1")
    idx = "const Vd<T_IDX, details::idx_lmul<T, T_IDX>(LMUL)>& vd0"
    res = []
    if fn == "gather":
        # unmasked: deduced from the index, whose LMUL differs from the one of the data
        data_lmul = "details::data_lmul<T, T_IDX>(LMUL_IDX)"
        res.append(Overload(f"Vd<T, {data_lmul}>", "gather", "const T* p0, const Vd<T_IDX, LMUL_IDX>& vd0",
                            f"return Vd<T, {data_lmul}>(mipp::gather(p0, vd0.vd));",
                            tparams=("typename T", "typename T_IDX", "int LMUL_IDX = 1"), lmul=data_lmul))
        mask_params = {"vm0": "const Vm<T, LMUL>& vm0", "vdsrc": "const Vd<T, LMUL>& vdsrc"}
        for variant, m_names, m_raw in _masked_variants(ms):
            res.append(Overload(
                "Vd<T, LMUL>", "gather", ", ".join([mask_params[n] for n in m_names] + ["const T* p0", idx]),
                f"return Vd<T, LMUL>(mipp::gather<V, T, T_IDX, LMUL>({', '.join(m_raw + ['p0', 'vd0.vd'])}));",
                variant=variant, tparams=tparams))
    elif fn == "scatter":
        res.append(Overload("void", "scatter", f"T* p0, {idx}, const Vd<T, LMUL>& vd1",
                            "mipp::scatter(p0, vd0.vd, vd1.vd);", tparams=tparams))
        if ms.is_maskable() or ms.is_maskzable():
            res.append(Overload("void", "scatter", f"const Vm<T, LMUL>& vm0, T* p0, {idx}, const Vd<T, LMUL>& vd1",
                                "mipp::scatter<V, T, T_IDX, LMUL>(vm0.vm, p0, vd0.vd, vd1.vd);",
                                variant="M" if ms.is_maskable() else "Z", tparams=tparams))
    else:
        raise ValueError(f"{fn}: no Object overload for this function with a register of indices")
    return res


def _imm_overload(fn):
    """
    Immediate version (`"imm"` of the registry, see codegen/imm.py): `mipp::slide<3>(a, b)`, the C++ Functional
    template of the same name on the registers. The integer argument is the template parameter.
    """
    info = interfaces[fn]
    p = info["proto"]
    cpp_fn = info.get("cpp_name", fn)
    ret_t = (info.get("cpp_ret") or "T") if p["ret"]["type"] == "val" else "Vd<T, LMUL>"
    typed, raw, _ = _proto_params(fn, {"args": [a for a in p["args"] if a["type"] in ("reg", "msk")]})
    call = f"mipp::{cpp_fn}<S>({', '.join(raw)})"
    return Overload(ret_t, cpp_fn, ", ".join(typed),
                    f"return {call if p['ret']['type'] == 'val' else ret_t + '(' + call + ')'};",
                    tparams=("int S", "typename T", "int LMUL = 1"))


def _obj_declarations(fn):
    """
    Declarations (Overload and Helper) of the Object API for the function `fn`, in the order of the headers. They are
    derived from the prototype and from the datatypes of the function in the registry.
    """
    info = interfaces[fn]
    p = info["proto"]
    if any(a.get("lmul") == "ratio" for a in p["args"]):
        decls = _indexed_declarations(fn)
    elif "," in info["datatypes"][0]:
        if any(a["fixeddatatype"] == "ret" for a in p["args"]):
            decls = _accumulated_declarations(fn)
        else:
            decls = _dst_typed_declarations(fn)
    else:
        decls = _function_overloads(fn) + _operator_overloads(fn)
    if info.get("imm"):
        decls.append(_imm_overload(fn))
    return decls


def generate_obj_func_file(fn, output_dir="../include", fine=False):
    """Writes the header(s) of the Object API for the function `fn`."""
    cat = _match_category(fn)
    decls = _obj_declarations(fn)
    if fine:
        _write_fine_granules(fn, cat, decls, output_dir)
    else:
        _write_coarse_header(fn, cat, decls, output_dir)


def _write_coarse_header(fn, cat, decls, output_dir):
    """Coarse Object layer for one function: one header with every declaration, after the cpp header it calls."""
    inc = "mipp/internal/interfaces"
    lines = [
        "#pragma once",
        "",
        f'#include "{inc}/obj/common.hpp"',
        f'#include "{inc}/cpp/functions/{cat}/{fn}.hpp"',
    ]
    # a single name (e.g. `cast`) works for both registers and masks: the header of the mask partner comes with it
    partner = _OBJ_PARTNERS.get(fn)
    if partner:
        lines.append(f'#include "{inc}/obj/functions/{_match_category(partner)}/{partner}.hpp"')
    lines += ["", "namespace mipp", "{"]
    for decl in decls:
        lines += decl.lines() + [""]
    lines.append("} // namespace mipp")

    func_dir = os.path.join(output_dir, "mipp", "internal", "interfaces", "obj", "functions", cat)
    os.makedirs(func_dir, exist_ok=True)
    with open(os.path.join(func_dir, f"{fn}.hpp"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _write_fine_granules(fn, cat, decls, output_dir):
    """
    Fine-grained obj layer for one function. For each (variant, LMUL) granule, writes a self-contained header:

      - it includes ONLY the cpp granule it calls, FIRST, so that the qualified calls `mipp::fn(r.vd)` of the
        overloads (resolved at definition time) see the right cpp declaration;
      - it defines only the overloads of that variant. The overloads keep the generic signature
        (`int LMUL = 1`) and are selected with `enable_if<LMUL == X>`, so every call form stays valid
        (deduced or explicit LMUL) and several LMUL granules can be included in the same translation unit.

    Masked overloads have a `VARIANT V` template parameter (default M or Z depending on the function). The
    m and z granules both receive them, constrained with `V == M` / `V == Z` respectively: the default V
    keeps selecting its own granule, and `f<mipp::Z>(...)` only compiles if the z atom was included (it does
    not silently rely on another granule). The s granule gets the 4-argument source overloads (`V == S`).
    """
    base = os.path.join(output_dir, "mipp", "internal", "interfaces", "obj", "functions", cat)
    variants = interfaces[fn]["variants"].variants()
    vname = {"m": "M", "z": "Z", "s": "S"}

    def decls_for(v):
        """Declarations hosted by the granules of the variant `v` (the helper structures: the unmasked ones)."""
        if v == "u":
            return [d for d in decls if isinstance(d, Helper) or d.variant is None]
        if v == "s":
            return [d for d in decls if isinstance(d, Overload) and d.variant == "S"]
        return [d for d in decls if isinstance(d, Overload) and d.variant in ("M", "Z")]

    partner = _OBJ_PARTNERS.get(fn)
    if partner and partner in interfaces:
        pcat = _match_category(partner)
        pvariants = interfaces[partner]["variants"].variants()
    else:
        partner = None

    inc = "mipp/internal/interfaces"
    # lo / hi / combine / wcvt: no function (so no header) for an LMUL whose resulting LMUL does not exist
    fine_lmuls = {l: val for l, val in LMUL_DIRS.items()
                  if is_defined_for_lmul(interfaces[fn]["proto"], val)}
    for v in variants:
        v_decls = decls_for(v)
        requires = {r for d in v_decls if isinstance(d, Overload) for r in d.requires}
        for l, val in fine_lmuls.items():
            out = ["#pragma once", "", f'#include "{inc}/obj/common.hpp"']
            out.append(f'#include "{inc}/cpp/functions/{cat}/{v}/{l}/{fn}.hpp"')
            if partner:
                pv = v if v in pvariants else "u"
                out.append(f'#include "{inc}/obj/functions/{pcat}/{pv}/{l}/{partner}.hpp"')
            # Operators building Vd/Vm from a scalar go through Vd(T)/Vm(bool): include the set1/set1_k obj
            # atom of this LMUL (it backs those constructors), unless this atom IS that one.
            for req in ("set1", "set1_k"):
                if req in requires and fn != req:
                    out.append(f'#include "{inc}/obj/functions/{_match_category(req)}/u/{l}/{req}.hpp"')
            out += ["", "namespace mipp", "{"]
            # helper structures are shared names: make them unique per granule
            helper_suffix = f"_{v}_{l}"
            for decl in v_decls:
                if isinstance(decl, Helper):
                    out += decl.lines(helper_suffix) + [""]
                    continue
                cond = f"{decl.lmul} == {val}"
                if decl.variant:
                    # U (mask ignored) is hosted by the same granule as its cpp specialization:
                    # m (or z if the function is not maskable) for the vm0 form, s for the vdsrc form
                    hosts_u = v == "s" or v == "m" or (v == "z" and "m" not in variants)
                    if hosts_u:
                        cond += f" && (V == {vname[v]} || V == U)"
                    else:
                        cond += f" && V == {vname[v]}"
                out += decl.lines(cond, helper_suffix) + [""]
            # Backing trait of the matching Vd/Vm member for this LMUL
            if v == "u" and fn in _OBJ_MEMBER_OPS:
                trait, ret_t, params, call = _OBJ_MEMBER_OPS[fn]
                L = str(val)
                fmt = dict(L=L, D=resolve_ret_lmul({"lmul": "down"}, val), U=resolve_ret_lmul({"lmul": "up"}, val))
                out += [
                    "namespace details",
                    "{",
                    "template <typename T>",
                    f"struct {trait}<T, {L}>",
                    "{",
                    f"\tstatic inline {ret_t.format(**fmt)} apply({params.format(**fmt)})",
                    f"\t{{ return {call.format(**fmt)}; }}",
                    "};",
                    "} // namespace details",
                    "",
                ]
            out.append("} // namespace mipp")
            atom_dir = os.path.join(base, v, l)
            os.makedirs(atom_dir, exist_ok=True)
            with open(os.path.join(atom_dir, f"{fn}.hpp"), "w", encoding="utf-8") as f:
                f.write("\n".join(out) + "\n")

    # Variant umbrellas: all LMULs of a variant
    for v in variants:
        os.makedirs(os.path.join(base, v), exist_ok=True)
        with open(os.path.join(base, v, f"{fn}.hpp"), "w", encoding="utf-8") as f:
            f.write("#pragma once\n\n")
            for l in fine_lmuls:
                f.write(f'#include "{inc}/obj/functions/{cat}/{v}/{l}/{fn}.hpp"\n')

    # LMUL umbrellas: all variants of an LMUL
    for l in fine_lmuls:
        os.makedirs(os.path.join(base, l), exist_ok=True)
        with open(os.path.join(base, l, f"{fn}.hpp"), "w", encoding="utf-8") as f:
            f.write("#pragma once\n\n")
            for v in variants:
                f.write(f'#include "{inc}/obj/functions/{cat}/{v}/{l}/{fn}.hpp"\n')

    # Function umbrella (used by the coarse per-function public header): everything
    with open(os.path.join(base, f"{fn}.hpp"), "w", encoding="utf-8") as f:
        f.write("#pragma once\n\n")
        for v in variants:
            f.write(f'#include "{inc}/obj/functions/{cat}/{v}/{fn}.hpp"\n')


def generate_obj(include_manager=None, output_dir="../include"):
    """
    Main generator entry point for C++ Object layer:
    1. Generates interfaces/obj/common.hpp
    2. Generates all interfaces/obj/functions/<cat>/<func>.hpp
    3. Generates mipp_obj.hpp including all modular components
    """
    fine = bool(include_manager and getattr(include_manager, "granularity", "coarse") == "fine")
    generate_obj_common(output_dir, fine=fine)

    for fn in interfaces:
        generate_obj_func_file(fn, output_dir, fine=fine)

    # Generate top-level mipp_obj.hpp
    obj_hpp_path = os.path.join(output_dir, "mipp_obj.hpp")
    with open(obj_hpp_path, "w", encoding="utf-8") as f:
        f.write("#pragma once\n\n")
        f.write('#include "mipp.hpp"\n')
        f.write('#include "mipp/internal/interfaces/obj/common.hpp"\n\n')
        for cat in sorted(categories.keys()):
            f.write(f'#include "mipp/obj/cat/{cat}.hpp"\n')
        # hand-written utilities (operator<<, reduce): utils_generator.py
        f.write('#include "mipp/obj/utils.hpp"\n')
        # compile-time permutations of the Vd registers (C++17): utils_generator.py
        f.write('#include "mipp/obj/patterns.hpp"\n')
        # transpositions of an array of Vd registers: utils_generator.py
        f.write('#include "mipp/obj/transpose.hpp"\n')

