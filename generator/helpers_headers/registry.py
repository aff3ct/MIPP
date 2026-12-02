"""
Registry Module
Loads the central registry of MIPP functions, prototypes, default scalar
fallback implementations, and generic emulation templates from JSON databases.
"""
import os
import json
import copy

import forms

from tools import resolve_datatypes
from datatypes import (
    all_float, all_uint, all_int, all_int_uint, all_datatypes, all_64bit, all_32bit, all_16bit, all_8bit,
    all_datatypes_cart_prod, all_datatypes_widenning,
    float64, float32, int64, int32, int16, int8, uint64, uint32, uint16, uint8
)

class VariantSet:
    def __init__(self, maskable=False, maskzable=False, masksable=False):
        self.maskable = maskable
        self.maskzable = maskzable
        self.masksable = masksable

    def is_maskable(self):
        return self.maskable
    def is_maskzable(self):
        return self.maskzable
    def is_masksable(self):
        return self.masksable
    def is_any_mask(self):
        return self.maskable or self.maskzable or self.masksable
    def is_none(self):
        return not self.is_any_mask()
    def is_supported(self, mask_str):
        if mask_str == "maskm":
            return self.maskable
        elif mask_str == "maskz":
            return self.maskzable
        elif mask_str == "masks":
            return self.masksable
        else:
            raise ValueError(f"Invalid mask type: {mask_str}")

    def variants(self):
        """Variants as in registry_interfaces.json: always `u`, then `m`, `z`, `s` when supported."""
        return (["u"] + (["m"] if self.maskable else []) + (["z"] if self.maskzable else [])
                + (["s"] if self.masksable else []))

    @classmethod
    def from_variants(cls, variants):
        """Builds the object from the `variants` list of registry_interfaces.json (`u`, `m`, `z`, `s`)."""
        unknown = set(variants) - {"u", "m", "z", "s"}
        if unknown or "u" not in variants:
            raise ValueError(f"Invalid variants {variants}: expected a list of 'u', 'm', 'z', 's' containing 'u'")
        return cls(maskable="m" in variants, maskzable="z" in variants, masksable="s" in variants)


# `variants` values of registry_scalar_implems.json -> internal names of the scalar generator.
_SCALAR_VARIANT_TO_INTERNAL = {"u": "no_mask", "m": "maskm", "z": "maskz", "s": "masks"}

# Main category of each function and all its categories (main first), filled by _load_funcs_registry
main_categories = {}
all_categories = {}


def main_category(func):
    """Main category of `func`: the directory of its headers, tests and documentation page ("common" for the common
    header, "miscellaneous" for a function in no category)."""
    if func == "common":
        return "common"
    return main_categories.get(func, "miscellaneous")


def _load_funcs_registry():
    current_dir = os.path.dirname(os.path.abspath(__file__))

    with open(os.path.join(current_dir, "registry_protos.json"), "r", encoding="utf-8") as f:
        raw_protos = json.load(f)

    with open(os.path.join(current_dir, "registry_categories.json"), "r", encoding="utf-8") as f:
        categories = json.load(f)

    with open(os.path.join(current_dir, "registry_interfaces.json"), "r", encoding="utf-8") as f:
        raw_interfaces = json.load(f)

    with open(os.path.join(current_dir, "registry_scalar_implems.json"), "r", encoding="utf-8") as f:
        raw_scalar_implems = json.load(f)

    from input_validation import (
        validate_protos_config, validate_categories_config,
        validate_interfaces_config, validate_scalar_implems_config,
        validate_categories_logical_integrity, validate_scalar_implems_logical_integrity
    )
    validate_protos_config(raw_protos)
    validate_categories_config(categories)
    validate_interfaces_config(raw_interfaces, raw_protos)
    validate_scalar_implems_config(raw_scalar_implems)

    # Scalar forms (`"forms"` of the interfaces, see forms.py): each one becomes a function of its own, with its
    # prototype, category and scalar reference derived from the base function.
    form_functions = forms.expand_interfaces(raw_protos, raw_interfaces)
    forms.expand_categories(categories, form_functions)
    forms.expand_scalar_implems(raw_scalar_implems, raw_interfaces, form_functions)

    validate_categories_logical_integrity(categories, raw_interfaces)
    validate_scalar_implems_logical_integrity(raw_scalar_implems, raw_interfaces)

    # Categories of each function, in the order of registry_categories.json. A function may be listed in several
    # categories (loadu_unzip2: rearrangement and load); its main category, which sets the location of its headers,
    # tests and documentation page, is then given by `"main_category"` in registry_interfaces.json (a scalar form inherits
    # the one of its base). The other categories only list it (category headers, documentation, API Explorer).
    memberships = {}
    for cat, funcs in categories.items():
        for f in funcs:
            memberships.setdefault(f, []).append(cat)
    for f, cats in memberships.items():
        main = raw_interfaces.get(f, {}).get("main_category", cats[0])
        main_categories[f] = main
        all_categories[f] = [main] + [c for c in cats if c != main]

    def resolve_fixed_datatype(fd):
        if fd is False:
            return False
        return fd

    # Resolve protos
    protos = {}
    for k, v in raw_protos.items():
        cleaned_proto = {
            "ret": {
                "type": v["ret"]["type"],
                "fixeddatatype": resolve_fixed_datatype(v["ret"]["fixeddatatype"])
            }
        }
        if "charac" in v["ret"]:
            cleaned_proto["ret"]["charac"] = v["ret"]["charac"]
        if "lmul" in v["ret"]:
            cleaned_proto["ret"]["lmul"] = v["ret"]["lmul"]
        if "changes_type" in v["ret"]:
            cleaned_proto["ret"]["changes_type"] = v["ret"]["changes_type"]
            
        if "ldiv" in v:
            # false: no half-vector version (see name_builder.is_defined_for_lmul)
            cleaned_proto["ldiv"] = v["ldiv"]
        cleaned_proto["args"] = []
        for arg in v["args"]:
            c_arg = {
                "type": arg["type"],
                "fixeddatatype": resolve_fixed_datatype(arg["fixeddatatype"])
            }
            if "charac" in arg:
                c_arg["charac"] = arg["charac"]
            if "offset_lmul" in arg:
                c_arg["offset_lmul"] = arg["offset_lmul"]
            if "lmul" in arg:
                # "ratio": LMUL of an index of gather / scatter (see name_builder.resolve_arg_lmul)
                c_arg["lmul"] = arg["lmul"]
            if "cpp_type" in arg:
                # type in the C++ APIs (bool for the lanes of a mask)
                c_arg["cpp_type"] = arg["cpp_type"]
            cleaned_proto["args"].append(c_arg)
        protos[k] = cleaned_proto

    # Resolve interfaces
    interfaces = {}
    for k, v in raw_interfaces.items():
        interfaces[k] = {
            "proto": protos[v["proto_ref"]],
            "datatypes": resolve_datatypes(v["datatypes"]),
            "horizontal": v["horizontal"],
            # moves lanes across the register: LMUL > 1 bodies from the lmulh templates, d2 bodies not lane-wise
            "lane_crossing": v.get("lane_crossing", False),
            # values of the integer argument with an immediate dispatch (see codegen/imm.py)
            "imm": v.get("imm"),
            # values of the lanes outside of which the function is undefined (scalar simulator of the docs)
            "domain": v.get("domain"),
            "variants": VariantSet.from_variants(v["variants"]),
            # main category (headers, tests, documentation page) and all the categories of the function
            "main_category": main_categories.get(k, "miscellaneous"),
            "categories": all_categories.get(k, []),
        }
        if "cpp_name" in v:
            interfaces[k]["cpp_name"] = v["cpp_name"]
        if "cpp_ret" in v:
            # return type of the C++ APIs (bool for the tests of masks), on a copy of the shared prototype
            interfaces[k]["proto"] = dict(interfaces[k]["proto"], cpp_ret=v["cpp_ret"])
            interfaces[k]["cpp_ret"] = v["cpp_ret"]
        if "operator" in v:
            # operators of the C++ Object API, as a tuple of symbols
            interfaces[k]["operator"] = (v["operator"],) if isinstance(v["operator"], str) else tuple(v["operator"])
        if v.get("obj_deduce_dst"):
            # the C++ Object function deduces its destination type from its arguments
            interfaces[k]["obj_deduce_dst"] = True
        if forms.FORM_OF_KEY in v:
            # scalar form: name of the base function and form ("vs", "sv"...)
            interfaces[k][forms.FORM_OF_KEY] = v[forms.FORM_OF_KEY]
            interfaces[k][forms.FORM_KEY] = v[forms.FORM_KEY]

    # Resolve scalar_implems
    scalar_implems = {}
    for k, v in raw_scalar_implems.items():
        scalar_implems[k] = []
        for item in v:
            implem_val = item["implem"]
            if isinstance(implem_val, list):
                implem_val = "\n".join(implem_val)
                # Keep leading and trailing newlines like original code
                implem_val = "\n" + implem_val + "\n"
            scalar_implems[k].append({
                "type": item["type"],
                "datatypes": resolve_datatypes(item["datatypes"]),
                "variants": [_SCALAR_VARIANT_TO_INTERNAL[x] for x in item["variants"]],
                "implem": implem_val
            })

    return protos, categories, interfaces, scalar_implems, raw_protos, raw_interfaces, form_functions

generic_flat_implems = None
generic_data_templates = None

def _load_generic_emu():
    global generic_flat_implems, generic_data_templates
    current_dir = os.path.dirname(os.path.abspath(__file__))

    # Load templates
    templates_path = os.path.join(current_dir, "generic_emu_templates.json")
    templates_lmulh_path = os.path.join(current_dir, "generic_emu_templates_lmulh.json")
    templates_mask_path = os.path.join(current_dir, "generic_emu_templates_mask.json")
    
    with open(templates_path, "r") as f:
        tpl_std = json.load(f)
    with open(templates_lmulh_path, "r") as f:
        tpl_lmulh = json.load(f)
    with open(templates_mask_path, "r") as f:
        tpl_mask = json.load(f)
        
    data_templates = {
        "tpl_generic_emu": tpl_std,
        "tpl_horiz_lmul_generic_emu": tpl_lmulh,
        "tpl_mask_generic_emu": tpl_mask
    }

    # Load implementations
    implems_path = os.path.join(current_dir, "generic_emu_implems.json")
    implems_lmulh_path = os.path.join(current_dir, "generic_emu_implems_lmulh.json")
    implems_mask_path = os.path.join(current_dir, "generic_emu_implems_mask.json")
    
    with open(implems_path, "r") as f:
        impl_std = json.load(f)
    with open(implems_lmulh_path, "r") as f:
        impl_lmulh = json.load(f)
    with open(implems_mask_path, "r") as f:
        impl_mask = json.load(f)
        
    data_implems = {
        "implems_generic_emu": impl_std,
        "implems_mask_generic_emu": impl_mask,
        "implems_horiz_lmul_generic_emu": impl_lmulh
    }

    from input_validation import (
        validate_templates_config, validate_implems_config, validate_template_references,
        audit_generic_templates_dead_code
    )
    # Validate each loaded split file
    validate_templates_config(tpl_std, templates_path)
    validate_templates_config(tpl_lmulh, templates_lmulh_path)
    validate_templates_config(tpl_mask, templates_mask_path)
    validate_implems_config(impl_std, implems_path)
    validate_implems_config(impl_lmulh, implems_lmulh_path)
    validate_implems_config(impl_mask, implems_mask_path)
    
    # Verify template references across section tables
    flat_implems = {}
    for sect in ["implems_generic_emu", "implems_mask_generic_emu", "implems_horiz_lmul_generic_emu"]:
        for name, items in data_implems[sect].items():
            if name not in flat_implems:
                flat_implems[name] = []
            flat_implems[name].extend(items)
            
    validate_template_references(flat_implems, data_templates, implems_path)
    generic_flat_implems = flat_implems
    generic_data_templates = data_templates
    audit_generic_templates_dead_code(flat_implems, data_templates)

    def clean_template_code(tpl):
        if not isinstance(tpl, dict) or "code" not in tpl:
            return tpl
        res = dict(tpl)
        code_val = res["code"]
        if isinstance(code_val, list):
            res["code"] = "\n\t".join(code_val)
        return res

    templates_pool = {}
    for section in ["tpl_generic_emu", "tpl_mask_generic_emu", "tpl_horiz_lmul_generic_emu"]:
        for name, tpl in data_templates[section].items():
            templates_pool[f"{section}.{name}"] = tpl

    jinja_kw_path = os.path.join(current_dir, "jinja_keywords.json")
    with open(jinja_kw_path, "r", encoding="utf-8") as f:
        jinja_keywords = set(json.load(f))

    def process_table(raw_table, default_type=None):
        processed = {}
        for func_name, items in raw_table.items():
            processed[func_name] = []
            for item in items:
                processed_item = {
                    "instr_name": item.get("instr_name", func_name),
                    "datatypes": resolve_datatypes(item["datatypes"])
                }
                for k, v in item.items():
                    if k not in ["instr_name", "datatypes", "template", "template_ref"]:
                        processed_item[k] = v
                
                # Resolve template
                template_code = ""
                if "template_ref" in item:
                    ref = item["template_ref"]
                    if ref in templates_pool:
                        processed_item["template"] = clean_template_code(templates_pool[ref])
                    else:
                        raise ValueError(f"Template reference not found: {ref}")
                elif "template" in item:
                    processed_item["template"] = clean_template_code(item["template"])

                # Auto-resolve dependencies from template placeholders
                auto_deps = set()
                if "template" in processed_item:
                    tpl = processed_item["template"]
                    if isinstance(tpl, dict):
                        code_val = tpl.get("code", "")
                        if isinstance(code_val, list):
                            template_code = "\n".join(code_val)
                        else:
                            template_code = str(code_val)
                    elif isinstance(tpl, str):
                        template_code = tpl

                if template_code:
                    import re
                    placeholder_regex = re.compile(r'(?<!\{)\%([^%{}\n]+)\%(?!\})')
                    matches = placeholder_regex.findall(template_code)
                    for m in matches:
                        m_clean = m.strip()
                        if m_clean and not m_clean.startswith("{") and not m_clean.endswith("}"):
                            dep_name = m_clean.split('<')[0].strip()
                            if dep_name:
                                first_word = dep_name.split()[0]
                                if first_word not in jinja_keywords:
                                    if dep_name not in ["vd", "vm", "s", "N"] and not dep_name.startswith("{"):
                                        if dep_name != func_name:
                                            auto_deps.add(dep_name)
                                            
                processed_item["dependencies"] = auto_deps
                
                # Set default type
                if "type" not in processed_item:
                    if default_type is not None:
                        processed_item["type"] = default_type
                    
                processed[func_name].append(processed_item)
        return processed

    # Generic bodies of the scalar forms (base function with the scalars broadcast, see forms.generic_implems):
    # added after the checks of the JSON files, as they are not written in them.
    forms_std, forms_mask = forms.generic_implems(_raw_protos, _raw_interfaces, form_functions)
    for table, extra in ((data_implems["implems_generic_emu"], forms_std),
                         (data_implems["implems_mask_generic_emu"], forms_mask)):
        for name, items in extra.items():
            table.setdefault(name, []).extend(items)

    implems_generic_emu = process_table(data_implems["implems_generic_emu"], default_type="emulated")
    implems_mask_generic_emu = process_table(data_implems["implems_mask_generic_emu"], default_type="emulated")
    implems_horiz_lmul_generic_emu = process_table(data_implems["implems_horiz_lmul_generic_emu"])
    
    return implems_generic_emu, implems_mask_generic_emu, implems_horiz_lmul_generic_emu

# Initialize globals dynamically
protos, categories, interfaces, scalar_implems, _raw_protos, _raw_interfaces, form_functions = _load_funcs_registry()
copy_interfaces = copy.deepcopy(interfaces)

_current_dir = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(_current_dir, "registry_scalar_isa.json"), "r") as f:
    scalar_isa = json.load(f)
from input_validation import validate_isa_config
validate_isa_config(scalar_isa, "scalar")

implems_generic_emu, implems_mask_generic_emu, implems_horiz_lmul_generic_emu = _load_generic_emu()
