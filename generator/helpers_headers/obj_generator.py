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
from tools import operators_arithm, operators_binary, operators_order, is_defined_for_lmul, resolve_ret_lmul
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


all_binary_ops = {}
all_binary_ops.update(operators_arithm)
all_binary_ops.update(operators_binary)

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


def _obj_declarations(fn):
    """Declarations (Overload and Helper) of the Object API for the function `fn`, in the order of the headers."""
    cat = _match_category(fn)
    info = interfaces[fn]
    p = info["proto"]
    args = [a["type"] for a in p["args"]]
    ms = info["variants"]
    is_maskable = ms.is_maskable()
    is_maskzable = ms.is_maskzable()
    is_masksable = ms.is_masksable()
    cpp_fn = info.get("cpp_name", fn)

    decls = []

    def add(ret, name, params, body, **kwargs):
        decls.append(Overload(ret, name, params, body, **kwargs))

    # Category 1: Load / initializers (free functions with _obj suffix)
    if fn in ("load", "loadu", "loadu_unzip"):
        add("Vd<T, LMUL>", f"{fn}_obj", "const T* p0",
            f"return Vd<T, LMUL>(mipp::{fn}<T, LMUL>(p0));")
        if is_maskzable:
            add("Vd<T, LMUL>", f"{fn}_obj", "const Vm<T, LMUL>& vm0, const T* p0",
                f"return Vd<T, LMUL>(mipp::{fn}<V, T, LMUL>(vm0.vm, p0));", variant="Z")
        if is_masksable:
            add("Vd<T, LMUL>", f"{fn}_obj", "const Vm<T, LMUL>& vm0, const Vd<T, LMUL>& vdsrc, const T* p0",
                f"return Vd<T, LMUL>(mipp::{fn}<V, T, LMUL>(vm0.vm, vdsrc.vd, p0));", variant="S")

    # Category 1c: lanes moved by a register of indices (unsigned, of the width of T) and by a mask (compress...)
    elif fn in ("permute", "permute_b128", "permute2", "ldexp"):
        # ldexp: the exponents, signed integers of the width of T
        idx_t = f"Vd<typename details::{'int_of' if fn == 'ldexp' else 'uint_of'}<T>::type, LMUL>"
        regs = ["vd0"] if fn != "permute2" else ["vd0", "vd1"]
        idx = "vd1" if fn != "permute2" else "vd2"
        typed = ", ".join([f"const Vd<T, LMUL>& {r}" for r in regs] + [f"const {idx_t}& {idx}"])
        raw = ", ".join([f"{r}.vd" for r in regs] + [f"{idx}.vd"])
        add("Vd<T, LMUL>", fn, typed,
            f"return Vd<T, LMUL>(mipp::{fn}({raw}));")
        add("Vd<T, LMUL>", fn, f"const Vm<T, LMUL>& vm0, {typed}",
            f"return Vd<T, LMUL>(mipp::{fn}<V, T, LMUL>(vm0.vm, {raw}));", variant="M")
        add("Vd<T, LMUL>", fn, f"const Vm<T, LMUL>& vm0, const Vd<T, LMUL>& vdsrc, {typed}",
            f"return Vd<T, LMUL>(mipp::{fn}<V, T, LMUL>(vm0.vm, vdsrc.vd, {raw}));", variant="S")
    elif fn == "frexp":
        # the mantissa is returned, the exponents (signed integers of the width of T) written to vd1
        add("Vd<T, LMUL>", fn, "const Vd<T, LMUL>& vd0, Vd<typename details::int_of<T>::type, LMUL>& vd1",
            f"return Vd<T, LMUL>(mipp::{fn}(vd0.vd, vd1.vd));")
    elif fn in ("compress", "expand"):
        add("Vd<T, LMUL>", fn, "const Vd<T, LMUL>& vd0, const Vm<T, LMUL>& vm0",
            f"return Vd<T, LMUL>(mipp::{fn}(vd0.vd, vm0.vm));")
    elif fn in ("storeu_compress", "storeuf_compress"):
        add("int32_t", fn, "T* p0, const Vd<T, LMUL>& vd0, const Vm<T, LMUL>& vm0",
            f"return mipp::{fn}(p0, vd0.vd, vm0.vm);")
    elif fn == "loadu_expand":
        add("Vd<T, LMUL>", fn, "const T* p0, const Vm<T, LMUL>& vm0",
            f"return Vd<T, LMUL>(mipp::{fn}(p0, vm0.vm));")
    # Category 1d: structures of 2 to 4 fields, a register per field (the registers of loadu_unzip2/3/4 are written)
    elif fn in ("loadu_unzip2", "loadu_unzip3", "loadu_unzip4", "storeu_zip2", "storeu_zip3", "storeu_zip4"):
        n = int(fn[-1])
        load = fn.startswith("loadu")
        typed = ", ".join(f"{'' if load else 'const '}Vd<T, LMUL>& vd{k}" for k in range(n))
        raw = ", ".join(f"vd{k}.vd" for k in range(n))
        add("void", fn, f"{'const ' if load else ''}T* p0, {typed}",
            f"mipp::{fn}(p0, {raw});")

    # Category 1a: scalar forms (`sub_vs`, `sub_sv`, `fmadd_vsv`, `cmplt_vs`, `select_vs`... see forms.py): overloads
    # of the base function (`mipp::sub(r, s)`), the scalars of type T exactly (no promotion: `Vd<int8_t> - 300`
    # does not compile, as T is deduced from both the register and the scalar).
    elif info.get("form_of"):
        ret = "Vm<T, LMUL>" if p["ret"]["type"] == "msk" else "Vd<T, LMUL>"
        typed_args, raw_args = [], []
        cnt = {"reg": 0, "msk": 0, "val": 0}
        for a_type in args:
            i = cnt[a_type]
            cnt[a_type] += 1
            if a_type == "reg":
                typed_args.append(f"const Vd<T, LMUL>& vd{i}")
                raw_args.append(f"vd{i}.vd")
            elif a_type == "msk":
                typed_args.append(f"const Vm<T, LMUL>& vm{i}")
                raw_args.append(f"vm{i}.vm")
            else:
                typed_args.append(f"const T s{i}")
                raw_args.append(f"s{i}")
        typed_str, raw_str = ", ".join(typed_args), ", ".join(raw_args)
        add(ret, cpp_fn, typed_str,
            f"return {ret}(mipp::{cpp_fn}({raw_str}));")
        if is_maskable or is_maskzable:
            # one overload for the merge and zero masking (V = M or Z), the default is the first variant
            add(ret, cpp_fn, f"const Vm<T, LMUL>& vm0, {typed_str}",
                f"return {ret}(mipp::{cpp_fn}<V, T, LMUL>(vm0.vm, {raw_str}));", variant="M" if is_maskable else "Z")
        if is_masksable:
            add(ret, cpp_fn, f"const Vm<T, LMUL>& vm0, const Vd<T, LMUL>& vdsrc, {typed_str}",
                f"return {ret}(mipp::{cpp_fn}<V, T, LMUL>(vm0.vm, vdsrc.vd, {raw_str}));", variant="S")

    # Category 1b: lo / hi / combine (the LMUL of the result differs from the one of the arguments)
    elif fn in ("lo", "hi", "lo_k", "hi_k"):
        cls = "Vm" if fn.endswith("_k") else "Vd"
        mem = "vm" if cls == "Vm" else "vd"
        call = "lo" if fn.startswith("lo") else "hi"
        ret = f"{cls}<T, details::lmul_down(LMUL)>"
        add(ret, cpp_fn, f"const {cls}<T, LMUL>& {mem}0",
            f"return {ret}({call}({mem}0.{mem}));")
    elif fn in ("combine", "combine_k"):
        cls = "Vm" if fn.endswith("_k") else "Vd"
        mem = "vm" if cls == "Vm" else "vd"
        ret = f"{cls}<T, details::lmul_up(LMUL)>"
        add(ret, cpp_fn, f"const {cls}<T, LMUL>& {mem}0, const {cls}<T, LMUL>& {mem}1",
            f"return {ret}(combine({mem}0.{mem}, {mem}1.{mem}));")

    elif fn == "set":
        add("Vd<T, LMUL>", "set_obj", "const T vals[mipp::N<T, LMUL>()]",
            "return Vd<T, LMUL>(mipp::set<T, LMUL>(vals));")

    elif fn == "set0":
        add("Vd<T, LMUL>", "set0_obj", "",
            "return Vd<T, LMUL>(mipp::set0<T, LMUL>());")

    elif fn == "iota":
        add("Vd<T, LMUL>", "iota_obj", "const T s0",
            "return Vd<T, LMUL>(mipp::iota<T, LMUL>(s0));")

    elif fn == "firstn":
        add("Vm<T, LMUL>", "firstn_obj", "const int32_t s0",
            "return Vm<T, LMUL>(mipp::firstn<T, LMUL>(s0));")

    elif fn == "set0_k":
        add("Vm<T, LMUL>", "set0_k_obj", "",
            "return Vm<T, LMUL>(mipp::set0_k<T, LMUL>());")

    elif fn == "set1":
        add("Vd<T, LMUL>", "set1_obj", "const T s0",
            "return Vd<T, LMUL>(mipp::set1<T, LMUL>(s0));")

    elif fn == "set1_k":
        add("Vm<T, LMUL>", "set1_k_obj", "const bool s0",
            "return Vm<T, LMUL>(mipp::set1_k<T, LMUL>(s0));")

    elif fn == "set_k":
        add("Vm<T, LMUL>", "set_k_obj", "const bool vals[mipp::N<T, LMUL>()]",
            "return Vm<T, LMUL>(mipp::set_k<T, LMUL>(vals));")

    # Category 2: Store / Memory operations
    elif fn in ("store", "storeu", "storeu_zip", "storent"):
        add("void", fn, "T* p0, const Vd<T, LMUL>& vd0",
            f"mipp::{fn}(p0, vd0.vd);")
        if is_maskable or is_maskzable:
            add("void", fn, "const Vm<T, LMUL>& vm0, T* p0, const Vd<T, LMUL>& vd0",
                f"mipp::{fn}<V, T, LMUL>(vm0.vm, p0, vd0.vd);", variant="M" if is_maskable else "Z")
    elif fn == "loadu_strided":
        # the lane i from p0[i * s0]
        add("Vd<T, LMUL>", f"{fn}_obj", "const T* p0, const int32_t s0",
            f"return Vd<T, LMUL>(mipp::{fn}<T, LMUL>(p0, s0));")
    elif fn == "loadu_ff":
        # first-faulting load: *s0 (when not null) the number of lanes read
        add("Vd<T, LMUL>", f"{fn}_obj", "const T* p0, int32_t* s0 = nullptr",
            f"return Vd<T, LMUL>(mipp::{fn}<T, LMUL>(p0, s0));")
    elif fn == "storeu_strided":
        # the lane i to p0[i * s0]
        add("void", fn, "T* p0, const Vd<T, LMUL>& vd0, const int32_t s0",
            f"mipp::{fn}(p0, vd0.vd, s0);")
    # gather / scatter: the index (T_IDX, unsigned) has one lane per lane of the data, so its own LMUL when its
    # width differs from the one of the data (32-bit indices of 64-bit data at LMUL 1: LMUL_IDX = -2). The mask has
    # the type and the LMUL of the data.
    elif fn == "gather":
        # unmasked: deduced from the index, whose LMUL differs from the one of the data
        data_lmul = "details::data_lmul<T, T_IDX>(LMUL_IDX)"
        idx_tparams = ("typename T", "typename T_IDX", "int LMUL = 1")
        add(f"Vd<T, {data_lmul}>", "gather", "const T* p0, const Vd<T_IDX, LMUL_IDX>& vd0",
            f"return Vd<T, {data_lmul}>(mipp::gather(p0, vd0.vd));",
            tparams=("typename T", "typename T_IDX", "int LMUL_IDX = 1"), lmul=data_lmul)
        if is_maskzable:
            add("Vd<T, LMUL>", "gather",
                "const Vm<T, LMUL>& vm0, const T* p0, const Vd<T_IDX, details::idx_lmul<T, T_IDX>(LMUL)>& vd0",
                "return Vd<T, LMUL>(mipp::gather<V, T, T_IDX, LMUL>(vm0.vm, p0, vd0.vd));",
                variant="Z", tparams=idx_tparams)
        if is_masksable:
            add("Vd<T, LMUL>", "gather",
                "const Vm<T, LMUL>& vm0, const Vd<T, LMUL>& vdsrc, const T* p0, "
                "const Vd<T_IDX, details::idx_lmul<T, T_IDX>(LMUL)>& vd0",
                "return Vd<T, LMUL>(mipp::gather<V, T, T_IDX, LMUL>(vm0.vm, vdsrc.vd, p0, vd0.vd));",
                variant="S", tparams=idx_tparams)
    elif fn == "scatter":
        idx_tparams = ("typename T", "typename T_IDX", "int LMUL = 1")
        add("void", "scatter",
            "T* p0, const Vd<T_IDX, details::idx_lmul<T, T_IDX>(LMUL)>& vd0, const Vd<T, LMUL>& vd1",
            "mipp::scatter(p0, vd0.vd, vd1.vd);", tparams=idx_tparams)
        if is_maskable or is_maskzable:
            add("void", "scatter",
                "const Vm<T, LMUL>& vm0, T* p0, const Vd<T_IDX, details::idx_lmul<T, T_IDX>(LMUL)>& vd0, "
                "const Vd<T, LMUL>& vd1",
                "mipp::scatter<V, T, T_IDX, LMUL>(vm0.vm, p0, vd0.vd, vd1.vd);",
                variant="M" if is_maskable else "Z", tparams=idx_tparams)
    elif fn == "get":
        add("T", "get", "const Vd<T, LMUL>& vd0, const size_t idx",
            "return mipp::get(vd0.vd, idx);")
    elif fn == "get_k":
        add("bool", "get", "const Vm<T, LMUL>& vm0, const size_t idx",
            "return mipp::get(vm0.vm, idx);")
    elif fn == "getfirst":
        add("T", "getfirst", "const Vd<T, LMUL>& vd0",
            "return mipp::getfirst(vd0.vd);")

    # Category 3: Selection (select)
    elif fn == "select":
        add("Vd<T, LMUL>", "select", "const Vm<T, LMUL>& vm0, const Vd<T, LMUL>& vd0, const Vd<T, LMUL>& vd1",
            "return Vd<T, LMUL>(mipp::select(vm0.vm, vd0.vd, vd1.vd));")

    # Category 4: Pure mask operations
    elif args == ["msk", "msk"]:
        if fn.startswith("testz"):
            add(info.get("cpp_ret", "int32_t"), fn, "const Vm<T, LMUL>& vm0, const Vm<T, LMUL>& vm1",
                f"return mipp::{cpp_fn}(vm0.vm, vm1.vm);")
        else:
            add("Vm<T, LMUL>", cpp_fn, "const Vm<T, LMUL>& vm0, const Vm<T, LMUL>& vm1",
                f"return Vm<T, LMUL>(mipp::{cpp_fn}(vm0.vm, vm1.vm));")

        mask_ops = {
            "andb_k": ("&", "&="),
            "orb_k":  ("|", "|="),
            "xorb_k": ("^", "^="),
        }
        if fn in mask_ops:
            op, op_assign = mask_ops[fn]
            add("Vm<T, LMUL>", f"operator{op}", "const Vm<T, LMUL>& vm0, const Vm<T, LMUL>& vm1",
                f"return mipp::{cpp_fn}(vm0, vm1);")
            add("Vm<T, LMUL>&", f"operator{op_assign}", "Vm<T, LMUL>& vm0, const Vm<T, LMUL>& vm1",
                f"vm0 = vm0 {op} vm1; return vm0;")
            # the scalar goes through Vm(bool), backed by set1_k
            add("Vm<T, LMUL>", f"operator{op}", "const Vm<T, LMUL>& vm0, const bool val",
                f"return vm0 {op} Vm<T, LMUL>(val);", requires=("set1_k",))
            add("Vm<T, LMUL>", f"operator{op}", "const bool val, const Vm<T, LMUL>& vm1",
                f"return Vm<T, LMUL>(val) {op} vm1;", requires=("set1_k",))
            add("Vm<T, LMUL>&", f"operator{op_assign}", "Vm<T, LMUL>& vm0, const bool val",
                f"vm0 = vm0 {op} Vm<T, LMUL>(val); return vm0;", requires=("set1_k",))

    elif args == ["msk"] and fn in ("notb_k", "none", "any", "all", "count", "findfirst", "findlast"):
        ret_t = info.get("cpp_ret", "int32_t") if fn in ("none", "any", "all", "count", "findfirst", "findlast") else "Vm<T, LMUL>"
        add(ret_t, cpp_fn, "const Vm<T, LMUL>& vm0",
            f"return {ret_t}(mipp::{cpp_fn}(vm0.vm));")
        if fn == "notb_k":
            add("Vm<T, LMUL>", "operator~", "const Vm<T, LMUL>& vm0",
                f"return mipp::{cpp_fn}(vm0);")
            add("Vm<T, LMUL>", "operator!", "const Vm<T, LMUL>& vm0",
                f"return mipp::{cpp_fn}(vm0);")

    # Category 5: Reductions (hadd, hadds, hmin, hmax, hmul)
    elif cat == "reduction" and args == ["reg"]:
        add("auto", fn, "const Vd<T, LMUL>& vd0",
            f"return mipp::{fn}(vd0.vd);", trailing=f"decltype(mipp::{fn}(vd0.vd))")
        if is_maskzable:
            add("auto", fn, "const Vm<T, LMUL>& vm0, const Vd<T, LMUL>& vd0",
                f"return mipp::{fn}<V, T, LMUL>(vm0.vm, vd0.vd);", variant="Z",
                trailing=f"decltype(mipp::{fn}<V, T, LMUL>(vm0.vm, vd0.vd))")

    # Category 5b: Reductions that also write the extremum through an optional pointer (argmin, argmax)
    elif cat == "reduction" and args == ["reg", "valout"]:
        add("auto", fn, "const Vd<T, LMUL>& vd0, T* s0 = nullptr",
            f"return mipp::{fn}(vd0.vd, s0);", trailing=f"decltype(mipp::{fn}(vd0.vd, s0))")
        if is_maskzable:
            add("auto", fn, "const Vm<T, LMUL>& vm0, const Vd<T, LMUL>& vd0, T* s0 = nullptr",
                f"return mipp::{fn}<V, T, LMUL>(vm0.vm, vd0.vd, s0);", variant="Z",
                trailing=f"decltype(mipp::{fn}<V, T, LMUL>(vm0.vm, vd0.vd, s0))")

    # Category 6: Comparisons (cmpeq, cmplt, ...) -> return Vm
    elif fn in operators_order:
        op = operators_order[fn]["operation"]
        add("Vm<T, LMUL>", fn, "const Vd<T, LMUL>& vd0, const Vd<T, LMUL>& vd1",
            f"return Vm<T, LMUL>(mipp::{fn}(vd0.vd, vd1.vd));")
        if is_maskzable:
            add("Vm<T, LMUL>", fn, "const Vm<T, LMUL>& vm0, const Vd<T, LMUL>& vd0, const Vd<T, LMUL>& vd1",
                f"return Vm<T, LMUL>(mipp::{fn}<V, T, LMUL>(vm0.vm, vd0.vd, vd1.vd));", variant="Z")
        add("Vm<T, LMUL>", f"operator{op}", "const Vd<T, LMUL>& vd0, const Vd<T, LMUL>& vd1",
            f"return mipp::{fn}(vd0, vd1);")
        # the scalar goes through Vd(T), backed by set1
        add("Vm<T, LMUL>", f"operator{op}", "const Vd<T, LMUL>& vd0, const T val",
            f"return vd0 {op} Vd<T, LMUL>(val);", requires=("set1",))
        add("Vm<T, LMUL>", f"operator{op}", "const T val, const Vd<T, LMUL>& vd1",
            f"return Vd<T, LMUL>(val) {op} vd1;", requires=("set1",))

    # Category 7: Conversions & reinterprets
    elif fn == "tovd":
        add("Vd<T, LMUL>", "tovd", "const Vm<T, LMUL>& vm0",
            "return Vd<T, LMUL>(mipp::tovd(vm0.vm));")
    elif fn == "tovm" or (p["ret"]["type"] == "msk" and args == ["reg"] and not is_maskable):  # signbit, isnan...
        add("Vm<T, LMUL>", fn, "const Vd<T, LMUL>& vd0",
            f"return Vm<T, LMUL>(mipp::{fn}(vd0.vd));")
    elif fn in ("cast", "cast_k"):
        cls, mem = ("Vm", "vm") if fn == "cast_k" else ("Vd", "vd")
        types_map = [
            ("double", "float64"),
            ("float", "float32"),
            ("int64_t", "int64"),
            ("uint64_t", "uint64"),
            ("int32_t", "int32"),
            ("uint32_t", "uint32"),
            ("int16_t", "int16"),
            ("uint16_t", "uint16"),
            ("int8_t", "int8"),
            ("uint8_t", "uint8"),
        ]
        helper = Helper(f"cast_{mem}_helper", "typename T_DST", [
            (c_t, "typename T_SRC, int LMUL", f"{cls}<{c_t}, LMUL>", f"const {cls}<T_SRC, LMUL>& {mem}0",
             f"return {cls}<{c_t}, LMUL>(mipp::cast_{f_suffix}({mem}0.{mem}));")
            for c_t, f_suffix in types_map])
        decls.append(helper)
        add(f"{cls}<T_DST, LMUL>", "cast", f"const {cls}<T_SRC, LMUL>& {mem}0",
            f"return details::{_HELPER}<T_DST>::apply({mem}0);",
            tparams=("typename T_DST", "typename T_SRC", "int LMUL = 1"), helper=helper)
    elif fn in ("cvt", "cvtceil", "cvtfloor", "cvtround", "cvtroundeven", "wpadd"):
        # cvt<T_DST>(vd0), and the conversions with a rounding (floating-point -> integer of the same size only)
        types_map = [
            ("double", "float64"),
            ("float", "float32"),
            ("int64_t", "int64"),
            ("uint64_t", "uint64"),
            ("int32_t", "int32"),
            ("uint32_t", "uint32"),
            ("int16_t", "int16"),
            ("uint16_t", "uint16"),
            ("int8_t", "int8"),
            ("uint8_t", "uint8"),
        ]
        if fn == "wpadd":
            # the sums of the neighbors: integers twice as wide as the source
            types_map = [t for t in types_map if t[1] in ("int64", "uint64", "int32", "uint32", "int16", "uint16")]
        elif fn != "cvt":
            types_map = [t for t in types_map if t[1] in ("int64", "uint64", "int32", "uint32")]
        helper = Helper(f"{fn}_vd_helper", "typename T_DST", [
            (c_t, "typename T_SRC, int LMUL", f"Vd<{c_t}, LMUL>", "const Vd<T_SRC, LMUL>& vd0",
             f"return Vd<{c_t}, LMUL>(mipp::{fn}_{f_suffix}(vd0.vd));")
            for c_t, f_suffix in types_map])
        decls.append(helper)
        add("Vd<T_DST, LMUL>", fn, "const Vd<T_SRC, LMUL>& vd0",
            f"return details::{_HELPER}<T_DST>::apply(vd0);",
            tparams=("typename T_DST", "typename T_SRC", "int LMUL = 1"), helper=helper)
    elif fn == "wcvt":
        types_map = [
            ("double", "float64"),
            ("int64_t", "int64"),
            ("uint64_t", "uint64"),
            ("int32_t", "int32"),
            ("uint32_t", "uint32"),
            ("int16_t", "int16"),
            ("uint16_t", "uint16"),
        ]
        helper = Helper("wcvt_vd_helper", "typename T_DST", [
            (c_t, "typename T_SRC, int LMUL", f"Vd<{c_t}, details::lmul_up(LMUL)>", "const Vd<T_SRC, LMUL>& vd0",
             f"return Vd<{c_t}, details::lmul_up(LMUL)>(mipp::wcvt_{f_suffix}(vd0.vd));")
            for c_t, f_suffix in types_map])
        decls.append(helper)
        add("Vd<T_DST, details::lmul_up(LMUL)>", "wcvt", "const Vd<T_SRC, LMUL>& vd0",
            f"return details::{_HELPER}<T_DST>::apply(vd0);",
            tparams=("typename T_DST", "typename T_SRC", "int LMUL = 1"), helper=helper)
    elif fn in ("dot2", "dot4", "dot4us"):
        # an accumulator of 32-bit lanes and two registers of 16 / 8-bit lanes of the same size (same LMUL): one
        # overload per pair of types, the C++ function is mipp::<fn>_<type of the accumulator>
        pairs = {"dot2": [("int16_t", "int16_t", "int32_t", "int32"), ("uint16_t", "uint16_t", "uint32_t", "uint32")],
                 "dot4": [("int8_t", "int8_t", "int32_t", "int32"), ("uint8_t", "uint8_t", "uint32_t", "uint32")],
                 "dot4us": [("uint8_t", "int8_t", "int32_t", "int32")]}[fn]
        for c_a, c_b, c_acc, f_suffix in pairs:
            typed = f"const Vd<{c_acc}, LMUL>& vd0, const Vd<{c_a}, LMUL>& vd1, const Vd<{c_b}, LMUL>& vd2"
            add(f"Vd<{c_acc}, LMUL>", fn, typed,
                f"return Vd<{c_acc}, LMUL>(mipp::{fn}_{f_suffix}(vd0.vd, vd1.vd, vd2.vd));",
                tparams=("int LMUL = 1",))
            # masked variants: the mask has the type of the accumulator (one lane of the mask per lane of the result)
            add(f"Vd<{c_acc}, LMUL>", fn, f"const Vm<{c_acc}, LMUL>& vm0, {typed}",
                f"return Vd<{c_acc}, LMUL>(mipp::{fn}_{f_suffix}<V, {c_a}, LMUL>(vm0.vm, vd0.vd, vd1.vd, vd2.vd));",
                variant="M", tparams=("int LMUL = 1",))
            add(f"Vd<{c_acc}, LMUL>", fn, f"const Vm<{c_acc}, LMUL>& vm0, const Vd<{c_acc}, LMUL>& vdsrc, {typed}",
                f"return Vd<{c_acc}, LMUL>(mipp::{fn}_{f_suffix}<V, {c_a}, LMUL>(vm0.vm, vdsrc.vd, vd0.vd, vd1.vd, vd2.vd));",
                variant="S", tparams=("int LMUL = 1",))
    elif fn == "wmul":
        # the type of the result is the one twice as wide as the arguments: deduced, a helper per type of the
        # arguments calls mipp::wmul_<dst>
        types_map = [
            ("float", "double", "float64"),
            ("int32_t", "int64_t", "int64"),
            ("uint32_t", "uint64_t", "uint64"),
            ("int16_t", "int32_t", "int32"),
            ("uint16_t", "uint32_t", "uint32"),
            ("int8_t", "int16_t", "int16"),
            ("uint8_t", "uint16_t", "uint16"),
        ]
        helper = Helper("wmul_vd_helper", "typename T_SRC", [
            (c_src, "int LMUL", f"Vd<{c_dst}, details::lmul_up(LMUL)>",
             f"const Vd<{c_src}, LMUL>& vd0, const Vd<{c_src}, LMUL>& vd1",
             f"return Vd<{c_dst}, details::lmul_up(LMUL)>(mipp::wmul_{f_suffix}(vd0.vd, vd1.vd));")
            for c_src, c_dst, f_suffix in types_map])
        decls.append(helper)
        # C++11: the type of the result is written (no deduction of the return type before C++14)
        add("auto", "wmul", "const Vd<T, LMUL>& vd0, const Vd<T, LMUL>& vd1",
            f"return details::{_HELPER}<T>::apply(vd0, vd1);",
            trailing=f"decltype(details::{_HELPER}<T>::apply(vd0, vd1))", helper=helper)

    elif fn in ("ncvt", "ncvts", "ncvtsrshiftround"):
        # ncvtsrshiftround: the count s0 of the rounding shift as a second argument
        # ncvt (truncating) and ncvts (saturating, integers only): the destination type is a template
        # parameter, dispatched to mipp::<fn>_<dst> by a helper structure
        sarg, scall = (", const int32_t s0", ", s0") if fn == "ncvtsrshiftround" else ("", "")
        types_map = [
            ("float", "float32"),
            ("int32_t", "int32"),
            ("uint32_t", "uint32"),
            ("int16_t", "int16"),
            ("uint16_t", "uint16"),
            ("int8_t", "int8"),
            ("uint8_t", "uint8"),
        ]
        if fn in ("ncvts", "ncvtsrshiftround"):
            types_map = types_map[1:]
        helper = Helper(f"{fn}_vd_helper", "typename T_DST", [
            (c_t, "typename T_SRC, int LMUL", f"Vd<{c_t}, details::lmul_down(LMUL)>",
             f"const Vd<T_SRC, LMUL>& vd0{sarg}",
             f"return Vd<{c_t}, details::lmul_down(LMUL)>(mipp::{fn}_{f_suffix}(vd0.vd{scall}));")
            for c_t, f_suffix in types_map])
        decls.append(helper)
        add("Vd<T_DST, details::lmul_down(LMUL)>", fn, f"const Vd<T_SRC, LMUL>& vd0{sarg}",
            f"return details::{_HELPER}<T_DST>::apply(vd0{scall});",
            tparams=("typename T_DST", "typename T_SRC", "int LMUL = 1"), helper=helper)

    # Category 8: General Register Operations (1-arg, 2-arg, 3-arg, shifts)
    else:
        cnt_reg = 0
        cnt_val = 0
        typed_args = []
        raw_args = []
        for a in p["args"]:
            a_type = a["type"]
            if a_type == "reg":
                arg_name = f"vd{cnt_reg}"
                cnt_reg += 1
                typed_args.append(f"const Vd<T, LMUL>& {arg_name}")
                raw_args.append(f"{arg_name}.vd")
            elif a_type == "val":
                # a count of lanes or of bits (int32_t), or a scalar of the type of the register (insert)
                arg_name = f"s{cnt_val}"
                cnt_val += 1
                typed_args.append(f"const {'T' if a.get('fixeddatatype') is False else 'int32_t'} {arg_name}")
                raw_args.append(arg_name)

        typed_str = ", ".join(typed_args)
        raw_str = ", ".join(raw_args)

        # 1. Free function overload (`cpp_fn`: name in the C++ APIs, `lshift` for `lshift_vs`)
        add("Vd<T, LMUL>", cpp_fn, typed_str,
            f"return Vd<T, LMUL>(mipp::{cpp_fn}({raw_str}));")

        # 2. Masked overloads
        if is_maskable:
            add("Vd<T, LMUL>", cpp_fn, f"const Vm<T, LMUL>& vm0, {typed_str}",
                f"return Vd<T, LMUL>(mipp::{cpp_fn}<V, T, LMUL>(vm0.vm, {raw_str}));", variant="M")
        if is_masksable:
            add("Vd<T, LMUL>", cpp_fn, f"const Vm<T, LMUL>& vm0, const Vd<T, LMUL>& vdsrc, {typed_str}",
                f"return Vd<T, LMUL>(mipp::{cpp_fn}<V, T, LMUL>(vm0.vm, vdsrc.vd, {raw_str}));", variant="S")

        # 3. Operators
        if fn in all_binary_ops and args == ["reg", "reg"]:
            op_info = all_binary_ops[fn]
            op = op_info["operation"]
            op_assign = op_info["option"]

            add("Vd<T, LMUL>", f"operator{op}", "const Vd<T, LMUL>& vd0, const Vd<T, LMUL>& vd1",
                f"return mipp::{fn}(vd0, vd1);")
            add("Vd<T, LMUL>&", f"operator{op_assign}", "Vd<T, LMUL>& vd0, const Vd<T, LMUL>& vd1",
                f"vd0 = vd0 {op} vd1; return vd0;")
            # the scalar goes through Vd(T), backed by set1
            add("Vd<T, LMUL>", f"operator{op}", "const Vd<T, LMUL>& vd0, const T val",
                f"return vd0 {op} Vd<T, LMUL>(val);", requires=("set1",))
            add("Vd<T, LMUL>", f"operator{op}", "const T val, const Vd<T, LMUL>& vd1",
                f"return Vd<T, LMUL>(val) {op} vd1;", requires=("set1",))
            add("Vd<T, LMUL>&", f"operator{op_assign}", "Vd<T, LMUL>& vd0, const T val",
                f"vd0 = vd0 {op} Vd<T, LMUL>(val); return vd0;", requires=("set1",))

        elif fn in ("lshift_vs", "rshift_vs"):
            # same count for every lane: `r << 3`
            op = "<<" if fn == "lshift_vs" else ">>"
            add("Vd<T, LMUL>", f"operator{op}", "const Vd<T, LMUL>& vd0, const int32_t val",
                f"return mipp::{cpp_fn}(vd0, val);")
            add("Vd<T, LMUL>&", f"operator{op}=", "Vd<T, LMUL>& vd0, const int32_t val",
                f"vd0 = vd0 {op} val; return vd0;")

        elif fn in ("lshift", "rshift"):
            # count of each lane in a register: `r << n`
            op = "<<" if fn == "lshift" else ">>"
            add("Vd<T, LMUL>", f"operator{op}", "const Vd<T, LMUL>& vd0, const Vd<T, LMUL>& vd1",
                f"return mipp::{fn}(vd0, vd1);")
            add("Vd<T, LMUL>&", f"operator{op}=", "Vd<T, LMUL>& vd0, const Vd<T, LMUL>& vd1",
                f"vd0 = vd0 {op} vd1; return vd0;")

        elif fn == "neg":
            add("Vd<T, LMUL>", "operator-", "const Vd<T, LMUL>& vd0",
                "return mipp::neg(vd0);")

        elif fn == "notb":
            add("Vd<T, LMUL>", "operator~", "const Vd<T, LMUL>& vd0",
                "return mipp::notb(vd0);")

    # Immediate version (`"imm"` of the registry, see codegen/imm.py): `mipp::slide<3>(a, b)`, the C++ Functional
    # template of the same name on the registers
    if info.get("imm"):
        ret_t = (info.get("cpp_ret") or "T") if p["ret"]["type"] == "val" else "Vd<T, LMUL>"
        typed, raw, cnt = [], [], {"reg": 0, "msk": 0}
        for a in args:  # the registers and masks; the integer argument is the template parameter
            if a in cnt:
                name = ("vd" if a == "reg" else "vm") + str(cnt[a])
                cnt[a] += 1
                typed.append(f"const {'Vd' if a == 'reg' else 'Vm'}<T, LMUL>& {name}")
                raw.append(f"{name}.{'vd' if a == 'reg' else 'vm'}")
        typed, raw = ", ".join(typed), ", ".join(raw)
        call = f"mipp::{cpp_fn}<S>({raw})"
        add(ret_t, cpp_fn, typed,
            f"return {call if p['ret']['type'] == 'val' else ret_t + '(' + call + ')'};",
            tparams=("int S", "typename T", "int LMUL = 1"))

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

