#!/usr/bin/env python3
"""
MIPP API Data Generator (gen_mipp_api_data.py)
Extracts and normalizes metadata from registry_interfaces, funcs_docs, tests_specs,
and per-ISA hardware implementations using candidate_resolver to compute effective
acceleration levels and build a comprehensive vendor intrinsics reverse index.
Exports: docs/assets/data/mipp_api_index.json (cards, filters, search) and
docs/assets/data/mipp_api_details.json (fields only read once a card or a modal
is opened, loaded after the first display).
"""
import sys
import os
import json
import re
import copy
import io
import textwrap

# Fields of a function exported to mipp_api_details.json instead of the index:
# scalar reference (Semantics tab, Algorithm modal) and test specification
# (Verification Specs tab, "Run in Godbolt")
API_DETAIL_FIELDS = ("reference_algo", "reference_algos", "scalar_macros", "test_specs")

# Ensure paths work whether executed from repo root or generator/
base_generator_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, base_generator_dir)
sys.path.insert(1, os.path.join(base_generator_dir, "helpers_headers"))
sys.path.insert(1, os.path.join(base_generator_dir, "simd_ext", "scalar"))

from tools import (
    load_isa_config, all_datatypes, all_datatypes_cart_prod,
    all_datatypes_same_size, all_datatypes_widenning,
    build_func_name, build_func_name_short, build_proto,
    operators_arithm, operators_binary, operators_order
)
from registry import interfaces, categories, scalar_isa, scalar_implems
from gen_mipp_headers import discover_and_sort_isas
from c_generator import resolve_lmul_in_isa, register_all_candidates
from codegen.candidate_resolver import resolve_candidates, render_template
from scalar_gen import gen_c_functions_scalar_one
from input_validation import validate_explorer_isa_config


def clean_latex(latex_str):
    if not latex_str:
        return ""
    # Remove surrounding \text{}, convert common LaTeX patterns to readable pseudo-math
    s = latex_str
    s = re.sub(r'\\text\{([^}]+)\}', r'\1', s)
    s = re.sub(r'\\operatorname\{([^}]+)\}', r'\1', s)
    s = s.replace(r'\_', '_').replace(r'\ ', ' ')
    s = s.replace(r'\sim', '~').replace(r'\&', '&').replace(r'\le', '<=').replace(r'\ge', '>=')
    return s


def clean_code_indentation(s):
    if not s:
        return ""
    s = s.replace('\t', '    ')
    lines = s.splitlines()
    non_empty = [l for l in lines[1:] if l.strip()]
    if len(lines) > 1 and len(lines[0]) - len(lines[0].lstrip()) == 0 and non_empty:
        common_prefix = os.path.commonprefix([l[:len(l) - len(l.lstrip())] for l in non_empty])
        if common_prefix:
            lines = [lines[0]] + [(l[len(common_prefix):] if l.strip() else '') for l in lines[1:]]
            s = '\n'.join(lines)
    return textwrap.dedent(s).strip()


def build_obj_prototype(func, interfaces_dict):
    """
    Generates a representative C++ Object API prototype (e.g. `vd0 + vd1` or `select(vm0, vd0, vd1)`).
    """
    args = interfaces_dict[func]["proto"]["args"]
    ret = interfaces_dict[func]["proto"]["ret"]
    ret_type = "Vm<T,LMUL>" if func.endswith("_k") or ret.get("type") == "msk" else "Vd<T,LMUL>"
    
    # Check operator overloads
    all_binary_ops = {}
    all_binary_ops.update(operators_arithm)
    all_binary_ops.update(operators_binary)
    all_binary_ops.update(operators_order)
    
    if func in all_binary_ops and len(args) == 2:
        sym = all_binary_ops[func]["operation"]
        return f"inline {ret_type} operator {sym} (const Vd<T,LMUL>& vd1) const;"
    elif func == "notb" and len(args) == 1:
        return f"inline {ret_type} operator~ () const;"
    
    # Method invocation on object (first argument is 'this', rest are passed as args)
    method_name = func[:-2] if func.endswith("_k") else func
    if len(args) <= 1:
        return f"inline {ret_type} vd0.{method_name}() const;"
    
    arg_strs = []
    reg_idx = 1
    mask_idx = 0
    for arg in args[1:]:
        atype = arg.get("type", "reg")
        if atype == "reg":
            arg_strs.append(f"const Vd<T,LMUL>& vd{reg_idx}")
            reg_idx += 1
        elif atype == "msk":
            arg_strs.append(f"const Vm<T,LMUL>& vm{mask_idx}")
            mask_idx += 1
        elif atype == "scl":
            arg_strs.append("const T val")
        elif atype == "cst":
            arg_strs.append("const T val")
        elif atype == "ptr":
            arg_strs.append("const T* ptr")
        else:
            arg_strs.append("arg")
            
    return f"inline {ret_type} vd0.{method_name}({', '.join(arg_strs)}) const;"


def extract_required_features(cond, isa_features=None):
    """
    Features of the ISA that a condition requires: the identifiers, in the order of their declaration,
    of the non-locked items whose macro the condition tests (non-negated). Of several tiers only the
    highest one is kept, since it includes the others.
    """
    if not cond or cond in ('0', '1') or not isa_features:
        return []
    mode = isa_features.get("mode")

    def is_tier(item):
        return mode == "hierarchy" or (mode == "mixed" and item.get("type") == "tier")

    found = []
    for item in isa_features.get("items", []):
        define = item.get("define", "")
        if item.get("locked") or not define or define not in cond:
            continue
        if f"!defined({define})" in cond or f"!{define}" in cond:
            continue
        found.append(item)
    tiers = [item for item in found if is_tier(item)]
    return [item["id"] for item in found if not is_tier(item) or item is tiers[-1]]


def format_scalar_proto(code):
    """
    Formats scalar function prototypes without the 'static inline' of the headers: the return type and the
    function name on the first line, and the parameters aligned one per line matching MIPP C styling.
    """
    code = code.strip()
    match = re.match(r"^(?:static\s+)?(?:inline\s+)?([a-zA-Z0-9_]+)\s+([a-zA-Z0-9_]+)\s*\((.*?)\)\s*\{", code, re.DOTALL)
    if not match:
        return re.sub(r"^(?:static\s+)?(?:inline\s+)?", "", code)
    ret_type, func_name, args_str = match.groups()
    body = code[match.end():]
    body = re.sub(r"^[ \t]*//[ \t]*Level[ \t]+\d[^\n]*\r?\n?", "", body, flags=re.MULTILINE)
    args = [a.strip() for a in args_str.split(",") if a.strip()]
    if not args:
        header = f"{ret_type} {func_name}()\n{{"
        return header + body

    parsed_args = []
    for a in args:
        parts = a.rsplit(None, 1)
        if len(parts) == 2:
            parsed_args.append((parts[0], parts[1]))
        else:
            parsed_args.append(("", a))

    max_type_len = max(len(t) for t, n in parsed_args)
    line2_prefix = f"{ret_type} {func_name}("
    indent_spaces = " " * len(line2_prefix)

    formatted_lines = []
    if len(parsed_args) == 1:
        t, n = parsed_args[0]
        formatted_lines.append(f"{line2_prefix}{t} {n})")
    else:
        for i, (t, n) in enumerate(parsed_args):
            aligned_t = t.ljust(max_type_len)
            suffix = ")" if i == len(parsed_args) - 1 else ","
            if i == 0:
                formatted_lines.append(f"{line2_prefix}{aligned_t} {n}{suffix}")
            else:
                formatted_lines.append(f"{indent_spaces}{aligned_t} {n}{suffix}")

    header = "\n".join(formatted_lines) + "\n{"
    return header + body


def _scalar_macro_description(name):
    """English description of a macro of the scalar ISA used in the scalar references, or "" (unknown)."""
    if name == "MIPP_BIT_CAST_1":
        return ("Copies the bits of `*src_ptr` into `*dst_ptr`, a variable of another type of the same size "
                "(`sizeof(*dst_ptr)` bytes): the value is reinterpreted, not converted. This is the portable "
                "way to read the bits of a float as an integer (or the reverse) in C, without the undefined "
                "behavior of a pointer cast (strict aliasing); compilers reduce it to a register move.")
    if name == "MIPP_BIT_CAST_N":
        return ("MIPP_BIT_CAST_1 on `n` consecutive elements: copies the bits of the `n` elements at `src_ptr` "
                "into the `n` elements at `dst_ptr` (`n * sizeof(*dst_ptr)` bytes), e.g. the lanes of a "
                "register into a register of another datatype, bit for bit.")
    m = re.fullmatch(r"MIPP_SCALAR_N_(U?INT|FLOAT)(8|16|32|64)(?:_(M|D)(\d))?", name)
    if m:
        dt = m.group(1).lower() + m.group(2)
        bits = int(m.group(2))
        k = int(m.group(4)) if m.group(4) else 1
        div = m.group(3) == "D"
        if div:
            where, formula = "a half-register (`d2`)", f"`MIPP_SCALAR_SIZE / {bits} / {k}`"
        elif k > 1:
            where, formula = f"a register group of LMUL {k}", f"`MIPP_SCALAR_SIZE / {bits} * {k}`"
        else:
            where, formula = "a register", f"`MIPP_SCALAR_SIZE / {bits}`"
        sizes = (128, 256, 512)
        vals = [size // bits // k if div else size // bits * k for size in sizes]
        return (f"Number of lanes of `{dt}` in {where} of the scalar ISA, the bound of the loops: {formula}, "
                f"where `MIPP_SCALAR_SIZE` is the size of a register in bits (`-DMIPP_SCALAR_SIZE=...`). "
                f"{vals[0]}, {vals[1]} and {vals[2]} lanes for 128, 256 and 512 bits.")
    return ""


def _standard_macros():
    """The limits of <stdint.h> and <float.h> used by the scalar references: description and value."""
    macros = {}
    for bits in (8, 16, 32, 64):
        for name, value, what in ((f"INT{bits}_MIN", -(1 << (bits - 1)), f"Minimum value of `int{bits}_t`"),
                                  (f"INT{bits}_MAX", (1 << (bits - 1)) - 1, f"Maximum value of `int{bits}_t`"),
                                  (f"UINT{bits}_MAX", (1 << bits) - 1, f"Maximum value of `uint{bits}_t`")):
            power = f"-2^{bits - 1}" if value < 0 else (f"2^{bits - 1} - 1" if name.startswith("INT") else f"2^{bits} - 1")
            macros[name] = (f"{what}, from the standard header `<stdint.h>`.",
                            f"#include <stdint.h>\n// {name} == {value} ({power})")
    macros["FLT_MAX"] = ("Largest finite value of `float32_t` (`float`), from the standard header `<float.h>`.",
                         "#include <float.h>\n// FLT_MAX == 0x1.fffffep+127 (about 3.40282347e+38)")
    macros["DBL_MAX"] = ("Largest finite value of `float64_t` (`double`), from the standard header `<float.h>`.",
                         "#include <float.h>\n// DBL_MAX == 0x1.fffffffffffffp+1023 (about 1.7976931348623157e+308)")
    return {name: {"name": name, "signature": name, "description": desc, "definition": definition, "body": ""}
            for name, (desc, definition) in macros.items()}


def extract_scalar_macros(common_h_path):
    """
    Macros of the scalar references (tooltips of the API Explorer): the #define of the generated
    scalar common.h (MIPP_BIT_CAST_1, MIPP_SCALAR_N_<TYPE>...), with their text as in the header
    and an English description, and the limits of <stdint.h> / <float.h>. A macro defined more than
    once (MIPP_SCALAR_SIZE, per architecture) is left out: it has no single definition.
    """
    macros = _standard_macros()
    if not os.path.exists(common_h_path):
        print(f"Warning: {common_h_path} not found (headers not generated?): no tooltip for the MIPP macros "
              "of the scalar references.", file=sys.stderr)
        return macros

    with open(common_h_path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()

    defined = {}
    i = 0
    while i < len(lines):
        if re.match(r"^\s*#\s*define\b", lines[i]):
            raw = [lines[i].strip()]
            while raw[-1].endswith("\\") and i + 1 < len(lines):
                i += 1
                raw.append("\t" + lines[i].strip())
            m = re.match(r"^#\s*define\s+([A-Za-z0-9_]+)(\([^)]*\))?", raw[0])
            if m:
                defined.setdefault(m.group(1), []).append((m.group(1) + (m.group(2) or ""), "\n".join(raw)))
        i += 1

    for name, defs in defined.items():
        if len(defs) != 1 or name.endswith("_H_") or name.endswith("_TYPEDEFS_"):
            continue
        sig, definition = defs[0]
        macros[name] = {
            "name": name,
            "signature": sig,
            "description": _scalar_macro_description(name),
            "definition": definition,
            "body": re.sub(r"^#\s*define\s+" + re.escape(sig) + r"\s*", "", definition.replace("\\\n\t", " ")).strip(),
        }
    return macros


def scalar_macros_used(ref_algos, catalog):
    """
    Names of the macros of `catalog` that the scalar references of a function use (outside of the
    comments). The definitions are written once, in the index ("scalar_macros"): data.js gives each
    entry the ones it names.
    """
    code = "\n".join(re.sub(r"//[^\n]*|/\*[\s\S]*?\*/", "", c) for c in _strings_of(ref_algos))
    used = set(re.findall(r"\b[A-Z_][A-Z0-9_]*\b", code))
    unknown = sorted(n for n in used if n.startswith("MIPP_") and n not in catalog)
    if unknown:
        print("Warning: macros of the scalar references without a definition for the tooltips: "
              + ", ".join(unknown), file=sys.stderr)
    return sorted(n for n in used if n in catalog)


def _strings_of(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings_of(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings_of(v)


def extract_scalar_reference_algos(func, dtypes, mask_flags):
    """
    Extracts C scalar reference implementations for all supported LMULs, datatypes, and mask variants.
    Returns a nested dict: { lmul_str: { dt: { "unmasked": code, "maskm": code, "maskz": code, "masks": code } } }
    """
    algos_by_lmul = {}
    if func not in scalar_implems:
        return algos_by_lmul

    mask_variants_to_extract = ["no_mask"]
    if mask_flags.get("maskm"):
        mask_variants_to_extract.append("maskm")
    if mask_flags.get("maskz"):
        mask_variants_to_extract.append("maskz")
    if mask_flags.get("masks"):
        mask_variants_to_extract.append("masks")

    # MIPP LMUL options to generate: 1 (lmul=0 in gen_c, or m1 for the functions that change the LMUL), 2, 4, 8, -2
    from gen_mipp_docs import lmuls_of, scalar_ref_lmul
    defined_lmuls = lmuls_of(func)
    lmul_map = {
        "1": 0,
        "2": 2,
        "4": 4,
        "8": 8,
        "-2": -2
    }

    for lmul_key, lmul_val in lmul_map.items():
        if int(lmul_key) not in defined_lmuls:
            # the function does not exist for this LMUL (e.g. wcvt from m8): nothing to show
            algos_by_lmul[lmul_key] = {}
            continue
        if lmul_key == "1":
            lmul_val = scalar_ref_lmul(func)
        algos_by_lmul[lmul_key] = {}
        for dt in dtypes:
            dt_par = dt.split(",")[0]
            matching_ff = None
            for ff in scalar_implems[func]:
                ff_dts = ff.get("datatypes", [])
                if not ff_dts or dt in ff_dts or dt_par in ff_dts:
                    matching_ff = ff
                    break
            if not matching_ff:
                matching_ff = scalar_implems[func][0]

            algos_by_lmul[lmul_key][dt] = {}
            for mvariant in mask_variants_to_extract:
                variant_key = "unmasked" if mvariant == "no_mask" else mvariant
                try:
                    ff_copy = copy.copy(matching_ff)
                    ff_copy["variants"] = [mvariant]
                    buf = io.StringIO()
                    gen_c_functions_scalar_one(scalar_isa, buf, interfaces, func, ff_copy, dt, lmul=lmul_val)
                    code = buf.getvalue().strip()
                    code = re.sub(r'\binline\s+', '', code)
                    code = format_scalar_proto(code)
                    algos_by_lmul[lmul_key][dt][variant_key] = code
                except Exception:
                    pass
    return algos_by_lmul


def explorer_test_specs(spec):
    """Test properties of a function for the "Verification Specs" tab (see helpers_docs/test_specs.py)."""
    from helpers_docs.test_specs import inputs_cell
    if spec is None:
        return {}
    variants = {}
    for key, v in spec["variants"].items():
        variants[key] = {
            "mask_pattern": v["mask_pattern"],
            "mask_text": v["mask_text"],
            "rows": [{"datatype": r["datatype"], "inputs": inputs_cell(r), "comparison": r["comparison"],
                      "exact": r["exact"], "ranges": r["ranges"]} for r in v["rows"]],
        }
    return {"variants": variants, "notes": spec["notes"], "special_values": spec["special_values"]}


def build_code_snippets(func, category, spec_info):
    """
    Generates minimal, self-contained reproducible code snippets for C99 and C++.
    """
    args = interfaces[func]["proto"]["args"]
    n_args = len(args)
    
    # C++ functional snippet
    cpp_lines = [
        "#include <iostream>",
        "#include <mipp.h>",
        "",
        "int main() {",
        "    // 1. Initialize vector registers",
        "    mipp::reg vd0 = mipp::set1<float>(1.5f);"
    ]
    call_args = ["vd0"]
    if n_args >= 2:
        if args[1].get("type") == "msk":
            cpp_lines.append("    mipp::msk vm0 = mipp::set0<float>();")
            call_args.append("vm0")
        else:
            cpp_lines.append("    mipp::reg vd1 = mipp::set1<float>(2.5f);")
            call_args.append("vd1")
    if n_args >= 3:
        if args[2].get("type") == "msk":
            cpp_lines.append("    mipp::msk vm0 = mipp::set0<float>();")
            call_args.append("vm0")
        else:
            cpp_lines.append("    mipp::reg vd2 = mipp::set1<float>(0.5f);")
            call_args.append("vd2")
            
    cpp_name = func[:-2] if func.endswith("_k") else func
    cpp_lines.append("")
    cpp_lines.append("    // 2. Execute MIPP operation")
    cpp_lines.append(f"    auto res = mipp::{cpp_name}({', '.join(call_args)});")
    cpp_lines.append("")
    cpp_lines.append("    // 3. Inspect results")
    cpp_lines.append("    std::cout << \"Vector elements count: \" << mipp::N<float>() << std::endl;")
    cpp_lines.append("    return 0;")
    cpp_lines.append("}")
    
    # C99 snippet
    c99_lines = [
        "#include <stdio.h>",
        "#include <mipp.h>",
        "",
        "int main(void) {",
        "    // 1. Initialize C99 vector registers",
        "    vd_float32_m1_t vd0 = mipp_set1_float32_m1(1.5f);"
    ]
    c_args = ["vd0"]
    if n_args >= 2:
        if args[1].get("type") == "msk":
            c99_lines.append("    vm_float32_m1_t vm0 = mipp_set0_float32_m1();")
            c_args.append("vm0")
        else:
            c99_lines.append("    vd_float32_m1_t vd1 = mipp_set1_float32_m1(2.5f);")
            c_args.append("vd1")
    if n_args >= 3:
        if args[2].get("type") == "msk":
            c99_lines.append("    vm_float32_m1_t vm0 = mipp_set0_float32_m1();")
            c_args.append("vm0")
        else:
            c99_lines.append("    vd_float32_m1_t vd2 = mipp_set1_float32_m1(0.5f);")
            c_args.append("vd2")
            
    c99_lines.append("")
    c99_lines.append("    // 2. Execute C99 MIPP function")
    c99_lines.append(f"    vd_float32_m1_t res = mipp_{func}_float32_m1({', '.join(c_args)});")
    c99_lines.append("")
    c99_lines.append("    // 3. Inspect first element")
    c99_lines.append("    printf(\"First vector element: %f\\n\", mipp_get_float32_m1(res, 0));")
    c99_lines.append("    return 0;")
    c99_lines.append("}")
    
    return {
        "cpp": "\n".join(cpp_lines),
        "c99": "\n".join(c99_lines)
    }


def build_isas_metadata(base_generator_dir, isas_dict):
    """
    Builds comprehensive metadata for all target ISAs (including scalar),
    including display names, vector sizes, header includes, compiler settings,
    feature switches, and hardware register/mask types per datatype.
    """
    # 1. Load and validate explorer configuration for each discovered ISA
    explorer_confs = {}
    for isa_name in isas_dict.keys():
        explorer_path = os.path.join(base_generator_dir, "simd_ext", isa_name, f"{isa_name}_explorer.json")
        exp_conf = {}
        if os.path.exists(explorer_path):
            with open(explorer_path, "r", encoding="utf-8") as f:
                exp_conf = json.load(f)
            validate_explorer_isa_config(exp_conf, explorer_path)
        explorer_confs[isa_name] = exp_conf

    # 2. Sort ISAs by explorer 'order' attribute (default to 999 if unspecified)
    sorted_isa_names = sorted(isas_dict.keys(), key=lambda name: explorer_confs.get(name, {}).get("order", 999))

    isas_meta = {}
    for isa_name in sorted_isa_names:
        conf = isas_dict[isa_name]
        is_scl = (isa_name == "scalar") or conf.get("is_scalar", False)
        explorer_conf = explorer_confs.get(isa_name, {})

        # Headers extraction: explorer config override or extracted from header_template
        headers = explorer_conf.get("headers")
        if not headers:
            headers = []
            for line in conf.get("header_template", []):
                m = re.search(r'#include\s*(<[^>]+>)', line)
                if m:
                    headers.append(m.group(1))

        # Datatypes (hardware reg and msk types)
        dts_conf = conf.get("datatypes", {})
        hw_lmul_list = conf.get("hw_lmul", [1]) if conf.get("hw_lmul") else [1]
        resolved_dts = {}
        for dt_name, dt_val in dts_conf.items():
            raw_reg = dt_val.get("reg", "")
            raw_msk = dt_val.get("msk", "")
            to_ptr = dt_val.get("to_ptr", f"{dt_name}_t")
            vars_dict = dt_val.get("variables", {})
            lsuffix_map = dt_val.get("lsuffix", vars_dict.get("lsuffix", {}))
            eew_map = dt_val.get("eew_emul", vars_dict.get("eew_emul", {}))
            width_val = dt_val.get("width", vars_dict.get("width", "32"))

            reg_by_lmul = {}
            msk_by_lmul = {}
            for lmul_val in hw_lmul_list:
                lmul_key = str(lmul_val)
                lsuff = lsuffix_map.get(lmul_key, f"m{lmul_val}" if lmul_val > 0 else f"mf{abs(lmul_val)}")
                r_type = raw_reg.replace("{lsuffix}", lsuff)
                eew = eew_map.get(lmul_key, width_val)
                m_type = raw_msk.replace("{eew_emul}", str(eew))
                reg_by_lmul[lmul_key] = r_type
                msk_by_lmul[lmul_key] = m_type

            # Base reg and msk (m1 or default)
            base_reg = reg_by_lmul.get("1", raw_reg.replace("{lsuffix}", "m1"))
            base_msk = msk_by_lmul.get("1", raw_msk.replace("{eew_emul}", str(width_val)))

            resolved_dts[dt_name] = {
                "reg": base_reg,
                "msk": base_msk,
                "to_ptr": to_ptr,
                "reg_by_lmul": reg_by_lmul,
                "msk_by_lmul": msk_by_lmul
            }

        # Scalable architecture detection: scalable if 'size' is missing, a list/set, or "scalable"
        raw_size = conf.get("size")
        if is_scl:
            vec_size = None
        elif raw_size is None or isinstance(raw_size, (list, set, tuple)) or raw_size == "scalable":
            vec_size = "scalable"
        else:
            try:
                vec_size = int(raw_size)
            except Exception:
                vec_size = raw_size

        isa_entry = {
            "id": isa_name,
            "name": isa_name,
            "label": explorer_conf.get("display_name", isa_name.upper()),
            "order": explorer_conf.get("order", 999),
            "is_scalar": is_scl,
            "vector_size_bits": vec_size,
            "define": conf.get("define", ""),
            "sub_isa": conf.get("sub_isa", None),
            "headers": headers,
            "features": explorer_conf.get("features", { "mode": "none", "items": [] }),
            "compiler": explorer_conf.get("compiler", {}),
            "ignored_intrinsics": explorer_conf.get("ignored_intrinsics", []),
            "buffer_sizes": [64, 128, 256, 512, 1024, 2048] if is_scl else [],
            "hw_lmul": hw_lmul_list,
            "sw_lmul": conf.get("sw_lmul", []),
            "datatypes": resolved_dts
        }
        if "layout" in conf:
            isa_entry["layout"] = conf["layout"]
        isas_meta[isa_name] = isa_entry
    return isas_meta


def build_datatypes_metadata():
    """
    Builds complete metadata for all MIPP datatypes dynamically from datatypes.py and tools.py.
    """
    from tools import datatypes as tools_dt
    from datatypes import all_datatypes, all_float, all_int, all_uint, cfloat, cuint

    res = {}
    for dt_name in all_datatypes:
        dt_info = tools_dt.get(dt_name, {})
        cat = dt_info.get("category")
        bits = dt_info.get("n_bits", 32)
        is_flt = (cat == cfloat)
        signed = (cat != cuint)

        if dt_name in all_float:
            c_type = "double" if bits == 64 else "float"
            suffix = "pd" if bits == 64 else "ps"
            group = "floats"
        elif dt_name in all_int:
            c_type = f"int{bits}_t"
            suffix = f"epi{bits}"
            group = "signed"
        else:
            c_type = f"uint{bits}_t"
            suffix = f"epi{bits}"
            group = "unsigned"

        res[dt_name] = {
            "id": dt_name,
            "label": dt_name,
            "group": group,
            "bits": bits,
            "is_float": is_flt,
            "signed": signed,
            "c_type": c_type,
            "uint_type": f"uint{bits}_t",
            "suffix": suffix
        }
    return res


def build_datatype_groups_metadata():
    """
    Builds datatype groups metadata dynamically from datatypes.py.
    """
    from datatypes import all_float, all_int, all_uint
    return {
        "floats": {
            "id": "floats",
            "label": "Floats",
            "types": list(all_float)
        },
        "signed": {
            "id": "signed",
            "label": "Signed",
            "types": list(all_int)
        },
        "unsigned": {
            "id": "unsigned",
            "label": "Unsigned",
            "types": list(all_uint)
        }
    }


def build_mask_modes_metadata():
    """
    Builds mask modes metadata supported across MIPP.
    """
    return {
        "unmasked": {
            "id": "unmasked",
            "label": "unmasked",
            "badge_class": "mask-unmasked",
            "description": "Unpredicated standard vector operation",
            "obj_support": True
        },
        "maskm": {
            "id": "maskm",
            "label": "maskm",
            "badge_class": "mask-maskm",
            "description": "Merge-masked: inactive lanes keep the first operand",
            "obj_support": True
        },
        "maskz": {
            "id": "maskz",
            "label": "maskz",
            "badge_class": "mask-maskz",
            "description": "Predicated execution with zeroing for false lanes",
            "obj_support": True
        },
        "masks": {
            "id": "masks",
            "label": "masks",
            "badge_class": "mask-masks",
            "description": "Predicated execution with explicit fallback source register",
            "obj_support": True
        }
    }


def build_levels_metadata():
    """
    Builds metadata for MIPP implementation levels (L0 to L3).
    """
    return {
        "0": { "name": "Native Hardware", "description": "Direct 1:1 hardware vector instruction mapping" },
        "1": { "name": "Dedicated Emulation", "description": "Target-specific multi-instruction sequence" },
        "2": { "name": "Generic Emulation", "description": "Algorithmic composition using portable MIPP primitives" },
        "3": { "name": "Scalar Fallback", "description": "Sequential element-by-element fallback" }
    }


UTILITIES_CATEGORY = "utilities"
UTILITY_APIS = ("c99", "cpp", "obj")


def build_utility_entries(datatypes, registry_names):
    """
    Entries of the utilities (registry_utilities.json): name, label, description, signatures and
    header of each API, link to the user documentation. Every datatype, so that the datatype
    filter only hides them when it hides everything.
    """
    path = os.path.join(base_generator_dir, "helpers_headers", "registry_utilities.json")
    with open(path, "r", encoding="utf-8") as f:
        utilities = json.load(f)["utilities"]
    entries = []
    for u in utilities:
        if u["name"] in registry_names:
            raise ValueError(f"registry_utilities.json: '{u['name']}' is also a function of the registry")
        apis = {api: u["apis"].get(api, []) for api in UTILITY_APIS}
        if not any(apis.values()):
            raise ValueError(f"registry_utilities.json: '{u['name']}' has no signature")
        page, _, anchor = u["doc"].partition("#")
        if not os.path.exists(os.path.join(base_generator_dir, "..", "docs", page)):
            raise ValueError(f"registry_utilities.json: '{u['name']}': no page docs/{page}")
        entries.append({
            "name": u["name"],
            "kind": "utility",
            "label": u.get("label", u["name"]),
            "category": UTILITIES_CATEGORY,
            "description": u["description"],
            "datatypes": datatypes,
            "variants": ["u"],
            "utility": {"apis": apis, "headers": u.get("headers", {})},
            # first C signature: indexed by the search like the C names of the registry functions
            "prototypes": {"c99": apis["c99"][0] if apis["c99"] else ""},
            # mkdocs: docs/user/x.md is served at user/x/, the Explorer at explorer/
            "doc_url": "../" + page[:-len(".md")] + "/" + (f"#{anchor}" if anchor else ""),
        })
    return entries


def generate_mipp_api_data(project_root=None):
    """
    Main extraction pipeline: merges metadata from registry, candidate solver,
    docs, and tests to produce the complete MIPP API Index dataset.
    """
    if project_root is None:
        project_root = os.path.dirname(base_generator_dir)

    from gen_mipp_docs import SpecFuncInfo, match_args_type_cpp, lmuls_of, imm_info, FORM_GROUPS, page_of
    from codegen.ldiv_mask import compute_changing_levels, changing_bodies, clear_changing_bodies

    # 1. Discover all target ISAs
    isas_dict, implems_dict_raw, sorted_names = discover_and_sort_isas(base_generator_dir)

    # Build top-level metadata dictionaries (sorted by explorer 'order')
    isas_meta = build_isas_metadata(base_generator_dir, isas_dict)
    target_isas = [name for name in isas_meta.keys() if name != "scalar"]
    datatypes_meta = build_datatypes_metadata()
    datatype_groups_meta = build_datatype_groups_metadata()
    mask_modes_meta = build_mask_modes_metadata()
    levels_meta = build_levels_metadata()

    # 2. Load Docs and Test Metadata
    funcs_docs_path = os.path.join(base_generator_dir, "helpers_headers", "funcs_docs.json")
    funcs_docs = {}
    if os.path.exists(funcs_docs_path):
        with open(funcs_docs_path, "r", encoding="utf-8") as f:
            funcs_docs = json.load(f)
    # scalar forms without an entry of their own: the description and the formula of their base
    import forms
    from registry import _raw_interfaces, form_functions
    forms.expand_docs(funcs_docs, _raw_interfaces, form_functions)

    # Test properties, resolved with the test generator (same source as the Function Support pages)
    from helpers_docs.test_specs import resolve_all
    resolved_specs = resolve_all(os.path.dirname(base_generator_dir), list(interfaces))

    # Collect ISA hardware LMUL metadata
    isa_metadata = {}
    for isa_name in target_isas:
        try:
            isa_conf = isas_dict[isa_name]
            hw_l = [int(x) for x in isa_conf.get("hw_lmul", [1])]
            if 1 not in hw_l and len(hw_l) == 0:
                hw_l = [1]
            sw_l = [int(x) for x in isa_conf.get("sw_lmul", [])]
        except Exception:
            hw_l = [1]
            sw_l = []
        isa_metadata[isa_name] = {
            "hw_lmul": hw_l,
            "sw_lmul": sw_l
        }

    # 3. Solve Candidates & Resolve Effective Levels per ISA across all hardware LMULs
    print(f"[gen_mipp_api_data] Resolving candidates for ISAs: {', '.join(target_isas)}...")
    isa_solved_map = {}
    for isa_name in target_isas:
        native_impl, emu_impl = implems_dict_raw[isa_name]
        isa_conf = isas_dict[isa_name]
        hw_lmuls = isa_metadata[isa_name]["hw_lmul"]
        isa_solved_map[isa_name] = {}
        for lm in hw_lmuls:
            lm_str = str(lm) if lm != 1 else "0"
            resolved_isa = resolve_lmul_in_isa(isa_conf, lm_str)
            resolved_isa["candidates"] = []
            copy_interfaces = copy.deepcopy(interfaces)
            register_all_candidates(resolved_isa, copy_interfaces, native_impl, emu_impl, lmul=lm)
            resolved_map = resolve_candidates(resolved_isa, copy_interfaces, lmul=lm)
            isa_solved_map[isa_name][lm] = (resolved_isa, resolved_map)

    # Levels of the functions that change the LMUL (lo, hi, combine, wcvt, ncvt): given by the
    # half-vector templates of the ISA, which the candidates above do not know
    changing_levels_by_isa = {}
    changing_bodies_by_isa = {}
    for isa_name in target_isas:
        base_isa = isa_solved_map[isa_name].get(1, list(isa_solved_map[isa_name].values())[0])[0]
        changing_levels_by_isa[isa_name] = compute_changing_levels(base_isa, interfaces)
        # the bodies with the descriptor of the headers (the one of base_isa has the names of LMUL 1: the bodies from
        # LMUL 1 to 2 of RVV would call the intrinsics of LMUL 1)
        clear_changing_bodies(isa_name)
        compute_changing_levels(isas_dict[isa_name], interfaces)
        changing_bodies_by_isa[isa_name] = changing_bodies(isa_name)

    # Dynamically build regex to identify vendor intrinsic calls based on ISA prefixes
    all_prefixes = sorted({conf.get("prefix") for conf in isas_dict.values() if conf.get("prefix")}, key=len, reverse=True)
    prefix_pattern = '|'.join(re.escape(p) for p in all_prefixes)
    intrinsic_call_regex = re.compile(rf'\b((?:{prefix_pattern})[a-zA-Z0-9_]+)\s*\(')

    # Aggregate ignored intrinsics from explorer configurations
    ignored_intrinsics = set()
    for im in isas_meta.values():
        ignored_intrinsics.update(im.get("ignored_intrinsics", []))

    # Macros of the scalar references (tooltips), from the generated scalar common.h
    scalar_macro_catalog = extract_scalar_macros(os.path.join(
        project_root, "include", "mipp", "internal", "simd_ext", "scalar", "c", "common.h"))

    # 4. Process each function of the registry
    # written by helpers_docs/algo_sources.py, exported before this file (gen_mipp_docs.py)
    imm_isas_of = {}
    algo_index = os.path.join(project_root, "docs", "assets", "data", "algo", "index.json")
    if os.path.exists(algo_index):
        with open(algo_index, "r", encoding="utf-8") as f:
            imm_isas_of = json.load(f).get("imm", {})

    api_entries = []

    for func, func_def in interfaces.items():
        # Main category (the page of the function) and all its categories (the filters of the Explorer)
        cat_name = func_def.get("main_category", "arithmetic")
        cat_names = func_def.get("categories") or [cat_name]

        doc_meta = funcs_docs.get(func, {})
        description = doc_meta.get("description", f"MIPP vector primitive {func}.")
        latex = doc_meta.get("latex", "")
        math_semantics = clean_latex(latex) if latex else description

        # Spec helper for prototype rendering
        spec_info = SpecFuncInfo()
        spec_info.gen_spec_func_info(func, interfaces, categories)

        # Variants of the function (short names: u, m, z, s), and the flags used internally below
        variant_set = func_def.get("variants", None)
        func_variants = variant_set.variants() if variant_set else ["u"]
        mask_flags = {
            "unmasked": True,
            "maskm": "m" in func_variants,
            "maskz": "z" in func_variants,
            "masks": "s" in func_variants
        }

        # Collect ISA support, levels, and native instructions
        isa_support = {}
        vendor_intrinsics_reverse_index = set()

        for isa_name in target_isas:
            hw_lmuls = isa_metadata.get(isa_name, {}).get("hw_lmul", [1])
            # Default/base LMUL is 1
            resolved_isa_base, resolved_map_base = isa_solved_map[isa_name].get(1, list(isa_solved_map[isa_name].values())[0])

            by_datatype = {}
            native_instructions = {}
            rendered_code_snippets = {}
            native_instructions_by_lmul = {}
            rendered_code_snippets_by_lmul = {}
            emulation_algorithms = {}
            masked_by_datatype = {"maskm": {}, "maskz": {}, "masks": {}}
            code_snippets_by_mask = {"maskm": {}, "maskz": {}, "masks": {}}
            native_instructions_by_mask = {"maskm": {}, "maskz": {}, "masks": {}}

            # 1. Process all hardware LMULs for native instructions and code snippets
            for lm in hw_lmuls:
                lm_key = str(lm)
                native_instructions_by_lmul[lm_key] = {}
                rendered_code_snippets_by_lmul[lm_key] = {}
                if lm not in isa_solved_map[isa_name]:
                    continue
                res_isa_lm, res_map_lm = isa_solved_map[isa_name][lm]
                for dt in func_def["datatypes"]:
                    dt_par, dt_ret = dt.split(",") if "," in dt else (dt, dt)
                    dt_key = f"{dt_par},{dt_ret}"
                    cands = res_map_lm.get((func, dt_key, None), [])
                    active_cands = [cand for cand, cond in cands if cond != "0"]
                    for cand in active_cands:
                        if cand["level"] == 0 and cand.get("ff") and "template" in cand["ff"]:
                            try:
                                rend = render_template(res_isa_lm, cand["ff"], dt_par, dt_ret, func, lmul=lm)
                                rend_no_comments = re.sub(r'/\*.*?\*/', '', rend, flags=re.DOTALL)
                                rend_no_comments = re.sub(r'//.*', '', rend_no_comments)

                                rend_clean = rend.strip().replace("\n", " ").replace("\t", " ")
                                rend_clean = re.sub(r'\s+', ' ', rend_clean)
                                rendered_code_snippets_by_lmul[lm_key][dt] = rend_clean

                                matches = intrinsic_call_regex.findall(rend_no_comments)
                                for m in matches:
                                    if m not in ignored_intrinsics:
                                        native_instructions_by_lmul[lm_key][dt] = m
                                        vendor_intrinsics_reverse_index.add(m)
                                        break
                            except Exception:
                                pass

            # the functions that change the LMUL (lo, hi, combine, wcvt, ncvt, wmul...): the intrinsics of their
            # half-vector templates of level 0, which the candidates above do not know (reverse lookup)
            for dt in func_def["datatypes"]:
                dt_par, dt_ret = dt.split(",") if "," in dt else (dt, dt)
                for b_lvl, body in changing_bodies_by_isa[isa_name].get((func, f"{dt_par},{dt_ret}"), []):
                    if b_lvl != 0:
                        continue
                    body = re.sub(r'//.*', '', re.sub(r'/\*.*?\*/', '', body, flags=re.DOTALL))
                    found = [m for m in intrinsic_call_regex.findall(body) if m not in ignored_intrinsics]
                    # the reinterpretations (cast, reinterpret, vlmul_trunc / vlmul_ext of RVV) only when they are the
                    # whole body (lo of AVX-512 is a cast): next to another intrinsic, they would only add noise
                    free = re.compile(r"cast|reinterpret|vlmul_(trunc|ext)")
                    useful = [m for m in found if not free.search(m)] or found
                    for m in useful:
                        vendor_intrinsics_reverse_index.add(m)
                        native_instructions_by_lmul.setdefault("1", {}).setdefault(dt, m)

            # Default to LMUL 1 for native_instructions and rendered_code_snippets
            native_instructions = native_instructions_by_lmul.get("1", {})
            rendered_code_snippets = rendered_code_snippets_by_lmul.get("1", {})
            required_features = {}
            fallback_levels = {}

            # 2. Process base LMUL (1) for by_datatype, emulation_algorithms, masked_by_datatype
            for dt in func_def["datatypes"]:
                dt_par, dt_ret = dt.split(",") if "," in dt else (dt, dt)
                dt_key = f"{dt_par},{dt_ret}"

                # Unmasked level
                cands = resolved_map_base.get((func, dt_key, None), [])
                active_cands = [cand for cand, cond in cands if cond != "0"]
                lvl = min([cand["level"] for cand in active_cands], default=3)
                by_datatype[dt] = changing_levels_by_isa[isa_name].get((func, dt_key), lvl)
                lvl = by_datatype[dt]

                # Detect if the candidate of the level (0 or 1: one that names instructions)
                # requires sub-extensions / feature flags (a list: AVX-512VL and AVX-512BW on SSE)
                for cand, cond in cands:
                    if lvl in (0, 1) and cand.get("level") == lvl:
                        feats = extract_required_features(cond, isas_meta.get(isa_name, {}).get("features"))
                        if feats:
                            required_features[dt] = feats
                            for cand_fb, cond_fb in cands:
                                if cand_fb.get("level") != lvl:
                                    fallback_levels[dt] = cand_fb.get("level", 2)
                                    break
                            break

                for cand in active_cands:
                    if cand["level"] in [1, 2] and cand.get("ff") and "template" in cand["ff"]:
                        try:
                            rend = render_template(resolved_isa_base, cand["ff"], dt_par, dt_ret, func, lmul=0)
                            s = rend
                            s = re.sub(r'%vd<[^>]*>%', 'mipp::reg', s)
                            s = re.sub(r'%vm<[^>]*>%', 'mipp::msk', s)
                            s = re.sub(r'%([a-zA-Z0-9_]+)<[^>]*>%', r'mipp::\1', s)
                            s = re.sub(r'%', '', s)
                            s = clean_code_indentation(s)
                            if s and dt not in emulation_algorithms:
                                emulation_algorithms[dt] = s
                        except Exception:
                            pass

                # Masked levels and snippets
                for mkind in ["maskm", "maskz", "masks"]:
                    if mask_flags.get(mkind, False):
                        m_cands = resolved_map_base.get((func, dt_key, mkind), [])
                        m_active = [cand for cand, cond in m_cands if cond != "0"]
                        m_lvl = min([cand["level"] for cand in m_active], default=3)
                        masked_by_datatype[mkind][dt] = m_lvl

                        for cand in m_active:
                            if cand["level"] in [0, 1] and cand.get("ff") and "template" in cand["ff"]:
                                try:
                                    rend = render_template(resolved_isa_base, cand["ff"], dt_par, dt_ret, func, lmul=1)
                                    rend_no_comments = re.sub(r'/\*.*?\*/', '', rend, flags=re.DOTALL)
                                    rend_no_comments = re.sub(r'//.*', '', rend_no_comments)
                                    rend_clean = rend.strip().replace("\n", " ").replace("\t", " ")
                                    rend_clean = re.sub(r'\s+', ' ', rend_clean)
                                    code_snippets_by_mask[mkind][dt] = rend_clean

                                    matches = intrinsic_call_regex.findall(rend_no_comments)
                                    for m in matches:
                                        if m not in ignored_intrinsics:
                                            native_instructions_by_mask[mkind][dt] = m
                                            vendor_intrinsics_reverse_index.add(m)
                                            break
                                    break
                                except Exception:
                                    pass

            # Overall level for this ISA (best level across all supported types)
            overall_level = min(by_datatype.values()) if by_datatype else 3

            isa_support[isa_name] = {
                "overall_level": overall_level,
                "by_datatype": by_datatype,
                "required_features": required_features,
                "fallback_levels": fallback_levels,
                "native_instructions": native_instructions,
                "code_snippets": rendered_code_snippets,
                "native_instructions_by_lmul": native_instructions_by_lmul,
                "code_snippets_by_lmul": rendered_code_snippets_by_lmul,
                "emulation_algorithms": emulation_algorithms,
                "masked_by_datatype": masked_by_datatype,
                "code_snippets_by_mask": code_snippets_by_mask,
                "native_instructions_by_mask": native_instructions_by_mask,
                "hw_lmul": hw_lmuls,
                "sw_lmul": isa_metadata.get(isa_name, {}).get("sw_lmul", [])
            }

        # Prototypes across flavors and LMUL ratios
        try:
            obj_proto = spec_info.func_to_str_obj(1)
        except Exception:
            obj_proto = build_obj_prototype(func, interfaces)

        c99_samples = {}
        cpp_samples = {}
        obj_samples = {}

        mask_variants_list = ["unmasked"]
        if mask_flags.get("maskm"):
            mask_variants_list.append("maskm")
        if mask_flags.get("maskz"):
            mask_variants_list.append("maskz")
        if mask_flags.get("masks"):
            mask_variants_list.append("masks")

        all_known_lmuls = sorted(list({
            lm for im in isas_meta.values()
            for lm in (im.get("hw_lmul", []) + im.get("sw_lmul", []))
            if lm != 0
        } | {1}))

        defined_lmuls = lmuls_of(func)
        for lmul in all_known_lmuls:
            lmul_key = str(lmul)
            c99_samples[lmul_key] = {}
            cpp_samples[lmul_key] = {}
            obj_samples[lmul_key] = {}
            if lmul not in defined_lmuls:
                # the function does not exist for this LMUL (e.g. wcvt from m8, lo from d2)
                continue

            for mvariant in mask_variants_list:
                m_param = None if mvariant == "unmasked" else mvariant
                try:
                    c99_text = spec_info.func_to_str_c(lmul, mask_kind=m_param).strip()
                    c99_lines = [re.sub(r'\binline\s+', '', line) for line in c99_text.splitlines()]
                    c99_samples[lmul_key][mvariant] = c99_lines
                except Exception:
                    c99_samples[lmul_key][mvariant] = []

                try:
                    cpp_text = spec_info.func_to_str_cpp(lmul, mask_kind=m_param).strip()
                    cpp_samples[lmul_key][mvariant] = re.sub(r'\binline\s+', '', cpp_text)
                except Exception:
                    cpp_samples[lmul_key][mvariant] = ""

                try:
                    obj_text = spec_info.func_to_str_obj(lmul, mask_kind=m_param).strip()
                    obj_samples[lmul_key][mvariant] = re.sub(r'\binline\s+', '', obj_text)
                except Exception:
                    obj_samples[lmul_key][mvariant] = ""

        # Test verification specifications
        merged_test_spec = explorer_test_specs(resolved_specs.get(func))

        # Reference algorithms across supported datatypes and mask variants
        ref_algos = extract_scalar_reference_algos(func, func_def["datatypes"], mask_flags)
        scalar_macros = scalar_macros_used(ref_algos, scalar_macro_catalog)
        first_dt = func_def["datatypes"][0] if func_def["datatypes"] else "float32"
        ref_algo_default = ref_algos.get("1", {}).get(first_dt, {}).get("unmasked", "") if ref_algos else ""

        # Scalar ISA support
        scalar_snippets = {}
        if ref_algos and "1" in ref_algos:
            for dt in func_def["datatypes"]:
                scalar_snippets[dt] = ref_algos["1"].get(dt, {}).get("unmasked", "")

        isa_support["scalar"] = {
            "overall_level": 3,
            "by_datatype": { dt: 3 for dt in func_def["datatypes"] },
            "native_instructions": {},
            "code_snippets": scalar_snippets,
            "emulation_algorithms": {},
            "masked_by_datatype": {
                "maskm": { dt: 3 for dt in func_def["datatypes"] } if mask_flags.get("maskm") else {},
                "maskz": { dt: 3 for dt in func_def["datatypes"] } if mask_flags.get("maskz") else {},
                "masks": { dt: 3 for dt in func_def["datatypes"] } if mask_flags.get("masks") else {}
            },
            "code_snippets_by_mask": {
                "maskm": { dt: ref_algos.get("1", {}).get(dt, {}).get("maskm", "") for dt in func_def["datatypes"] } if mask_flags.get("maskm") else {},
                "maskz": { dt: ref_algos.get("1", {}).get(dt, {}).get("maskz", "") for dt in func_def["datatypes"] } if mask_flags.get("maskz") else {},
                "masks": { dt: ref_algos.get("1", {}).get(dt, {}).get("masks", "") for dt in func_def["datatypes"] } if mask_flags.get("masks") else {}
            },
            "native_instructions_by_mask": {"maskm": {}, "maskz": {}, "masks": {}},
            "hw_lmul": [1],
            "sw_lmul": []
        }

        # Reproducible code snippet generator
        snippets = build_code_snippets(func, cat_name, spec_info)

        # Generic traits, derived from the interface (never from the category name)
        proto = func_def["proto"]
        is_memory = any(arg["type"] == "ptr" for arg in proto["args"])
        traits = {
            "memory": is_memory,
            "returns_mask": proto["ret"]["type"] == "msk",
            "reduction": bool(func_def.get("horizontal", False)),
            "changes_datatype": (not is_memory) and any(
                "," in dt and dt.split(",")[0] != dt.split(",")[1] for dt in func_def["datatypes"]),
            "needs_math": bool(re.search(r"\b(exp|log|pow|sin|cos|tan|asin|acos|atan|sinh|cosh|tanh|sqrt)f?\(",
                                         json.dumps([ref_algos, scalar_macros]))),
        }

        # Standardized API object
        entry = {
            "name": func,
            "category": cat_name,
            "categories": cat_names,
            "traits": traits,
            "description": description,
            "latex": latex,
            "math_semantics": math_semantics,
            "datatypes": func_def["datatypes"],
            "variants": func_variants,
            "isa_support": isa_support,
            "vendor_intrinsics_reverse_index": sorted(list(vendor_intrinsics_reverse_index)),
            "prototypes": {
                "c99": (c99_samples.get("1", {}).get("unmasked", [""])[0]
                        if c99_samples.get("1", {}).get("unmasked") else ""),
                "cpp": cpp_samples.get("1", {}).get("unmasked", ""),
                "obj": obj_proto,
                "c99_samples": c99_samples,
                "defined_lmuls": [str(l) for l in defined_lmuls],
                "cpp_samples": cpp_samples,
                "obj_samples": obj_samples
            },
            "reference_algo": ref_algo_default,
            "reference_algos": ref_algos,
            "scalar_macros": scalar_macros,
            "test_specs": merged_test_spec,
            "snippets": snippets,
            "doc_url": f"../funcs_support/{cat_name}/{page_of(func)}.md"
        }
        # integer argument that is often a constant: what the Explorer shows on it, with the
        # ISAs that have a body of their own for an immediate (found in the generated headers)
        imm = imm_info(func)
        if imm:
            entry["imm"] = dict(imm, isas=imm_isas_of.get(func, []))
        # values of the lanes outside of which the function is undefined: refused by the scalar simulator
        if interfaces[func].get("domain"):
            entry["domain"] = interfaces[func]["domain"]

        api_entries.append(entry)

    # Sort entries alphabetically by function name
    api_entries.sort(key=lambda x: x["name"])

    # Scalar forms (`add_vs`, `fmadd_vvs`, `lshift_vs`...): a function and its forms are one
    # card of the Explorer, with a form selector. Each entry gets the list of the forms of its
    # function, {"form": "vv", "name": "add"}, {"form": "vs", "name": "add_vs"}... (the function
    # itself first, written with one `v` per operand), and a form the name of its function
    # (`form_of`) and its own letters (`form`).
    by_name = {e["name"]: e for e in api_entries}
    for base, members in FORM_GROUPS.items():
        group = [{"form": letters, "name": name} for letters, name in members if name in by_name]
        if base not in by_name or len(group) < 2:
            continue
        for member in group:
            by_name[member["name"]]["forms"] = group
            if member["name"] != base:
                by_name[member["name"]]["form_of"] = base
                by_name[member["name"]]["form"] = member["form"]

    # Utilities (category "utilities"): the functions written by hand in helpers_headers/templates/,
    # outside the registry, listed in registry_utilities.json. Their cards only show the signatures
    # in the three APIs and link to the user documentation (kind "utility"; no ISA support, no masks).
    api_entries += build_utility_entries(list(datatypes_meta.keys()), set(by_name))

    # 5. Export JSON to docs/assets/data/: the index, needed for the first display
    # (cards, filters, search), and the details, only read once a card tab or the
    # Algorithm modal is opened: the Explorer loads them after the first display
    output_dir = os.path.join(project_root, "docs", "assets", "data")
    os.makedirs(output_dir, exist_ok=True)
    output_file = os.path.join(output_dir, "mipp_api_index.json")
    details_file = os.path.join(output_dir, "mipp_api_details.json")
    details_payload = {
        e["name"]: {k: e.pop(k) for k in API_DETAIL_FIELDS if k in e}
        for e in api_entries
    }

    export_payload = {
        "isas": isas_meta,
        "datatypes": datatypes_meta,
        "datatype_groups": datatype_groups_meta,
        "mask_modes": mask_modes_meta,
        "levels": levels_meta,
        "categories": list(categories.keys()) + [UTILITIES_CATEGORY],
        # definitions of the macros named by the "scalar_macros" of the details (tooltips)
        "scalar_macros": {n: scalar_macro_catalog[n] for n in sorted(
            {n for d in details_payload.values() for n in d.get("scalar_macros", [])})},
        "primitives": api_entries
    }

    with open(output_file, "w", encoding="utf-8") as f:
        # Compact: the file is only read by the Explorer (about half the size of indent=2)
        json.dump(export_payload, f, separators=(",", ":"), ensure_ascii=False)
    with open(details_file, "w", encoding="utf-8") as f:
        json.dump(details_payload, f, separators=(",", ":"), ensure_ascii=False)

    # Live sync to site/ and active MkDocs livereload temporary cache directories
    import glob, shutil
    data_dirs = [os.path.join(project_root, "site", "assets", "data")]
    data_dirs += glob.glob("/var/folders/*/*/*/mkdocs_*/assets/data") + glob.glob("/tmp/mkdocs_*/assets/data")
    for data_dir in data_dirs:
        if not os.path.isdir(data_dir):
            continue
        for src in (output_file, details_file):
            try:
                shutil.copyfile(src, os.path.join(data_dir, os.path.basename(src)))
            except Exception:
                pass

    file_size_kb = os.path.getsize(output_file) / 1024
    details_size_kb = os.path.getsize(details_file) / 1024
    print(f"[gen_mipp_api_data] Successfully generated {len(api_entries)} functions in {output_file} ({file_size_kb:.1f} KB)"
          f" and {details_file} ({details_size_kb:.1f} KB)")
    return output_file


def export_api_data(project_root=None):
    """
    Public entrypoint called by gen_mipp_docs.py.
    """
    return generate_mipp_api_data(project_root)


if __name__ == "__main__":
    generate_mipp_api_data()
