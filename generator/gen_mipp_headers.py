#!/usr/bin/env python3
import sys
import re
import os
import shutil
import struct
import argparse
import copy
import time


path = os.getcwd()

sys.path.insert(1, path + "/helpers_headers/")

from tools import all_lmul, all_ldiv, clear_memo_caches, load_isa_config, is_defined_for_lmul, LMUL_DIRS
from registry import scalar_isa
from registry import scalar_implems
from registry import interfaces, categories

from include_gen import generate_mipp_h, _match_category
from utils_generator import generate_utils
from ci_generator import generate_c_interface
from cpp_generator import generate_cpp
from obj_generator import generate_obj

from include_gen import IncludeManager

include_gen_path = "../include/"
internal_gen_path = os.path.join(include_gen_path, "mipp", "internal")

# folder paths
simd_ext_path = os.path.join(internal_gen_path, "simd_ext")
interfaces_path = os.path.join(internal_gen_path, "interfaces")
templates_path = os.path.join(internal_gen_path, "templates")

def create_folder(folder_path):
    if not os.path.exists(folder_path):
        os.makedirs(folder_path)

def clean_folder(folder_path):
    try:
        shutil.rmtree(folder_path)
    except Exception as e:
        print(f"Failed to delete folder: {folder_path}. Reason: {e}")

def check_mipp_funcs_scalar_implems():
    should_exit_at_the_end = False
    for f in interfaces:
        mipp_funcs_datatypes = interfaces[f]["datatypes"]
        mipp_funcs_mask_variants = ["no_mask"]
        if ("variants" in interfaces[f]):
            if interfaces[f]["variants"].is_maskable():
                mipp_funcs_mask_variants = mipp_funcs_mask_variants + ["maskm"]
            if interfaces[f]["variants"].is_maskzable():
                mipp_funcs_mask_variants = mipp_funcs_mask_variants + ["maskz"]
            if interfaces[f]["variants"].is_masksable():
                mipp_funcs_mask_variants = mipp_funcs_mask_variants + ["masks"]

        if f not in scalar_implems:
            print("Panic: '" + f + "' function does not exist in 'scalar_implems'.")
            should_exit_at_the_end = True
            continue

        for mv in mipp_funcs_mask_variants:
            for dt in mipp_funcs_datatypes:
                found = False
                for ff in scalar_implems[f]:
                    if "datatypes" not in ff:
                        print("Panic: '" + f + "<" + dt + "," + mv + ">': \"datatypes\" field is missing in 'scalar_implems'.")
                        should_exit_at_the_end = True
                        continue
                    if "variants" not in ff:
                        print("Panic: '" + f + "<" + dt + "," + mv + ">': \"variants\" field is missing in 'scalar_implems'.")
                        should_exit_at_the_end = True
                        continue
                    if not ff["datatypes"] and not ff["variants"]:
                        found = True
                        break
                    if dt in ff["datatypes"] and not ff["variants"]:
                        found = True
                        break
                    if mv in ff["variants"] and not ff["datatypes"]:
                        found = True
                        break
                    if dt in ff["datatypes"] and mv in ff["variants"]:
                        found = True
                        break
                if not found:
                    print("Panic: '" + f + "<" + dt + "," + mv + ">' function is not defined in 'scalar_implems'.")
                    should_exit_at_the_end = True
                    continue

    if should_exit_at_the_end:
        sys.exit(-1)

def _parse_layers(layers_raw):
    """
    layers_raw: list[str] coming from argparse.
    Returns a set of normalized layer tokens.
    """
    if not layers_raw:
        return {"all"}

    normalized = set()
    for item in layers_raw:
        # allow comma-separated too: --layers sse,avx
        for tok in item.split(","):
            tok = tok.strip().lower()
            if tok:
                normalized.add(tok)
    return normalized

def _expand_layer_keywords(selected, isa_all):
    """
    Expand convenience keywords into concrete actions.
    Returns: (isa_layers_to_run, run_wrappers: bool)
      - isa_layers_to_run is a subset of isa_all (the ISAs discovered in simd_ext/)
      - run_wrappers means run generate_mipp_h + generate_c_interface + generate_cpp + generate_obj
    """
    isa_all = set(isa_all)

    # default == all
    if "all" in selected:
        return (set(isa_all), True)

    isa_layers = set()
    run_wrappers = False

    if "all_isas" in selected:
        isa_layers |= isa_all

    if "wrappers" in selected:
        run_wrappers = True

    # direct ISA tokens
    for tok in selected:
        if tok in isa_all:
            isa_layers.add(tok)

    # If user selected only ISA(s) and no explicit wrapper keyword, we keep wrappers off.
    # If you'd rather always regenerate wrappers whenever any ISA is regenerated,
    # uncomment the next line:
    # run_wrappers = run_wrappers or bool(isa_layers)

    unknown = selected - (isa_all | {"all", "all_isas", "wrappers"})
    if unknown:
        raise ValueError(f"Unknown layer keyword(s): {', '.join(sorted(unknown))}")

    return (isa_layers, run_wrappers)

def discover_and_sort_isas(path, limit_to_isas=None):
    """
    Scans the simd_ext directory, validates the existence of mandatory configuration files
    for each extension, and returns:
      - isas_dict: dict of isa_name -> isa_config
      - implems_dict: dict of isa_name -> (native_implems, emu_implems)
      - sorted_names: list of isa_names in topological order based on sub_isa dependencies
    """
    import os
    from tools import load_isa_config, list_simd_ext_names
    from registry import scalar_isa, scalar_implems

    simd_ext_dir = os.path.join(path, "simd_ext")
    subdirs = list_simd_ext_names()

    # Resolve active ISAs (including dependencies)
    if limit_to_isas is not None:
        invalid_isas = [ext for ext in limit_to_isas if ext not in subdirs]
        if invalid_isas:
            raise ValueError(f"Requested invalid SIMD extension(s) that do not exist: {', '.join(invalid_isas)}")

        active_isas = set(limit_to_isas)
        active_isas.add("scalar")  # Always include fallback

        changed = True
        while changed:
            changed = False
            for ext in list(active_isas):
                if ext == "scalar":
                    continue
                ext_dir = os.path.join(simd_ext_dir, ext)
                isa_json_path = os.path.join(ext_dir, f"{ext}_isa.json")
                if os.path.exists(isa_json_path):
                    with open(isa_json_path, "r") as f:
                        import json
                        isa = json.load(f)
                    sub = isa.get("sub_isa", None)
                    if sub and sub not in active_isas:
                        active_isas.add(sub)
                        changed = True
        subdirs = [d for d in subdirs if d in active_isas]

    isas_dict = {}
    implems_dict = {}

    for ext in subdirs:
        if ext == "scalar":
            isas_dict["scalar"] = scalar_isa
            implems_dict["scalar"] = (None, scalar_implems)
            continue

        # Validation checks
        ext_dir = os.path.join(simd_ext_dir, ext)
        mandatory_files = [
            f"{ext}_isa.json",
            f"{ext}_native_implems.json",
            f"{ext}_native_templates.json"
        ]
        missing = [f for f in mandatory_files if not os.path.exists(os.path.join(ext_dir, f))]
        if missing:
            raise FileNotFoundError(f"Missing mandatory configuration files for SIMD extension '{ext}': {', '.join(missing)}")

        # Load config
        isa, native, emu = load_isa_config(ext)
        isas_dict[ext] = isa
        implems_dict[ext] = (native, emu)

    # Topological sort based on sub_isa dependencies
    sorted_names = []
    visited = set()

    def visit(name):
        if name in visited:
            return
        visited.add(name)
        # scalar is the fallback, it doesn't have dependencies
        if name != "scalar":
            sub = isas_dict[name].get("sub_isa", None)
            if sub and sub in isas_dict:
                visit(sub)
        sorted_names.append(name)

    for name in isas_dict:
        visit(name)

    for name, isa in isas_dict.items():
        sub_name = isa.get("sub_isa")
        if sub_name and sub_name in isas_dict:
            isas_dict[sub_name]["super_isa"] = isa

    return isas_dict, implems_dict, sorted_names


def generate_public_headers(output_dir="../include", granularity="coarse"):
    """
    Generates granular public headers:
    - include/mipp/c/cat/<cat>.h
    - include/mipp/c/fun/<func>.h
    - include/mipp/cpp/cat/<cat>.hpp
    - include/mipp/cpp/fun/<func>.hpp

    In fine mode, additionally generates:
    - include/mipp/<wrapper>/cat/<v>/<l>/<cat>
    - include/mipp/<wrapper>/cat/<v>/<cat>
    - include/mipp/<wrapper>/cat/<l>/<cat>
    - include/mipp/<wrapper>/fun/<v>/<l>/<func>
    - include/mipp/<wrapper>/fun/<v>/<func>
    - include/mipp/<wrapper>/fun/<l>/<func>
    """
    mipp_dir = os.path.join(output_dir, "mipp")

    def _get_supported_variants(f_name):
        return interfaces[f_name]["variants"].variants()

    # the C++ Object API is in the C++ headers (publish_headers() merges its layers into the C++ Functional ones)
    wrappers_meta = [
        ("c", "h"),
        ("cpp", "hpp"),
    ]

    def _lmuls_of(f_name):
        """LMULs for which the function exists (no header for the LMULs where lo / hi / combine / wcvt have no result)."""
        proto = interfaces[f_name]["proto"]
        return [l for l, val in LMUL_DIRS.items() if is_defined_for_lmul(proto, val)]

    # 1. Categories
    for cat, funcs in categories.items():
        # Top-level category umbrellas: mipp/{c, cpp, obj}/cat/<cat>.{h, hpp}
        for w_name, ext in wrappers_meta:
            cat_dir = os.path.join(mipp_dir, w_name, "cat")
            os.makedirs(cat_dir, exist_ok=True)
            with open(os.path.join(cat_dir, f"{cat}.{ext}"), "w", encoding="utf-8") as f:
                f.write("#pragma once\n\n")
                f.write(f'#include "mipp/internal/interfaces/{w_name}/common.{ext}"\n')
                for fn in funcs:
                    # a function listed in several categories: its headers are in its home category
                    f.write(f'#include "mipp/internal/interfaces/{w_name}/functions/{_match_category(fn)}/{fn}.{ext}"\n')

        if granularity == "fine":
            cat_variants = sorted(list(set(v for fn in funcs for v in _get_supported_variants(fn))))
            cat_lmuls = list(LMUL_DIRS)

            for w_name, ext in wrappers_meta:
                # 1a. Atomic: cat/<v>/<l>/<cat>.{ext}
                for v in cat_variants:
                    funcs_in_v = [fn for fn in funcs if v in _get_supported_variants(fn)]
                    for l in cat_lmuls:
                        atom_dir = os.path.join(mipp_dir, w_name, "cat", v, l)
                        os.makedirs(atom_dir, exist_ok=True)
                        with open(os.path.join(atom_dir, f"{cat}.{ext}"), "w", encoding="utf-8") as f:
                            f.write("#pragma once\n\n")
                            f.write(f'#include "mipp/internal/interfaces/{w_name}/common.{ext}"\n')
                            for fn in funcs_in_v:
                                if l in _lmuls_of(fn):
                                    f.write(f'#include "mipp/internal/interfaces/{w_name}/functions/{_match_category(fn)}/{v}/{l}/{fn}.{ext}"\n')

                # 1b. Variant umbrella: cat/<v>/<cat>.{ext}
                for v in cat_variants:
                    funcs_in_v = [fn for fn in funcs if v in _get_supported_variants(fn)]
                    v_dir = os.path.join(mipp_dir, w_name, "cat", v)
                    os.makedirs(v_dir, exist_ok=True)
                    with open(os.path.join(v_dir, f"{cat}.{ext}"), "w", encoding="utf-8") as f:
                        f.write("#pragma once\n\n")
                        f.write(f'#include "mipp/internal/interfaces/{w_name}/common.{ext}"\n')
                        for fn in funcs_in_v:
                            f.write(f'#include "mipp/internal/interfaces/{w_name}/functions/{_match_category(fn)}/{v}/{fn}.{ext}"\n')

                # 1c. LMUL umbrella: cat/<l>/<cat>.{ext}
                for l in cat_lmuls:
                    l_dir = os.path.join(mipp_dir, w_name, "cat", l)
                    os.makedirs(l_dir, exist_ok=True)
                    with open(os.path.join(l_dir, f"{cat}.{ext}"), "w", encoding="utf-8") as f:
                        f.write("#pragma once\n\n")
                        f.write(f'#include "mipp/internal/interfaces/{w_name}/common.{ext}"\n')
                        for fn in funcs:
                            if l in _lmuls_of(fn):
                                f.write(f'#include "mipp/internal/interfaces/{w_name}/functions/{_match_category(fn)}/{l}/{fn}.{ext}"\n')

    # 2. Per-function headers: mipp/{c, cpp, obj}/fun/<fn>.{h, hpp}
    for fn in interfaces:
        cat = _match_category(fn)

        # mipp/c/fun/<fn>.h
        func_c_dir = os.path.join(mipp_dir, "c", "fun")
        os.makedirs(func_c_dir, exist_ok=True)
        with open(os.path.join(func_c_dir, f"{fn}.h"), "w", encoding="utf-8") as f:
            f.write(f"#pragma once\n#include \"mipp/internal/interfaces/c/functions/{cat}/{fn}.h\"\n")

        # mipp/cpp/fun/<fn>.hpp
        func_cpp_dir = os.path.join(mipp_dir, "cpp", "fun")
        os.makedirs(func_cpp_dir, exist_ok=True)
        with open(os.path.join(func_cpp_dir, f"{fn}.hpp"), "w", encoding="utf-8") as f:
            f.write(f"#pragma once\n#include \"mipp/internal/interfaces/cpp/functions/{cat}/{fn}.hpp\"\n")

        if granularity == "fine":
            func_variants = _get_supported_variants(fn)
            func_lmuls = _lmuls_of(fn)

            for w_name, ext in wrappers_meta:
                # 2a. Atomic: fun/<v>/<l>/<fn>
                for v in func_variants:
                    for l in func_lmuls:
                        atom_dir = os.path.join(mipp_dir, w_name, "fun", v, l)
                        os.makedirs(atom_dir, exist_ok=True)
                        with open(os.path.join(atom_dir, f"{fn}.{ext}"), "w", encoding="utf-8") as f:
                            f.write(f"#pragma once\n#include \"mipp/internal/interfaces/{w_name}/functions/{cat}/{v}/{l}/{fn}.{ext}\"\n")

                # 2b. Variant umbrella: fun/<v>/<fn>
                for v in func_variants:
                    v_dir = os.path.join(mipp_dir, w_name, "fun", v)
                    os.makedirs(v_dir, exist_ok=True)
                    with open(os.path.join(v_dir, f"{fn}.{ext}"), "w", encoding="utf-8") as f:
                        f.write(f"#pragma once\n#include \"mipp/internal/interfaces/{w_name}/functions/{cat}/{v}/{fn}.{ext}\"\n")

                # 2c. LMUL umbrella: fun/<l>/<fn>
                for l in func_lmuls:
                    l_dir = os.path.join(mipp_dir, w_name, "fun", l)
                    os.makedirs(l_dir, exist_ok=True)
                    with open(os.path.join(l_dir, f"{fn}.{ext}"), "w", encoding="utf-8") as f:
                        f.write(f"#pragma once\n#include \"mipp/internal/interfaces/{w_name}/functions/{cat}/{l}/{fn}.{ext}\"\n")


def isa_guard(name, isas):
    """Text of the guard `mipp/c/require_<name>.h` of the public headers of the ISA `name`: the compilation stops
    unless the ISA is the scalar one, the target, or an ISA that the target is built on (its sub_isa chain).
    isas: name -> descriptor of the generated ISAs."""
    def built_on(isa):
        res, sub = [], isa.get("sub_isa")
        while sub in isas:
            res.append(sub)
            sub = isas[sub].get("sub_isa")
        return res
    targets = [name] + sorted(other for other, cfg in isas.items() if name in built_on(cfg))
    guard = ("#pragma once\n"
             f"// Included by the public headers of {name.upper()} (<mipp/{{c,cpp}}/{name}/...>).\n\n"
             '#include "mipp/c/common.h"\n')
    if not isas[name].get("is_scalar", False):
        condition = " || ".join(f"defined(MIPP_{t.upper()})" for t in targets)
        guard += (f"\n#if !({condition})\n"
                  f'#error "MIPP: the headers of <mipp/{{c,cpp}}/{name}/...> need a target that has '
                  f'{name.upper()}: {", ".join(t.upper() for t in targets)}."\n'
                  "#endif\n")
    return guard


def generate_isa_public_headers(isas, output_dir="../include", every_isa=False):
    """
    Public headers of each ISA, next to the ones of the target: `mipp/{c, cpp, obj}/<isa>/{cat, fun}/...` is the
    tree of `mipp/{c, cpp, obj}/{cat, fun}/...` for the functions of `<isa>` (`mipp_<isa>_add_float32_m1` in C, the
    overloads and specializations on `vd<T, LMUL, <ISA>>` in C++, the functions on `Vd<T, LMUL, <ISA>>` in the Object
    API), whatever the target. They are how a program uses another ISA
    than its target: the scalar ISA, or an ISA that the target is built on (its `sub_isa`, and so on: SSE and AVX on
    AVX-512, NEON on SVE). The headers of the target never include them, and an ISA that is not allowed stops the
    compilation (`mipp/internal/interfaces/c/require_<isa>.h`).

    The tree mirrors the headers that the layer of the ISA wrote (`mipp/internal/simd_ext/<isa>/{c, cpp, obj}/functions/`):
    a function, a variant or an LMUL that the ISA does not have has no header.

    isas: configurations of the generated ISAs (the scalar one included).
    every_isa: False (`--no-multi-isa-headers`, the default) writes the headers of the scalar ISA only, which the
        generated tests take as reference; True (`--multi-isa-headers`, which also defines `MIPP_MULTI_ISA_HEADERS` in
        the common header) writes the ones of every generated ISA. The headers of an ISA that is not written are
        removed from an existing tree (`--no-clean`).
    """
    mipp_dir = os.path.join(output_dir, "mipp")
    by_name = {isa["name"]: isa for isa in isas}

    def write(path, includes):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("#pragma once\n" + "".join(f'#include "{inc}"\n' for inc in includes))

    for name, isa in by_name.items():
        # Guard: the ISA is the target, or the target is built on it (the scalar ISA is always allowed)
        require = f"mipp/c/require_{name}.h"
        if not every_isa and not isa.get("is_scalar", False):
            for api in ("c", "cpp"):
                shutil.rmtree(os.path.join(mipp_dir, api, name), ignore_errors=True)
            if os.path.exists(os.path.join(output_dir, require)):
                os.remove(os.path.join(output_dir, require))
            continue
        with open(os.path.join(output_dir, require), "w", encoding="utf-8") as f:
            f.write(isa_guard(name, by_name))

        for api, ext in (("c", "h"), ("cpp", "hpp")):
            internal = f"mipp/internal/simd_ext/{name}/{api}/functions"
            root = os.path.join(output_dir, internal)
            # headers written by the layer of the ISA: "<category>/[<variant>/][<lmul>/]<function>.<ext>"
            existing = set()
            for dirpath, _, files in os.walk(root):
                rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
                existing.update(f"{rel_dir}/{file}" for file in files if rel_dir != "." and file.endswith("." + ext))

            if isa.get("is_scalar", False):
                # the headers of the scalar layers are its public headers (publish_headers() moves them
                # to mipp/<api>/scalar/fun/ once every header is written): no forwarding header; the ones already
                # moved by a previous generation (--no-clean) are listed from there
                fun_root = os.path.join(mipp_dir, api, name, "fun")
                for dirpath, _, files in os.walk(fun_root):
                    rel_dir = os.path.relpath(dirpath, fun_root).replace(os.sep, "/")
                    sub_dir = "" if rel_dir == "." else f"{rel_dir}/"
                    existing.update(f"{_match_category(os.path.splitext(file)[0])}/{sub_dir}{file}"
                                    for file in files if file.endswith("." + ext))
                header = lambda rel: f"mipp/{api}/{name}/fun/{rel.split('/', 1)[1]}"
            else:
                # mipp/<api>/<isa>/fun/[<variant>/][<lmul>/]<function>
                for rel in sorted(existing):
                    write(os.path.join(mipp_dir, api, name, "fun", rel.split("/", 1)[1]), [require, f"{internal}/{rel}"])
                header = lambda rel: f"{internal}/{rel}"

            # mipp/<api>/<isa>/cat/[<variant>/][<lmul>/]<category>: the functions of the category that the ISA has
            shapes = sorted({os.path.dirname(rel.split("/", 1)[1]) for rel in existing})
            for cat, funcs in categories.items():
                for shape in shapes:
                    sub_dir = f"{shape}/" if shape else ""
                    rels = [f"{_match_category(fn)}/{sub_dir}{fn}.{ext}" for fn in funcs]
                    includes = [header(rel) for rel in rels if rel in existing]
                    if includes:
                        write(os.path.join(mipp_dir, api, name, "cat", shape, f"{cat}.{ext}"), [require] + includes)


def _merge_object_layer(output_dir, include_re):
    """
    The C++ Object API is in the C++ headers: each header of the Object layer of an ISA
    (`mipp/internal/simd_ext/<isa>/obj/functions/...`) is appended to the C++ Functional header of the same path
    (its own includes first, without the one of that header); the headers that only include other headers (the
    umbrellas) are dropped, as their C++ twins include the same functions. The common header of the Object API (the
    Vd and Vm classes) is appended to the one of the C++ Functional API, and the Object utilities to the C++ ones
    (`mipp/obj/{utils, patterns, transpose}.hpp` to `mipp/cpp/...`). `mipp/obj/` and `mipp_obj.hpp` are removed.
    """
    obj_inc = re.compile(r'("mipp/internal/(?:simd_ext/\w+|interfaces))/obj/')

    def append(src, dst):
        """Appends `src` to `dst` (or moves it when `dst` does not exist), without its `#pragma once` and without the
        include of `dst`; nothing for a header that only includes other headers."""
        dst_inc = os.path.relpath(dst, output_dir).replace(os.sep, "/")
        with open(src, encoding="utf-8") as f:
            lines = f.read().split("\n")
        code = [l for l in lines if l.strip() and not l.strip().startswith(("#pragma once", "#include", "//"))]
        if code:
            # the includes of the Object headers name the C++ headers that receive them
            lines = [obj_inc.sub(r"\1/cpp/", l) if include_re.match(l) else l for l in lines]
            keep = [l for l in lines if l.strip() != "#pragma once"
                    and not ((m := include_re.match(l)) and m.group(1) == dst_inc)]
            if os.path.exists(dst):
                with open(dst, encoding="utf-8") as f:
                    text = f.read()
                text = text.rstrip("\n") + "\n\n// C++ Object API\n" + "\n".join(keep).strip("\n") + "\n"
            else:
                text = "#pragma once\n" + "\n".join(keep)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        os.remove(src)

    simd_ext = os.path.join(output_dir, "mipp", "internal", "simd_ext")
    for isa in sorted(os.listdir(simd_ext)) if os.path.isdir(simd_ext) else []:
        obj_root = os.path.join(simd_ext, isa, "obj")
        for dirpath, _, files in os.walk(obj_root):
            for file in files:
                src = os.path.join(dirpath, file)
                append(src, os.path.join(simd_ext, isa, "cpp", os.path.relpath(src, obj_root)))
        shutil.rmtree(obj_root, ignore_errors=True)
    interfaces = os.path.join(output_dir, "mipp", "internal", "interfaces")
    if os.path.exists(os.path.join(interfaces, "obj", "common.hpp")):
        append(os.path.join(interfaces, "obj", "common.hpp"), os.path.join(interfaces, "cpp", "common.hpp"))
    shutil.rmtree(os.path.join(interfaces, "obj"), ignore_errors=True)
    for util in ("utils", "patterns", "transpose"):
        src = os.path.join(output_dir, "mipp", "obj", f"{util}.hpp")
        if os.path.exists(src):
            append(src, os.path.join(output_dir, "mipp", "cpp", f"{util}.hpp"))
    shutil.rmtree(os.path.join(output_dir, "mipp", "obj"), ignore_errors=True)
    if os.path.exists(os.path.join(output_dir, "mipp_obj.hpp")):
        os.remove(os.path.join(output_dir, "mipp_obj.hpp"))


def _inline_isa_layers(output_dir, isas, order, include_re, keep_all=False):
    """
    The C++ functions of the ISAs other than the scalar one are in the public headers: each header of
    `mipp/internal/simd_ext/<isa>/cpp/functions/<category>/<rest>` that has code (the C++ Functional and Object
    functions of the ISA, thin wrappers of its C functions) is pasted in `mipp/cpp/fun/<rest>`, in a block compiled
    when the ISA is the target (`#if defined(MIPP_<ISA>)`, in the order of `order`). The C implementations stay in
    `mipp/internal/simd_ext/<isa>/c/`. The `#if defined(MIPP_<ISA>)` chain of includes of the public header becomes
    these blocks, the include of the scalar header for the scalar target and, if the chain ended with an `#error`,
    the same error when no ISA is defined.

    The block of the code of an ISA that another ISA calls (SSE on AVX, AVX on AVX-512: the half-vectors, the
    functions that change the LMUL...), and of what this code calls, is compiled when the target is the ISA or an ISA
    built on it. With `keep_all` (`--multi-isa-headers`), the code of each header of an ISA is in its public header
    `mipp/cpp/<isa>/fun/<rest>` instead (after the guard `mipp/c/require_<isa>.h`), which the block of
    `mipp/cpp/fun/<rest>` and the headers of the other ISAs include.

    isas: configurations of the generated ISAs (name -> descriptor); order: the names of the ISAs other than the
    scalar one, an ISA after its sub_isa.
    """
    simd_ext = os.path.join(output_dir, "mipp", "internal", "simd_ext")
    atom_re = re.compile(r'^mipp/internal/simd_ext/(\w+)/(cpp)/functions/[^/]+/(.+)$')

    # headers of the layers of the ISAs: path -> (isa, public path, header of the ISA (--multi-isa-headers), text)
    headers = {}
    for name in order:
        for api in ("cpp",):
            for dirpath, _, files in os.walk(os.path.join(simd_ext, name, api, "functions")):
                for file in files:
                    path = os.path.join(dirpath, file)
                    rel = os.path.relpath(path, output_dir).replace(os.sep, "/")
                    m = atom_re.match(rel)
                    with open(path, encoding="utf-8") as f:
                        headers[rel] = (name, f"mipp/cpp/fun/{m.group(3)}", f"mipp/cpp/{name}/fun/{m.group(3)}",
                                        f.read())

    def allowed(name):
        """ISAs whose target compiles the code of `name`: `name` and the ones built on it (its sub_isa chain)."""
        res = []
        for other in order:
            sub = other
            while sub in isas:
                if sub == name:
                    res.append(other)
                    break
                sub = isas[sub].get("sub_isa")
        return res

    def includes(text):
        return [m.group(1) for m in map(include_re.match, text.split("\n")) if m and m.group(1) in headers]

    # the copies: the headers that an include of another ISA reaches, and what they include
    keep = set(headers) if keep_all else set()
    if not keep_all:
        todo = [t for rel, (name, _, _, text) in headers.items() for t in includes(text) if headers[t][0] != name]
        while todo:
            t = todo.pop()
            if t not in keep:
                keep.add(t)
                todo += includes(headers[t][3])

    def rewrite(text, isa, copy):
        """Includes of `text`, the code of `isa` (None: a header of no ISA), in a copy or in a public block."""
        out = []
        for line in text.split("\n"):
            m = include_re.match(line)
            if not (m and m.group(1) in headers):
                out.append(line)
                continue
            _, public, copy_path, _ = headers[m.group(1)]
            # with --multi-isa-headers, the code of the ISAs is in their own headers (the blocks of the public
            # headers include them); otherwise every header of an ISA is named by its public header
            out.append(f'#include "{copy_path}"' if keep_all else f'#include "{public}"')
        return "\n".join(out)

    chain_if = re.compile(r'^#(el)?if defined\(MIPP_(\w+)\)\s*$')
    rank = {name: i for i, name in enumerate(order)}
    for api in ("cpp",):
        for dirpath, _, files in os.walk(os.path.join(output_dir, "mipp", api)):
            for file in files:
                path = os.path.join(dirpath, file)
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                if "mipp/internal/simd_ext/" not in text:
                    continue
                dispatch = os.path.normpath(dirpath).startswith(os.path.normpath(os.path.join(output_dir, "mipp", api, "fun")))
                lines = text.split("\n")
                out, i = [], 0
                while i < len(lines):
                    m = chain_if.match(lines[i])
                    inc = include_re.match(lines[i + 1]) if m and i + 1 < len(lines) else None
                    # the dispatch of a function header (mipp/cpp/fun/): a chain of includes of headers of the ISAs
                    if not (dispatch and m and not m.group(1) and inc and "/cpp/functions/" in inc.group(1)):
                        out.append(lines[i])
                        i += 1
                        continue
                    # #if defined(MIPP_A) / #include / #elif defined(MIPP_B) / #include / ... [#else / #error] / #endif
                    branches, error = [], None
                    while i < len(lines) and not lines[i].startswith("#endif"):
                        m = chain_if.match(lines[i])
                        if m:
                            branches.append((m.group(2).lower(), include_re.match(lines[i + 1]).group(1)))
                            i += 2
                        elif lines[i].startswith("#else"):
                            error = lines[i + 1]
                            i += 2
                        else:
                            i += 1
                    i += 1  # #endif
                    blocks, scalar = [], None
                    for name, inc in sorted(branches, key=lambda b: rank.get(b[0], len(rank))):
                        if name == "scalar":  # its own headers (already moved: the include follows)
                            scalar = inc
                            continue
                        if inc not in headers:
                            continue
                        if keep_all:  # its code is in the header of the ISA, mipp/cpp/<isa>/fun/<rest>
                            code = [f'#include "{headers[inc][2]}"']
                        else:
                            code = [l for l in rewrite(headers[inc][3], name, False).split("\n")
                                    if l.strip() != "#pragma once"]
                        # compiled for the target, and also for the ISAs built on it when another ISA calls it
                        targets = allowed(name) if inc in keep and not keep_all else [name]
                        guard = " || ".join(f"defined(MIPP_{t.upper()})" for t in targets)
                        blocks += [f"#if {guard} // MIPP block: {name}"] + code
                        blocks += [f"#endif // MIPP block: {name}", ""]
                    if scalar:
                        blocks += ["#if defined(MIPP_SCALAR)", f'#include "{scalar}"', "#endif"]
                    if error:
                        names = " || ".join(f"defined(MIPP_{n.upper()})" for n, _ in branches)
                        blocks += [f"#if !({names})", error, "#endif"]
                    out += blocks
                new = rewrite("\n".join(out), None, False)
                if new != text:
                    with open(path, "w", encoding="utf-8", newline="") as f:
                        f.write(new)
    for rel, (name, _, copy_path, text) in headers.items():
        if keep_all:
            require = os.path.join(output_dir, "mipp", "c", f"require_{name}.h")
            if not os.path.exists(require):
                with open(require, "w", encoding="utf-8", newline="") as f:
                    f.write(isa_guard(name, isas))
            first, _, rest = rewrite(text, name, True).partition("\n")
            dst = os.path.join(output_dir, copy_path)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w", encoding="utf-8", newline="") as f:
                f.write(f'{first}\n#include "mipp/c/require_{name}.h"\n{rest}')
        os.remove(os.path.join(output_dir, rel))
    for name in order:
        for dirpath, _, files in os.walk(os.path.join(simd_ext, name, "cpp", "functions"), topdown=False):
            if not os.listdir(dirpath):
                os.rmdir(dirpath)


def publish_headers(output_dir="../include", isas=None, order=None, multi_isa_headers=False):
    """
    Final layout of the generated tree, once every header is written (also by a partial generation with
    `--no-clean`): the layers of the C++ Object API are merged into the C++ ones (`_merge_object_layer()`), the
    headers that the generators write in `mipp/internal/` but that are public, or that have a shorter path, are
    moved, without forwarding header, and the includes of the whole tree follow.

    - The interface headers: `mipp/internal/interfaces/{c, cpp}/functions/<category>/<rest>` become
      `mipp/{c, cpp}/fun/<rest>` (the dispatch to the target; `<rest>`: `[<variant>/][<lmul>/]<function>`), and
      their common headers `mipp/{c, cpp}/common.h(pp)`.
    - The headers of the functions of the scalar ISA: `mipp/internal/simd_ext/scalar/{c, cpp}/functions/<category>/<rest>`
      become `mipp/{c, cpp}/scalar/fun/<rest>`, with the guard `mipp/c/require_scalar.h` (the ISA detection of the
      common header), and the other headers of these layers (`common.h(pp)`, the glue header `mipp_scalar.h`)
      `mipp/{c, cpp}/scalar/`: `mipp/internal/simd_ext/` only has the layers of the other ISAs.

    The other includes of a forwarding header that a moved header replaces are kept. In the whole tree, an include
    of a header of the Object API becomes the one of the C++ header that has its content, and an include of the file
    itself is removed.
    """
    include_re = re.compile(r'^\s*#\s*include\s*"([^"]+)"\s*$')
    _merge_object_layer(output_dir, include_re)
    # (source directory, destination directory, guard, the first level (<category>) is removed)
    moves = []
    file_moves = []
    for api, ext in (("c", "h"), ("cpp", "hpp")):
        moves.append((f"mipp/internal/interfaces/{api}/functions", f"mipp/{api}/fun", None, True))
        moves.append((f"mipp/internal/simd_ext/scalar/{api}/functions", f"mipp/{api}/scalar/fun",
                      "mipp/c/require_scalar.h", True))
        moves.append((f"mipp/internal/simd_ext/scalar/{api}", f"mipp/{api}/scalar", None, False))
        file_moves.append((f"mipp/internal/interfaces/{api}/common.{ext}", f"mipp/{api}/common.{ext}"))
    # relative includes of the glue headers next to a moved directory of functions (mipp_scalar.h:
    # '"functions/<category>/'), made absolute
    relative = {os.path.normpath(os.path.join(output_dir, os.path.dirname(src_rel))): dst_rel
                for src_rel, dst_rel, _, strip in moves if strip}
    relative_re = re.compile(r'(#include\s*)"functions/[^/"]+/')
    for src_rel, dst_rel in file_moves:
        if os.path.exists(os.path.join(output_dir, src_rel)):
            os.makedirs(os.path.dirname(os.path.join(output_dir, dst_rel)), exist_ok=True)
            os.replace(os.path.join(output_dir, src_rel), os.path.join(output_dir, dst_rel))
    for src_rel, dst_rel, guard, strip in moves:
        root = os.path.join(output_dir, src_rel)
        for dirpath, _, files in os.walk(root, topdown=False):
            rel_dir = os.path.relpath(dirpath, root)
            if rel_dir == "." and strip:
                continue
            parts = [] if rel_dir == "." else rel_dir.split(os.sep)
            glue_dst = relative.get(os.path.normpath(dirpath))
            for file in files:
                src = os.path.join(dirpath, file)
                dst = os.path.join(output_dir, dst_rel, *(parts[1:] if strip else parts), file)
                src_inc = "/".join([src_rel] + parts + [file])
                extra = [guard] if guard else []
                if os.path.exists(dst):
                    with open(dst, encoding="utf-8") as f:
                        for line in f:
                            m = include_re.match(line)
                            if m and m.group(1) != src_inc and m.group(1) not in extra:
                                extra.append(m.group(1))
                with open(src, encoding="utf-8") as f:
                    text = f.read()
                if glue_dst:
                    text = relative_re.sub(rf'\1"{glue_dst}/', text)
                head = "".join(f'#include "{inc}"\n' for inc in extra)
                first, _, rest = text.partition("\n")
                text = f"{first}\n{head}{rest}" if first.strip() == "#pragma once" else head + text
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
                os.remove(src)
            if os.path.isdir(dirpath) and not os.listdir(dirpath):
                os.rmdir(dirpath)
        if os.path.isdir(root) and not os.listdir(root):
            os.rmdir(root)
    if isas:
        _inline_isa_layers(output_dir, isas, [n for n in order if n in isas and n != "scalar"], include_re,
                           keep_all=multi_isa_headers)
    for empty in ("mipp/internal/interfaces/c", "mipp/internal/interfaces/cpp", "mipp/internal/interfaces",
                  "mipp/internal/simd_ext/scalar"):
        path = os.path.join(output_dir, empty)
        if os.path.isdir(path) and not os.listdir(path):
            os.rmdir(path)

    # Includes: the Object API first (its headers are in the C++ ones), then '"<source>/[<category>/]' ->
    # '"<destination>/' (the directories of functions before their parent directory) and the moved files
    rules = [(re.compile(r'"mipp/internal/simd_ext/(\w+)/obj/'), r'"mipp/internal/simd_ext/\1/cpp/'),
             (re.compile(r'"mipp/internal/interfaces/obj/'), '"mipp/internal/interfaces/cpp/'),
             (re.compile(r'"mipp/obj/'), '"mipp/cpp/'),
             (re.compile(r'"mipp_obj\.hpp"'), '"mipp.hpp"')]
    rules += [(re.compile(rf'"{re.escape(src_rel)}/' + (r'[^/"]+/' if strip else "")), f'"{dst_rel}/')
              for src_rel, dst_rel, _, strip in moves]
    rules += [(re.compile(rf'"{re.escape(src_rel)}"'), f'"{dst_rel}"') for src_rel, dst_rel in file_moves]
    for dirpath, _, files in os.walk(output_dir):  # mipp/ and the global headers mipp.h, mipp.hpp
        for file in files:
            path = os.path.join(dirpath, file)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            new = text
            if "mipp/internal/" in new or "mipp/obj/" in new or "mipp_obj.hpp" in new:
                for pattern, repl in rules:
                    new = pattern.sub(repl, new)
                # an include of the file itself (an Object header that included its C++ twin); the repeated
                # includes are kept: they can be in different branches of an #if
                own = os.path.relpath(path, output_dir).replace(os.sep, "/")
                new = "\n".join(line for line in new.split("\n")
                                 if not ((m := include_re.match(line)) and m.group(1) == own))
            if new != text:
                with open(path, "w", encoding="utf-8", newline="") as f:
                    f.write(new)


def build_arg_parser():
    """Command-line parser of gen_mipp_headers.py (also rendered in the CLI reference by gen_mipp_docs.py)."""
    from tools import list_simd_ext_names
    from helpers_docs.cli import MippHelpFormatter, set_examples
    available_isas = list_simd_ext_names()
    isa_values = ", ".join(f"'{isa}'" for isa in available_isas)

    parser = argparse.ArgumentParser(
        prog="gen_mipp_headers.py",
        formatter_class=MippHelpFormatter,
        description=(
            "Generate the MIPP headers in '../include/' from the JSON files of 'generator/'.\n\n"
            "The script validates the JSON files and runs the audits, generates the C code of each ISA "
            "(one layer per directory of 'simd_ext/'), then the C, C++ Functional and C++ Object "
            "interfaces and the public headers. It ends with a table of the number of functions per "
            "implementation level and per ISA."
        ),
    )
    parser.add_argument(
        "-l", "--layers",
        nargs="+",
        metavar="LAYER",
        default=["all"],
        help=(
            "Parts of the tree to (re)generate: an ISA layer (one per directory of 'simd_ext/'), "
            "'all_isas' (every ISA layer), 'wrappers' (the C, C++ Functional and C++ Object interfaces "
            "and the public headers) or 'all'. Comma-separated lists are accepted. Mostly useful with "
            f"--no-clean, to regenerate a part of an existing tree. ISA layers: {isa_values}."
        ),
    )
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help="Do not delete '../include/' before generating. Needed when --layers regenerates only a part of the tree.",
    )
    parser.add_argument(
        "--simd-ext",
        nargs="+",
        metavar="ISA",
        default=["all"],
        help=(
            "ISAs present in the generated tree ('all' for every directory of 'simd_ext/'; "
            "comma-separated lists are accepted). The 'sub_isa' chain of each selected ISA and the "
            "scalar fallback are always added: '--simd-ext avx512' generates AVX-512, AVX, SSE and "
            f"scalar. ISAs: {isa_values}."
        ),
    )
    parser.add_argument(
        "--header-type",
        choices=["function_header", "category_header"],
        default="function_header",
        help=(
            "Organization of the internal headers: one header per function ('function_header') or "
            "one header per category ('category_header', experimental)."
        ),
    )
    parser.add_argument(
        "--granularity",
        choices=["coarse", "fine"],
        default="fine",
        help=(
            "'coarse': one public header per function and per category ('<mipp/cpp/fun/add.hpp>'). "
            "'fine': in addition, one header per mask variant, per LMUL and per (variant, LMUL) pair "
            "('<mipp/cpp/fun/m/m2/add.hpp>'), built on atomic internal headers."
        ),
    )
    parser.add_argument(
        "--multi-isa-headers",
        action=argparse.BooleanOptionalAction,
        default=False,
        help=(
            "Also write the public headers of each ISA ('<mipp/cpp/avx/fun/add.hpp>': the functions of one "
            "ISA, for a program that uses an ISA its target is built on, such as AVX on AVX-512 or NEON on "
            "SVE), and define 'MIPP_MULTI_ISA_HEADERS' in the generated headers. They are one more public tree per "
            "ISA. The ones of the scalar ISA ('<mipp/cpp/scalar/fun/add.hpp>') are always written."
        ),
    )
    parser.add_argument(
        "--audit",
        nargs="+",
        metavar="AUDIT",
        choices=["levels", "dead-code", "duplicates", "json-structure", "all", "none"],
        default=["all"],
        help=(
            "Audits to run. They print warnings and never stop the generation (the validation checks "
            "always run and do). 'levels': an implementation is in the file of the wrong level. "
            "'dead-code': templates and implementations that are never used. 'duplicates': "
            "overlapping implementations of the same function and datatype. 'json-structure': unsorted "
            "keys and empty lists in the JSON files."
        ),
    )
    set_examples(parser, [
        ("./gen_mipp_headers.py", "every ISA, fine granularity (as in the CI)"),
        ("./gen_mipp_headers.py --granularity coarse", "every ISA, coarse granularity"),
        ("./gen_mipp_headers.py --multi-isa-headers", "with the public headers of each ISA"),
        ("./gen_mipp_headers.py --simd-ext neon --audit none", "NEON and scalar only, no audit"),
        ("./gen_mipp_headers.py --layers neon --no-clean", "regenerate the NEON layer in place"),
    ])
    return parser


def main(argv=None):
    from tools import list_simd_ext_names
    available_isas = list_simd_ext_names()

    args = build_arg_parser().parse_args(argv)

    import input_validation
    input_validation.ACTIVE_AUDITS = set()
    if args.audit:
        has_none = False
        for a in args.audit:
            for item in a.split(","):
                if item.strip().lower() == "none":
                    has_none = True
        
        if not has_none:
            for a in args.audit:
                for item in a.split(","):
                    item = item.strip().lower()
                    if item == "all":
                        input_validation.ACTIVE_AUDITS.update(["levels", "dead-code", "duplicates", "json-structure"])
                    elif item in ("levels", "dead-code", "duplicates", "json-structure"):
                        input_validation.ACTIVE_AUDITS.add(item)

    input_validation.audit_json_files_structure(path)

    # Audit generic templates now that ACTIVE_AUDITS is populated
    import registry
    if registry.generic_flat_implems is not None and registry.generic_data_templates is not None:
        input_validation.audit_generic_templates_dead_code(
            registry.generic_flat_implems, registry.generic_data_templates
        )
    
    if registry.categories is not None and registry.interfaces is not None:
        input_validation.validate_categories_logical_integrity(
            registry.categories, registry.interfaces
        )


    # check that all mipp funcs have a scalar implem before to start
    check_mipp_funcs_scalar_implems()

    # Clear tracking sets for separators to handle multiple runs/interactive environments cleanly
    from codegen.lmul_orchestrator import seen_lmul_separators, seen_ldiv_separators, lmul1_definitions
    seen_lmul_separators.clear()
    seen_ldiv_separators.clear()
    lmul1_definitions.clear()

    selected = _parse_layers(args.layers)
    isa_layers, run_wrappers = _expand_layer_keywords(selected, available_isas)

    # Parse limit_to_isas from --simd-ext
    limit_to_isas = None
    if args.simd_ext:
        parsed_isas = set()
        for item in args.simd_ext:
            for tok in item.split(","):
                tok = tok.strip().lower()
                if tok:
                    parsed_isas.add(tok)
        if "all" not in parsed_isas:
            limit_to_isas = parsed_isas

    # Auto-discovery, validation and sorting of SIMD extensions
    isas_dict, implems_dict, sorted_names = discover_and_sort_isas(path, limit_to_isas=limit_to_isas)

    if registry.implems_generic_emu is not None:
        emu_dicts = {
            "implems_generic_emu": registry.implems_generic_emu,
            "implems_mask_generic_emu": registry.implems_mask_generic_emu,
            "implems_horiz_lmul_generic_emu": registry.implems_horiz_lmul_generic_emu,
        }
        input_validation.audit_generic_emu_dead_code(emu_dicts, isas_dict, implems_dict)

    print("=" * 85)
    print(" MIPP Header Generator")
    print("=" * 85)
    print(f"  LMUL options: {all_lmul} | LDIV options: {all_ldiv}")
    print("-" * 85)

    # clean all (optional)
    if not args.no_clean:
        print("  ➔ Cleaning old generated files...", end="", flush=True)
        t0 = time.perf_counter()
        clean_folder(include_gen_path)
        print(f" Done (elapsed time: {time.perf_counter() - t0:.3f} sec)!")

    # create folders (always ensure these exist)
    for folder in [simd_ext_path, interfaces_path, templates_path]:
        create_folder(folder)


    # CREATE INCLUDE MANAGER
    include_manager = IncludeManager(sorted_names, mode=args.header_type, granularity=args.granularity,
                                     multi_isa_headers=args.multi_isa_headers)
    include_manager.set_isa_configs(isas_dict)

    # ISA generators
    from c_generator import generate_c_layer
    for name in sorted_names:
        if name in isa_layers:
            clear_memo_caches()
            display_name = name.upper() if name != 'avx512' else 'AVX-512'
            display_name = display_name if name != 'scalar' else 'Scalar'
            display_name = display_name if name != 'rvv' else 'RVV1.0'
            print(f"  ➔ Generating {display_name}...", end="", flush=True)
            t0 = time.perf_counter()
            if name == "scalar":
                # import scalar_gen dynamically
                import importlib
                scalar_path = os.path.join(path, "simd_ext", "scalar")
                if scalar_path not in sys.path:
                    sys.path.insert(1, scalar_path)
                scalar_gen_module = importlib.import_module("scalar_gen")
                scalar_gen = getattr(scalar_gen_module, "scalar_gen")
                scalar_gen(include_manager)
            else:
                native, emu = implems_dict[name]
                generate_c_layer(isas_dict[name], include_manager, native, emu)
            print(f" Done (elapsed time: {time.perf_counter() - t0:.3f} sec)!")

    # Wrappers / top-level headers
    if run_wrappers:
        print("  ➔ Generating wrappers & C/C++ interface...", end="", flush=True)
        t0 = time.perf_counter()
        generate_mipp_h(include_manager)
        isa_list = [isas_dict[name] for name in sorted_names]
        generate_c_interface(isa_list, include_manager, multi_isa=args.multi_isa_headers)
        generate_cpp(include_manager, isa_list, all_isa_names=available_isas)
        generate_obj(include_manager, isa_list, output_dir=include_gen_path)
        generate_public_headers(output_dir=include_gen_path, granularity=args.granularity)
        generate_isa_public_headers(isa_list, output_dir=include_gen_path, every_isa=args.multi_isa_headers)
        generate_utils(output_dir=include_gen_path)
        print(f" Done (elapsed time: {time.perf_counter() - t0:.3f} sec)!")

    # Inlining forced on the functions with an immediate dispatch (tools.force_inline_headers), once every header is
    # written: the layers still open (C++ templates) are flushed first
    for layer_name in list(include_manager.layers) + sorted({k[0] for k in include_manager.atomic_files}):
        include_manager.close_layer_fds(layer_name)
    from tools import force_inline_headers
    force_inline_headers(os.path.join(include_gen_path, "mipp"), interfaces)

    # Print summary table at the end
    print_summary_table(include_gen_path, sorted_names)

    # The layers of the C++ Object API are merged into the C++ ones, the interface headers and the headers of the
    # scalar layers become the public headers mipp/{c,cpp}/fun/ and mipp/{c,cpp}/scalar/ (after the summary table,
    # which reads the C headers of every layer in mipp/internal/simd_ext/)
    publish_headers(include_gen_path, isas=isas_dict, order=sorted_names, multi_isa_headers=args.multi_isa_headers)

def print_summary_table(include_dir, sorted_names=None):
    import os
    import glob
    import re

    def classify_func_name(func_name):
        m = re.search(r'_(m|d)(\d+)', func_name)
        if m and int(m.group(2)) != 1:
            return "LM/D"
        # The variant comes before the LMUL suffix: mipp_<isa>_add_float32_maskm_m1
        if re.search(r'_(maskm|maskz|masks)(_|$)', func_name):
            return "Msk"
        return "Std"

    # Dynamic ISA detection: use sorted_names if provided, otherwise scan the filesystem
    simd_ext_dir = os.path.join(include_dir, "mipp", "internal", "simd_ext")
    if not os.path.isdir(simd_ext_dir):
        simd_ext_dir = os.path.join(include_dir, "simd_ext")
    if sorted_names is not None:
        candidate_isas = sorted_names
    else:
        if not os.path.isdir(simd_ext_dir):
            return
        candidate_isas = sorted(os.listdir(simd_ext_dir))

    # Keep only ISAs that actually have generated C function headers
    existing_isas = []
    for isa in candidate_isas:
        isa_dir = os.path.join(simd_ext_dir, isa, "c", "functions")
        if os.path.isdir(isa_dir):
            existing_isas.append(isa)

    if not existing_isas:
        return

    # Print Table Header
    print("\n" + "="*167)
    print(" MIPP IMPLEMENTATION LEVEL SUMMARY")
    print("="*167)
    
    # Header row 1: Levels
    h1 = f"{'Extension':<12} | {'Level 0 (Native)':^33} | {'Level 1 (Dedicated)':^33} | {'Level 2 (Generic)':^33} | {'Level 3 (Scalar)':^33} | {'Stubs':>8}"
    print(h1)
    
    # Header row 2: Sub-columns
    sub_cols = f"{'Std':^5} {'Msk':^5} {'LM/D':^6} | {'Total':^12}"
    h2 = f"{'':<12} | {sub_cols} | {sub_cols} | {sub_cols} | {sub_cols} | {'':>8}"
    print(h2)
    print("-" * 167)

    for isa in existing_isas:
        stats = {
            0: {"Std": 0, "Msk": 0, "LM/D": 0},
            1: {"Std": 0, "Msk": 0, "LM/D": 0},
            2: {"Std": 0, "Msk": 0, "LM/D": 0},
            3: {"Std": 0, "Msk": 0, "LM/D": 0},
            "stub": 0
        }
        
        isa_dir = os.path.join(simd_ext_dir, isa, "c", "functions")
        files = glob.glob(os.path.join(isa_dir, "**", "*.h"), recursive=True)
            
        # Read all files and extract function levels and categories
        for filepath in files:
            try:
                with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                    current_func = None
                    for line in f:
                        if line.startswith("static ") or line.startswith("inline ") or (" static " in line) or (" inline " in line):
                            m = re.search(r'(mipp_\w+)\s*\(', line)
                            if m:
                                current_func = m.group(1)
                        
                        if "Level 0" in line:
                            if current_func:
                                stats[0][classify_func_name(current_func)] += 1
                        elif "Level 1" in line:
                            if current_func:
                                stats[1][classify_func_name(current_func)] += 1
                        elif "Level 2" in line:
                            if current_func:
                                stats[2][classify_func_name(current_func)] += 1
                        elif "Level 3" in line:
                            if current_func:
                                stats[3][classify_func_name(current_func)] += 1
                        elif "MIPP panic" in line:
                            stats["stub"] += 1
            except Exception:
                pass
                
        # Calculate totals for each category to compute percentages
        totals = {
            "Std": sum(stats[lvl]["Std"] for lvl in [0, 1, 2, 3]),
            "Msk": sum(stats[lvl]["Msk"] for lvl in [0, 1, 2, 3]),
            "LM/D": sum(stats[lvl]["LM/D"] for lvl in [0, 1, 2, 3])
        }
        
        def fmt_tot_cell(val, total):
            if total == 0:
                pct_str = "(0%)"
            else:
                pct = (val / total) * 100
                pct_str = f"({pct:.0f}%)"
            return f"{val:>5} {pct_str:>6}"

        def fmt_level(level, isa_name):
            if isa_name == "scalar" and level > 0:
                return f"{'N/A':>5} {'N/A':>5} {'N/A':>6} | {'N/A':>12}"

            std_val = stats[level]["Std"]
            msk_val = stats[level]["Msk"]
            lmd_val = stats[level]["LM/D"]
            tot_val = std_val + msk_val + lmd_val
            
            total_all = totals["Std"] + totals["Msk"] + totals["LM/D"]
            
            return f"{std_val:>5} {msk_val:>5} {lmd_val:>6} | {fmt_tot_cell(tot_val, total_all)}"

        stub_print = "N/A" if isa == "scalar" else str(stats["stub"])
        print(f"{isa:<12} | {fmt_level(0, isa)} | {fmt_level(1, isa)} | {fmt_level(2, isa)} | {fmt_level(3, isa)} | {stub_print:>8}")
    print("="*167 + "\n")

if __name__ == "__main__":
    main()
