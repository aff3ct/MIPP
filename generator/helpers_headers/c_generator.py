"""
C Generator Module
Orchestrates the generation of C-style SIMD headers, registry defines, typedefs,
and fallback implementations for each SIMD ISA.
"""
from jinja2 import Template, StrictUndefined
import json
import re
import sys
import os
import copy

# Add the directory containing c_generator.py to path
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))

from tools import *
from include_gen import *
from registry import *

from codegen.emit_helpers import (
    emit_ifdef_begin_and_update_emulated,
    emit_short_format_prologue,
    emit_ifdef_end,
    emit_already_implemented_message,
    emit_ifdef_begin,
    gen_ldiv_defines_sub_isa,
    gen_ldiv_structs_sub_isa,
    gen_ldiv_defines_mask,
    gen_ldiv_structs_mask,
)
from codegen.candidate_resolver import resolve_and_emit_missing_functions
from codegen.lmul_orchestrator import gen_c_lmul, gen_c_lmul1_aliases, gen_c_ldiv, record_lmul1_definition
from codegen.ldiv_mask import gen_c_ldiv_mask
from codegen.sw_lmul import gen_c_sw_lmul
from codegen.ldiv_modes import ldiv_modes, apply_ldiv_mode, mode_guard


def gen_c_vd_align_define(isa_name_upper, file):
    """
    Writes MIPP_<ISA>_VD_ALIGN_BYTE, the alignment of the register types emulated by arrays (struct { T v[N]; }):
    the register size, capped to 8 bytes on 32-bit ARM. There the AAPCS only guarantees an 8-byte aligned stack and
    GCC cannot realign the stack slots of all the temporaries (MAX_SUPPORTED_STACK_ALIGNMENT is 64 bits): a 16-byte
    aligned type returned into such a slot (e.g. a result passed by value) is written by the callee with an
    alignment-checked NEON store (vst1.64 {..}, [r0 :128]) and the program dies with SIGBUS.
    """
    print(f"#if defined(__arm__) && !defined(__aarch64__)", file=file)
    print(f"	#define MIPP_{isa_name_upper}_VD_ALIGN_BYTE ((MIPP_{isa_name_upper}_VD_SIZE_BYTE) > 8 ? 8 : (MIPP_{isa_name_upper}_VD_SIZE_BYTE))", file=file)
    print(f"#else", file=file)
    print(f"	#define MIPP_{isa_name_upper}_VD_ALIGN_BYTE MIPP_{isa_name_upper}_VD_SIZE_BYTE", file=file)
    print(f"#endif", file=file)


def gen_c_defines(isa, file, vla_size=None):
    layout = isa.get("layout", None)
    if layout:
        template_def = layout["defines_template"]
    else:
        template_def = "#define MIPP_{{isa_name_upper}}_N_{{type_category_upper}}{{n_bits}}_{{lsuffix_upper}} {{type_size}}"

    j2_template = Template(template_def, undefined=StrictUndefined)

    # 1. Print VD size defines
    isa_name_upper = isa["name"].upper()
    if layout and "size_symbol" in layout:
        size_symbol = str(vla_size) if vla_size is not None else layout["size_symbol"]
    else:
        size_symbol = str(isa["size"])

    print(f"#define MIPP_{isa_name_upper}_VD_SIZE_BIT {size_symbol}", file=file)
    if not layout or vla_size is None or isinstance(vla_size, str) or isinstance(isa["size"], str):
        print(f"#if MIPP_{isa_name_upper}_VD_SIZE_BIT == 0", file=file)
        print(f"\t#error \"MIPP_{isa_name_upper}_VD_SIZE_BIT can't be null\"", file=file)
        print(f"#endif", file=file)

    if layout and "size_symbol" in layout and (vla_size is None or isinstance(vla_size, str)):
        print(f"#define MIPP_{isa_name_upper}_VD_SIZE_BYTE ({size_symbol}/8)", file=file)
        print(f"#if MIPP_{isa_name_upper}_VD_SIZE_BYTE == 0", file=file)
        print(f"\t#error \"MIPP_{isa_name_upper}_VD_SIZE_BYTE can't be null\"", file=file)
        print(f"#endif", file=file)
    else:
        val = int(vla_size / 8) if (vla_size is not None and not isinstance(vla_size, str)) else int(isa["size"] / 8)
        print(f"#define MIPP_{isa_name_upper}_VD_SIZE_BYTE {val}", file=file)
    gen_c_vd_align_define(isa_name_upper, file)

    # 2. Base N defines
    for dt in isa["datatypes"]:
        n_bits = datatypes[dt]["n_bits"]
        if layout and "size_symbol" in layout and (vla_size is None or isinstance(vla_size, str)):
            type_size = f"{size_symbol}/{n_bits}"
        else:
            type_size = str(int((vla_size if vla_size is not None else isa["size"]) / n_bits))
        
        print(f"#define MIPP_{isa_name_upper}_N_{datatypes[dt]['category'].upper()}{n_bits} {type_size}", file=file)

    # 3. Positive lmuls
    lmuls = [x for x in (isa.get("hw_lmul", [1]) if layout else [1]) + isa.get("sw_lmul", []) if x > 0]
    seen = set()
    lmuls = [x for x in lmuls if not (x in seen or seen.add(x))]
    if 1 in lmuls and "{{lsuffix_upper}}" not in template_def:
        lmuls = [x for x in lmuls if x != 1]

    for lmul in lmuls:
        lsuffix_upper = f"M{lmul}"
        coeff = f"*{lmul}" if lmul > 1 else ""
        for dt in isa["datatypes"]:
            n_bits = datatypes[dt]["n_bits"]
            if layout and "size_symbol" in layout and (vla_size is None or isinstance(vla_size, str)):
                type_size = f"{size_symbol}/{n_bits}{coeff}"
            else:
                type_size = str(int((vla_size if vla_size is not None else isa["size"]) / n_bits * lmul))
            print(j2_template.render(
                isa_name_upper=isa_name_upper,
                vla_size=size_symbol,
                n_bits=n_bits,
                type_size=type_size,
                type_category_upper=datatypes[dt]["category"].upper(),
                lsuffix_upper=lsuffix_upper
            ), file=file)

    # 4. Negative lmuls (ldivs)
    ldivs = [abs(x) for x in isa.get("hw_lmul", []) if x < 0] if layout else []
    for ldiv in ldivs:
        lsuffix_upper = f"D{ldiv}"
        for dt in isa["datatypes"]:
            n_bits = datatypes[dt]["n_bits"]
            if layout and "size_symbol" in layout and (vla_size is None or isinstance(vla_size, str)):
                type_size = f"{size_symbol}/{n_bits}/{ldiv}"
            else:
                type_size = str(int((vla_size if vla_size is not None else isa["size"]) / (n_bits * ldiv)))
            print(j2_template.render(
                isa_name_upper=isa_name_upper,
                vla_size=size_symbol,
                n_bits=n_bits,
                type_size=type_size,
                type_category_upper=datatypes[dt]["category"].upper(),
                lsuffix_upper=lsuffix_upper
            ), file=file)

def gen_c_structures(isa, file, is_scalar=False, vla_size=None, parts=("pos", "ldiv")):
    """
    Register types of the ISA. `parts` selects the LMUL >= 1 types ("pos") and / or the half-vector types ("ldiv"):
    an ISA with several half-vector representations (`ldiv_modes`) writes its half-vector types once per mode, each
    time from the descriptor of the mode (codegen/ldiv_modes.py), under the macro of the mode.
    """
    layout = isa.get("layout", None)
    if not layout:
        if is_scalar:
            vd_tmpl = "typedef struct __attribute__((aligned(MIPP_{{isa_name_upper}}_VD_ALIGN_BYTE))) { {{isa_datatype.reg}} vd[MIPP_{{isa_name_upper}}_N_{{type_category_upper}}{{datatype.n_bits}}]; } vd_{{isa.name}}_{{datatype.category}}{{datatype.n_bits}}_m1_t;"
            vm_tmpl = "typedef struct __attribute__((aligned(MIPP_{{isa_name_upper}}_VD_ALIGN_BYTE))) { {{isa_datatype.msk}} vm[MIPP_{{isa_name_upper}}_N_{{type_category_upper}}{{datatype.n_bits}}]; } vm_{{isa.name}}_{{datatype.category}}{{datatype.n_bits}}_m1_t;"
        else:
            vd_tmpl = "typedef struct { {{ isa_datatype.reg }} vd; } vd_{{ isa.name }}_{{ datatype.category }}{{ datatype.n_bits }}_m1_t;"
            vm_tmpl = "typedef struct { {{ isa_datatype.msk }} vm; } vm_{{ isa.name }}_{{ datatype.category }}{{ datatype.n_bits }}_m1_t;"
        
        layout = {
            "vd_struct_template": vd_tmpl,
            "vm_struct_template": vm_tmpl
        }

    size_symbol = str(vla_size) if vla_size is not None else layout.get("size_symbol", None)

    # 1. Vector typedefs (VLA only)
    if "vector_typedef_template" in layout:
        j2_vector_typedef = Template(layout["vector_typedef_template"], undefined=StrictUndefined)
        for lmul in ([x for x in isa.get("hw_lmul", [1]) if x > 0] if "pos" in parts else []):
            resolved_isa = resolve_lmul_in_isa(isa, lmul)
            lsuffix_mipp = f"m{lmul}"
            lmul_expr = f"*{lmul}" if lmul > 1 else ""
            for dt in resolved_isa["datatypes"]:
                guard = resolved_isa["datatypes"][dt].get("if", None)
                if guard:
                    print(f"#if {guard}", file=file)
                print(j2_vector_typedef.render(
                    isa_datatype=resolved_isa["datatypes"][dt],
                    vla_size=size_symbol,
                    lsuffix_mipp=lsuffix_mipp,
                    lmul_expr=("" if resolved_isa["datatypes"][dt].get("ldiv_vl") else lmul_expr)
                ), file=file)
                if guard:
                    print(f"#endif", file=file)
        for ldiv in ([abs(x) for x in isa.get("hw_lmul", []) if x < 0] if "ldiv" in parts else []):
            resolved_isa = resolve_lmul_in_isa(isa, -ldiv)
            lsuffix_mipp = f"d{ldiv}"
            lmul_expr = f"/{ldiv}"
            for dt in resolved_isa["datatypes"]:
                if "if_lmul" in resolved_isa["datatypes"][dt] and str(-ldiv) in resolved_isa["datatypes"][dt]["if_lmul"]:
                    guard = resolved_isa["datatypes"][dt]["if_lmul"][str(-ldiv)]
                else:
                    guard = resolved_isa["datatypes"][dt].get("if", None)
                if guard == "0":
                    continue
                if guard:
                    print(f"#if {guard}", file=file)
                print(j2_vector_typedef.render(
                    isa_datatype=resolved_isa["datatypes"][dt],
                    vla_size=size_symbol,
                    lsuffix_mipp=lsuffix_mipp,
                    lmul_expr=("" if resolved_isa["datatypes"][dt].get("ldiv_vl") else lmul_expr)
                ), file=file)
                if guard:
                    print(f"#endif", file=file)

    # 2. Mask typedefs (VLA only)
    if "mask_typedef_template" in layout:
        j2_mask_typedef = Template(layout["mask_typedef_template"], undefined=StrictUndefined)
        # A mask typedef may not depend on the datatype (SVE: fixed_m1_bool_t): emit each
        # distinct typedef once, a redefinition being a C11 feature (-Wtypedef-redefinition in C99).
        emitted_mask_typedefs = set()
        for lmul in ([x for x in isa.get("hw_lmul", [1]) if x > 0] if "pos" in parts else []):
            resolved_isa = resolve_lmul_in_isa(isa, lmul)
            lsuffix_mipp = f"m{lmul}"
            lmul_expr = f"*{lmul}" if lmul > 1 else ""
            for dt in resolved_isa["datatypes"]:
                guard = resolved_isa["datatypes"][dt].get("if", None)
                mask_typedef = j2_mask_typedef.render(
                    isa_datatype=resolved_isa["datatypes"][dt],
                    vla_size=size_symbol,
                    lsuffix_mipp=lsuffix_mipp,
                    lmul_expr=("" if resolved_isa["datatypes"][dt].get("ldiv_vl") else lmul_expr),
                    n_bits=datatypes[dt]["n_bits"]
                )
                if (guard, mask_typedef) in emitted_mask_typedefs:
                    continue
                emitted_mask_typedefs.add((guard, mask_typedef))
                if guard:
                    print(f"#if {guard}", file=file)
                print(mask_typedef, file=file)
                if guard:
                    print(f"#endif", file=file)
        for ldiv in ([abs(x) for x in isa.get("hw_lmul", []) if x < 0] if "ldiv" in parts else []):
            resolved_isa = resolve_lmul_in_isa(isa, -ldiv)
            lsuffix_mipp = f"d{ldiv}"
            lmul_expr = f"/{ldiv}"
            for dt in resolved_isa["datatypes"]:
                if "if_lmul" in resolved_isa["datatypes"][dt] and str(-ldiv) in resolved_isa["datatypes"][dt]["if_lmul"]:
                    guard = resolved_isa["datatypes"][dt]["if_lmul"][str(-ldiv)]
                else:
                    guard = resolved_isa["datatypes"][dt].get("if", None)
                if guard == "0":
                    continue
                mask_typedef = j2_mask_typedef.render(
                    isa_datatype=resolved_isa["datatypes"][dt],
                    vla_size=size_symbol,
                    lsuffix_mipp=lsuffix_mipp,
                    lmul_expr=("" if resolved_isa["datatypes"][dt].get("ldiv_vl") else lmul_expr),
                    n_bits=datatypes[dt]["n_bits"]
                )
                if (guard, mask_typedef) in emitted_mask_typedefs:
                    continue
                emitted_mask_typedefs.add((guard, mask_typedef))
                if guard:
                    print(f"#if {guard}", file=file)
                print(mask_typedef, file=file)
                if guard:
                    print(f"#endif", file=file)

    # 3. Vd structs (native or emulated)
    j2_vd_struct = Template(layout["vd_struct_template"], undefined=StrictUndefined)
    hw_lmuls = isa.get("hw_lmul", [])
    if not hw_lmuls:
        hw_lmuls = [1]
    sw_lmuls_pos = [x for x in isa.get("sw_lmul", []) if int(x) > 0 and int(x) not in hw_lmuls]
    
    # Loop over all lmuls (1, 2, 4, 8)
    lmuls_to_gen = sorted(list(set([1] + all_lmul)))
    for lmul in (lmuls_to_gen if "pos" in parts else []):
        lsuffix_mipp = f"m{lmul}"
        if lmul in hw_lmuls:
            # Native implementation using template
            resolved_isa = resolve_lmul_in_isa(isa, lmul)
            for dt in resolved_isa["datatypes"]:
                guard = resolved_isa["datatypes"][dt].get("if", None)
                indent = "\t" if guard else ""
                if guard:
                    print(f"#if {guard}", file=file)
                struct_str = j2_vd_struct.render(
                    isa=resolved_isa,
                    datatype=datatypes[dt],
                    isa_datatype=resolved_isa["datatypes"][dt],
                    vla_size=size_symbol,
                    lsuffix_mipp=lsuffix_mipp,
                    isa_name_upper=resolved_isa["name"].upper(),
                    type_category_upper=datatypes[dt]["category"].upper(),
                )
                print(f"{indent}{struct_str}", file=file)
                
                # The type without suffix is an alias of the LMUL 1 type
                if lmul == 1:
                    print(f"{indent}typedef vd_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_m1_t vd_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_t;", file=file)
                
                if guard:
                    print(f"#else", file=file)
                    c_type = f"{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_t"
                    if lmul == 1:
                        print(f"	typedef struct __attribute__((aligned(MIPP_{isa['name'].upper()}_VD_ALIGN_BYTE))) {{ {c_type} vd[MIPP_{isa['name'].upper()}_N_{datatypes[dt]['category'].upper()}{datatypes[dt]['n_bits']}]; }} vd_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_m1_t;", file=file)
                        print(f"	typedef vd_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_m1_t vd_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_t;", file=file)
                    else:
                        print(f"	typedef struct __attribute__((aligned(MIPP_{isa['name'].upper()}_VD_ALIGN_BYTE))) {{ {c_type} vd[MIPP_{isa['name'].upper()}_N_{datatypes[dt]['category'].upper()}{datatypes[dt]['n_bits']}_M{lmul}]; }} vd_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_{lsuffix_mipp}_t;", file=file)
                    print(f"#endif", file=file)
        elif lmul in sw_lmuls_pos:
            # Emulated pairwise implementation
            lmul_2 = int(lmul / 2)
            for dt in isa["datatypes"]:
                print(f"typedef struct {{ vd_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_m{lmul_2}_t lo, hi; }} vd_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_m{lmul}_t;", file=file)

    # Negative lmuls (ldivs, VLA only)
    for ldiv in ([abs(x) for x in isa.get("hw_lmul", []) if x < 0] if "ldiv" in parts else []):
        lsuffix_mipp = f"d{ldiv}"
        resolved_isa = resolve_lmul_in_isa(isa, -ldiv)
        for dt in resolved_isa["datatypes"]:
            dt_cat = datatypes[dt]['category']
            n_bits = datatypes[dt]['n_bits']
            c_type = f"{dt_cat}{n_bits}_t"
            if "if_lmul" in resolved_isa["datatypes"][dt] and str(-ldiv) in resolved_isa["datatypes"][dt]["if_lmul"]:
                guard = resolved_isa["datatypes"][dt]["if_lmul"][str(-ldiv)]
            else:
                guard = resolved_isa["datatypes"][dt].get("if", None)

            def print_ldiv_fallback_typedef_vd(indent=""):
                if size_symbol and ldiv > 1:
                    min_vlen = n_bits * ldiv
                    print(f"{indent}#if defined({size_symbol}) && {size_symbol} >= {min_vlen}", file=file)
                    print(f"{indent}\ttypedef struct __attribute__((aligned((MIPP_{isa['name'].upper()}_VD_ALIGN_BYTE) / {ldiv}))) {{ {c_type} vd[MIPP_{isa['name'].upper()}_N_{dt_cat.upper()}{n_bits}_D{ldiv}]; }} vd_{isa['name']}_{dt_cat}{n_bits}_{lsuffix_mipp}_t;", file=file)
                    print(f"{indent}#else", file=file)
                    print(f"{indent}\ttypedef struct __attribute__((aligned(MIPP_{isa['name'].upper()}_VD_ALIGN_BYTE))) {{ {c_type} vd[MIPP_{isa['name'].upper()}_N_{dt_cat.upper()}{n_bits}]; }} vd_{isa['name']}_{dt_cat}{n_bits}_{lsuffix_mipp}_t;", file=file)
                    print(f"{indent}#endif", file=file)
                else:
                    print(f"{indent}typedef struct __attribute__((aligned(MIPP_{isa['name'].upper()}_VD_ALIGN_BYTE))) {{ {c_type} vd[MIPP_{isa['name'].upper()}_N_{dt_cat.upper()}{n_bits}]; }} vd_{isa['name']}_{dt_cat}{n_bits}_{lsuffix_mipp}_t;", file=file)

            if guard == "0":
                print_ldiv_fallback_typedef_vd("")
            else:
                if guard:
                    print(f"#if {guard}", file=file)
                print(j2_vd_struct.render(
                    isa=resolved_isa,
                    datatype=datatypes[dt],
                    isa_datatype=resolved_isa["datatypes"][dt],
                    vla_size=size_symbol,
                    lsuffix_mipp=lsuffix_mipp,
                    isa_name_upper=resolved_isa["name"].upper(),
                    type_category_upper=datatypes[dt]["category"].upper(),
                ), file=file)
                if guard:
                    print(f"#else", file=file)
                    print_ldiv_fallback_typedef_vd("\t")
                    print(f"#endif", file=file)

    # 4. Vm structs (native or emulated)
    j2_vm_struct = Template(layout["vm_struct_template"], undefined=StrictUndefined)
    for lmul in (lmuls_to_gen if "pos" in parts else []):
        lsuffix_mipp = f"m{lmul}"
        if lmul in hw_lmuls:
            # Native implementation using template
            resolved_isa = resolve_lmul_in_isa(isa, lmul)
            for dt in resolved_isa["datatypes"]:
                guard = resolved_isa["datatypes"][dt].get("if", None)
                indent = "\t" if guard else ""
                if guard:
                    print(f"#if {guard}", file=file)
                struct_str = j2_vm_struct.render(
                    isa=resolved_isa,
                    datatype=datatypes[dt],
                    isa_datatype=resolved_isa["datatypes"][dt],
                    vla_size=size_symbol,
                    lsuffix_mipp=lsuffix_mipp,
                    isa_name_upper=resolved_isa["name"].upper(),
                    type_category_upper=datatypes[dt]["category"].upper(),
                )
                print(f"{indent}{struct_str}", file=file)
                
                # The type without suffix is an alias of the LMUL 1 type
                if lmul == 1:
                    print(f"{indent}typedef vm_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_m1_t vm_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_t;", file=file)

                if guard:
                    print(f"#else", file=file)
                    mask_type = f"uint{datatypes[dt]['n_bits']}_t"
                    if lmul == 1:
                        print(f"	typedef struct __attribute__((aligned(MIPP_{isa['name'].upper()}_VD_ALIGN_BYTE))) {{ {mask_type} vm[MIPP_{isa['name'].upper()}_N_{datatypes[dt]['category'].upper()}{datatypes[dt]['n_bits']}]; }} vm_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_m1_t;", file=file)
                        print(f"	typedef vm_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_m1_t vm_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_t;", file=file)
                    else:
                        print(f"	typedef struct __attribute__((aligned(MIPP_{isa['name'].upper()}_VD_ALIGN_BYTE))) {{ {mask_type} vm[MIPP_{isa['name'].upper()}_N_{datatypes[dt]['category'].upper()}{datatypes[dt]['n_bits']}_M{lmul}]; }} vm_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_{lsuffix_mipp}_t;", file=file)
                    print(f"#endif", file=file)
        elif lmul in sw_lmuls_pos:
            # Emulated pairwise implementation
            lmul_2 = int(lmul / 2)
            for dt in isa["datatypes"]:
                print(f"typedef struct {{ vm_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_m{lmul_2}_t lo, hi; }} vm_{isa['name']}_{datatypes[dt]['category']}{datatypes[dt]['n_bits']}_m{lmul}_t;", file=file)

    # Negative lmuls (ldivs, VLA only)
    for ldiv in ([abs(x) for x in isa.get("hw_lmul", []) if x < 0] if "ldiv" in parts else []):
        lsuffix_mipp = f"d{ldiv}"
        resolved_isa = resolve_lmul_in_isa(isa, -ldiv)
        for dt in resolved_isa["datatypes"]:
            dt_cat = datatypes[dt]['category']
            n_bits = datatypes[dt]['n_bits']
            mask_type = f"uint{n_bits}_t"
            if "if_lmul" in resolved_isa["datatypes"][dt] and str(-ldiv) in resolved_isa["datatypes"][dt]["if_lmul"]:
                guard = resolved_isa["datatypes"][dt]["if_lmul"][str(-ldiv)]
            else:
                guard = resolved_isa["datatypes"][dt].get("if", None)

            def print_ldiv_fallback_typedef_vm(indent=""):
                if size_symbol and ldiv > 1:
                    min_vlen = n_bits * ldiv
                    print(f"{indent}#if defined({size_symbol}) && {size_symbol} >= {min_vlen}", file=file)
                    print(f"{indent}\ttypedef struct __attribute__((aligned((MIPP_{isa['name'].upper()}_VD_ALIGN_BYTE) / {ldiv}))) {{ {mask_type} vm[MIPP_{isa['name'].upper()}_N_{dt_cat.upper()}{n_bits}_D{ldiv}]; }} vm_{isa['name']}_{dt_cat}{n_bits}_{lsuffix_mipp}_t;", file=file)
                    print(f"{indent}#else", file=file)
                    print(f"{indent}\ttypedef struct __attribute__((aligned(MIPP_{isa['name'].upper()}_VD_ALIGN_BYTE))) {{ {mask_type} vm[MIPP_{isa['name'].upper()}_N_{dt_cat.upper()}{n_bits}]; }} vm_{isa['name']}_{dt_cat}{n_bits}_{lsuffix_mipp}_t;", file=file)
                    print(f"{indent}#endif", file=file)
                else:
                    print(f"{indent}typedef struct __attribute__((aligned(MIPP_{isa['name'].upper()}_VD_ALIGN_BYTE))) {{ {mask_type} vm[MIPP_{isa['name'].upper()}_N_{dt_cat.upper()}{n_bits}]; }} vm_{isa['name']}_{dt_cat}{n_bits}_{lsuffix_mipp}_t;", file=file)

            if guard == "0":
                print_ldiv_fallback_typedef_vm("")
            else:
                if guard:
                    print(f"#if {guard}", file=file)
                print(j2_vm_struct.render(
                    isa=resolved_isa,
                    datatype=datatypes[dt],
                    isa_datatype=resolved_isa["datatypes"][dt],
                    vla_size=size_symbol,
                    lsuffix_mipp=lsuffix_mipp,
                    isa_name_upper=resolved_isa["name"].upper(),
                    type_category_upper=datatypes[dt]["category"].upper(),
                ), file=file)
                if guard:
                    print(f"#else", file=file)
                    print_ldiv_fallback_typedef_vm("\t")
                    print(f"#endif", file=file)

    if "pos" not in parts:
        return
    if uses_sub_isa_ldiv(isa):
        sub_isa = load_isa_config(isa["sub_isa"])[0]
        if sub_isa:
            gen_ldiv_structs_sub_isa(isa, sub_isa, file)
            gen_ldiv_defines_sub_isa(isa, sub_isa, file)
    elif uses_mask_ldiv(isa):
        gen_ldiv_defines_mask(isa, file)
        gen_ldiv_structs_mask(isa, file)

def register_candidates(isa, funcs, implems, cand_type="native_or_emu", lmul=0, default_level=None):
    if "candidates" not in isa:
        isa["candidates"] = []
    for f in implems:
        if f not in funcs:
            print("Panic: '" + f + "' function does not exist.")
            exit(-1)
        for ff in implems[f]:
            for dt in ff["datatypes"]:
                dt_par, dt_ret = compute_dt_par_dt_ret(funcs, f, dt)
                ff_local = ff.copy()
                guards = []
                if cand_type in ["native_or_emu", "generic_emu"]:
                    g_par = None
                    g_ret = None
                    if "if_lmul" in isa.get("datatypes", {}).get(dt_par, {}) and str(lmul) in isa["datatypes"][dt_par]["if_lmul"]:
                        g_par = isa["datatypes"][dt_par]["if_lmul"][str(lmul)]
                    if "if_lmul" in isa.get("datatypes", {}).get(dt_ret, {}) and str(lmul) in isa["datatypes"][dt_ret]["if_lmul"]:
                        g_ret = isa["datatypes"][dt_ret]["if_lmul"][str(lmul)]
                    if not g_par:
                        g_par = isa.get("datatypes", {}).get(dt_par, {}).get("if", None)
                    if not g_ret:
                        g_ret = isa.get("datatypes", {}).get(dt_ret, {}).get("if", None)
                    if g_par: guards.append(g_par)
                    if g_ret and g_ret not in guards: guards.append(g_ret)

                guard = " && ".join(guards) if guards else None
                if guard:
                    if "if" in ff_local and ff_local["if"]:
                        ff_local["if"] = ff_local["if"] + " && " + guard
                    else:
                        ff_local["if"] = guard

                if default_level is not None:
                    level = ff.get("level", default_level)
                else:
                    level = ff.get("level", 1 if ("type" in ff and ff["type"] == "emulated") else 0)
                    if cand_type == "generic_emu":
                        level = 2

                c_dict = {
                    "type": cand_type,
                    "f": f,
                    "ff": ff_local,
                    "dt": dt,
                    "emitted": False,
                    "level": level
                }
                if c_dict not in isa["candidates"]:
                    isa["candidates"].append(c_dict)

def register_all_candidates(isa, funcs, native_implems, emu_implems, lmul=0):
    register_candidates(isa, funcs, native_implems, cand_type="native_or_emu", lmul=lmul, default_level=0)
    register_candidates(isa, funcs, emu_implems, cand_type="native_or_emu", lmul=lmul, default_level=1)
    register_candidates(isa, funcs, implems_generic_emu, cand_type="generic_emu", lmul=lmul, default_level=2)
    register_candidates(isa, funcs, implems_mask_generic_emu, cand_type="generic_emu", lmul=lmul, default_level=2)

def gen_c_functions(isa, file, funcs, implems, lmul=0):
    register_candidates(isa, funcs, implems, cand_type="native_or_emu", lmul=lmul)

def gen_c_generic_functions(isa, file, funcs, implems, lmul=0):
    register_candidates(isa, funcs, implems, cand_type="generic_emu", lmul=lmul)

def gen_c_missing_functions(isa, file, funcs):
    resolve_and_emit_missing_functions(isa, file, funcs, lmul=0, emit_separators=False)

def gen_c_missing_functions_lmul(isa, file, funcs, lmul):
    resolve_and_emit_missing_functions(isa, file, funcs, lmul=lmul, emit_separators=True)

def resolve_lmul_in_isa(isa, lmul):
    resolved_isa = copy.deepcopy(isa)
    for dt in resolved_isa["datatypes"]:
        dt_cfg = resolved_isa["datatypes"][dt]
        
        # 1. Scan for all placeholders in string values of this datatype
        placeholders = set()
        for val in dt_cfg.values():
            if isinstance(val, str):
                placeholders.update(re.findall(r'\{([a-zA-Z0-9_]+)\}', val))
                
        # 2. Resolve values for each found placeholder with strict checks
        fmt_params = {}
        for p in placeholders:
            if p not in dt_cfg:
                print(f"Error: Datatype '{dt}' in ISA '{isa['name']}' has a template referencing placeholder '{{{p}}}', "
                      f"but '{p}' is not defined as a field in its configuration in the JSON file.", file=sys.stderr)
                sys.exit(1)
                
            if isinstance(dt_cfg[p], dict):
                # Check if current lmul exists in mapping dictionary
                if str(lmul) not in dt_cfg[p]:
                    print(f"Error: Datatype '{dt}' in ISA '{isa['name']}' defines a mapping for placeholder '{{{p}}}', "
                          f"but is missing a configuration for the current lmul value '{lmul}'. "
                          f"Available lmul keys: {list(dt_cfg[p].keys())}", file=sys.stderr)
                    sys.exit(1)
                fmt_params[p] = dt_cfg[p][str(lmul)]
            else:
                # Constant value
                fmt_params[p] = str(dt_cfg[p])

        # 3. Format the configurations of this datatype
        for key in list(dt_cfg.keys()):
            if isinstance(dt_cfg[key], str):
                # Only format if placeholders in the string are resolved
                active_placeholders = re.findall(r'\{([a-zA-Z0-9_]+)\}', dt_cfg[key])
                sub_params = {p: fmt_params[p] for p in active_placeholders if p in fmt_params}
                if sub_params:
                    dt_cfg[key] = dt_cfg[key].format(**sub_params)
                    
    return resolved_isa

def generate_c_layer(isa, include_manager, native_implems, emu_implems):


    # Pre-process emu_implems to set default type
    for iemu in emu_implems:
        for sub_iemu in emu_implems[iemu]:
            if "type" not in sub_iemu:
                sub_iemu["type"] = "emulated"

    # 1. Emit the common header specific to the ISA
    file_common = include_manager.get_fd(isa["name"], "common")
    if file_common is None:
        print(f"Panic: common.h file descriptor not found for {isa['name']}.", file=sys.stderr)
        exit(-1)

    if "header_template" not in isa:
        print(f"Panic: 'header_template' is missing from {isa['name']}_isa.json config file.", file=sys.stderr)
        exit(-1)

    header_tpl_val = isa["header_template"]
    if isinstance(header_tpl_val, list):
        header_tpl_val = "\n".join(header_tpl_val)
    tpl_header = Template(header_tpl_val, undefined=StrictUndefined).render(name=isa["name"], name_upper=isa["name"].upper())
    print(tpl_header, file=file_common)
    print("", file=file_common)
    print(FORCE_INLINE_DEFINE, file=file_common)
    print(PAGE_SIZE_DEFINE, file=file_common)
    print("", file=file_common)

    # 2. Emit the defines and structures
    gen_c_defines(isa, file_common)
    print("", file=file_common)

    modes = ldiv_modes(isa)
    if modes:
        # the half-vector types, once per representation of the half-vectors (codegen/ldiv_modes.py)
        gen_c_structures(isa, file_common, is_scalar=isa.get("is_scalar", False), parts=("pos",))
        for mode in modes:
            print(f"\n#if {mode_guard(mode)} // half-vectors: '{mode['name']}' representation", file=file_common)
            gen_c_structures(apply_ldiv_mode(isa, mode), file_common, is_scalar=isa.get("is_scalar", False), parts=("ldiv",))
            print(f"#endif // {mode_guard(mode)}", file=file_common)
    else:
        gen_c_structures(isa, file_common, is_scalar=isa.get("is_scalar", False))
    print("", file=file_common)

    print(f"#endif /* MIPP_INTERNAL_{isa['name'].upper()}_COMMON_H_ */", file=file_common)

    # 3. Register and resolve hardware candidates (HW LMUL)
    copy_interfaces = copy.deepcopy(interfaces)
    hw_lmuls = isa.get("hw_lmul", [1])
    
    # Positive / non-negative hw_lmul (negative values like -2 are processed separately). Inside an ISA, LMUL 0 (no
    # LMUL) and LMUL 1 are the same level (`_m1`): LMUL 0 is only generated when LMUL 1 is not a hardware LMUL.
    hw_lmuls_pos = sorted(set([int(x) for x in hw_lmuls if int(x) >= 0]))
    m1_is_hw = 1 in hw_lmuls_pos
    if not m1_is_hw:
        hw_lmuls_pos = [0] + hw_lmuls_pos
    for lmul in hw_lmuls_pos:
        resolved_isa = resolve_lmul_in_isa(isa, str(lmul))
        resolved_isa["candidates"] = []
        register_all_candidates(resolved_isa, copy_interfaces, native_implems, emu_implems, lmul=lmul)
        resolve_and_emit_missing_functions(resolved_isa, include_manager, copy_interfaces, lmul=lmul, emit_separators=(lmul != 0))

    # Negative hw_lmul values (fractional LMUL/ldiv like -2, -4, -8, if present)
    hw_lmuls_neg = sorted([int(x) for x in hw_lmuls if int(x) < 0])
    for lmul_neg in hw_lmuls_neg:
        # several half-vector representations (`ldiv_modes`): the d2 functions are written once per mode, under the
        # macro of the mode, from the descriptor of the mode
        variants = [(apply_ldiv_mode(isa, m), mode_guard(m)) for m in modes] if (modes and lmul_neg == -2) else [(isa, None)]
        for k, (misa, guard) in enumerate(variants):
            resolved_isa = resolve_lmul_in_isa(misa, str(lmul_neg))
            resolved_isa["candidates"] = []
            register_all_candidates(resolved_isa, copy_interfaces, native_implems, emu_implems, lmul=lmul_neg)
            resolve_and_emit_missing_functions(resolved_isa, include_manager, copy_interfaces, lmul=lmul_neg,
                                               emit_separators=(k == 0), outer_guard=guard)

    sw_lmuls = [x for x in isa.get("sw_lmul", []) if int(x) > 0]

    # 4. Generate the half-vectors (ldiv), if half-vectors are built on the sub_isa registers or from templates
    if uses_sub_isa_ldiv(isa):
        sub_isa = load_isa_config(isa["sub_isa"])[0]
        if sub_isa:
            gen_c_ldiv(isa, sub_isa, include_manager, copy_interfaces)
        if uses_ldiv_templates(isa):
            gen_c_ldiv_mask(isa, include_manager, copy_interfaces, only_changing=True)
    elif uses_mask_ldiv(isa):
        gen_c_ldiv_mask(isa, include_manager, copy_interfaces)
    elif uses_hw_ldiv_templates(isa):
        if modes:
            # the functions between hardware LMULs once, those between m1 and d2 once per half-vector representation
            gen_c_ldiv_mask(isa, include_manager, copy_interfaces, only_changing=True, ldiv_pairs=False)
            for mode in modes:
                gen_c_ldiv_mask(apply_ldiv_mode(isa, mode), include_manager, copy_interfaces, only_changing=True,
                                ldiv_pairs=True, other_pairs=False, outer_guard=mode_guard(mode))
        else:
            gen_c_ldiv_mask(isa, include_manager, copy_interfaces, only_changing=True)

    # 5. The LMUL 1 of the functions that build a software LMUL 2 register (wcvt, combine), then the functions without
    # suffix, aliases of the `_m1` ones just written (all of them are known now). The bodies of wcvt m1 -> m2 and
    # ncvt m2 -> m1 given by the ISA (`<isa>_sw_lmul.json`) come first: lmul_orchestrator skips them.
    if sw_lmuls:
        gen_c_sw_lmul(isa, include_manager, copy_interfaces)
        gen_c_lmul(isa, include_manager, copy_interfaces, sw_lmuls, lmul1=True)
    if m1_is_hw or sw_lmuls:
        gen_c_lmul1_aliases(isa, include_manager, copy_interfaces)

    # 6. Generate software wrappers (SW LMUL > 1)
    if sw_lmuls:
        gen_c_lmul(isa, include_manager, copy_interfaces, sw_lmuls)

    # 7. Resolve dependencies and create glue file
    include_manager.resolve_all_dependencies(isa["name"], copy_interfaces)
    include_manager.create_glue_file(isa["name"], f"mipp_{isa['name']}.h")
    include_manager.close_layer_fds(isa["name"])
