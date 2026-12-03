"""
C Interface Generator Module
Generates the C-style interface wrapping MIPP functions for interoperability.
"""
from jinja2 import Template, StrictUndefined, Environment, FileSystemLoader
import json
import re

from tools import *
from registry import *
from include_gen import IncludeManager, _match_category

from codegen.lmul_orchestrator import gen_c_horiz_lmul
from codegen.emit_helpers import emit_panic_stub
from registry import implems_horiz_lmul_generic_emu

def prepare_isa_defines(isa_list):
    isa_list_copy = copy.deepcopy(isa_list)
    for isa in isa_list_copy:
        isa["gen_define"] = "defined(MIPP_" + isa["name"].upper() + ")"
    return isa_list_copy

def _isa_include_common(isa):
    content = "#include \"mipp/internal/simd_ext/"+isa["name"]+"/c/common.h\"\n"
    if uses_sub_isa_ldiv(isa):
        content += "#include \"mipp/internal/simd_ext/"+isa["sub_isa"]+"/c/common.h\"\n"
    return content

def _isa_include_function(isa, func):
    category = _match_category(func)
    if isa == "c":
        content = "#include \"mipp/internal/interfaces/c/functions/" + category + "/" + func + ".h\"\n"
        return content
    
    content = "#include \"mipp/internal/simd_ext/"+isa["name"]+"/c/functions/" + category + "/" + func + ".h\"\n"
    if uses_sub_isa_ldiv(isa):
        content += "#include \"mipp/internal/simd_ext/"+isa["sub_isa"]+"/c/functions/" + category + "/" + func + ".h\"\n"
    return content

def _custom_prefix_generator(func, isa_list, is_common=False, mode="function_header", multi_isa=False):
    """
    Creates custom prefix for the function inside of c/functions/name.h 
    
    These function should include every isa/common.h 
    and the relevant isa/function/name.h 
    also adds #pragma once @ the start of the file.
    
    returns a string with the content of the prefix.
    """
    content = "#pragma once\n"
    if is_common:
        is_first = True
        
        # Sort ISAs by dependency depth descending (and force scalar first)
        isa_map = {isa["name"]: isa for isa in isa_list}
        def get_depth(isa_item):
            if isa_item.get("is_scalar", False):
                return 999
            depth = 0
            curr = isa_item.get("sub_isa", None)
            while curr and curr in isa_map:
                depth += 1
                curr = isa_map[curr].get("sub_isa", None)
            return depth
        
        isa_list = sorted(isa_list, key=get_depth, reverse=True)
        
        tpl_path = os.path.join(os.path.dirname(__file__), "templates", "mipp_common_head.tpl.h")
        with open(tpl_path, "r") as f_tpl:
            content += "\n" + f_tpl.read() + "\n"

        if multi_isa:
            content += ("// Defined when the headers have the public headers of each ISA, next to the ones of the scalar ISA\n"
                        "// (<mipp/{c,cpp,obj}/<isa>/...>, gen_mipp_headers.py --multi-isa-headers).\n"
                        "#define MIPP_MULTI_ISA_HEADERS\n\n")

        is_first_block = True
        for isa in isa_list:
            is_scalar = isa.get("is_scalar", False)
            cond = "defined(MIPP_SCALAR)" if is_scalar else isa.get("define", "")
            if not cond:
                continue
            if is_first_block:
                content += f"#if {cond}\n"
                is_first_block = False
            else:
                content += f"#elif {cond}\n"
            # same condition as the d2 types (the scalar backend always has them)
            has_ldiv2 = is_scalar or (-2 in isa.get("hw_lmul", [])) or (-2 in isa.get("sw_lmul", []))
            defs = list(isa.get("mipp_definitions", []))
            if not is_scalar:
                primary_def = f"#define MIPP_{isa['name'].upper()}"
                if primary_def not in defs:
                    content += f"\t{primary_def}\n"
            if has_ldiv2 and "#define MIPP_LDIV_2" not in defs:
                defs.append("#define MIPP_LDIV_2")

            for line in defs:
                content += f"\t{line}\n"
        content += "#else\n"
        content += '#error "No supported SIMD extension detected by compiler flags. Pass appropriate target flags (e.g. -mavx2, -march=native) or define -DMIPP_SCALAR for scalar fallback."\n'
        content += "#endif\n\n"
        content += "#ifndef MIPP_FLOAT_TYPEDEFS_\n"
        content += "#define MIPP_FLOAT_TYPEDEFS_\n"
        content += "typedef double float64_t;\n"
        content += "typedef float float32_t;\n"
        content += "#endif\n\n"

        for isa in isa_list:
            if is_first:
                content += "#if " + "defined(MIPP_" + isa["name"].upper() + ")\n"
                is_first = False
            else:
                content += "#elif " + "defined(MIPP_" + isa["name"].upper() + ")\n"
            content += _isa_include_common(isa)
        content += "#else\n#error \"Unsupported architecture, MIPP may not work properly\"\n#endif\n"
    else : 
        # print('Generating custom prefix for function "'+func+'"')
        is_first = True

        content += "\n#include \"mipp/internal/interfaces/c/common.h\"\n\n"
        for isa in isa_list:
            if is_first:
                content += "#if " + "defined(MIPP_" + isa["name"].upper() + ")\n"
                is_first = False
            else:
                content += "#elif " + "defined(MIPP_" + isa["name"].upper() + ")\n"
                
            content += _isa_include_function(isa, func)
        content += "#endif\n"
    
        # here we go through implems_horiz_lmul_generic_emu to check for "dependencies" of the lmul variants 
        # this is a hacky fix bc we don't do dependency resolution in the C layer and above. 
        if func in implems_horiz_lmul_generic_emu:
            
            for implem in implems_horiz_lmul_generic_emu[func]:
                if "dependencies" in implem:
                    for dep in sorted(implem["dependencies"]):
                        content += _isa_include_function("c", dep)

    return content

def _gen_mipp_info_simd_ext_block(isa_list):
    """
    Builds the preprocessor block of mipp_info() that names the SIMD extension.
    One branch per ISA (guarded by MIPP_<NAME>); inside it, the "info_names"
    entries of the ISA descriptor are tested in order, the entry without "if"
    being the default. Without "info_names", the upper-cased ISA name is used.
    """
    def c_str(s):
        return json.dumps(s, ensure_ascii=False)

    lines = []
    for i, isa in enumerate(isa_list):
        lines.append(("#if " if i == 0 else "#elif ") + "defined(MIPP_" + isa["name"].upper() + ")")
        entries = isa.get("info_names") or [{"name": isa["name"].upper()}]
        conds = [e for e in entries if "if" in e]
        default = next((e["name"] for e in entries if "if" not in e), isa["name"].upper())
        if not conds:
            lines.append(f"\tsimd_ext = {c_str(default)};")
            continue
        for j, e in enumerate(conds):
            lines.append(("\t#if " if j == 0 else "\t#elif ") + e["if"])
            lines.append(f"\t\tsimd_ext = {c_str(e['name'])};")
        lines.append("\t#else")
        lines.append(f"\t\tsimd_ext = {c_str(default)};")
        lines.append("\t#endif")
    if lines:
        lines.append("#else")
        lines.append('\tsimd_ext = "UNKNOWN (this case should never happen)";')
        lines.append("#endif")
    else:
        lines.append('\tsimd_ext = "UNKNOWN (this case should never happen)";')
    return "\n".join(lines)

def generate_c_interface(isa_list, include_manager=None, multi_isa=False):
    
    # file = open("../include/mipp.h", "a")
    file_common = include_manager.get_fd("c", "common")
    custom_prefix = _custom_prefix_generator("common", isa_list, is_common=True, multi_isa=multi_isa)
    print(custom_prefix, file=file_common)
    
    tpl_header_interface = """#ifndef MIPP_INTERNAL_INTERFACE_COMMON_H_
#define MIPP_INTERNAL_INTERFACE_COMMON_H_"""
    j2_template = Template(tpl_header_interface, undefined=StrictUndefined)
    print(j2_template.render(), file=file_common)
    # use try ldiv sve
    isa_list = prepare_isa_defines(isa_list)
    _gen_ci_defines(isa_list, file_common)
    _gen_ci_structures(isa_list, file_common)

    _gen_ci_vv_aliases(file_common)

    tpl_footer_interface = """#endif /* MIPP_INTERNAL_INTERFACE_COMMON_H_ */"""
    j2_template = Template(tpl_footer_interface, undefined=StrictUndefined)
    print(j2_template.render(), file=file_common)

    # Add mipp_info function to mipp.h
    env = Environment(loader=FileSystemLoader("./helpers_headers/templates/"), undefined=StrictUndefined)
    template_mipp_info = env.get_template("mipp_info.tpl.h")
    str_mipp_info = template_mipp_info.render(simd_ext_block=_gen_mipp_info_simd_ext_block(isa_list))
    print(str_mipp_info, file=file_common)

    _gen_ci_functions(isa_list, include_manager, copy_interfaces)

def _gen_ci_vv_aliases(file):
    """
    `mipp_<f>_vv_<...>`: aliases of the functions that have scalar forms (forms.py), named as their base form `vv`
    (decision 9.5), for every datatype, mask variant and LMUL suffix. Macros: nothing is compiled when they are not
    used, and they are visible from every header of the C API (all of them include this one).
    """
    import forms
    bases = sorted(set(form_functions.values()))
    if not bases:
        return
    print("\n/* Aliases of the base form (all registers) of the functions with scalar forms: mipp_<f>_vv_<...> */", file=file)
    for f in bases:
        variants = interfaces[f]["variants"].variants()
        dts = sorted({dt.split(",")[0] for dt in interfaces[f]["datatypes"]})
        for line in forms.c_vv_aliases(f, variants, dts, ["", "_m1", "_m2", "_m4", "_m8", "_d2"]):
            print(line, file=file)

def _gen_ci_defines(isa_list, file):
    for i, isa in enumerate(isa_list):
        if i == 0:
            print("#if " + isa["gen_define"], file=file)
        else:
            print("#elif " + isa["gen_define"], file=file)
            
        print("#define MIPP_VD_SIZE_BYTE MIPP_"+isa["name"].upper()+"_VD_SIZE_BYTE", file=file)

        template = """#define MIPP_N_{{type_category_upper}}{{n_bits}} MIPP_{{isa_name_upper}}_N_{{type_category_upper}}{{n_bits}}"""
        
        for lmul in all_lmul:
            tmp = "\n#define MIPP_N_{{type_category_upper}}{{n_bits}}_M{ lmul } (MIPP_{{isa_name_upper}}_N_{{type_category_upper}}{{n_bits}} * { lmul })"
            tmp = tmp.replace("{ lmul }", str(lmul))
            template += tmp

        # same condition as the vd_*_d2_t typedefs (see _gen_ci_structures)
        has_ldiv = isa.get("is_scalar", False) or any(x < 0 for x in isa.get("hw_lmul", []) + isa.get("sw_lmul", []))
        for ldiv in (all_ldiv if has_ldiv else []):
            tmp = "\n#define MIPP_N_{{type_category_upper}}{{n_bits}}_D{ ldiv } (MIPP_{{isa_name_upper}}_N_{{type_category_upper}}{{n_bits}} / { ldiv })"
            tmp = tmp.replace("{ ldiv }", str(ldiv))
            template += tmp
            
        for dt in isa["datatypes"]:
            j2_template = Template(template, undefined=StrictUndefined)
            print(j2_template.render(isa_name_upper=isa["name"].upper(), n_bits=datatypes[dt]["n_bits"], type_category_upper=datatypes[dt]["category"].upper()), file=file)

        if i == len(isa_list)-1:
            print("#endif", file=file)
           
    print("#define MIPP_LMUL_STRIDE(elmt_byte, m) ((MIPP_VD_SIZE_BYTE) / (elmt_byte) * (m))", file=file)


def _gen_ci_structures(isa_list, file):

    rvv_isa = next((isa for isa in isa_list if isa["name"].startswith("rvv")), None)
    scalar_isa = next((isa for isa in isa_list if isa["name"].startswith("scalar")), None)
    
    for index, isa in enumerate(isa_list):
        
        if index == 0:
            print("#if " + isa["gen_define"], file=file)
        else:
            print("#elif " + isa["gen_define"], file=file)

        template = """typedef vd_{{ isa.name }}_{{ datatype.category }}{{ datatype.n_bits }}_t vd_{{ datatype.category }}{{ datatype.n_bits }}_t;"""
        j2_template = Template(template, undefined=StrictUndefined)

        for dt in isa["datatypes"]:
            print(j2_template.render(isa=isa, datatype=datatypes[dt]), file=file)

        template = """typedef vm_{{ isa.name }}_{{ datatype.category }}{{ datatype.n_bits }}_t vm_{{ datatype.category }}{{ datatype.n_bits }}_t;"""
        j2_template = Template(template, undefined=StrictUndefined)

        for dt in isa["datatypes"]:
            print(j2_template.render(isa=isa, datatype=datatypes[dt]), file=file)

        has_ldiv = isa.get("is_scalar", False) or any(x < 0 for x in isa.get("hw_lmul", []) + isa.get("sw_lmul", []))
        if has_ldiv:
            ldiv = 2
            template = """typedef vd_{{ isa.name }}_{{ datatype.category }}{{ datatype.n_bits }}_d{{ ldiv }}_t vd_{{ datatype.category }}{{ datatype.n_bits }}_d{{ ldiv }}_t;"""
            j2_template = Template(template, undefined=StrictUndefined)
            for dt in isa["datatypes"]:
                print(j2_template.render(isa=isa, datatype=datatypes[dt], ldiv=str(ldiv)), file=file)
            template = """typedef vm_{{ isa.name }}_{{ datatype.category }}{{ datatype.n_bits }}_d{{ ldiv }}_t vm_{{ datatype.category }}{{ datatype.n_bits }}_d{{ ldiv }}_t;"""
            j2_template = Template(template, undefined=StrictUndefined)
            for dt in isa["datatypes"]:
                print(j2_template.render(isa=isa, datatype=datatypes[dt], ldiv=str(ldiv)), file=file)

        if index == len(isa_list)-1:
            print("#endif", file=file)

    for index, isa in enumerate(isa_list):
        if index == 0:
            print("#if " + isa["gen_define"], file=file)
        else:
            print("#elif " + isa["gen_define"], file=file)
        for lmul in all_lmul:
            template = """typedef vd_{{ isa.name }}_{{ datatype.category }}{{ datatype.n_bits }}_m{{ lmul }}_t vd_{{ datatype.category }}{{ datatype.n_bits }}_m{{ lmul }}_t;"""
            j2_template = Template(template, undefined=StrictUndefined)
            for dt in isa["datatypes"]:
                print(j2_template.render(isa=isa, datatype=datatypes[dt], lmul=str(lmul)), file=file)
            template = """typedef vm_{{ isa.name }}_{{ datatype.category }}{{ datatype.n_bits }}_m{{ lmul }}_t vm_{{ datatype.category }}{{ datatype.n_bits }}_m{{ lmul }}_t;"""
            j2_template = Template(template, undefined=StrictUndefined)
            for dt in isa["datatypes"]:
                print(j2_template.render(isa=isa, datatype=datatypes[dt], lmul=str(lmul)), file=file)
    print("#endif", file=file)    
   
def _ci_lmul_writer(f,func_name, dt, dt_par, dt_ret, isa_list, funcs, file, mask_type=None, lmul=0):
    if not is_defined_for_dt_lmul(funcs[f]["proto"], dt, lmul):
        # gather / scatter: index LMUL that does not exist for this pair at this LMUL
        return
    # now that lmul funcs have been moved to simd_ext layer, this is just a wrapper to call the correct function depending on the ISA.

    if changes_lmul(funcs[f]["proto"]):
        isa_list = [isa for isa in isa_list if isa_provides_lmul(isa, funcs[f]["proto"], lmul)]
        if not isa_list:
            return

    if len(dt.split(',')) <= 1:
        full_func_name = build_func_name_short(isa_list[0], dt_par, f, isa_name=False, lmul=lmul, masked_version=mask_type)
    else:
        full_func_name = build_func_name(isa_list[0], dt_par, dt_ret, f, isa_name=False, lmul=lmul, masked_version=mask_type)

    print("\nstatic " + build_proto(funcs[f]["proto"], dt_par, dt_ret, {}, full_func_name, lmul, False, False, mask_type) + " {", file=file)
    for i, isa in  enumerate(isa_list):
        if i == 0:
            print("#if " + isa["gen_define"], file=file)
        else:
            print("#elif " + isa["gen_define"], file=file)
                       
        if len(dt.split(',')) <= 1:
            func_name_impl = build_func_name_short(isa, dt_par, f, True, lmul, mask_type)
        else:
            func_name_impl = build_func_name(isa, dt_par, dt_ret, f, True, lmul, mask_type)
        print("\t" + build_call(funcs[f]["proto"], dt_par, dt_ret, isa, func_name_impl, masked_version=mask_type) + ";", file=file)
    print("#else", file=file)
    emit_panic_stub(full_func_name, file=file, unused_args=proto_arg_names(funcs[f]["proto"]) if changes_lmul(funcs[f]["proto"]) else ())
    print("#endif", file=file)
    print("}", file=file)

def _ci_ldiv_writer(f,func_name, dt, dt_par, dt_ret, isa_list, funcs, file, mask_type=None, ldiv=0):
    if not is_defined_for_dt_lmul(funcs[f]["proto"], dt, ldiv):
        return
    # temporary writer while support is added for ldiv in the simd_ext layer.
    if len(dt.split(',')) <= 1:
        full_func_name = build_func_name_short(isa_list[0], dt_par, f, isa_name=False, lmul=ldiv, masked_version=mask_type)
    else:
        full_func_name = build_func_name(isa_list[0], dt_par, dt_ret, f, isa_name=False, lmul=ldiv, masked_version=mask_type)

    ldiv_isas = [
        isa for isa in isa_list
        if isa.get("is_scalar", False) or any(x < 0 for x in isa.get("hw_lmul", []) + isa.get("sw_lmul", []))
    ]
    ldiv_isas = [isa for isa in ldiv_isas if isa_provides_lmul(isa, funcs[f]["proto"], ldiv)]

    for i, isa in enumerate(ldiv_isas):
        if i == 0:
            print("#if " + isa["gen_define"], file=file)
        else:
            print("#elif " + isa["gen_define"], file=file)

        print("\nstatic " + build_proto(funcs[f]["proto"], dt_par, dt_ret, {}, full_func_name, ldiv, False, False, mask_type) + " {", file=file)
        if len(dt.split(',')) <= 1:
            func_name_impl = build_func_name_short(isa, dt_par, f, True, ldiv, mask_type)
        else:
            func_name_impl = build_func_name(isa, dt_par, dt_ret, f, True, ldiv, mask_type)
        print("\t" + build_call(funcs[f]["proto"], dt_par, dt_ret, isa, func_name_impl, masked_version=mask_type) + ";", file=file)
        print("}", file=file)

    if ldiv_isas:
        print("#endif", file=file)

def _ci_alias_writer(f, dt, dt_par, dt_ret, funcs, file, mask_type=None):
    """The function without suffix, an alias of the LMUL 1 one (`_m1`), which is the one that dispatches to the ISAs."""
    if len(dt.split(',')) <= 1:
        name = build_func_name_short({}, dt_par, f, isa_name=False, lmul=0, masked_version=mask_type)
        name_m1 = build_func_name_short({}, dt_par, f, isa_name=False, lmul=1, masked_version=mask_type)
    else:
        name = build_func_name({}, dt_par, dt_ret, f, isa_name=False, lmul=0, masked_version=mask_type)
        name_m1 = build_func_name({}, dt_par, dt_ret, f, isa_name=False, lmul=1, masked_version=mask_type)
    proto = funcs[f]["proto"]
    lmul = 1 if changes_lmul(proto) else 0
    print("\nstatic " + build_proto(proto, dt_par, dt_ret, {}, name, lmul, False, False, mask_type) + " {", file=file)
    print("\t" + build_call(proto, dt_par, dt_ret, {}, name_m1, lmul=lmul, masked_version=mask_type) + ";", file=file)
    print("}", file=file)

def _ci_m1_level(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, get_file):
    """
    LMUL 1 of a function, for the unmasked variant and the masked ones: the `_m1` functions dispatch to the ISAs, the
    functions without suffix follow as their aliases. A function that changes the LMUL (lo, hi, combine, wcvt,
    ncvt...) only has them if an ISA provides it.
    `get_file(variant)` gives the file of a variant (one per variant in fine granularity, a single one in coarse).
    """
    if changes_lmul(funcs[f]["proto"]) and not any(isa_provides_lmul(isa, funcs[f]["proto"], 1) for isa in isa_list):
        return
    variants = funcs[f]["variants"] if "variants" in funcs[f] else VariantSet()
    kinds = [("u", None)]
    if variants.is_maskable():
        kinds.append(("m", "maskm"))
    if variants.is_maskzable():
        kinds.append(("z", "maskz"))
    if variants.is_masksable():
        kinds.append(("s", "masks"))
    for variant, mask_type in kinds:
        _ci_lmul_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, get_file(variant), mask_type=mask_type, lmul=1)
    for variant, mask_type in kinds:
        _ci_alias_writer(f, dt, dt_par, dt_ret, funcs, get_file(variant), mask_type)

def _gen_ci_functions_fine(f, isa_list, include_manager, funcs):
    category = _match_category(f)
    for dt in funcs[f]["datatypes"]:
        if len(dt.split(',')) <= 1:
            dt_par = dt.split(',')[0]
            dt_ret = dt.split(',')[0]
        else:
            dt_par = dt.split(',')[0]
            dt_ret = dt.split(',')[1]

        if len(dt.split(',')) <= 1:
            func_name = build_func_name_short(isa_list[0], dt_par, f, False)
        else:
            func_name = build_func_name(isa_list[0], dt_par, dt_ret, f, False)

        mask_status = funcs[f]["variants"] if "variants" in funcs[f] else VariantSet()
        # 1. LMUL 1 (m1)
        _ci_m1_level(f, func_name, dt, dt_par, dt_ret, isa_list, funcs,
                     lambda variant: include_manager.get_fd("c", f, variant=variant, lmul=1))

        # 3. LMULs (the LMUL 1 has been written above)
        for lmul in all_lmul:
            if lmul == 1:
                continue
            file_u_lmul = include_manager.get_fd("c", f, variant="u", lmul=lmul)
            _ci_lmul_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file_u_lmul, lmul=lmul)

            if mask_status.is_maskable():
                file_m_lmul = include_manager.get_fd("c", f, variant="m", lmul=lmul)
                _ci_lmul_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file_m_lmul, mask_type="maskm", lmul=lmul)
            if mask_status.is_maskzable():
                file_z_lmul = include_manager.get_fd("c", f, variant="z", lmul=lmul)
                _ci_lmul_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file_z_lmul, mask_type="maskz", lmul=lmul)
            if mask_status.is_masksable():
                file_s_lmul = include_manager.get_fd("c", f, variant="s", lmul=lmul)
                _ci_lmul_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file_s_lmul, mask_type="masks", lmul=lmul)

        # 4. LDIV (lmul = -2)
        file_u_ldiv = include_manager.get_fd("c", f, variant="u", lmul=-2)
        _ci_ldiv_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file_u_ldiv, ldiv=-2)
        if mask_status.is_maskable():
            file_m_ldiv = include_manager.get_fd("c", f, variant="m", lmul=-2)
            _ci_ldiv_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file_m_ldiv, mask_type="maskm", ldiv=-2)
        if mask_status.is_maskzable():
            file_z_ldiv = include_manager.get_fd("c", f, variant="z", lmul=-2)
            _ci_ldiv_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file_z_ldiv, mask_type="maskz", ldiv=-2)
        if mask_status.is_masksable():
            file_s_ldiv = include_manager.get_fd("c", f, variant="s", lmul=-2)
            _ci_ldiv_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file_s_ldiv, mask_type="masks", ldiv=-2)

def _gen_ci_functions(isa_list, include_manager, funcs):
    is_fine = getattr(include_manager, "granularity", "coarse") == "fine"
    for f in funcs:
        if is_fine:
            _gen_ci_functions_fine(f, isa_list, include_manager, funcs)
        else:
            file = include_manager.get_fd("c", f)
            for dt in funcs[f]["datatypes"]:
                if len(dt.split(',')) <= 1:
                    dt_par = dt.split(',')[0]
                    dt_ret = dt.split(',')[0]
                else:
                    dt_par = dt.split(',')[0]
                    dt_ret = dt.split(',')[1]
                    dtk = dt_par + "," + dt_ret
                dt_key = dt_par + "," + dt_ret

                if len(dt.split(',')) <= 1:
                    func_name = build_func_name_short(isa_list[0], dt_par, f, False);
                else:
                    func_name = build_func_name(isa_list[0], dt_par, dt_ret, f, False);
                _ci_m1_level(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, lambda variant: file)

                # the LMUL 1 has been written above
                lmuls = [lmul for lmul in all_lmul if lmul != 1]
                for lmul in lmuls:
                    _ci_lmul_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file, lmul=lmul)

                for lmul in lmuls:
                    mask_status = funcs[f]["variants"] if "variants" in funcs[f] else VariantSet()

                    if not mask_status.is_any_mask() :
                        continue
                    if mask_status.is_maskable() :
                        _ci_lmul_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file, mask_type="maskm", lmul=lmul)
                    
                    if mask_status.is_maskzable() :
                        _ci_lmul_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file, mask_type="maskz", lmul=lmul)
                    if mask_status.is_masksable() :			
                        _ci_lmul_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file, mask_type="masks", lmul=lmul)
                
                # for ldiv in all_ldiv:
                _ci_ldiv_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file, ldiv=-2)

                # Masked ldiv wrappers (same variants as in the fine granularity)
                ldiv_mask_status = funcs[f]["variants"] if "variants" in funcs[f] else VariantSet()
                if ldiv_mask_status.is_maskable():
                    _ci_ldiv_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file, mask_type="maskm", ldiv=-2)
                if ldiv_mask_status.is_maskzable():
                    _ci_ldiv_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file, mask_type="maskz", ldiv=-2)
                if ldiv_mask_status.is_masksable():
                    _ci_ldiv_writer(f, func_name, dt, dt_par, dt_ret, isa_list, funcs, file, mask_type="masks", ldiv=-2)

            if include_manager.mode == "function_header":
                custom_prefix = _custom_prefix_generator(f, isa_list)
                include_manager.write_custom_prefix("c", f, custom_prefix)

    if not is_fine and include_manager.mode == "category_header":
        for category in include_manager.layers["c"].categories:
            custom_prefix = _custom_prefix_generator(category, isa_list)
            include_manager.write_custom_prefix("c", category, custom_prefix)
    elif is_fine:
        # Write prefix for all atomic files in layer "c"
        for key, item in list(include_manager.atomic_files.items()):
            if key[0] == "c":
                fn = item["func"]
                cat = item["category"]
                v = item["variant"]
                l = item["lmul"]
                valid_isas = [
                    isa for isa in isa_list
                    if l != "d2" or (isa.get("is_scalar", False) or any(x < 0 for x in isa.get("hw_lmul", []) + isa.get("sw_lmul", [])))
                ]
                if changes_lmul(interfaces[fn]["proto"]):
                    lmul_n = -2 if l == "d2" else (int(l[1:]) if l[:1] == "m" and l[1:].isdigit() else 0)
                    valid_isas = [isa for isa in valid_isas if isa_provides_lmul(isa, interfaces[fn]["proto"], lmul_n)]
                pfx = f'#pragma once\n// C wrapper: {fn} [{v}/{l}]\n\n#include "mipp/internal/interfaces/c/common.h"\n\n'
                for i, isa in enumerate(valid_isas):
                    macro = isa["gen_define"]
                    inc = f'#include "mipp/internal/simd_ext/{isa["name"].lower()}/c/functions/{cat}/{v}/{l}/{fn}.h"\n'
                    if i == 0:
                        pfx += f"#if {macro}\n{inc}"
                    else:
                        pfx += f"#elif {macro}\n{inc}"
                if valid_isas:
                    pfx += "#endif\n\n"
                include_manager._write_atomic_prefix(item)
                if item.get("_empty"):
                    # no ISA provides this function for this LMUL: no header
                    continue
                # Ensure the prefix includes the ISA dispatch
                full_path = item["full_path"]
                with open(full_path, "r", encoding="utf-8") as f_in:
                    cur = f_in.read()
                if "#pragma once" in cur:
                    cur = cur.replace("#pragma once\n\n", "")
                with open(full_path, "w", encoding="utf-8") as f_out:
                    f_out.write(pfx + cur)

        include_manager.generate_umbrella_headers("c")
        include_manager.close_layer_fds("c")

