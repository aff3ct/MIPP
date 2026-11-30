#!/usr/bin/env python3
"""
MIPP Documentation Generator (gen_mipp_docs.py)
Generates Markdown reference pages for MIPP functions and ISA capability matrices.
"""
import sys
import os
import shutil
import json
import copy
import io
import re

path = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, path)
sys.path.insert(1, os.path.join(path, "helpers_headers"))
sys.path.insert(1, os.path.join(path, "simd_ext", "scalar"))

from tools import (
    load_isa_config,
    all_datatypes,
    all_datatypes_cart_prod,
    all_datatypes_same_size,
    all_datatypes_widenning,
    build_func_name,
    build_func_name_short,
    build_proto,
)
from registry import (
    interfaces,
    categories,
    scalar_isa,
    scalar_implems,
)
from gen_mipp_headers import discover_and_sort_isas
from c_generator import resolve_lmul_in_isa, register_all_candidates
from codegen.candidate_resolver import resolve_candidates
from scalar_gen import gen_c_functions_scalar_one
from name_builder import is_defined_for_lmul, is_defined_for_dt_lmul, resolve_ret_lmul, changes_lmul
from codegen.ldiv_mask import compute_changing_levels

# Load Centralized Function Documentation Metadata
funcs_docs_path = os.path.join(path, "helpers_headers", "funcs_docs.json")
if os.path.exists(funcs_docs_path):
    with open(funcs_docs_path, "r", encoding="utf-8") as f:
        funcs_docs = json.load(f)
else:
    funcs_docs = {}
# scalar forms without an entry of their own: the description and the formula of their base (forms.expand_docs)
import forms
from registry import _raw_interfaces, form_functions
forms.expand_docs(funcs_docs, _raw_interfaces, form_functions)


def form_groups():
    """{function: [(letters, name), ...]}: the functions that have scalar forms (`add_vs`,
    `fmadd_vvs`...), with the function itself first, written with one `v` per operand (`vv`), then
    its forms in the order of the registry. `lshift_vs`, `rshift_vs` and `rshiftl_vs`, declared as
    functions of their own, are the `vs` forms of `lshift`, `rshift` and `rshiftl`."""
    letters_of = {}
    for name, base in form_functions.items():
        letters_of.setdefault(base, []).append(name[len(base) + 1:])
    for func in interfaces:
        base, _, letters = func.rpartition("_")
        if func not in form_functions and base in interfaces and re.fullmatch(r"[vs]*s[vs]*", letters):
            letters_of.setdefault(base, []).append(letters)
    return {base: [("v" * len(letters[0]), base)] + [(f, f"{base}_{f}") for f in letters]
            for base, letters in letters_of.items()}


# A function and its forms share a page of the documentation and a card of the API Explorer
FORM_GROUPS = form_groups()
FORM_BASE = {name: base for base, members in FORM_GROUPS.items() for _, name in members[1:]}


def page_of(func):
    """Function whose page documents `func`: its base for a scalar form, itself otherwise."""
    return FORM_BASE.get(func, func)


def _split_page(text):
    """(lines before the first section, [(heading, lines)]) of a function page, cut at its `## ` headings."""
    preamble, sections = [], []
    for line in text.split("\n"):
        if line.startswith("## "):
            sections.append((line, []))
        elif sections:
            sections[-1][1].append(line)
        else:
            preamble.append(line)
    return preamble, sections


def _merge_form_bodies(bodies):
    """Body of a section for a function and its forms, `bodies` being [(letters, lines)]: the
    common body when they are all the same, otherwise one tab per form. What they share around
    their own tabs (an introduction, the `<div markdown>` that wraps them) stays outside."""
    texts = [lines for _, lines in bodies]
    if all(t == texts[0] for t in texts):
        return texts[0]
    pre = suf = 0
    if all(any(l.startswith("=== ") for l in t) for t in texts):
        first_tab = min(next(i for i, l in enumerate(t) if l.startswith("=== ")) for t in texts)
        while pre < first_tab and all(t[pre] == texts[0][pre] for t in texts):
            pre += 1
        shortest = min(len(t) for t in texts) - pre
        while suf < shortest and all(t[-1 - suf] == texts[0][-1 - suf] for t in texts) \
                and not texts[0][-1 - suf].startswith((" ", "=== ")):
            suf += 1
    out = list(texts[0][:pre])
    for letters, lines in bodies:
        own = lines[pre:len(lines) - suf]
        while own and not own[0]:
            own = own[1:]
        while own and not own[-1]:
            own = own[:-1]
        out += [f'=== "`{letters}`"', ""] + [("    " + l if l else "") for l in own] + [""]
    return out + (texts[0][len(texts[0]) - suf:] if suf else [])


def merge_form_pages(base, members):
    """Page of the function `base` and of its scalar forms, from their own pages (`members`:
    [(letters, name, text)], the function first): the sections of the function, with one tab per
    form where the forms differ (linked across the sections by content.tabs.link)."""
    pages = [(letters, name) + _split_page(text) for letters, name, text in members]
    out = list(pages[0][2])
    while out and not out[-1]:
        out.pop()
    scalar = ("A scalar `int32_t` count takes the place of the vector of counts and is used for every lane"
              if base in ("lshift", "rshift", "rshiftl") else
              "A scalar of the element type takes the place of a vector and is used for every lane")
    out += ["", "## Scalar Forms", "",
            f"{scalar} ([Scalar Forms](../../user/scalar_forms.md)). The sections below have one tab per form.", "",
            "| Form | Operands | C function | Semantics |", "| :--- | :--- | :--- | :--- |"]
    for letters, name in [(l, n) for l, n, _, _ in pages]:
        operands = ", ".join("vector" if c == "v" else "scalar" for c in letters)
        latex = funcs_docs.get(name, {}).get("latex", "").replace("|", "\\vert ")
        out.append(f"| `{letters}` | {operands} | `mipp_{name}_[type]` | " + (f"\\({latex}\\)" if latex else "") + " |")
    out.append("")
    headings = []
    for _, _, _, sections in pages:
        headings += [h for h, _ in sections if h not in headings]
    for heading in headings:
        bodies = [(letters, dict(sections)[heading]) for letters, _, _, sections in pages if heading in dict(sections)]
        body = _merge_form_bodies(bodies)
        out += [heading] + ([""] if body and body[0] else []) + body
    return "\n".join(out)

# Test properties of the functions, resolved with the test generator (helpers_docs/test_specs.py)
_resolved_test_specs = None


def resolved_test_specs():
    global _resolved_test_specs
    if _resolved_test_specs is None:
        from helpers_docs.test_specs import resolve_all
        _resolved_test_specs = resolve_all(os.path.dirname(path), list(interfaces))
    return _resolved_test_specs

dict_datatypes_short = {
    "int8": "i8",
    "int16": "i16",
    "int32": "i32",
    "int64": "i64",
    "uint8": "u8",
    "uint16": "u16",
    "uint32": "u32",
    "uint64": "u64",
    "float32": "f32",
    "float64": "f64",
}

all_datatypes_short = [dict_datatypes_short[dt] for dt in all_datatypes]

def pair_to_short(pair_str):
    src, dst = pair_str.split(",")
    return f"{dict_datatypes_short.get(src, src)}&rarr;{dict_datatypes_short.get(dst, dst)}"

all_datatypes_short_cart_prod = [pair_to_short(p) for p in all_datatypes_cart_prod]
all_datatypes_same_size_short = [pair_to_short(p) for p in all_datatypes_same_size]
all_datatypes_widenning_short = [pair_to_short(p) for p in all_datatypes_widenning]


def is_pair_function(func_name):
    """True if the datatypes of the function are (source,destination) pairs of different types
    (cast, cvt, wcvt, ncvt, ...), deduced from the registry."""
    for dt in interfaces[func_name]["datatypes"]:
        parts = dt.split(",")
        if len(parts) == 2 and parts[0] != parts[1]:
            return True
    return False


def is_indexed_function(func_name):
    """True for gather / scatter: their datatypes are (data,index) pairs, and the index register
    ("fixeddatatype": "ret" and "lmul": "ratio" in the registry) has a type and an LMUL of its own, T_IDX in C++.
    The accumulator of dot2 / dot4 has the type of the result too, but the LMUL of the other registers."""
    return any(arg.get("type") == "reg" and arg.get("fixeddatatype") == "ret" and arg.get("lmul") == "ratio"
               for arg in interfaces[func_name]["proto"]["args"])


# Comment under the prototypes of gather / scatter: what the LMUL of their index register is
IDX_LMUL_NOTE = ("// idx_lmul<T, T_IDX>(L) = L * sizeof(T_IDX) / sizeof(T): the LMUL that gives the indices as many lanes as "
                 "the data (float64 data with uint32 indices: LMUL 1/2, written -2)")


def pair_arg_datatype(arg, dt_par, dt_ret):
    """Datatype of a register argument of a function on datatype pairs: the first type of the pair, the second one
    ("ret": the accumulator of dot4), a category of the width of the first one ("int": the signed operand of
    dot4us) or a fixed datatype."""
    fd = arg.get("fixeddatatype", False)
    if fd is False or fd == "par":
        return dt_par
    if fd == "ret":
        return dt_ret
    if fd in ("int", "uint", "float"):
        return fd + "".join(c for c in dt_par if c.isdigit())
    return fd


def index_reg_type_cpp(reg, fixed_dtype, lmul):
    """C++ type of an index register (`reg`: "vd" or "Vd"), None for a data register. The helpers
    are written without their `details::` namespace, as the ISA parameter is left out."""
    if fixed_dtype == "uint":  # permute: unsigned integers of the width of T
        return f"{reg}<uint_of<T>" + ("" if lmul == 1 else f", {lmul}") + ">"
    if fixed_dtype == "int":  # ldexp: signed integers of the width of T
        return f"{reg}<int_of<T>" + ("" if lmul == 1 else f", {lmul}") + ">"
    if fixed_dtype == "ret":  # gather / scatter: one index per lane, so an LMUL of its own
        return f"{reg}<T_IDX, idx_lmul<T, T_IDX>({lmul})>"
    return None


# Integer argument that is often a constant (`"imm"` of the registry, see codegen/imm.py): range of the
# constant as plain text (tooltip of the "imm" badge) and as LaTeX, and what its bound stands for
IMM_RANGES = {
    "lt_n": ("0 <= S < N", r"0 \le {arg} < N", None),
    "le_n": ("0 <= S <= N", r"0 \le {arg} \le N", None),
    "lt_nb": ("0 <= S < B, the lanes of a block of 128 bits", r"0 \le {arg} < B", "$B$ the number of lanes of a block of 128 bits"),
    "le_nb": ("0 <= S <= B, the lanes of a block of 128 bits", r"0 \le {arg} \le B", "$B$ the number of lanes of a block of 128 bits"),
    "lt_bits": ("0 <= S < bits of T", r"0 \le {arg} < b", "$b$ the number of bits of an element"),
}


def imm_info(func_name):
    """Integer argument of `func_name` that has an immediate version, None for the other functions:
    {"arg": its name, "range": the registry value, "text": range of the constant as plain text, "latex": range of the
    argument, "bound": what the bound of the range stands for (markup of the descriptions) or None,
    "template": call of the C++ template version}."""
    kind = interfaces[func_name].get("imm")
    if not kind:
        return None
    args = interfaces[func_name]["proto"]["args"]
    arg = "s" + str(sum(a["type"] == "val" for a in args) - 1)
    text, latex, bound = IMM_RANGES[kind]
    cnt, call_args = {"reg": 0, "msk": 0}, []
    for a in args:  # the registers and the masks: the integer is the template parameter
        if a["type"] in cnt:
            call_args.append(("vd" if a["type"] == "reg" else "vm") + str(cnt[a["type"]]))
            cnt[a["type"]] += 1
    cpp_name = interfaces[func_name].get("cpp_name", func_name)
    return {"arg": arg, "range": kind, "text": text, "latex": latex.format(arg=arg), "bound": bound,
            "template": f"mipp::{cpp_name}<S>({', '.join(call_args)})"}


def imm_template_line(func_name, line):
    """Template version (`mipp::slide<S>(a, b)`) of the unmasked C++ prototype `line`: the integer argument
    becomes the template parameter S. None when the function has no immediate version."""
    imm = imm_info(func_name)
    m = re.search(r", const (u?int32_t s\d+|size_t idx)\);$", line)
    if not imm or not m or "template <" not in line:
        return None
    return line[:m.start()].replace("template <", "template <int S, ", 1) + ");"


def ret_lmul_of(func_name, lmul):
    """LMUL of the returned register when the arguments have the LMUL `lmul`."""
    r = resolve_ret_lmul(interfaces[func_name]["proto"]["ret"], lmul)
    return lmul if r is None else r


def lmuls_of(func_name, lmuls=(1, 2, 4, 8, -2)):
    """LMULs for which the function is defined (the ones that change the LMUL are not defined everywhere)."""
    proto = interfaces[func_name]["proto"]
    return [l for l in lmuls if is_defined_for_lmul(proto, l)]


def scalar_ref_lmul(func_name):
    """LMUL used to render the scalar reference of the base level (m1): 0 (no LMUL) for the
    functions that keep the LMUL, 1 for the ones that change it (they are not defined at 0)."""
    return 1 if changes_lmul(interfaces[func_name]["proto"]) else 0


# ---------------------------------------------------------------------------
# ISA Capability Tracking via Header Solver
# ---------------------------------------------------------------------------

class FuncInfo:
    def __init__(self, func_name=""):
        self.func_name = func_name
        self.levels = {}  # (dt_key, mask_kind) -> int (0, 1, 2, 3, 4)

    def get_level(self, dt, mask_kind=None):
        dt_par, dt_ret = dt.split(",") if "," in dt else (dt, dt)
        dt_key = f"{dt_par},{dt_ret}"
        return self.levels.get((dt_key, mask_kind), 3)

    def is_generic(self, dt):
        return self.get_level(dt, None) == 2

    def is_emulated(self, dt):
        return self.get_level(dt, None) == 1

    def is_native(self, dt):
        return self.get_level(dt, None) == 0

    def is_generic_mkind(self, dt, mkind):
        return self.get_level(dt, mkind) == 2

    def is_emulated_mkind(self, dt, mkind):
        return self.get_level(dt, mkind) == 1

    def is_native_mkind(self, dt, mkind):
        return self.get_level(dt, mkind) == 0

    def is_supported_dt(self, dt):
        return self.get_level(dt, None) <= 2

    def is_def_mkind(self, dt, mkind):
        return self.get_level(dt, mkind) <= 2


class IsaInfo:
    def __init__(self, isa_name):
        self.isa_name = isa_name
        self.func_infos = {}

    def get_func_info(self, func_name):
        return self.func_infos.get(func_name, None)


class MippInfo:
    def __init__(self):
        self.isa_infos = []

    def gen_mipp_infos(self, interfaces, isas_map):
        for isa_name, conf in isas_map.items():
            isa_info = IsaInfo(isa_name)
            isa_conf = conf["isa_conf"]
            native_impl, emu_impl = conf["implems"]

            resolved_isa = resolve_lmul_in_isa(isa_conf, "0")
            resolved_isa["candidates"] = []
            copy_interfaces = copy.deepcopy(interfaces)
            register_all_candidates(resolved_isa, copy_interfaces, native_impl, emu_impl, lmul=0)
            resolved_map = resolve_candidates(resolved_isa, copy_interfaces, lmul=0)
            # lo/hi/combine/wcvt/ncvt: given by the half-vector templates, not by the candidates
            changing_levels = compute_changing_levels(resolved_isa, interfaces)

            for func in interfaces:
                f_info = FuncInfo(func)
                for dt in interfaces[func]["datatypes"]:
                    dt_par, dt_ret = dt.split(",") if "," in dt else (dt, dt)
                    dt_key = f"{dt_par},{dt_ret}"
                    mask_kinds = [None]
                    if "variants" in interfaces[func]:
                        support = interfaces[func]["variants"]
                        if support.is_maskable():
                            mask_kinds.append("mask")
                        if support.is_maskzable():
                            mask_kinds.append("maskz")
                        if support.is_masksable():
                            mask_kinds.append("masks")

                    for mkind in mask_kinds:
                        cands = resolved_map.get((func, dt_key, mkind), [])
                        active_levels = [cand["level"] for cand, cond in cands if cond != "0"]
                        lvl = min(active_levels, default=3)
                        f_info.levels[(dt_key, mkind)] = lvl
                        if mkind is None and (func, dt_key) in changing_levels:
                            f_info.levels[(dt_key, mkind)] = changing_levels[(func, dt_key)]
                isa_info.func_infos[func] = f_info
            self.isa_infos.append(isa_info)

    def get_intersection(self):
        intersection = IsaInfo("intersection")
        for func in interfaces:
            f_info = FuncInfo(func)
            for dt in interfaces[func]["datatypes"]:
                dt_par, dt_ret = dt.split(",") if "," in dt else (dt, dt)
                dt_key = f"{dt_par},{dt_ret}"
                mask_kinds = [None]
                if "variants" in interfaces[func]:
                    support = interfaces[func]["variants"]
                    if support.is_maskable():
                        mask_kinds.append("mask")
                    if support.is_maskzable():
                        mask_kinds.append("maskz")
                    if support.is_masksable():
                        mask_kinds.append("masks")

                for mkind in mask_kinds:
                    isa_levels = [
                        isa_info.get_func_info(func).get_level(dt, mkind)
                        for isa_info in self.isa_infos
                        if isa_info.get_func_info(func) is not None
                    ]
                    if isa_levels and all(lvl <= 2 for lvl in isa_levels):
                        if any(lvl == 2 for lvl in isa_levels):
                            f_info.levels[(dt_key, mkind)] = 2
                        elif any(lvl == 1 for lvl in isa_levels):
                            f_info.levels[(dt_key, mkind)] = 1
                        else:
                            f_info.levels[(dt_key, mkind)] = 0
                    else:
                        f_info.levels[(dt_key, mkind)] = 3
            intersection.func_infos[func] = f_info
        return intersection


# ---------------------------------------------------------------------------
# ISA Support Matrix Writers
# ---------------------------------------------------------------------------

# Heading pragma excluding the section from the site search: the search shows
# a table as its flattened cell text ("add L0 L0 - L2 ..."), unreadable for the
# level matrices; the Function Support page of each function is found instead
NO_SEARCH = " { data-search-exclude }"

badge_l0 = '<span class="mipp-badge lvl-0">L0</span>'
badge_l1 = '<span class="mipp-badge lvl-1">L1</span>'
badge_l2 = '<span class="mipp-badge lvl-2">L2</span>'
badge_l3 = '<span class="mipp-badge lvl-3">L3</span>'
badge_na = '<span class="mipp-badge lvl-na">&minus;</span>'

def level_to_badge(level):
    if level == 0:
        return badge_l0
    elif level == 1:
        return badge_l1
    elif level == 2:
        return badge_l2
    elif level == 3:
        return badge_l3
    else:
        return badge_na


# ---------------------------------------------------------------------------
# Hardware Support pages: titles and navigation
# ---------------------------------------------------------------------------

INTERSECTION_TITLE = "All Targets"

def isa_display_name(isa_name):
    """Display name of an ISA ('AVX-512'), from 'display_name' of <isa>_explorer.json."""
    if isa_name == "intersection":
        return INTERSECTION_TITLE
    explorer_file = os.path.join(path, "simd_ext", isa_name, f"{isa_name}_explorer.json")
    try:
        with open(explorer_file, encoding="utf-8") as f:
            return json.load(f).get("display_name", isa_name.upper())
    except OSError:
        return isa_name.upper()

def category_title(category):
    return category[:1].upper() + category[1:]

def write_isa_page_header(f, isa_name, masked):
    name = isa_display_name(isa_name)
    variants = "masked variants (`mask`, `maskz`, `masks`)" if masked else "unmasked functions"
    # No table of contents: the wide support matrices get the full content width
    print("---\nhide:\n  - toc\n---\n", file=f)
    print(f"# {name}{' (Masked)' if masked else ''}\n", file=f)
    if isa_name == "intersection":
        intro = (f"Worst implementation level among all the targets, for the {variants} at LMUL = 1: "
                 "a function at <span class=\"mipp-badge lvl-0\">L0</span> here is native on every target.")
    else:
        intro = (f"Implementation level of the {variants} on {name}, at LMUL = 1. "
                 "When the level depends on a compiler flag, the best level is shown.")
    print(intro + " See the [legend](index.md#implementation-levels).", file=f)

MASK_VARIANT_TITLES = {"mask": "Merge-Masked", "maskz": "Zero-Masked", "masks": "Source-Masked"}

# Tab titles of the mask variants, as in the implementation matrix of the
# Function Support pages (identical titles: content.tabs.link syncs them)
SCALAR_VARIANT_TAB_TITLES = {
    "no_mask": "Unmasked (`U`)",
    "mask": "Merge-Masked (`M`)",
    "maskz": "Zero-Masked (`Z`)",
    "masks": "Source-Masked (`S`)",
}

def scalar_mask_variants(func, scalar_entry):
    """Mask variants of the scalar reference of a function (same rule as
    gen_c_functions_scalar_one in simd_ext/scalar/scalar_gen.py)."""
    if scalar_entry.get("variants"):
        return list(scalar_entry["variants"])
    variants = ["no_mask"]
    support = interfaces[func].get("variants")
    if support is not None:
        if support.is_maskable():
            variants.append("mask")
        if support.is_maskzable():
            variants.append("maskz")
        if support.is_masksable():
            variants.append("masks")
    return variants

def dt_tab_label(dt):
    """Tab title of a datatype or datatype pair ("float32 → int32")."""
    parts = [p.strip() for p in dt.split(",")]
    if len(parts) == 2 and parts[0] != parts[1]:
        return f"{parts[0]} → {parts[1]}"
    return parts[0]

def write_isas_support_nav(base_dir, isa_names):
    """Navigation of docs/isas_support/ (mkdocs-awesome-pages-plugin)."""
    # The index page is the section page (navigation.indexes): titled like the section
    lines = ["nav:", "  - Hardware Support: index.md", f"  - {INTERSECTION_TITLE}: intersection.md"]
    for isa_name in isa_names:
        name = isa_display_name(isa_name)
        lines.append(f"  - {name}: {isa_name}.md")
        lines.append(f"  - {name} (Masked): {isa_name}_masked.md")
    with open(os.path.join(base_dir, ".pages"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

def write_funcs_support_nav(base_dir):
    """Navigation of docs/funcs_support/: index (section page) first, then the categories."""
    with open(os.path.join(base_dir, ".pages"), "w", encoding="utf-8") as f:
        f.write("nav:\n  - Function Support: index.md\n  - ...\n")

# Functions on datatype pairs with a section of their own in the Hardware Support pages; the others of
# is_pair_function are in the sections below (pair_function_groups)
PAIR_FUNCS_DEDICATED = ("cvt", "cvtceil", "cvtfloor", "cvtround", "cvtroundeven", "wcvt", "cast", "cast_k")
GATHER_SCATTER = ("gather", "scatter")


def _func_link(func):
    return f"[{func}](../funcs_support/{interfaces[func]['main_category']}/{page_of(func)}.md)"


def _ordered_pairs(funcs):
    """the datatype pairs of the functions, without duplicates, by source then destination datatype
    (order of all_datatypes: f32->f64, i32->i64, i16->i32, i8->i16, i8->i32...)"""
    pairs = set(dt for func in funcs for dt in interfaces[func]["datatypes"])
    rank = {dt: i for i, dt in enumerate(all_datatypes)}
    return sorted(pairs, key=lambda p: tuple(rank.get(t, len(rank)) for t in p.split(",")))


def pair_function_groups(after=None):
    """(title, functions) of the functions on datatype pairs without a dedicated section: the narrowing
    conversions (ncvt, ncvts...), the widening arithmetic (wmul, wpadd, dot2...) and the others; the
    names of the functions shown are appended to the title by write_pair_table. `after`: the groups
    written right after the section of this category (the widening arithmetic after arithmetic), None
    for the ones written with the conversions"""
    rest = [f for f in interfaces if is_pair_function(f) and f not in PAIR_FUNCS_DEDICATED and f not in GATHER_SCATTER]
    narrowing = [f for f in rest if f.startswith("ncvt")]
    arithmetic = [f for f in rest if f not in narrowing and interfaces[f]["main_category"] == "arithmetic"]
    others = [f for f in rest if f not in narrowing and f not in arithmetic]
    groups = [("Narrowing Conversions", narrowing, None), ("Widening Arithmetic", arithmetic, "arithmetic"),
              ("Other Functions on Datatype Pairs", others, None)]
    return [(title, funcs) for title, funcs, cat in groups if funcs and cat == after]


def write_pair_table(f, isa_info, title, funcs, mkind=None, heading="##"):
    """a table of functions on datatype pairs: one row per function, one column per pair (src→dst)"""
    funcs = [func for func in funcs if mkind is None or exists_msk_in_func(func, mkind)]
    if not funcs:
        return
    pairs = _ordered_pairs(funcs)
    print(f"\n{heading} {title} ({', '.join(f'`{func}`' for func in funcs)}){NO_SEARCH}\n", file=f)
    print("| Function | " + " | ".join(pair_to_short(p) for p in pairs) + " |", file=f)
    print("| :--- | " + " | ".join([":---:"] * len(pairs)) + " |", file=f)
    for func in funcs:
        func_info = isa_info.get_func_info(func)
        line = f"| {_func_link(func)} | "
        for pair in pairs:
            if pair in interfaces[func]["datatypes"]:
                lvl = func_info.get_level(pair, mkind) if func_info else 3
                line += f"{level_to_badge(lvl)} | "
            else:
                line += f"{badge_na} | "
        print(line, file=f)


def write_gather_scatter_table(f, isa_info, mkind=None, heading="##"):
    """gather and scatter: one row per function and index type, one column per datatype of the elements"""
    funcs = [func for func in GATHER_SCATTER if func in interfaces and (mkind is None or exists_msk_in_func(func, mkind))]
    if not funcs:
        return
    print(f"\n{heading} Gather & Scatter (per index type){NO_SEARCH}\n", file=f)
    print("| Function | " + " | ".join(all_datatypes_short) + " |", file=f)
    print("| :--- | " + " | ".join([":---:"] * len(all_datatypes)) + " |", file=f)
    for func in funcs:
        func_info = isa_info.get_func_info(func)
        idx_types = list(dict.fromkeys(dt.split(",")[1] for dt in interfaces[func]["datatypes"]))
        for idx in idx_types:
            line = f"| {_func_link(func)} <small>`{idx}_t`&nbsp;indices</small> | "
            for dtype in all_datatypes:
                pair = f"{dtype},{idx}"
                if pair in interfaces[func]["datatypes"]:
                    lvl = func_info.get_level(pair, mkind) if func_info else 3
                    line += f"{level_to_badge(lvl)} | "
                else:
                    line += f"{badge_na} | "
            print(line, file=f)


def write_mipp_infos(mipp_infos, base_dir):
    for isa_info in mipp_infos.isa_infos:
        file_path = os.path.join(base_dir, f"{isa_info.isa_name}.md")
        with open(file_path, "w", encoding="utf-8") as f:
            write_isa_page_header(f, isa_info.isa_name, masked=False)
            for category, funcs in categories.items():
                dttypes = all_datatypes
                # The functions on datatype pairs (cvt, wcvt, ncvt, cast...) have
                # their own sections below: no section for a category made only
                # of them (e.g. convert), it would be an empty table
                single_type_funcs = [func for func in funcs if not is_pair_function(func)]
                if not single_type_funcs:
                    continue
                print(f"\n## {category_title(category)}{NO_SEARCH}\n", file=f)
                print("| Function | " + " | ".join(all_datatypes_short) + " |", file=f)
                print("| :--- | " + " | ".join([":---:"] * len(dttypes)) + " |", file=f)
                for func in single_type_funcs:
                    func_info = isa_info.get_func_info(func)
                    line = f"| {_func_link(func)} | "
                    for dtype in dttypes:
                        if dtype in interfaces[func]["datatypes"]:
                            lvl = func_info.get_level(dtype, None) if func_info else 3
                            line += f"{level_to_badge(lvl)} | "
                        else:
                            line += f"{badge_na} | "
                    print(line, file=f)
                # the functions on datatype pairs of this category (Widening Arithmetic after Arithmetic)
                for title, pair_funcs in pair_function_groups(after=category):
                    write_pair_table(f, isa_info, title, pair_funcs)

            # Type Conversions (cvt)
            print(f"\n## Type Conversions (`cvt`, `cvtceil`, `cvtfloor`, `cvtround`, `cvtroundeven`){NO_SEARCH}\n", file=f)
            print("| Function | " + " | ".join(all_datatypes_same_size_short) + " |", file=f)
            print("| :--- | " + " | ".join([":---:"] * len(all_datatypes_same_size)) + " |", file=f)
            # cvt, and the conversions with a rounding (floating-point -> integer of the same size)
            for func in [fn for fn in ("cvt", "cvtceil", "cvtfloor", "cvtround", "cvtroundeven") if fn in interfaces]:
                func_info = isa_info.get_func_info(func)
                line = f"| [{func}](../funcs_support/convert/{func}.md) | "
                for dtype in all_datatypes_same_size:
                    if dtype in interfaces[func]["datatypes"]:
                        lvl = func_info.get_level(dtype, None) if func_info else 3
                        line += f"{level_to_badge(lvl)} | "
                    else:
                        line += f"{badge_na} | "
                print(line, file=f)

            # Widening Conversions (wcvt)
            print(f"\n## Widening Conversions (`wcvt`){NO_SEARCH}\n", file=f)
            print("| Function | " + " | ".join(all_datatypes_widenning_short) + " |", file=f)
            print("| :--- | " + " | ".join([":---:"] * len(all_datatypes_widenning)) + " |", file=f)
            func = "wcvt"
            func_info = isa_info.get_func_info(func)
            line = f"| [{func}](../funcs_support/convert/{func}.md) | "
            for dtype in all_datatypes_widenning:
                if dtype in interfaces[func]["datatypes"]:
                    lvl = func_info.get_level(dtype, None) if func_info else 3
                    line += f"{level_to_badge(lvl)} | "
                else:
                    line += f"{badge_na} | "
            print(line, file=f)

            # Narrowing conversions (ncvt, ncvts...)
            for title, funcs in pair_function_groups():
                write_pair_table(f, isa_info, title, funcs)

            # Gather / scatter: the datatype of the elements and the one of the indices
            write_gather_scatter_table(f, isa_info)

            # Cartesian product table for cast and cast_k
            print(f"\n## Type Reinterpretations (`cast` & `cast_k`){NO_SEARCH}\n", file=f)
            print("| Function | " + " | ".join(all_datatypes_short_cart_prod) + " |", file=f)
            print("| :--- | " + " | ".join([":---:"] * len(all_datatypes_cart_prod)) + " |", file=f)
            for func in ["cast", "cast_k"]:
                func_info = isa_info.get_func_info(func)
                line = f"| [{func}](../funcs_support/reinterpret/{func}.md) | "
                for dtype in all_datatypes_cart_prod:
                    if dtype in interfaces[func]["datatypes"]:
                        lvl = func_info.get_level(dtype, None) if func_info else 3
                        line += f"{level_to_badge(lvl)} | "
                    else:
                        line += f"{badge_na} | "
                print(line, file=f)


def exists_msk_in_func(func, mkind):
    if func in interfaces and "variants" in interfaces[func]:
        return interfaces[func]["variants"].is_supported(mkind)
    return False


def write_mipp_infos_masked(mipp_infos, base_dir):
    for isa_info in mipp_infos.isa_infos:
        file_path = os.path.join(base_dir, f"{isa_info.isa_name}_masked.md")
        with open(file_path, "w", encoding="utf-8") as f:
            write_isa_page_header(f, isa_info.isa_name, masked=True)
            dttypes = all_datatypes
            for mkind in ["mask", "maskz", "masks"]:
                print(f"\n## {MASK_VARIANT_TITLES[mkind]} (`{mkind}`)\n", file=f)
                for category, funcs in categories.items():
                    rows = [func for func in funcs if exists_msk_in_func(func, mkind) and not is_pair_function(func)]
                    if rows:
                        print(f"\n### {category_title(category)}{NO_SEARCH}\n", file=f)
                        print("| Function | " + " | ".join(all_datatypes_short) + " |", file=f)
                        print("| :--- | " + " | ".join([":---:"] * len(dttypes)) + " |", file=f)
                    for func in rows:
                        func_info = isa_info.get_func_info(func)
                        line = f"| {_func_link(func)} | "
                        for dtype in dttypes:
                            if dtype in interfaces[func]["datatypes"] and interfaces[func]["variants"].is_supported(mkind):
                                lvl = func_info.get_level(dtype, mkind) if func_info else 3
                                line += f"{level_to_badge(lvl)} | "
                            else:
                                line += f"{badge_na} | "
                        print(line, file=f)
                    for title, pair_funcs in pair_function_groups(after=category):
                        write_pair_table(f, isa_info, title, pair_funcs, mkind=mkind, heading="###")
                # the other functions on datatype pairs with this variant (ncvt..., gather, scatter)
                for title, funcs in pair_function_groups():
                    write_pair_table(f, isa_info, title, funcs, mkind=mkind, heading="###")
                write_gather_scatter_table(f, isa_info, mkind=mkind, heading="###")


# ---------------------------------------------------------------------------
# Function Prototype Formatter & Spec Writer
# ---------------------------------------------------------------------------

def match_args_type_cpp(arg_type, cast=False, ret=False, fixed_dtype=False, lmul=1):
    lmul_str = "" if lmul == 1 else (f", {lmul}" if lmul > 0 else f", -2")
    if not arg_type:
        return "void"
    if arg_type == "msk":
        t_param = "T2" if (cast and ret) else ("T1" if cast else "T")
        return f"vm<{t_param}{lmul_str}>"
    elif arg_type in ("reg", "regout"):
        t_param = "T2" if (cast and ret) else ("T1" if cast else "T")
        return f"vd<{t_param}{lmul_str}>"
    elif arg_type == "val":
        return f"{fixed_dtype}_t" if fixed_dtype else "T"
    elif arg_type == "valout":
        return f"{fixed_dtype}_t*" if fixed_dtype else "T*"
    elif arg_type == "ptr":
        return f"const {fixed_dtype}_t*" if fixed_dtype else "const T*"
    elif arg_type == "Nele":
        return f"const {fixed_dtype}_t[]" if fixed_dtype else "const T[]"
    return "int32_t"


def match_args_type_obj(arg_type, cast=False, ret=False, fixed_dtype=False, lmul=1):
    lmul_str = "" if lmul == 1 else (f", {lmul}" if lmul > 0 else f", -2")
    if not arg_type:
        return "void"
    if arg_type == "msk":
        t_param = "T2" if (cast and ret) else ("T1" if cast else "T")
        return f"Vm<{t_param}{lmul_str}>"
    elif arg_type in ("reg", "regout"):
        t_param = "T2" if (cast and ret) else ("T1" if cast else "T")
        return f"Vd<{t_param}{lmul_str}>"
    elif arg_type == "val":
        return f"{fixed_dtype}_t" if fixed_dtype else "T"
    elif arg_type == "valout":
        return f"{fixed_dtype}_t*" if fixed_dtype else "T*"
    elif arg_type == "ptr":
        return f"const {fixed_dtype}_t*" if fixed_dtype else "const T*"
    elif arg_type == "Nele":
        return f"const {fixed_dtype}_t[]" if fixed_dtype else "const T[]"
    return "int32_t"


def match_args_type_c(arg_type, cast=False, ret=False, fixed_dtype=False):
    if arg_type == "msk":
        return "vm_{type 2}_t" if (cast and ret) else ("vm_{type 1}_t" if cast else "vm_{type}_t")
    elif arg_type == "reg":
        return "vd_{type 2}_t" if (cast and ret) else ("vd_{type 1}_t" if cast else "vd_{type}_t")
    elif arg_type == "regout":
        return "vd_{type}_t*"
    elif arg_type == "val":
        return f"{fixed_dtype}_t" if fixed_dtype else "{type}_t"
    elif arg_type == "valout":
        return f"{fixed_dtype}_t*" if fixed_dtype else "{type}_t*"
    elif arg_type == "ptr":
        return f"const {fixed_dtype}_t*" if fixed_dtype else "const {type}_t*"
    elif arg_type == "Nele":
        return f"const {fixed_dtype}_t[]" if fixed_dtype else "const {type}_t[]"
    return "int32_t"


def _c_proto(proto):
    """C prototype as shown in the documentation: without the `static inline` of the headers."""
    return re.sub(r"^(?:static\s+)?(?:inline\s+)?", "", proto)


def _nele_param(type_str, lmul_arg):
    """Array parameter of set / set_k (`Nele`): `const T vals[N<T>()]`, as declared by the C++ headers."""
    base = type_str.replace("[]", "").strip()
    if not base.startswith("const "):
        base = "const " + base
    return f"{base} vals[N<T{lmul_arg}>()]"


# Behaviour of the inactive lanes of each mask variant (bullet list of "Mask Execution Variants"). The default
# depends on what the function returns; an entry "variants" of funcs_docs.json replaces it for one function.
MASK_VARIANT_LABELS = (("mask", "Merge-Masked", "_maskm", "mipp::M"), ("maskz", "Zero-Masked", "_maskz", "mipp::Z"),
                       ("masks", "Source-Masked", "_masks", "mipp::S"))


def default_mask_variant_texts(proto):
    ret = proto["ret"]["type"]
    reads_memory = any(a["type"] == "ptr" for a in proto["args"]) and ret == "reg"
    if not ret:  # stores and scatter
        return {"mask": "only the active lanes are written: the memory of the inactive lanes is left untouched.",
                "maskz": "every lane is written, with 0 for the inactive lanes."}
    if reads_memory:  # loads and gather
        return {"maskz": "the active lanes are loaded; the inactive lanes are set to 0 and their memory is not read.",
                "masks": "the active lanes are loaded; the inactive lanes take the value of `vdsrc` and their memory is not read."}
    if ret == "msk":  # comparisons
        return {"maskz": "the active lanes are computed; the inactive lanes are false in the resulting mask."}
    if ret == "val":  # reductions
        return {"maskz": "only the active lanes are reduced: the inactive ones count as the neutral element of the "
                         "operation, which is also the result when no lane is active."}
    return {"mask": "the active lanes are computed; the inactive lanes keep the value of `vd0`, the first vector operand.",
            "maskz": "the active lanes are computed; the inactive lanes are set to 0.",
            "masks": "the active lanes are computed; the inactive lanes take the value of `vdsrc`."}


class SpecFuncInfo:
    def __init__(self):
        self.func_name = None
        self.args = []
        self.ret = None
        self.dttypes = []
        self.variant_set = None
        self.category = "miscellaneous"

    def gen_spec_func_info(self, func, interfaces, categories):
        self.func_name = func
        self.args = interfaces[func]["proto"]["args"]
        self.ret = interfaces[func]["proto"]["ret"]
        # return type of the C++ APIs when it differs from the C one (`cpp_ret` of the registry: bool)
        self.cpp_ret = interfaces[func]["proto"].get("cpp_ret")
        self.dttypes = interfaces[func]["datatypes"]
        self.variant_set = interfaces[func].get("variants", None)

        # main category (the directory of the page), and all the categories of the function
        self.category = interfaces[func].get("main_category", "miscellaneous")
        self.categories = interfaces[func].get("categories", [self.category])

    def get_cpp_func_name(self):
        # name in the C++ APIs given by the registry: the scalar forms are overloads of their base (`sub_sv` is
        # `mipp::sub(s, r)`), `lshift_vs` is `mipp::lshift(r, n)`
        if forms.FORM_OF_KEY in interfaces.get(self.func_name, {}) or self.func_name in ("lshift_vs", "rshift_vs", "rshiftl_vs"):
            return interfaces[self.func_name].get("cpp_name", self.func_name)
        has_reg_or_msk_arg = any(arg["type"] in ("reg", "regout", "msk") for arg in self.args)
        if has_reg_or_msk_arg and self.func_name.endswith("_k"):
            return self.func_name[:-2]
        return self.func_name

    def func_to_str_cpp(self, lmul=1, mask_kind=None):
        cpp_name = self.get_cpp_func_name()
        is_indexed = is_indexed_function(self.func_name)
        is_pair_func = is_pair_function(self.func_name) and not is_indexed
        
        tmpl_parts = []
        if mask_kind == "mask":
            tmpl_parts.append("VARIANT V = M")
        elif mask_kind == "maskz":
            tmpl_parts.append("VARIANT V = Z")
        elif mask_kind == "masks":
            tmpl_parts.append("VARIANT V = S")

        if is_pair_func:
            regs = [a for a in self.args if a["type"] in ("reg", "msk")]
            masked = mask_kind is not None and mask_kind != "unmasked"
            if masked and (len(regs) < 2 or not exists_msk_in_func(self.func_name, mask_kind)):
                return ""
            type_name = "vm" if self.func_name.endswith("_k") else "vd"
            arg_name = "vm0" if type_name == "vm" else "vd0"
            lmul_arg = f", {lmul}" if lmul != 1 else ""
            rl = ret_lmul_of(self.func_name, lmul)
            ret_lmul_arg = f", {rl}" if rl != 1 else ""
            lines = []
            for dt in self.dttypes:
                dt_par, dt_ret = dt.split(",")
                if len(regs) > 1:  # wmul, dot2, dot4...: every register with its own type
                    args = ", ".join(f"const {type_name}<{pair_arg_datatype(a, dt_par, dt_ret)}_t{lmul_arg}> vd{k}"
                                     for k, a in enumerate(regs))
                else:
                    args = f"const {type_name}<{dt_par}_t{lmul_arg}> {arg_name}"
                tmpl = ""
                if masked:
                    # dot2 / dot4: the mask (and vdsrc) have the type of the result, the accumulator
                    margs = f"const vm<{dt_ret}_t{lmul_arg}> vm0, "
                    if mask_kind == "masks":
                        margs += f"const vd<{dt_ret}_t{lmul_arg}> vdsrc, "
                    args = margs + args
                    tmpl = f"template <{', '.join(tmpl_parts)}> "
                lines.append(f"{tmpl}{type_name}<{dt_ret}_t{ret_lmul_arg}> {cpp_name}_{dt_ret}({args});")
            return "\n".join(lines)

        cnt_reg = 0
        cnt_msk = 0
        cnt_val = 0
        cnt_ptr = 0
        args_parts = []

        tmpl_parts = []
        if mask_kind == "mask":
            tmpl_parts.append("VARIANT V = M")
        elif mask_kind == "maskz":
            tmpl_parts.append("VARIANT V = Z")
        elif mask_kind == "masks":
            tmpl_parts.append("VARIANT V = S")

        if mask_kind and mask_kind != "unmasked":
            lmul_arg = f", {lmul}" if lmul != 1 else ""
            if mask_kind in ("mask", "maskz"):
                args_parts.append(f"const vm<T{lmul_arg}> vm0")
                cnt_msk += 1
            elif mask_kind == "masks":
                args_parts.append(f"const vm<T{lmul_arg}> vm0")
                args_parts.append(f"const vd<T{lmul_arg}> vdsrc")
                cnt_msk += 1

        for arg in self.args:
            fixed = arg.get("fixeddatatype", False)
            arg_type = arg["type"]
            type_str = match_args_type_cpp(arg_type, False, False, fixed, lmul=lmul)
            if self.func_name in ("set_k", "set1_k") and arg_type in ("Nele", "val"):
                type_str = "bool"  # the C API takes int32_t
            is_const = arg.get("charac", "RO") == "RO"
            if arg_type == "reg":
                type_str = index_reg_type_cpp("vd", fixed, lmul) or type_str
            elif arg_type == "ptr" and not is_const:
                type_str = type_str.replace("const ", "", 1)  # written pointer (stores, scatter)
            elif arg_type == "regout":
                type_str += "&"  # register written by the function (loadu_unzip3...)
            const_prefix = "const " if (is_const and not type_str.startswith("const ")) else ""

            if arg_type in ("reg", "regout"):
                name = f"vd{cnt_reg}"
                cnt_reg += 1
            elif arg_type == "msk":
                name = f"vm{cnt_msk}"
                cnt_msk += 1
            elif arg_type == "val":
                name = f"s{cnt_val}"
                cnt_val += 1
            elif arg_type == "valout":
                name = f"s{cnt_val} = nullptr"  # optional: the scalar is written when the pointer is not null
                cnt_val += 1
            elif arg_type == "ptr":
                name = f"p{cnt_ptr}"
                cnt_ptr += 1
            elif arg_type == "Nele":
                name = "vals"
            else:
                name = f"a{cnt_val}"
                cnt_val += 1

            if arg_type == "Nele":
                args_parts.append(_nele_param(type_str, f", {lmul}" if lmul != 1 else ""))
                continue
            args_parts.append(f"{const_prefix}{type_str} {name}".strip())

        args_str = ", ".join(args_parts)
        ret_fixed = self.ret.get("fixeddatatype", False)
        ret_str = match_args_type_cpp(self.ret["type"], False, True, ret_fixed, lmul=ret_lmul_of(self.func_name, lmul))
        if self.cpp_ret:
            ret_str = self.cpp_ret
        
        tmpl_parts.append("typename T")
        if is_indexed:
            tmpl_parts.append("typename T_IDX")
        tmpl_header = f"template <{', '.join(tmpl_parts)}> "

        line = f"{tmpl_header}{ret_str} {cpp_name}({args_str});"
        if is_indexed:
            line += "\n" + IDX_LMUL_NOTE
        imm_line = imm_template_line(self.func_name, line) if not mask_kind or mask_kind == "unmasked" else None
        return line + "\n" + imm_line if imm_line else line

    def func_to_str_obj(self, lmul=1, mask_kind=None):
        cpp_name = self.get_cpp_func_name()
        is_indexed = is_indexed_function(self.func_name)
        is_pair_func = is_pair_function(self.func_name) and not is_indexed
        lmul_arg = f", {lmul}" if lmul != 1 else ""

        # the Object API has one masked scatter (obj_generator.py): M when the function has it
        if is_indexed and not self.ret["type"] and mask_kind == "maskz" and exists_msk_in_func(self.func_name, "mask"):
            return ""

        if is_pair_func:
            regs = [a for a in self.args if a["type"] in ("reg", "msk")]
            masked = mask_kind is not None and mask_kind != "unmasked"
            if masked and (len(regs) < 2 or not exists_msk_in_func(self.func_name, mask_kind)):
                return ""
            variant_tmpl = [{"mask": "VARIANT V = M", "maskz": "VARIANT V = Z", "masks": "VARIANT V = S"}.get(mask_kind, "")]
            tmpl_parts = ["typename T_DST", "typename T_SRC"]
            tmpl_str = f"template <{', '.join(tmpl_parts)}> "
            type_name = "Vm" if self.func_name.endswith("_k") else "Vd"
            arg_name = "vm0" if type_name == "Vm" else "vd0"
            rl = ret_lmul_of(self.func_name, lmul)
            ret_lmul_arg = f", {rl}" if rl != 1 else ""
            if len(regs) > 1:
                # wmul, dot2, dot4...: one overload per pair, the types deduced from the registers
                lines = []
                for dt in self.dttypes:
                    dt_par, dt_ret = dt.split(",")
                    args = ", ".join(f"const {type_name}<{pair_arg_datatype(a, dt_par, dt_ret)}_t{lmul_arg}>& vd{k}"
                                     for k, a in enumerate(regs))
                    tmpl = ""
                    if masked:
                        # dot2 / dot4: the mask (and vdsrc) have the type of the result, the accumulator
                        margs = f"const Vm<{dt_ret}_t{lmul_arg}>& vm0, "
                        if mask_kind == "masks":
                            margs += f"const Vd<{dt_ret}_t{lmul_arg}>& vdsrc, "
                        args = margs + args
                        tmpl = f"template <{', '.join(variant_tmpl)}> "
                    lines.append(f"{tmpl}{type_name}<{dt_ret}_t{ret_lmul_arg}> {cpp_name}({args});")
                return "\n".join(lines)
            return f"{tmpl_str}{type_name}<T_DST{ret_lmul_arg}> {cpp_name}(const {type_name}<T_SRC{lmul_arg}>& {arg_name});"

        has_simd_arg = any(arg["type"] in ("reg", "regout", "msk") for arg in self.args)
        returns_simd = self.ret["type"] in ("reg", "msk")
        if not has_simd_arg and returns_simd:
            func_call_name = f"{self.func_name}_obj"
        else:
            func_call_name = cpp_name

        tmpl_parts = []
        if mask_kind == "mask":
            tmpl_parts.append("VARIANT V = M")
        elif mask_kind == "maskz":
            tmpl_parts.append("VARIANT V = Z")
        elif mask_kind == "masks":
            tmpl_parts.append("VARIANT V = S")

        cnt_reg = 0
        cnt_msk = 0
        cnt_val = 0
        cnt_ptr = 0
        args_parts = []

        if mask_kind and mask_kind != "unmasked":
            if mask_kind in ("mask", "maskz"):
                args_parts.append(f"const Vm<T{lmul_arg}>& vm0")
                cnt_msk += 1
            elif mask_kind == "masks":
                args_parts.append(f"const Vm<T{lmul_arg}>& vm0")
                args_parts.append(f"const Vd<T{lmul_arg}>& vdsrc")
                cnt_msk += 1

        for arg in self.args:
            fixed = arg.get("fixeddatatype", False)
            arg_type = arg["type"]
            type_str = match_args_type_obj(arg_type, False, False, fixed, lmul=lmul)
            if self.func_name in ("set_k", "set1_k") and arg_type in ("Nele", "val"):
                type_str = "bool"  # the C API takes int32_t
            is_const = arg.get("charac", "RO") == "RO"
            if arg_type == "reg":
                type_str = index_reg_type_cpp("Vd", fixed, lmul) or type_str
            elif arg_type == "ptr" and not is_const:
                type_str = type_str.replace("const ", "", 1)  # written pointer (stores, scatter)

            if arg_type in ("reg", "msk"):
                type_str = f"const {type_str}&"
            elif arg_type == "regout":
                type_str = f"{type_str}&"  # register written by the function (loadu_unzip3...)
            elif is_const and not type_str.startswith("const "):
                type_str = f"const {type_str}"

            if arg_type in ("reg", "regout"):
                name = f"vd{cnt_reg}"
                cnt_reg += 1
            elif arg_type == "msk":
                name = f"vm{cnt_msk}"
                cnt_msk += 1
            elif arg_type == "val":
                name = f"s{cnt_val}"
                cnt_val += 1
            elif arg_type == "valout":
                name = f"s{cnt_val} = nullptr"  # optional: the scalar is written when the pointer is not null
                cnt_val += 1
            elif arg_type == "ptr":
                name = f"p{cnt_ptr}"
                cnt_ptr += 1
            elif arg_type == "Nele":
                name = "vals"
            else:
                name = f"a{cnt_val}"
                cnt_val += 1

            if arg_type == "Nele":
                args_parts.append(_nele_param(type_str, lmul_arg))
                continue
            if self.func_name in ("get", "get_k") and arg_type == "val":
                type_str, name = "const size_t", "idx"
            args_parts.append(f"{type_str} {name}".strip())

        args_str = ", ".join(args_parts)
        ret_fixed = self.ret.get("fixeddatatype", False)
        ret_str = match_args_type_obj(self.ret["type"], False, True, ret_fixed, lmul=ret_lmul_of(self.func_name, lmul))
        if self.cpp_ret:
            ret_str = self.cpp_ret

        tmpl_parts.append("typename T")
        if is_indexed:
            tmpl_parts.append("typename T_IDX")
        tmpl_header = f"template <{', '.join(tmpl_parts)}> "

        lines = [f"{tmpl_header}{ret_str} {func_call_name}({args_str});"]
        imm_line = imm_template_line(self.func_name, lines[0]) if not mask_kind or mask_kind == "unmasked" else None
        if imm_line:
            lines.append(imm_line)
        if is_indexed:
            lines.append(IDX_LMUL_NOTE)

        if not mask_kind or mask_kind == "unmasked":
            op_map = {
                "add": "+", "sub": "-", "mul": "*", "div": "/",
                "andb": "&", "orb": "|", "xorb": "^",
                "andb_k": "&", "orb_k": "|", "xorb_k": "^",
                "cmpeq": "==", "cmpneq": "!=", "cmplt": "<", "cmple": "<=", "cmpgt": ">", "cmpge": ">=",
                "lshift": "<<", "rshift": ">>", "lshift_vs": "<<", "rshift_vs": ">>"
            }
            if self.func_name in op_map and len(self.args) == 2:
                op = op_map[self.func_name]
                if self.func_name.endswith("_k"):
                    lines.append(f"{tmpl_header}Vm<T{lmul_arg}> operator{op}(const Vm<T{lmul_arg}>& vm0, const Vm<T{lmul_arg}>& vm1);")
                    lines.append(f"{tmpl_header}Vm<T{lmul_arg}> operator{op}(const Vm<T{lmul_arg}>& vm0, const bool val);")
                    lines.append(f"{tmpl_header}Vm<T{lmul_arg}> operator{op}(const bool val, const Vm<T{lmul_arg}>& vm1);")
                    lines.append(f"{tmpl_header}Vm<T{lmul_arg}>& operator{op}=(Vm<T{lmul_arg}>& vm0, const Vm<T{lmul_arg}>& vm1);")
                    lines.append(f"{tmpl_header}Vm<T{lmul_arg}>& operator{op}=(Vm<T{lmul_arg}>& vm0, const bool val);")
                elif self.func_name in ("cmpeq", "cmpneq", "cmplt", "cmple", "cmpgt", "cmpge"):
                    lines.append(f"{tmpl_header}Vm<T{lmul_arg}> operator{op}(const Vd<T{lmul_arg}>& vd0, const Vd<T{lmul_arg}>& vd1);")
                    lines.append(f"{tmpl_header}Vm<T{lmul_arg}> operator{op}(const Vd<T{lmul_arg}>& vd0, const T val);")
                    lines.append(f"{tmpl_header}Vm<T{lmul_arg}> operator{op}(const T val, const Vd<T{lmul_arg}>& vd1);")
                elif self.func_name in ("lshift_vs", "rshift_vs"):
                    # same count for every lane
                    lines.append(f"{tmpl_header}Vd<T{lmul_arg}> operator{op}(const Vd<T{lmul_arg}>& vd0, const int32_t val);")
                    lines.append(f"{tmpl_header}Vd<T{lmul_arg}>& operator{op}=(Vd<T{lmul_arg}>& vd0, const int32_t val);")
                elif self.func_name in ("lshift", "rshift"):
                    # count of each lane in a register
                    lines.append(f"{tmpl_header}Vd<T{lmul_arg}> operator{op}(const Vd<T{lmul_arg}>& vd0, const Vd<T{lmul_arg}>& vd1);")
                    lines.append(f"{tmpl_header}Vd<T{lmul_arg}>& operator{op}=(Vd<T{lmul_arg}>& vd0, const Vd<T{lmul_arg}>& vd1);")
                else:
                    lines.append(f"{tmpl_header}Vd<T{lmul_arg}> operator{op}(const Vd<T{lmul_arg}>& vd0, const Vd<T{lmul_arg}>& vd1);")
                    lines.append(f"{tmpl_header}Vd<T{lmul_arg}> operator{op}(const Vd<T{lmul_arg}>& vd0, const T val);")
                    lines.append(f"{tmpl_header}Vd<T{lmul_arg}> operator{op}(const T val, const Vd<T{lmul_arg}>& vd1);")
                    lines.append(f"{tmpl_header}Vd<T{lmul_arg}>& operator{op}=(Vd<T{lmul_arg}>& vd0, const Vd<T{lmul_arg}>& vd1);")
                    lines.append(f"{tmpl_header}Vd<T{lmul_arg}>& operator{op}=(Vd<T{lmul_arg}>& vd0, const T val);")
            elif self.func_name == "notb" and len(self.args) == 1:
                lines.append(f"{tmpl_header}Vd<T{lmul_arg}> operator~(const Vd<T{lmul_arg}>& vd0);")
            elif self.func_name == "notb_k" and len(self.args) == 1:
                lines.append(f"{tmpl_header}Vm<T{lmul_arg}> operator~(const Vm<T{lmul_arg}>& vm0);")
                lines.append(f"{tmpl_header}Vm<T{lmul_arg}> operator!(const Vm<T{lmul_arg}>& vm0);")
            elif self.func_name == "neg" and len(self.args) == 1:
                lines.append(f"{tmpl_header}Vd<T{lmul_arg}> operator-(const Vd<T{lmul_arg}>& vd0);")

        return "\n".join(lines)

    def func_to_str_c(self, lmul=1, mask_kind=None):
        is_pair_func = is_pair_function(self.func_name)
        lines = []
        if is_pair_func:
            for dt in self.dttypes:
                if not is_defined_for_dt_lmul(interfaces[self.func_name]["proto"], dt, lmul):
                    continue  # gather / scatter: the index LMUL does not exist (m16, or d2 with mixed widths)
                dt_par, dt_ret = dt.split(",")
                full_func_name = build_func_name({}, dt_par, dt_ret, self.func_name, isa_name=False, lmul=lmul, masked_version=mask_kind)
                proto = build_proto(interfaces[self.func_name]["proto"], dt_par, dt_ret, {}, full_func_name, lmul=lmul, isa_name=False, masked_version=mask_kind)
                lines.append(_c_proto(proto) + ";")
        else:
            for dt in self.dttypes:
                dt_single = dt.split(",")[0]
                full_func_name = build_func_name_short({}, dt_single, self.func_name, isa_name=False, lmul=lmul, masked_version=mask_kind)
                proto = build_proto(interfaces[self.func_name]["proto"], dt_single, dt_single, {}, full_func_name, lmul=lmul, isa_name=False, masked_version=mask_kind)
                lines.append(_c_proto(proto) + ";")
        return "\n".join(lines)

    def write_func_algo(self, file):
        """Scalar reference of the function: one tab per datatype (the entry of
        registry_scalar_implems.json that covers it, e.g. bitwise integers vs
        floats), then one tab per mask variant, labelled like the tabs of the
        implementation matrix so that content.tabs.link keeps them in sync."""
        if self.func_name not in scalar_implems:
            return
        isa = scalar_isa
        funcs = interfaces
        f = self.func_name
        lmul = scalar_ref_lmul(f)

        # entries of each datatype: one per set of variants for some functions (store: [u, z] and [m])
        entry_of = {}
        for ff in scalar_implems[f]:
            for dt in (ff["datatypes"] or funcs[f]["datatypes"]):
                entry_of.setdefault(dt, []).append(ff)
        dts = [dt for dt in funcs[f]["datatypes"] if dt in entry_of]
        dts += [dt for dt in entry_of if dt not in dts]

        def scalar_code(ff, dt, variant):
            buf = io.StringIO()
            gen_c_functions_scalar_one(isa, buf, funcs, f, dict(ff, variants=[variant]), dt, lmul=lmul)
            # the level comment of the headers means nothing for the reference itself
            code = re.sub(r"^[ \t]*// Level \d[^\n]*\n", "", buf.getvalue(), flags=re.M).strip("\n")
            # without the `static inline` of the headers, as the prototypes of the page
            return re.sub(r"^static\s+(?:inline\s+)?", "", code, flags=re.M)

        def code_block(code, indent):
            pad = " " * indent
            lines = ["```c"] + code.split("\n") + ["```"]
            return "\n".join(pad + l if l else l for l in lines) + "\n"

        def write_dt(dt, label, indent):
            entry_of_variant = {}
            for ff in entry_of[dt]:
                for variant in scalar_mask_variants(f, ff):
                    entry_of_variant.setdefault(variant, ff)
            variants = [v for v in SCALAR_VARIANT_TAB_TITLES if v in entry_of_variant]
            pad = " " * indent
            print(f'{pad}=== "{label}"\n', file=file)
            if len(variants) == 1:
                print(code_block(scalar_code(entry_of_variant[variants[0]], dt, variants[0]), indent + 4), file=file)
                return
            for variant in variants:
                print(f'{pad}    === "{SCALAR_VARIANT_TAB_TITLES[variant]}"\n', file=file)
                print(code_block(scalar_code(entry_of_variant[variant], dt, variant), indent + 8), file=file)

        print('<div class="mipp-scalar-reference" markdown>\n', file=file)
        pairs = [dt.split(",") for dt in dts]
        if len(dts) > 26 and all(len(p) == 2 for p in pairs):
            # Many datatype pairs (cast: 100): source type tabs, then target type tabs
            sources = list(dict.fromkeys(p[0].strip() for p in pairs))
            for src in sources:
                print(f'=== "{src} →"\n', file=file)
                for dt in dts:
                    a, b = (x.strip() for x in dt.split(","))
                    if a == src:
                        write_dt(dt, f"→ {b}", 4)
        else:
            for dt in dts:
                write_dt(dt, dt_tab_label(dt), 0)
        print('</div>\n', file=file)

    def write_spec_func_info(self, base_dir, mipp_infos=None, text=None):
        file_path = os.path.join(base_dir, self.category, f"{self.func_name}.md")
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(self.page_text(mipp_infos) if text is None else text)

    def page_text(self, mipp_infos=None):
        """Markdown page of the function."""
        with io.StringIO() as f:
            print(f"# `{self.func_name}`\n", file=f)
            
            doc_entry = funcs_docs.get(self.func_name, {})
            desc = doc_entry.get("description", "Vector function reference.")
            print(f"{desc}\n", file=f)
            latex = doc_entry.get("latex")
            if latex:
                # Same formula as the API Explorer, typeset by MathJax (pymdownx.arithmatex)
                print('<div class="mipp-math-semantics" markdown>\n', file=f)
                print(f"**Mathematical semantics:** \\({latex}\\)\n", file=f)
                print("</div>\n", file=f)
            print(f"[Open in the API Explorer →](../../explorer/index.md#focus={self.func_name})"
                  "{ .mipp-explorer-link }\n", file=f)

            print("## Prototypes\n", file=f)
            print('=== "C API"', file=f)
            print("    ```c", file=f)
            for lmul in lmuls_of(self.func_name):
                lmul_label = f"LMUL = {lmul}" if lmul > 0 else "d2 (half-vector)"
                if lmul == 1:
                    lmul_label += " (also without the _m1 suffix)"
                print(f"    // {lmul_label}", file=f)
                c_block = self.func_to_str_c(lmul)
                for line in c_block.splitlines():
                    print(f"    {line}", file=f)
            print("    ```\n", file=f)

            print('=== "C++ Functional API"', file=f)
            print("    ```cpp", file=f)
            for lmul in lmuls_of(self.func_name):
                lmul_label = f"LMUL = {lmul}" if lmul > 0 else "d2 (half-vector)"
                print(f"    // {lmul_label}", file=f)
                for line in self.func_to_str_cpp(lmul).splitlines():
                    print(f"    {line}", file=f)
            print("    ```\n", file=f)

            print('=== "C++ Object API"', file=f)
            print("    ```cpp", file=f)
            for lmul in lmuls_of(self.func_name):
                lmul_label = f"LMUL = {lmul}" if lmul > 0 else "d2 (half-vector)"
                print(f"    // {lmul_label}", file=f)
                obj_block = self.func_to_str_obj(lmul)
                for line in obj_block.splitlines():
                    print(f"    {line}", file=f)
            print("    ```\n", file=f)

            imm = imm_info(self.func_name)
            if imm:
                rng = f"${imm['latex']}$" + (f", with {imm['bound']}" if imm["bound"] else "")
                print(f"`{imm['arg']}` can be an immediate ({rng}): see "
                      f"[Constant Counts](../../user/rearrangements.md#31-constant-counts).\n", file=f)

            print("## Headers\n", file=f)

            example_var = "m" if (self.variant_set and self.variant_set.is_maskable()) else "u"
            var_desc = f"'{example_var}' variant only (*)"
            var_lmul_desc = f"'{example_var}' + LMUL=2 (*)"
            atomic_desc = f"2D atomic: '{example_var}' + LMUL=2 (fastest compilation) (*)"
            pad = lambda s: s.ljust(52)

            def _print_headers_block(flavor_dir, ext, mono_header, lang):
                print(f'=== "{lang}"', file=f)
                code_fence = "cpp" if lang != "C API" else "c"
                print(f"    ```{code_fence}", file=f)
                headers = [
                    "// Option 1: Monolithic (entire library)",
                    f"#include <{mono_header}>",
                    "",
                    "// Option 2: Category level",
                    f"{pad(f'#include <mipp/{flavor_dir}/cat/{self.category}.{ext}>')}// all variants & LMULs",
                    f"{pad(f'#include <mipp/{flavor_dir}/cat/{example_var}/{self.category}.{ext}>')}// 1D: {var_desc}",
                    f"{pad(f'#include <mipp/{flavor_dir}/cat/m2/{self.category}.{ext}>')}// 1D: LMUL=2 only (*)",
                    f"{pad(f'#include <mipp/{flavor_dir}/cat/{example_var}/m2/{self.category}.{ext}>')}// 2D: {var_lmul_desc}",
                ]
                # the other categories of the function include it too
                headers += [f"{pad(f'#include <mipp/{flavor_dir}/cat/{c}.{ext}>')}// also in the category '{c}'"
                            for c in self.categories if c != self.category]
                headers += [
                    "",
                    "// Option 3: Function level (recommended for minimal dependencies)",
                    f"{pad(f'#include <mipp/{flavor_dir}/fun/{self.func_name}.{ext}>')}// all variants & LMULs",
                    f"{pad(f'#include <mipp/{flavor_dir}/fun/{example_var}/{self.func_name}.{ext}>')}// 1D: {var_desc}",
                    f"{pad(f'#include <mipp/{flavor_dir}/fun/m2/{self.func_name}.{ext}>')}// 1D: LMUL=2 only (*)",
                    f"{pad(f'#include <mipp/{flavor_dir}/fun/{example_var}/m2/{self.func_name}.{ext}>')}// {atomic_desc}",
                    "",
                    "// (*) Fine-grained headers require MIPP generated with '--granularity fine'",
                ]
                for line in headers:
                    print(f"    {line}", file=f)
                print("    ```\n", file=f)

            _print_headers_block("c", "h", "mipp.h", "C API")
            _print_headers_block("cpp", "hpp", "mipp.hpp", "C++ Functional API")
            _print_headers_block("obj", "hpp", "mipp_obj.hpp", "C++ Object API")

            print("## Supported Datatypes\n", file=f)
            if self.func_name == "cast":
                print("All the pairs of datatypes (100): the register keeps its size and its bits, the number of lanes changes.\n", file=f)
            elif self.func_name == "cast_k":
                print("All the pairs of datatypes of the same element size: the mask keeps its lanes.\n", file=f)
            elif is_pair_function(self.func_name):
                for dt in self.dttypes:
                    src, dst = dt.split(",")
                    print(f"- `{src}` &rarr; `{dst}`", file=f)
                print("", file=f)
            else:
                for dtype in self.dttypes:
                    dt_single = dtype.split(",")[0]
                    print(f"- `{dt_single}`", file=f)
                print("", file=f)

            if self.variant_set and self.variant_set.is_any_mask():
                self.write_mask_variants(f, doc_entry)

            if mipp_infos is not None:
                self.write_isa_matrix(f, mipp_infos)

            # Excluded from the site search (Material: pragma on the heading of the
            # section): the same code for each datatype and variant tab
            print(f"## Reference Algorithm{NO_SEARCH}\n", file=f)
            print("The scalar reference of MIPP defines the expected result of the function, for each datatype and mask variant: "
                  "the unit tests compare the SIMD implementations of every target with it.\n", file=f)
            self.write_func_algo(f)

            self.write_test_specs(f)
            return f.getvalue()

    def write_mask_variants(self, file, doc_entry):
        """Section "Mask Execution Variants": the behaviour of the inactive lanes, then the masked prototypes (one
        LMUL: the others follow the same suffixes as the unmasked prototypes)."""
        texts = dict(default_mask_variant_texts(interfaces[self.func_name]["proto"]), **doc_entry.get("variants", {}))
        kinds = [k for k, *_ in MASK_VARIANT_LABELS if self.variant_set.is_supported(k)]
        print("## Mask Execution Variants\n", file=file)
        lines = ["- **Unmasked (no suffix / `<mipp::U>`)**: every lane is computed, no mask argument."]
        for kind, title, suffix, enum in MASK_VARIANT_LABELS:
            if kind in kinds:
                lines.append(f"- **{title} (`{suffix}` / `<{enum}>`)**: {texts[kind]}")
        print("\n".join(lines) + "\n", file=file)

        lmul = lmuls_of(self.func_name)[0]
        lmul_label = f"LMUL = {lmul}" if lmul > 0 else "d2 (half-vector)"
        order = "The mask comes first, " + ("then `vdsrc` for Source-Masked, " if "masks" in kinds else "")
        print(order + "then the arguments of the unmasked function:\n", file=file)
        print('=== "C API"', file=file)
        print("    ```c", file=file)
        for kind in kinds:
            title = next(t for k, t, *_ in MASK_VARIANT_LABELS if k == kind)
            print(f"    // {title}, {lmul_label}", file=file)
            for line in self.func_to_str_c(lmul, kind).splitlines():
                print(f"    {line}", file=file)
        print("    ```\n", file=file)
        # C++: one overload for the variants without vdsrc (the default is M, else Z: `f<Z>(...)` for the other
        # one) and one for Source-Masked
        three = [k for k in ("mask", "maskz") if k in kinds]
        for api, render in (("C++ Functional API", self.func_to_str_cpp), ("C++ Object API", self.func_to_str_obj)):
            print(f'=== "{api}"', file=file)
            print("    ```cpp", file=file)
            groups = ([(three[0], f"Merge-Masked, and Zero-Masked with {self.get_cpp_func_name()}<Z>(...)" if len(three) == 2
                        else next(t for k, t, *_ in MASK_VARIANT_LABELS if k == three[0]))] if three else [])
            groups += [("masks", "Source-Masked")] if "masks" in kinds else []
            for kind, comment in groups:
                body = render(lmul, kind)
                if not body:
                    continue
                print(f"    // {comment}, {lmul_label}", file=file)
                for line in body.splitlines():
                    print(f"    {line}", file=file)
            print("    ```\n", file=file)

    def write_isa_matrix(self, file, mipp_infos):
        print(f"## Architecture & Implementation Matrix{NO_SEARCH}\n", file=file)
        print(f'<small>**Legend:** {badge_l0} Native Hardware &bull; {badge_l1} Dedicated Emulation &bull; {badge_l2} Generic Emulation &bull; {badge_l3} Scalar Fallback &bull; {badge_na} N/A &nbsp;—&nbsp; *[Full details](../../user/implementation_levels.md)*. When the level depends on a compiler flag, the best level is shown.</small>\n', file=file)
        mode = interfaces[self.func_name]["proto"]["ret"].get("lmul", "same")
        if mode in ("up", "down"):
            side = "of the result (the arguments are half-vectors)" if mode == "up" else "of the argument"
            print(f"<small>The levels are the ones at LMUL = 1 {side}.</small>\n", file=file)
        
        if self.func_name in ("cast", "cast_k"):
            dts = all_datatypes_cart_prod
            dts_headers = all_datatypes_short_cart_prod
        elif self.func_name == "cvt":
            dts = all_datatypes_same_size
            dts_headers = all_datatypes_same_size_short
        elif self.func_name == "wcvt":
            dts = all_datatypes_widenning
            dts_headers = all_datatypes_widenning_short
        elif is_pair_function(self.func_name):
            dts = list(interfaces[self.func_name]["datatypes"])
            dts_headers = [pair_to_short(p) for p in dts]
        else:
            dts = all_datatypes
            dts_headers = all_datatypes_short
        
        # Same titles as the tabs of the Reference Algorithm (linked tabs)
        variants = [(SCALAR_VARIANT_TAB_TITLES["no_mask"], None)]
        if self.variant_set and self.variant_set.is_any_mask():
            if self.variant_set.is_maskable():
                variants.append((SCALAR_VARIANT_TAB_TITLES["mask"], "mask"))
            if self.variant_set.is_maskzable():
                variants.append((SCALAR_VARIANT_TAB_TITLES["maskz"], "maskz"))
            if self.variant_set.is_masksable():
                variants.append((SCALAR_VARIANT_TAB_TITLES["masks"], "masks"))
                
        for var_title, var_kind in variants:
            print(f'=== "{var_title}"', file=file)
            print("    | Architecture | " + " | ".join(dts_headers) + " |", file=file)
            print("    | :--- | " + " | ".join([":---:"] * len(dts)) + " |", file=file)
            
            for isa_info in mipp_infos.isa_infos:
                func_info = isa_info.get_func_info(self.func_name)
                row = f"    | **{isa_info.isa_name.upper()}** | "
                for dt in dts:
                    dtype_check = f"{dt},{dt}" if self.func_name in ("gather", "scatter") else dt
                    if dtype_check in interfaces[self.func_name]["datatypes"]:
                        if var_kind is None or (self.variant_set and self.variant_set.is_supported(var_kind)):
                            lvl = func_info.get_level(dtype_check, var_kind) if func_info else 3
                            row += f"{level_to_badge(lvl)} | "
                        else:
                            row += f"{badge_na} | "
                    else:
                        row += f"{badge_na} | "
                print(row, file=file)
            print("", file=file)

    def write_test_specs(self, file):
        from helpers_docs.test_specs import inputs_cell, variants_alike, group_rows, datatypes_label
        spec = resolved_test_specs().get(self.func_name)
        print("## Test & Verification Specifications\n", file=file)
        if spec is None:
            print("No unit test is generated for this function.\n", file=file)
            return
        cells = [t for v in spec["variants"].values() for r in v["rows"] for t in inputs_cell(r)]
        legend = []
        if any(t.startswith("in1:") for t in cells):
            legend.append("`in1`, `in2`, `in3`: inputs in the order of the arguments")
        if any(t.startswith("src:") for t in cells):
            legend.append("`src`: source register of the Source-Masked variant")
        if any("(" in t and ":" in t.split("(", 1)[1] for t in cells):
            legend.append("in parentheses: values used when the named target is compiled")
        print("How the unit tests draw the inputs (random values) and compare each lane of the result with "
              "the scalar reference, as in the generated C API tests"
              + (f" ({'; '.join(legend)})" if legend else "") + ".\n", file=file)

        def cell(text):
            return text.replace("|", "\\|")

        def write_table(variant, indent):
            pad = " " * indent
            rows = variant["rows"]
            all_dts = [r["datatype"] for r in rows]
            print(f"{pad}| Datatypes | Inputs | Comparison with the reference |", file=file)
            print(f"{pad}| :--- | :--- | :--- |", file=file)
            for dts, row in group_rows(rows):
                label = ", ".join("All" if d == "all" else f"`{d}`" for d in datatypes_label(dts, all_dts))
                inputs = "<br>".join(cell(t) for t in inputs_cell(row))
                print(f"{pad}| {label} | {inputs} | {cell(row['comparison'])} |", file=file)
            print("", file=file)
            if variant["mask_text"]:
                print(f"{pad}**Input masks:** {variant['mask_text']}.\n", file=file)

        variants = spec["variants"]
        if variants_alike(spec):
            first = variants["unmasked"]
            masked = [v for k, v in variants.items() if k != "unmasked"]
            write_table({**first, "mask_text": masked[0]["mask_text"] if masked else None}, 0)
        else:
            # Same titles as the matrix and the Reference Algorithm (linked tabs)
            for key, variant in variants.items():
                title = SCALAR_VARIANT_TAB_TITLES["no_mask" if key == "unmasked" else key]
                print(f'=== "{title}"\n', file=file)
                write_table(variant, 4)

        for note in spec["notes"]:
            print(f"- {note}", file=file)
        if spec["notes"]:
            print("", file=file)
        if spec["special_values"]:
            print('??? note "Special values"\n', file=file)
            print("    Every other iteration, the lanes of the inputs take these values (cycling, each further "
                  "input one value later in the list), to cover the cases that random values never hit:\n", file=file)
            for dt, vals in spec["special_values"].items():
                print(f"    - `{dt}`: " + ", ".join(f"`{v}`" for v in vals), file=file)
            print("", file=file)


class SpecFuncInfos:
    def __init__(self):
        self.spec_func_infos = []

    def gen_spec_func_infos(self, interfaces, categories):
        for func in interfaces:
            spec_func_info = SpecFuncInfo()
            spec_func_info.gen_spec_func_info(func, interfaces, categories)
            self.spec_func_infos.append(spec_func_info)

    def write_spec_func_infos(self, base_dir, mipp_infos=None):
        by_name = {info.func_name: info for info in self.spec_func_infos}
        for spec_func_info in self.spec_func_infos:
            func = spec_func_info.func_name
            if func in FORM_BASE:
                continue  # a scalar form: in the page of its function
            if func in FORM_GROUPS:
                members = [(letters, name, by_name[name].page_text(mipp_infos))
                           for letters, name in FORM_GROUPS[func] if name in by_name]
                spec_func_info.write_spec_func_info(base_dir, text=merge_form_pages(func, members))
            else:
                spec_func_info.write_spec_func_info(base_dir, mipp_infos=mipp_infos)


# ---------------------------------------------------------------------------
# Guide Pages Generator
# ---------------------------------------------------------------------------

def write_isas_support_index(base_dir):
    file_path = os.path.join(base_dir, "index.md")
    with open(file_path, "w", encoding="utf-8") as f:
        print("""# Target ISA Capability & Hardware Support Guide

MIPP provides high-performance SIMD/vector abstractions across a broad spectrum of hardware instruction set architectures (ISAs).

<a id="implementation-levels"></a>
## Implementation Levels & Acceleration Legend

Every MIPP function is resolved against a 4-level hierarchy (details and examples in [Implementation Levels](../user/implementation_levels.md)):

| Badge | Implementation Level | Meaning |
| :---: | :--- | :--- |
| <span class="mipp-badge lvl-0">L0</span> | **Level 0 (Native Hardware)** | A single hardware instruction (vendor intrinsic) for this datatype and variant; the constants it uses do not count. |
| <span class="mipp-badge lvl-1">L1</span> | **Level 1 (Dedicated Emulation)** | A sequence of intrinsics written for this ISA, where no single instruction does the job. |
| <span class="mipp-badge lvl-2">L2</span> | **Level 2 (Generic Emulation)** | Generic code shared by the ISAs, built on other MIPP functions (in a few cases a loop over the lanes, or the identity). |
| <span class="mipp-badge lvl-3">L3</span> | **Level 3 (Scalar Fallback)** | The registers are copied to the scalar target, which computes the elements one by one. |
| <span class="mipp-badge lvl-na">&minus;</span> | **N/A (Not Applicable)** | Operation is not defined for this element datatype or masking variant. |

---

## Universal Portability & Guaranteed Vectorization

- [**All Targets (Intersection Matrix)**](intersection.md): For each function and datatype, the worst level among **all** the supported target ISAs. A primitive shown at <span class="mipp-badge lvl-0">L0</span>, <span class="mipp-badge lvl-1">L1</span> or <span class="mipp-badge lvl-2">L2</span> there has an implementation without the scalar fallback on x86, ARM and RISC-V alike, provided that the best compiler flags of each ISA are enabled (the tables show the best level when it depends on a flag, such as SSE4.1, AVX2 or AArch64); one at <span class="mipp-badge lvl-3">L3</span> falls back to scalar code on at least one target.

---

## Architecture Capability Breakdowns

Explore hardware acceleration matrices by instruction set architecture:

### x86 / x86-64 Architectures
- [**SSE (Streaming SIMD Extensions)**](sse.md): 128-bit vector extensions (SSE2 through SSE4.2). ([Masked Variant Matrix](sse_masked.md))
- [**AVX (Advanced Vector Extensions)**](avx.md): 256-bit vector extensions (AVX, AVX2, FMA3). ([Masked Variant Matrix](avx_masked.md))
- [**AVX-512**](avx512.md): 512-bit vector extensions with native opmask registers ($k_0-k_7$). ([Masked Variant Matrix](avx512_masked.md))

### ARM Architectures
- [**ARM NEON**](neon.md): 128-bit fixed-length vector processing for ARMv7 and ARMv8/AArch64. ([Masked Variant Matrix](neon_masked.md))
- [**ARM SVE (Scalable Vector Extension)**](sve.md): Variable-length vector architecture with native predicate registers ($p_0-p_{15}$). ([Masked Variant Matrix](sve_masked.md))

### RISC-V Architectures
- [**RISC-V Vector (RVV 1.0)**](rvv.md): Variable-length vector extension with dynamic register grouping (LMUL) and active masking ($v_0$). ([Masked Variant Matrix](rvv_masked.md))

---

!!! tip "Looking for a Specific Function?"
    If you want to check the status or prototypes for a particular operation (like `add`, `mul`, or `select`), browse the [**API Reference**](../funcs_support/index.md) where every function page displays an interactive architecture matrix.
""", file=f)


def write_funcs_support_index(base_dir, categories):
    file_path = os.path.join(base_dir, "index.md")
    n_funcs = len({func for funcs in categories.values() for func in funcs if func not in FORM_BASE})
    with open(file_path, "w", encoding="utf-8") as f:
        print(f"""# Function Reference & Implementation Directory

This section contains complete API reference documentation, mathematical semantics, test specifications, and architecture acceleration matrices for all MIPP functions.

!!! tip "MIPP API Explorer"
    Search across all {n_funcs} primitives, perform reverse lookup on vendor hardware intrinsics (AVX, NEON, RVV, SVE), filter by guaranteed acceleration levels, and switch between the C, C++ Functional and C++ Object APIs in the [**MIPP API Explorer**](../explorer/index.md).

<a id="implementation-levels"></a>
## Implementation Levels & Acceleration Legend

Every MIPP function is resolved against a 4-level hierarchy (details and examples in [Implementation Levels](../user/implementation_levels.md)):

| Badge | Implementation Level | Meaning |
| :---: | :--- | :--- |
| <span class="mipp-badge lvl-0">L0</span> | **Level 0 (Native Hardware)** | A single hardware instruction (vendor intrinsic) for this datatype and variant; the constants it uses do not count. |
| <span class="mipp-badge lvl-1">L1</span> | **Level 1 (Dedicated Emulation)** | A sequence of intrinsics written for this ISA, where no single instruction does the job. |
| <span class="mipp-badge lvl-2">L2</span> | **Level 2 (Generic Emulation)** | Generic code shared by the ISAs, built on other MIPP functions (in a few cases a loop over the lanes, or the identity). |
| <span class="mipp-badge lvl-3">L3</span> | **Level 3 (Scalar Fallback)** | The registers are copied to the scalar target, which computes the elements one by one. |
| <span class="mipp-badge lvl-na">&minus;</span> | **N/A (Not Applicable)** | Operation is not defined for this element datatype or masking variant. |

---

## Documentation Structure for Each Function

Each function reference page provides:

1. **Description & Semantics**: Mathematical operation and vector execution behavior.
2. **Prototypes**: C, C++ Functional and C++ Object API signatures across all LMUL ratios.
3. **Headers**: Includes of each API, from the whole library down to one function.
4. **Supported Datatypes & Mask Execution Variants**: Supported element types and masking execution modes.
5. **ISA & Variant Support Matrix**: Per-architecture hardware capability breakdown across masking variants.
6. **Reference Algorithm**: Scalar C reference implementation demonstrating exact arithmetic and masking semantics.
7. **Test & Verification Specifications**: Values drawn by the unit tests and comparison with the scalar reference.

---

## Function Directory by Category
""", file=f)
        for cat, funcs in categories.items():
            cat_title = cat.capitalize()
            print(f"### {cat_title}\n", file=f)
            for func in funcs:
                if func in FORM_BASE:
                    continue  # a scalar form: listed with its function
                doc_entry = funcs_docs.get(func, {})
                desc = doc_entry.get("description", "Vector function reference.")
                forms_note = ""
                if func in FORM_GROUPS:
                    forms_note = " Scalar forms: " + ", ".join(f"`{letters}`" for letters, _ in FORM_GROUPS[func][1:]) + "."
                print(f"- [`{func}`]({interfaces[func]['main_category']}/{func}.md): {desc}{forms_note}", file=f)
            print("", file=f)


# ---------------------------------------------------------------------------
# Main Execution Entrypoint
# ---------------------------------------------------------------------------

DOC_PARTS = ["isas_support", "funcs_support", "explorer", "simulator", "dev_reference", "includes"]


def build_arg_parser():
    """Command-line parser of gen_mipp_docs.py (also rendered in the CLI reference)."""
    import argparse
    from helpers_docs.cli import MippHelpFormatter, set_examples
    parser = argparse.ArgumentParser(
        prog="gen_mipp_docs.py",
        formatter_class=MippHelpFormatter,
        description=(
            "Generate the generated parts of the documentation in '../docs/', from the same JSON files as "
            "the headers.\n\n"
            "Parts (selected with --only):\n\n"
            "- 'isas_support': Hardware Support pages ('docs/isas_support/'), the implementation level of each "
            "function per ISA, found with the candidate resolver of the header generator;\n"
            "- 'funcs_support': Function Support pages ('docs/funcs_support/'), one page per function with its "
            "prototypes and support tables;\n"
            "- 'explorer': data files of the API Explorer ('docs/assets/data/mipp_api_index.json' and "
            "'mipp_api_details.json') and the symbol tables of its Algorithm modal ('docs/assets/data/algo/'), "
            "read from the generated headers: run gen_mipp_headers.py first, otherwise the tables are skipped. "
            "It also validates the '<isa>_explorer.json' files;\n"
            "- 'simulator': WebAssembly modules of the scalar simulator of the API Explorer ('docs/assets/data/sim/'): "
            "the scalar references compiled with clang for WebAssembly, one module per register size (128 to 2048 "
            "bits) and LMUL, from the generated headers and the 'explorer' data. It needs a WebAssembly toolchain "
            "(WASI_SDK_PATH, or clang, wasm-ld and wasi-libc installed), otherwise it is skipped with a warning;\n"
            "- 'dev_reference': command-line and registry reference of the Developer Guide "
            "('docs/developer/reference/cli.md' and 'docs/developer/reference/registries/');\n"
            "- 'includes': tables included in the hand-written pages ('docs/includes/generated/'): LMUL and "
            "half-vector availability per target, datatypes, categories, 'variants' lists, scalar forms, the latest release of MIPPv2 "
            "(nearest Git tag), the functions to write first for a new ISA (about 30 s: the candidate resolver is run a few hundred times).\n\n"
            "All these outputs are ignored by Git."
        ),
    )
    parser.add_argument(
        "--only",
        nargs="+",
        metavar="PART",
        choices=DOC_PARTS + ["all"],
        default=["all"],
        help="Parts to generate.",
    )
    set_examples(parser, [
        ("./gen_mipp_docs.py", "every part, as in the CI"),
        ("./gen_mipp_docs.py --only dev_reference includes", "parts needed by the hand-written pages only"),
    ])
    return parser


def write_dev_reference(project_root):
    """Developer Guide reference pages generated from the generators themselves."""
    from helpers_docs.cli import render_cli_page
    from helpers_docs.schemas import write_registries_reference
    import gen_mipp_headers
    import gen_mipp_tests

    ref_dir = os.path.join(project_root, "docs", "developer", "reference")
    entries = [
        {"script": "gen_mipp_headers.py", "anchor": "gen_mipp_headers", "parser": gen_mipp_headers.build_arg_parser(),
         "see_also": [("Static Audits", "audits.md"), ("Header Layout", "../internals/header_layout.md"),
                      ("Headers & Compile Time", "../../user/headers_and_compile_time.md")]},
        {"script": "gen_mipp_tests.py", "anchor": "gen_mipp_tests", "parser": gen_mipp_tests.build_arg_parser(),
         "see_also": [("Test Generator", "../internals/test_generator.md"),
                      ("Test Specifications", "registries/tests_specs.md"),
                      ("Build and Run the Unit Tests", "../setup.md#4-build-and-run-the-unit-tests")]},
        {"script": "gen_mipp_docs.py", "anchor": "gen_mipp_docs", "parser": build_arg_parser(),
         "see_also": [("Docs & API Explorer", "../internals/docs_and_explorer.md")]},
    ]
    with open(os.path.join(ref_dir, "cli.md"), "w", encoding="utf-8") as f:
        f.write(render_cli_page(entries))

    reg_dir = os.path.join(ref_dir, "registries")
    if os.path.exists(reg_dir):
        shutil.rmtree(reg_dir)
    write_registries_reference(path, reg_dir)


def main(argv=None):
    args = build_arg_parser().parse_args(argv)
    parts = set(DOC_PARTS) if "all" in args.only else set(args.only)

    base_generator_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(base_generator_dir)

    if parts & {"isas_support", "funcs_support"}:
        print("[MIPP DocGen] Discovering and sorting target ISAs...")
        isas_dict, implems_dict_raw, sorted_names = discover_and_sort_isas(base_generator_dir)

        isas_map = {}
        for isa_name in sorted_names:
            if isa_name == "scalar":
                continue
            native_impl, emu_impl = implems_dict_raw[isa_name]
            isas_map[isa_name] = {
                "isa_conf": isas_dict[isa_name],
                "implems": [native_impl, emu_impl],
            }

        print(f"[MIPP DocGen] Loaded {len(isas_map)} target ISAs: {', '.join(isas_map.keys())}")

        print("[MIPP DocGen] Solving candidate dependencies across all target ISAs...")
        mipp_infos = MippInfo()
        mipp_infos.gen_mipp_infos(interfaces, isas_map)

    if "isas_support" in parts:
        # Generate ISA Support Documentation
        isas_support_dir = os.path.join(project_root, "docs", "isas_support")
        if os.path.exists(isas_support_dir):
            shutil.rmtree(isas_support_dir)
        os.makedirs(isas_support_dir, exist_ok=True)

        print("[MIPP DocGen] Writing ISA capability matrices...")
        write_mipp_infos(mipp_infos, isas_support_dir)
        write_mipp_infos_masked(mipp_infos, isas_support_dir)

        # Generate Intersection Matrix
        intersection = mipp_infos.get_intersection()
        int_mipp_infos = MippInfo()
        int_mipp_infos.isa_infos.append(intersection)
        write_mipp_infos(int_mipp_infos, isas_support_dir)

        # Generate ISA Support Guide Landing Page
        write_isas_support_index(isas_support_dir)
        write_isas_support_nav(isas_support_dir, [i.isa_name for i in mipp_infos.isa_infos])

    if "funcs_support" in parts:
        # Generate Function Support Documentation
        funcs_support_dir = os.path.join(project_root, "docs", "funcs_support")
        if os.path.exists(funcs_support_dir):
            shutil.rmtree(funcs_support_dir)
        os.makedirs(funcs_support_dir, exist_ok=True)

        print("[MIPP DocGen] Generating Function Reference Documentation pages...")
        spec_func_infos = SpecFuncInfos()
        spec_func_infos.gen_spec_func_infos(interfaces, categories)
        spec_func_infos.write_spec_func_infos(funcs_support_dir, mipp_infos=mipp_infos)

        # Generate Function Reference Guide Landing Page
        write_funcs_support_index(funcs_support_dir, categories)
        write_funcs_support_nav(funcs_support_dir)

    if "explorer" in parts:
        # Source code of the "Algorithm" modal: symbol tables of the generated headers (include/).
        # First: the Explorer metadata read in its index the ISAs that have a body of their own
        # for an immediate
        print("[MIPP DocGen] Exporting the header symbol tables of the Algorithm modal (docs/assets/data/algo/)...")
        from helpers_docs.algo_sources import export_algo_sources
        simd_ext_dir = os.path.join(base_generator_dir, "simd_ext")
        algo_isas = sorted(d for d in os.listdir(simd_ext_dir) if os.path.isdir(os.path.join(simd_ext_dir, d)))
        export_algo_sources(project_root, algo_isas)
        # Export Interactive API Explorer metadata
        print("[MIPP DocGen] Exporting Interactive API Explorer metadata (docs/assets/data/mipp_api_index.json, mipp_api_details.json)...")
        from gen_mipp_api_data import export_api_data
        export_api_data(project_root)

    if "simulator" in parts:
        print("[MIPP DocGen] Compiling the scalar references for the simulator of the API Explorer (docs/assets/data/sim/)...")
        from helpers_docs.simulator import build_simulator
        build_simulator(project_root)

    if "dev_reference" in parts:
        print("[MIPP DocGen] Writing the Developer Guide reference (docs/developer/reference/cli.md, registries/)...")
        write_dev_reference(project_root)

    if "includes" in parts:
        print("[MIPP DocGen] Writing the tables included in the hand-written pages (docs/includes/generated/)...")
        from helpers_docs.includes import write_includes
        write_includes(base_generator_dir, os.path.join(project_root, "docs", "includes", "generated"))

    print("[MIPP DocGen] Complete! Documentation and API Explorer dataset generated in docs/.")


if __name__ == "__main__":
    main()
