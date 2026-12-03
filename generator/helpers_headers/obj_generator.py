"""
Generator of the C++ Object API (`Vd<T, LMUL, ISA_TYPE>` and `Vm<T, LMUL, ISA_TYPE>`). Writes:

1. `include/mipp/internal/interfaces/obj/common.hpp`: the `Vd` and `Vm` classes, the same for every ISA;
2. `include/mipp/internal/simd_ext/<isa>/obj/functions/<cat>/<func>.hpp`: the free functions and the operators of
   each function on the registers of one ISA (namespace `mipp`), and in fine granularity the atoms
   `functions/<cat>/<variant>/<lmul>/<func>.hpp` with their umbrella headers;
3. `include/mipp/internal/interfaces/obj/functions/...`: the same headers for the target, which include the ones of
   the target ISA;
4. `include/mipp_obj.hpp`: the header of the whole API.

The functions of an ISA include the C++ Functional header of that ISA that they call, first: their calls are
qualified (`mipp::add(a.vd, b.vd)`), so they are bound to the overloads already declared.

The public headers `include/mipp/obj/[<isa>/]{cat, fun}/...` are written by `generate_public_headers()` and
`generate_isa_public_headers()` (gen_mipp_headers.py).
"""
import os
from dataclasses import dataclass
from typing import Optional

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from registry import interfaces, categories
from name_builder import LMUL_DIRS, obj_func_name
from tools import datatypes, resolve_ret_lmul
from include_gen import _match_category
from ci_generator import prepare_isa_defines
from cpp_generator import gen_isa_dispatch_headers, _upper_isas, _upper_isas_condition


@dataclass(frozen=True)
class MemberOp:
    """
    Operation of the C++ Functional API that members of Vd / Vm rely on.

    obj/common.hpp includes no function header: the members go through the trait `details::<trait><T, LMUL, ISA_TYPE>`,
    declared there and specialised by the obj header of the function for its ISA (and, in fine granularity, by its
    unmasked atom for each LMUL), so that a translation unit includes the headers of the members it uses. In coarse
    granularity obj/common.hpp includes these headers for the target, at its end.

    fn      function of the registry
    trait   name of the trait
    member  members that use the operation (in the error message of a missing header)
    ret     return type of the trait
    params  parameters of the trait: (type, name) pairs
    callee  function called, with its template arguments

    `{L}` is the LMUL of the class, `{D}` / `{U}` the LMULs below / above it, `{I}` its ISA and `{W}` whether the
    function is called on registers of LMUL 1 (see `details::widened` in templates/mipp_obj.tpl.hpp).
    """
    fn: str
    trait: str
    member: str
    ret: str
    params: tuple
    callee: str

    @property
    def category(self):
        return _match_category(self.fn)

    def call(self, *args):
        """Expression of the operation in a member of Vd<T, LMUL, ISA_TYPE> / Vm<T, LMUL, ISA_TYPE>."""
        return f"details::{self.trait}<T, LMUL, ISA_TYPE>::apply({', '.join(args)})"

    def trait_lines(self, isa, lmul=None):
        """Specialisation of the trait for an ISA: for one LMUL (fine granularity), or for every LMUL."""
        if lmul is None:
            head, spec = "template <typename T, int LMUL>", f"<T, LMUL, {isa}>"
            fmt = dict(L="LMUL", D="details::lmul_down(LMUL)", U="details::lmul_up(LMUL)", I=isa, W="LMUL == 1")
        else:
            head, spec = "template <typename T>", f"<T, {lmul}, {isa}>"
            fmt = dict(L=str(lmul), D=resolve_ret_lmul({"lmul": "down"}, lmul), U=resolve_ret_lmul({"lmul": "up"}, lmul),
                       I=isa, W="true" if lmul == 1 else "false")
        params = ", ".join(f"{p_type} {name}" for p_type, name in self.params).format(**fmt)
        names = ", ".join(name for _, name in self.params)
        return [
            "namespace details",
            "{",
            head,
            f"struct {self.trait}{spec}",
            "{",
            f"\tstatic inline {self.ret.format(**fmt)} apply({params})",
            f"\t{{ return {self.callee.format(**fmt)}({names}); }}",
            "};",
            "} // namespace details",
        ]


_VD, _VM = "const vd<T, {L}, {I}>&", "const vm<T, {L}, {I}>&"
_OBJ_MEMBER_OPS = {op.fn: op for op in (
    MemberOp("loadu", "vd_loadu_op", "Vd(const T*)", "vd<T, {L}, {I}>", (("const T*", "p0"),),
             "mipp::loadu<T, {L}, {I}>"),
    MemberOp("set1", "vd_set1_op", "Vd(const T)/Vd = T", "vd<T, {L}, {I}>", (("const T", "s0"),),
             "mipp::set1<T, {L}, {I}>"),
    MemberOp("get", "vd_get_op", "Vd::operator[]", "T", ((_VD, "vd0"), ("const size_t", "idx")), "mipp::get"),
    MemberOp("set1_k", "vm_set1_k_op", "Vm(bool)/Vm = bool", "vm<T, {L}, {I}>", (("const bool", "s0"),),
             "mipp::set1_k<T, {L}, {I}>"),
    MemberOp("set_k", "vm_set_k_op", "Vm(const bool[])", "vm<T, {L}, {I}>", (("const bool*", "vals"),),
             "mipp::set_k<T, {L}, {I}>"),
    MemberOp("get_k", "vm_get_k_op", "Vm::operator[]", "bool", ((_VM, "vm0"), ("const size_t", "idx")), "mipp::get"),
    # lo / hi / combine: the register returned by the function is converted to the class of its LMUL
    MemberOp("lo", "vd_lo_op", "Vd::lo()", "Vd<T, {D}, {I}>", ((_VD, "vd0"),), "mipp::lo"),
    MemberOp("hi", "vd_hi_op", "Vd::hi()", "Vd<T, {D}, {I}>", ((_VD, "vd0"),), "mipp::hi"),
    MemberOp("combine", "vd_combine_op", "Vd::combine()", "typename details::widened<Vd<T, {U}, {I}>, {W}>::type",
             ((_VD, "vd0"), (_VD, "vd1")), "mipp::combine"),
    MemberOp("lo_k", "vm_lo_op", "Vm::lo()", "Vm<T, {D}, {I}>", ((_VM, "vm0"),), "mipp::lo"),
    MemberOp("hi_k", "vm_hi_op", "Vm::hi()", "Vm<T, {D}, {I}>", ((_VM, "vm0"),), "mipp::hi"),
    MemberOp("combine_k", "vm_combine_op", "Vm::combine()", "typename details::widened<Vm<T, {U}, {I}>, {W}>::type",
             ((_VM, "vm0"), (_VM, "vm1")), "mipp::combine"),
)}


def _write_header(file, lines, replace=True):
    """
    Writes a header of the layer in a file object of the IncludeManager. `replace`: in place of what the file may
    already hold (a tree regenerated with --no-clean); otherwise after it (several functions in one header).
    """
    if replace:
        file.truncate(0)
    file.write("\n".join(lines) + "\n")


def generate_obj_common(include_manager, isas):
    """Writes obj/common.hpp (the Vd and Vm classes) from templates/mipp_obj.tpl.hpp and _OBJ_MEMBER_OPS."""
    fine = include_manager.granularity == "fine"
    # ISAs whose registers are the half-vectors of another ISA: the registers that their functions can return there
    widenings = []
    for isa in isas:
        uppers = _upper_isas(isa, isas)
        if uppers:
            widenings.append({"isa": isa["name"].upper(), "upper": uppers[0]["name"].upper(),
                              "condition": _upper_isas_condition(uppers)})
    env = Environment(loader=FileSystemLoader(os.path.join(os.path.dirname(__file__), "templates")),
                      undefined=StrictUndefined, keep_trailing_newline=True, trim_blocks=True, lstrip_blocks=True)
    content = env.get_template("mipp_obj.tpl.hpp").render(
        fine=fine, member_ops=list(_OBJ_MEMBER_OPS.values()), widenings=widenings,
        call=lambda fn, *args: _OBJ_MEMBER_OPS[fn].call(*args))
    _write_header(include_manager.get_fd("obj", "common"), content.rstrip("\n").split("\n"))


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
    isa_param True when the ISA is a template parameter of the overload (`ISA_TYPE`, the last one): it has no register
              nor mask to deduce it from, and is selected with an `enable_if` on it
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
    isa_param: bool = False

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


def _cpp_type(dt):
    """C++ name of a datatype of the registry in the Object headers."""
    return {"float64": "double", "float32": "float"}.get(dt, f"{dt}_t")


def _dst_order(dt):
    """Order of the destination types in the helper structures: the floating-point types, then the integers from the
    widest to the narrowest (signed before unsigned)."""
    d = datatypes[dt]
    return (d["category"] != "float", -d["n_bits"], d["category"] == "uint")


def _value_type(fn, param, elt="T"):
    """C++ type of a scalar of a prototype (argument or return value): `cpp_type`, a fixed datatype, or `elt`."""
    fdt = param["fixeddatatype"]
    if param.get("cpp_type"):
        return param["cpp_type"]
    if not fdt:
        return elt
    if fdt not in datatypes:
        raise ValueError(f"{fn}: no Object type for a value of type '{fdt}'")
    return _cpp_type(fdt)


@dataclass(frozen=True)
class Isa:
    """
    ISA whose registers the declarations are written for.

    name    name of the ISA in the `mipp::ISA` enum (`AVX512`), or None for the documentation: the target, the ISA
            is then left out of the types (`Vd<T, LMUL>`)
    widens  True when the registers of the ISA are the half-vectors of another generated ISA: its functions that take
            registers of LMUL 1 and return a register of LMUL 2 return a register of that ISA when it is the target
            (`details::widened` in templates/mipp_obj.tpl.hpp)
    """
    name: Optional[str] = None
    widens: bool = False

    @property
    def sfx(self):
        """End of the template arguments of a register of the ISA: `Vd<T, LMUL{sfx}>`."""
        return f", {self.name}" if self.name else ""

    def widened(self, ret, from_lmul_1):
        """Return type `ret` (a register of LMUL 2) of a function, `from_lmul_1`: its registers are of LMUL 1."""
        return f"typename details::widened<{ret}, ({from_lmul_1})>::type" if self.widens else ret


def _proto_params(fn, p, elt="T", types=None, sfx=""):
    """
    Parameters of the Object overload of a prototype, as three lists: the typed parameters, the arguments of the call
    of the C++ Functional function, and the names.

    elt     element type of the registers and of the masks
    types   element type per value of `fixeddatatype`, for the functions with one overload per pair of types
    sfx     end of the template arguments of the registers: their ISA (Isa.sfx)
    """
    typed, raw, names = [], [], []
    cnt = {"vd": 0, "vm": 0, "s": 0, "p": 0}

    def new_name(prefix):
        cnt[prefix] += 1
        return f"{prefix}{cnt[prefix] - 1}"

    for a in p["args"]:
        a_type, fdt = a["type"], a["fixeddatatype"]
        if a_type in ("reg", "regout"):
            if types is not None:
                reg_elt = types[fdt]
            elif not fdt:
                reg_elt = elt
            elif fdt in ("int", "uint"):  # integers of the width of T (indices, exponents)
                reg_elt = f"typename details::{fdt}_of<{elt}>::type"
            else:
                raise ValueError(f"{fn}: no Object parameter for a register of type '{fdt}'")
            name = new_name("vd")
            param = f"{'const ' if a_type == 'reg' else ''}Vd<{reg_elt}, LMUL{sfx}>& {name}"
            arg = f"{name}.vd"
        elif a_type == "msk":
            name = new_name("vm")
            param = f"const Vm<{elt}, LMUL{sfx}>& {name}"
            arg = f"{name}.vm"
        elif a_type in ("val", "valout"):
            # a scalar of the type of the register, or of a fixed type (a count of lanes or of bits, an index)
            name = new_name("s")
            val_t = _value_type(fn, a, elt)
            param = f"const {val_t} {name}" if a_type == "val" else f"{val_t}* {name} = nullptr"
            arg = name
        elif a_type == "ptr":
            name = new_name("p")
            param = f"{'const ' if a['charac'] == 'RO' else ''}{elt}* {name}"
            arg = name
        elif a_type == "Nele":
            name = "vals"
            param = f"const {_value_type(fn, a, elt)} vals[mipp::N<{elt}, LMUL{sfx}>()]"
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


def _ret_register(p, isa, cls, elt="T"):
    """
    Type of the register returned by a function whose registers have the LMUL of the function: `cls` (Vd or Vm) of
    `elt`. A function that returns the LMUL above takes registers of LMUL 1 when its LMUL is 1 (Isa.widened).
    """
    ret = f"{cls}<{elt}, {_ret_lmul(p)}{isa.sfx}>"
    return isa.widened(ret, "LMUL == 1") if p["ret"].get("lmul") == "up" else ret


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


def _function_overloads(fn, isa):
    """Overloads of a function whose registers and masks all have the type T: derived from the prototype."""
    info = interfaces[fn]
    p = info["proto"]
    cpp_fn = info.get("cpp_name", fn)
    name = obj_func_name(fn, info)
    ret_type = p["ret"]["type"]

    def overload(call, params, sfx, variant=None, **kwargs):
        if ret_type in ("reg", "msk"):  # the C++ Functional register, wrapped in its class
            ret = _ret_register(p, Isa(sfx[2:] or None, isa.widens), "Vd" if ret_type == "reg" else "Vm")
            return Overload(ret, name, params, f"return {ret}({call});", variant=variant, **kwargs)
        if ret_type == "val":
            ret = info.get("cpp_ret") or _value_type(fn, p["ret"])
            return Overload(ret, name, params, f"return {call};", variant=variant, **kwargs)
        return Overload("void", name, params, f"{call};", variant=variant, **kwargs)

    if name == cpp_fn:
        typed, raw, _ = _proto_params(fn, p, sfx=isa.sfx)
        res = [overload(f"mipp::{cpp_fn}({', '.join(raw)})", ", ".join(typed), isa.sfx)]
    else:
        # T, LMUL and the ISA cannot be deduced without a register or a mask: they are the template arguments of the
        # function, which has the `_obj` suffix
        sfx = ", ISA_TYPE" if isa.name else ""
        typed, raw, _ = _proto_params(fn, p, sfx=sfx)
        tparams = ("typename T", "int LMUL = 1") + (("ISA ISA_TYPE = DEFAULT_ISA",) if isa.name else ())
        res = [overload(f"mipp::{cpp_fn}<T, LMUL{sfx}>({', '.join(raw)})", ", ".join(typed), sfx,
                        tparams=tparams, isa_param=bool(isa.name))]

    typed, raw, _ = _proto_params(fn, p, sfx=isa.sfx)
    mask_params = {"vm0": f"const Vm<T, LMUL{isa.sfx}>& vm0", "vdsrc": f"const Vd<T, LMUL{isa.sfx}>& vdsrc"}
    for variant, m_names, m_raw in _masked_variants(info["variants"]):
        res.append(overload(f"mipp::{cpp_fn}<V, T, LMUL{isa.sfx}>({', '.join(m_raw + raw)})",
                            ", ".join([mask_params[n] for n in m_names] + typed), isa.sfx, variant))
    return res


def operator_overloads(fn, isa=Isa()):
    """Operators of a function (`"operator"` of the registry), derived from its prototype."""
    info = interfaces[fn]
    symbols = info.get("operator")
    p = info["proto"]
    args = [a["type"] for a in p["args"]]
    if not symbols:
        return []
    cpp_fn = info.get("cpp_name", fn)
    cls, mem = ("Vm", "vm") if args[0] == "msk" else ("Vd", "vd")
    x = f"{cls}<T, LMUL{isa.sfx}>"
    ret = f"{'Vm' if p['ret']['type'] == 'msk' else 'Vd'}<T, LMUL{isa.sfx}>"
    res = []

    if len(args) == 1:  # -r, ~r, !m
        for op in symbols:
            res.append(Overload(ret, f"operator{op}", f"const {x}& {mem}0", f"return mipp::{cpp_fn}({mem}0);"))
        return res

    op, = symbols
    assign = ret == x  # no compound assignment for a comparison
    if args == ["reg", "val"]:  # r << 3: the scalar has the type of the prototype
        val_t = _value_type(fn, p["args"][1])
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
    scalar_owner = any(o != fn and op in other.get("operator", ())
                       and [a["type"] for a in other["proto"]["args"]] == ["reg", "val"]
                       for o, other in interfaces.items())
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


def _dst_typed_declarations(fn, isa):
    """
    Function whose destination type differs from the type of its arguments (`"par,ret"` datatypes): the C++ Functional
    function has one name per destination type (`mipp::cvt_int32`), a helper structure dispatches to it. The
    destination type is a template parameter (`cvt<int32_t>(r)`), or is deduced from the arguments (`"obj_deduce_dst"`).
    """
    info = interfaces[fn]
    p = info["proto"]
    cpp_fn = info.get("cpp_name", fn)
    cls, mem = ("Vm", "vm") if p["args"][0]["type"] == "msk" else ("Vd", "vd")
    pairs = [dt.split(",") for dt in info["datatypes"]]
    helper_name = f"{cpp_fn}_{mem}_helper"

    if info.get("obj_deduce_dst"):
        # a helper per type of the arguments calls mipp::<fn>_<dst>
        specs = []
        for src, dst in sorted(pairs, key=lambda pair: _dst_order(pair[1])):
            typed, raw, _ = _proto_params(fn, p, elt=_cpp_type(src), sfx=isa.sfx)
            ret = _ret_register(p, isa, cls, _cpp_type(dst))
            specs.append((_cpp_type(src), "int LMUL", ret, ", ".join(typed),
                          f"return {ret}(mipp::{cpp_fn}_{dst}({', '.join(raw)}));"))
        helper = Helper(helper_name, "typename T_SRC", specs)
        typed, _, names = _proto_params(fn, p, sfx=isa.sfx)
        call = f"details::{_HELPER}<T>::apply({', '.join(names)})"
        # C++11: the type of the result is written (no deduction of the return type before C++14)
        return [helper, Overload("auto", cpp_fn, ", ".join(typed), f"return {call};",
                                 trailing=f"decltype({call})", helper=helper)]

    typed, raw, names = _proto_params(fn, p, elt="T_SRC", sfx=isa.sfx)
    specs = []
    for dst in sorted({dst for _, dst in pairs}, key=_dst_order):
        ret = _ret_register(p, isa, cls, _cpp_type(dst))
        specs.append((_cpp_type(dst), "typename T_SRC, int LMUL", ret, ", ".join(typed),
                      f"return {ret}(mipp::{cpp_fn}_{dst}({', '.join(raw)}));"))
    helper = Helper(helper_name, "typename T_DST", specs)
    return [helper, Overload(_ret_register(p, isa, cls, "T_DST"), cpp_fn, ", ".join(typed),
                             f"return details::{_HELPER}<T_DST>::apply({', '.join(names)});",
                             tparams=("typename T_DST", "typename T_SRC", "int LMUL = 1"), helper=helper)]


def _accumulated_declarations(fn, isa):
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
        ret = f"Vd<{c_acc}, LMUL{isa.sfx}>"
        typed, raw, _ = _proto_params(fn, p, types={"ret": c_acc, False: _cpp_type(par), "int": _cpp_type(signed)},
                                      sfx=isa.sfx)
        mask_params = {"vm0": f"const Vm<{c_acc}, LMUL{isa.sfx}>& vm0", "vdsrc": f"const {ret}& vdsrc"}
        res.append(Overload(ret, fn, ", ".join(typed),
                            f"return {ret}(mipp::{fn}_{acc}({', '.join(raw)}));", tparams=("int LMUL = 1",)))
        for variant, m_names, m_raw in _masked_variants(info["variants"]):
            res.append(Overload(
                ret, fn, ", ".join([mask_params[n] for n in m_names] + typed),
                f"return {ret}(mipp::{fn}_{acc}<V, {_cpp_type(par)}, LMUL{isa.sfx}>({', '.join(m_raw + raw)}));",
                variant=variant, tparams=("int LMUL = 1",)))
    return res


def _indexed_declarations(fn, isa):
    """
    gather / scatter: the index (T_IDX, unsigned) has one lane per lane of the data, so its own LMUL when its width
    differs from the one of the data (32-bit indices of 64-bit data at LMUL 1: LMUL_IDX = -2). The mask has the type
    and the LMUL of the data.
    """
    ms = interfaces[fn]["variants"]
    sfx = isa.sfx
    tparams = ("typename T", "typename T_IDX", "int LMUL = 1")
    idx = f"const Vd<T_IDX, details::idx_lmul<T, T_IDX>(LMUL){sfx}>& vd0"
    data = f"Vd<T, LMUL{sfx}>"
    res = []
    if fn == "gather":
        # unmasked: deduced from the index, whose LMUL differs from the one of the data. With indices half as wide
        # as the data, the index register of LMUL 1 gives data of LMUL 2 (Isa.widened)
        data_lmul = "details::data_lmul<T, T_IDX>(LMUL_IDX)"
        ret = isa.widened(f"Vd<T, {data_lmul}{sfx}>", f"LMUL_IDX == 1 && {data_lmul} == 2")
        res.append(Overload(ret, "gather", f"const T* p0, const Vd<T_IDX, LMUL_IDX{sfx}>& vd0",
                            f"return {ret}(mipp::gather(p0, vd0.vd));",
                            tparams=("typename T", "typename T_IDX", "int LMUL_IDX = 1"), lmul=data_lmul))
        mask_params = {"vm0": f"const Vm<T, LMUL{sfx}>& vm0", "vdsrc": f"const {data}& vdsrc"}
        for variant, m_names, m_raw in _masked_variants(ms):
            res.append(Overload(
                data, "gather", ", ".join([mask_params[n] for n in m_names] + ["const T* p0", idx]),
                f"return {data}(mipp::gather<V, T, T_IDX, LMUL{sfx}>({', '.join(m_raw + ['p0', 'vd0.vd'])}));",
                variant=variant, tparams=tparams))
    elif fn == "scatter":
        res.append(Overload("void", "scatter", f"T* p0, {idx}, const {data}& vd1",
                            "mipp::scatter(p0, vd0.vd, vd1.vd);", tparams=tparams))
        if ms.is_maskable() or ms.is_maskzable():
            res.append(Overload("void", "scatter", f"const Vm<T, LMUL{sfx}>& vm0, T* p0, {idx}, const {data}& vd1",
                                f"mipp::scatter<V, T, T_IDX, LMUL{sfx}>(vm0.vm, p0, vd0.vd, vd1.vd);",
                                variant="M" if ms.is_maskable() else "Z", tparams=tparams))
    else:
        raise ValueError(f"{fn}: no Object overload for this function with a register of indices")
    return res


def _imm_overload(fn, isa):
    """
    Immediate version (`"imm"` of the registry, see codegen/imm.py): `mipp::slide<3>(a, b)`, the C++ Functional
    template of the same name on the registers. The integer argument, the last one, is the template parameter; the
    others are kept (the value of `insert<S>(v, x)`).
    """
    info = interfaces[fn]
    p = info["proto"]
    cpp_fn = info.get("cpp_name", fn)
    ret_t = (info.get("cpp_ret") or "T") if p["ret"]["type"] == "val" else f"Vd<T, LMUL{isa.sfx}>"
    typed, raw, _ = _proto_params(fn, {"args": p["args"][:-1]}, sfx=isa.sfx)
    call = f"mipp::{cpp_fn}<S>({', '.join(raw)})"
    return Overload(ret_t, cpp_fn, ", ".join(typed),
                    f"return {call if p['ret']['type'] == 'val' else ret_t + '(' + call + ')'};",
                    tparams=("int S", "typename T", "int LMUL = 1"))


def _obj_declarations(fn, isa=Isa()):
    """
    Declarations (Overload and Helper) of the Object API for the function `fn` on the registers of `isa`, in the order
    of the headers. They are derived from the prototype and from the datatypes of the function in the registry.
    """
    info = interfaces[fn]
    p = info["proto"]
    if any(a.get("lmul") == "ratio" for a in p["args"]):
        decls = _indexed_declarations(fn, isa)
    elif "," in info["datatypes"][0]:
        if any(a["fixeddatatype"] == "ret" for a in p["args"]):
            decls = _accumulated_declarations(fn, isa)
        else:
            decls = _dst_typed_declarations(fn, isa)
    else:
        decls = _function_overloads(fn, isa) + operator_overloads(fn, isa)
    if info.get("imm"):
        decls.append(_imm_overload(fn, isa))
    return decls


def _isa_constraint(decl, isa, constraint=None):
    """`constraint` of an overload of `isa`, with the selection of the ISA when it is a template parameter."""
    if not decl.isa_param:
        return constraint
    return f"{constraint} && ISA_TYPE == {isa.name}" if constraint else f"ISA_TYPE == {isa.name}"


def _write_coarse_header(fn, cat, decls, include_manager, isa_name, isa):
    """
    Coarse Object layer of one ISA for one function: one header with every declaration, after the cpp header of the
    ISA that it calls. Every LMUL is in the same template: only the overloads without a register to deduce the ISA
    from are selected with an `enable_if`.
    """
    base = f"mipp/internal/simd_ext/{isa_name}"
    lines = [
        "#pragma once",
        "",
        '#include "mipp/internal/interfaces/obj/common.hpp"',
        f'#include "{base}/cpp/functions/{cat}/{fn}.hpp"',
    ]
    # Operators building Vd/Vm from a scalar go through Vd(T)/Vm(bool), backed by the obj header of set1/set1_k
    requires = {r for d in decls if isinstance(d, Overload) for r in d.requires}
    for req in ("set1", "set1_k"):
        if req in requires and fn != req:
            lines.append(f'#include "{base}/obj/functions/{_match_category(req)}/{req}.hpp"')
    lines += ["", "namespace mipp", "{"]
    # helper structures are shared names: make them unique per ISA
    helper_suffix = f"_{isa_name}"
    for decl in decls:
        if isinstance(decl, Helper):
            lines += decl.lines(helper_suffix) + [""]
        else:
            lines += decl.lines(_isa_constraint(decl, isa), helper_suffix) + [""]
    # Backing trait of the matching Vd/Vm members
    if fn in _OBJ_MEMBER_OPS:
        lines += _OBJ_MEMBER_OPS[fn].trait_lines(isa.name) + [""]
    lines.append("} // namespace mipp")
    # one header per function ('function_header'), or the functions of a category one after the other
    _write_header(include_manager.get_fd(f"{isa_name}_obj", fn), lines,
                  replace=include_manager.mode == "function_header")


def _write_fine_granules(fn, cat, decls, include_manager, isa_name, isa):
    """
    Fine-grained obj layer of one ISA for one function. For each (variant, LMUL) granule that the C++ Functional layer
    of the ISA has, writes a self-contained header:

      - it includes ONLY the cpp granule it calls, FIRST, so that the qualified calls `mipp::fn(r.vd)` of the
        overloads (resolved at definition time) see the right cpp declaration;
      - it defines only the overloads of that variant. The overloads keep the generic signature
        (`int LMUL = 1`) and are selected with `enable_if<LMUL == X>`, so every call form stays valid
        (deduced or explicit LMUL) and several LMUL granules can be included in the same translation unit.

    Masked overloads have a `VARIANT V` template parameter (default M or Z depending on the function). The
    m and z granules both receive them, constrained with `V == M` / `V == Z` respectively: the default V
    keeps selecting its own granule, and `f<mipp::Z>(...)` only compiles if the z atom was included (it does
    not silently rely on another granule). The s granule gets the 4-argument source overloads (`V == S`).

    The IncludeManager writes the atoms, and the umbrella headers of the variants, of the LMULs and of the function
    (generate_umbrella_headers).
    """
    layer = f"{isa_name}_obj"
    base = f"mipp/internal/simd_ext/{isa_name}"
    variants = interfaces[fn]["variants"].variants()
    vname = {"m": "M", "z": "Z", "s": "S"}
    # granules of the C++ Functional layer of the ISA: the ones it provides (no LMUL whose resulting LMUL does not
    # exist for lo / hi / combine / wcvt, no half-vector on the ISAs without them...)
    emitted = include_manager.emitted_atomics.get(f"{isa_name}_cpp", {})

    def decls_for(v):
        """Declarations hosted by the granules of the variant `v` (the helper structures: the unmasked ones)."""
        if v == "u":
            return [d for d in decls if isinstance(d, Helper) or d.variant is None]
        if v == "s":
            return [d for d in decls if isinstance(d, Overload) and d.variant == "S"]
        return [d for d in decls if isinstance(d, Overload) and d.variant in ("M", "Z")]

    for v in variants:
        v_decls = decls_for(v)
        requires = {r for d in v_decls if isinstance(d, Overload) for r in d.requires}
        for l, val in LMUL_DIRS.items():
            if (v, l) not in emitted.get(fn, ()):
                continue
            out = ["#pragma once", "", '#include "mipp/internal/interfaces/obj/common.hpp"']
            out.append(f'#include "{base}/cpp/functions/{cat}/{v}/{l}/{fn}.hpp"')
            # Operators building Vd/Vm from a scalar go through Vd(T)/Vm(bool): include the set1/set1_k obj
            # atom of this LMUL (it backs those constructors), unless this atom IS that one.
            for req in ("set1", "set1_k"):
                if req in requires and fn != req and ("u", l) in emitted.get(req, ()):
                    out.append(f'#include "{base}/obj/functions/{_match_category(req)}/u/{l}/{req}.hpp"')
            out += ["", "namespace mipp", "{"]
            # helper structures are shared names: make them unique per ISA and per granule
            helper_suffix = f"_{isa_name}_{v}_{l}"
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
                out += decl.lines(_isa_constraint(decl, isa, cond), helper_suffix) + [""]
            # Backing trait of the matching Vd/Vm member for this LMUL
            if v == "u" and fn in _OBJ_MEMBER_OPS:
                out += _OBJ_MEMBER_OPS[fn].trait_lines(isa.name, val) + [""]
            out.append("} // namespace mipp")
            _write_header(include_manager.get_fd(layer, fn, variant=v, lmul=l), out)


def generate_obj(include_manager, isa_list, output_dir="../include"):
    """
    Main generator entry point for C++ Object layer:
    1. Generates interfaces/obj/common.hpp
    2. Generates the functions of each ISA, simd_ext/<isa>/obj/functions/<cat>/<func>.hpp (and, in fine granularity,
       their atoms and umbrellas)
    3. Generates the functions of the target, interfaces/obj/functions/...: the ones of the target ISA
    4. Generates mipp_obj.hpp including all modular components

    isa_list: configurations of the generated ISAs. The C++ Functional layer is generated before (generate_cpp).
    """
    isas = prepare_isa_defines(isa_list)
    fine = include_manager.granularity == "fine"
    generate_obj_common(include_manager, isas)

    for cfg in isas:
        isa_name = cfg["name"]
        isa = Isa(isa_name.upper(), widens=bool(_upper_isas(cfg, isas)))
        for fn in interfaces:
            cat = _match_category(fn)
            decls = _obj_declarations(fn, isa)
            if fine:
                _write_fine_granules(fn, cat, decls, include_manager, isa_name, isa)
            else:
                _write_coarse_header(fn, cat, decls, include_manager, isa_name, isa)
        if fine:
            include_manager.generate_umbrella_headers(f"{isa_name}_obj")
        include_manager.close_layer_fds(f"{isa_name}_obj")

    gen_isa_dispatch_headers(isas, include_manager, interfaces, "obj")
    include_manager.close_layer_fds("obj")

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
