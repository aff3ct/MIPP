"""Symbol tables of the generated C headers, for the "Algorithm" modal of the API Explorer.

For each ISA, the C headers of include/mipp/internal/simd_ext/<isa>/c/ (include/mipp/c/scalar/ for the scalar ISA)
are split into top-level
symbols (macros, types, functions, other declarations). Each symbol keeps its exact code, the
preprocessor conditions under which it is defined, and the names of the other symbols it uses.
The Explorer rebuilds from these tables the self-contained code of any function (the transitive
closure of its dependencies), for the compiler flags selected by the user.

Output: docs/assets/data/algo/<isa>.json and docs/assets/data/algo/index.json.
"""
import json
import os
import re

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
GUARD_RE = re.compile(r"^#ifndef\s+(\w+_H_?)\s*$")
INCLUDE_SIMD_RE = re.compile(r"#include\s+[<\"]mipp/(?:internal/simd_ext/(\w+)/|(?:c|cpp|obj)/(scalar)/)")
DIRECTIVE_RE = re.compile(r"^\s*#\s*(\w+)\s*(.*)$")


def _strip_comments(code):
    """Code without comments and string literals (for the dependency scan only)."""
    code = re.sub(r"/\*.*?\*/", " ", code, flags=re.S)
    code = re.sub(r"//[^\n]*", " ", code)
    return re.sub(r"\"(?:\\.|[^\"\\])*\"", "\"\"", code)


def _brace_delta(line):
    s = _strip_comments(line)
    return s.count("{") - s.count("}")


def _decl_name(text):
    """Name declared by a top-level statement (typedef, function, variable)."""
    s = _strip_comments(text)
    s = re.sub(r"__attribute__\s*\(\(.*?\)\)", " ", s, flags=re.S)
    head = s.split("{", 1)[0] if "(" not in s.split("{", 1)[0] or s.lstrip().startswith("typedef") else s
    if s.lstrip().startswith("typedef"):
        body = re.sub(r"\{.*\}", " ", s, flags=re.S)  # struct / union body
        names = IDENT.findall(body.rsplit(";", 1)[0])
        return names[-1] if names else None
    m = re.match(r"[^(=;{]*?\b([A-Za-z_]\w*)\s*\(", head, flags=re.S)
    if m:
        return m.group(1)
    names = IDENT.findall(re.split(r"[=;\[]", s, maxsplit=1)[0])
    return names[-1] if names else None


def parse_header(path, isa, symbols, imports, system_includes=None, text=None):
    """Adds the symbols of one header (or of `text`, a part of it) to `symbols` ({name: [variant, ...]})."""
    if text is None:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    lines = text.split("\n")
    conds = []  # stack of lists: the conditions of the branches of each open #if
    stmt, stmt_conds, depth = [], None, 0
    i = 0
    guard = None
    while i < len(lines):
        line = lines[i]
        i += 1
        if stmt:  # inside a multi-line statement (function body, struct typedef): keep everything
            stmt.append(line)
            depth += _brace_delta(line)
            if depth <= 0 and (_strip_comments(line).rstrip().endswith("}") or _strip_comments(line).rstrip().endswith(";")):
                if depth == 0 and _strip_comments(line).rstrip().endswith("}") and stmt[0].lstrip().startswith("typedef"):
                    continue  # typedef struct {...} name; may end on a later line
                _add(symbols, "\n".join(stmt), stmt_conds, isa)
                stmt = []
            continue
        d = DIRECTIVE_RE.match(line)
        if d:
            kw, rest = d.group(1), d.group(2).strip()
            if kw == "pragma" or kw == "error" or kw == "warning":
                continue
            if kw == "include":
                m = INCLUDE_SIMD_RE.search(line)
                if m and (m.group(1) or m.group(2)) != isa:
                    imports.add(m.group(1) or m.group(2))
                sm = re.match(r"\s*#\s*include\s*(<[^>]+>)", line)
                if sm and system_includes is not None and sm.group(1) not in system_includes:
                    system_includes.append(sm.group(1))
                continue
            if kw == "ifndef" and guard is None and GUARD_RE.match(line.strip()) and i < len(lines) and lines[i].strip().startswith("#define " + rest.split()[0]):
                guard = rest.split()[0]
                i += 1  # skip the #define of the guard
                conds.append(None)  # marks the guard level
                continue
            if kw in ("if", "ifdef", "ifndef"):
                expr = {"if": rest, "ifdef": f"defined({rest})", "ifndef": f"!defined({rest})"}[kw]
                conds.append([expr])
                continue
            if kw == "elif":
                prev = conds[-1]
                conds[-1] = prev + [rest]
                continue
            if kw == "else":
                if conds[-1] is not None:
                    conds[-1] = conds[-1] + ["1"]
                continue
            if kw == "endif":
                conds.pop()
                continue
            if kw == "define":
                text = line
                while text.endswith("\\") and i < len(lines):
                    text += "\n" + lines[i]
                    i += 1
                name = IDENT.match(rest).group(0)
                if name.startswith("MIPP_FLOAT_TYPEDEFS"):
                    continue
                _add(symbols, text, _active(conds), isa, name=name, kind="macro")
                continue
            if kw == "undef":
                continue
            continue
        s = _strip_comments(line).strip()
        if not s:
            continue
        # forward declarations of functions: skipped (the definitions are kept)
        if re.match(r"static\s+inline\b", s) and s.endswith(");") and "{" not in s:
            continue
        stmt, stmt_conds = [line], _active(conds)
        depth = _brace_delta(line)
        ends = s.endswith(";") and depth == 0
        if ends or (depth == 0 and s.endswith("}")):
            _add(symbols, line, stmt_conds, isa)
            stmt = []


def _active(conds):
    """Condition of the current position: each open #if contributes its last branch, the
    previous branches of an #elif / #else chain are negated."""
    out = []
    for branch in conds:
        if branch is None:
            continue
        for prev in branch[:-1]:
            out.append(f"!({prev})")
        if branch[-1] != "1":
            out.append(branch[-1])
    return out


def _add(symbols, code, cond, isa, name=None, kind=None):
    first = _strip_comments(code).strip()
    if kind is None:
        if first.startswith("typedef"):
            kind = "type"
        elif re.match(r"(static\s+)?(inline\s+)?[^;{]*\([^;]*\)\s*\{", first, flags=re.S):
            kind = "func"
        else:
            kind = "decl"
    if name is None:
        name = _decl_name(code)
    if not name:
        return
    variants = symbols.setdefault(name, [])
    for v in variants:
        if v["code"] == code and v["cond"] == cond:
            return
    variants.append({"kind": kind, "code": code.rstrip(), "cond": cond})


def _layer_roots(include_dir, isa, api):
    """Directories of the headers of the layer `api` (c, cpp) of `isa`: the headers of the scalar ISA are its public
    headers (mipp/<api>/scalar/); the other ISAs have their common header in mipp/internal/simd_ext/<isa>/<api>/ and
    their functions in blocks of the public headers mipp/<api>/fun/ (_isa_blocks())."""
    if isa == "scalar":
        return [os.path.join(include_dir, "mipp", api, "scalar")]
    return [os.path.join(include_dir, "mipp", "internal", "simd_ext", isa, api)]


def _isa_sources(include_dir, isa, api):
    """(path, text) of the code of the layer `api` of `isa`: its headers, then, for an ISA other than the scalar one,
    its blocks in the public headers (`#if ... // MIPP block: <isa>` ... `#endif // MIPP block: <isa>`)."""
    ext = ".h" if api == "c" else ".hpp"
    paths = []
    for root in _layer_roots(include_dir, isa, api):
        for dirpath, _, files in os.walk(root):
            paths += [os.path.join(dirpath, fn) for fn in files if fn.endswith(ext)]
    # common.h first: macros and types before the functions
    paths.sort(key=lambda p: (not p.endswith(os.sep + "common" + ext), p))
    out = [(p, None) for p in paths]
    if isa != "scalar":
        start, end = f"// MIPP block: {isa}", f"#endif // MIPP block: {isa}"
        blocks = []
        for dirpath, _, files in os.walk(os.path.join(include_dir, "mipp", api, "fun")):
            for fn in files:
                path = os.path.join(dirpath, fn)
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                if start not in text:
                    continue
                lines, inside, part = text.split("\n"), False, []
                for line in lines:
                    if inside and line == end:
                        blocks.append((path, "\n".join(part)))
                        inside, part = False, []
                    elif inside:
                        part.append(line)
                    elif line.startswith("#if ") and line.endswith(start):
                        inside = True
        out += sorted(blocks)
    return out


def parse_isa(include_dir, isa):
    symbols, imports = {}, set()
    includes = []
    sources = _isa_sources(include_dir, isa, "c")
    for p, text in sources:
        parse_header(p, isa, symbols, imports, includes if (text is None and p.endswith(os.sep + "common.h")) else None,
                     text=text)
    # the ISAs whose functions the blocks call (their headers are named by their public paths, not by the ISA)
    names = sorted(os.listdir(os.path.join(include_dir, "mipp", "internal", "simd_ext")) + ["scalar"], key=len,
                   reverse=True)
    called = re.compile(r"\bmipp_(" + "|".join(names) + r")_")
    for _, text in sources:
        if text is not None:
            imports.update(n for n in called.findall(text) if n != isa)
    # Prototypes of the functions defined in these headers (RVV declares its functions first,
    # as they call each other in any order): the definitions are the symbols. A prototype
    # listed first would be resolved in their place, and it has no body to show.
    for variants in symbols.values():
        if any(v["kind"] == "func" for v in variants):
            variants[:] = [v for v in variants if v["kind"] != "decl"]
    return symbols, sorted(imports), includes


# `inline` or `MIPP_FORCE_INLINE` (the functions with an immediate version), and the wrappers that return nothing
# (stores, loadu_unzip2...): `{ mipp_..._m1(p0, &vd0, &vd1); }`
CPP_WRAPPER_RE = re.compile(
    r"\b(?:inline|MIPP_FORCE_INLINE)\s+[^\n]*?\b(\w+)\s*(<[^>()]*>)?\s*\([^)]*\)\s*\{\s*(?:return\s+)?(mipp_\w+)\s*\(",
    re.S)


def parse_cpp_wrappers(include_dir, isa):
    """C function -> C++ Functional API call head ('add', 'add<M, float32_t, 1>', 'set0<float32_t, 1>')."""
    out = {}
    for path, text in _isa_sources(include_dir, isa, "cpp"):
        if text is None:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        for m in CPP_WRAPPER_RE.finditer(text):
            name, targs, cfunc = m.group(1), m.group(2), m.group(3)
            if targs:
                args = [a.strip() for a in targs[1:-1].split(",")]
                args = [a for a in args if a and a not in (isa.upper(), "ISA::" + isa.upper())]
                targs = "<" + ", ".join(args) + ">" if args else ""
            out.setdefault(cfunc, name + (targs or ""))
    return out


_D2_FORWARD_RE = re.compile(r"\{\s*return\s+(mipp_\w+_m1)\s*\(")


def _add_half_vector_wrappers(tables, cpp):
    """
    C++ call head of the `_d2` C functions that have no C++ function of their own. When the half-vector of an ISA is
    the register of its sub-ISA (AVX-512 on AVX, AVX on SSE), the unmasked C++ functions of the half-vectors are the
    LMUL 1 ones of the sub-ISA (cpp_generator._d2_is_sub_isa_m1): the `_d2` C function, which forwards to the `_m1`
    function of the sub-ISA, is written as that one in the C++ Functional API.
    """
    for isa, symbols in tables.items():
        for name, variants in symbols.items():
            if name in cpp[isa] or not name.endswith("_d2"):
                continue
            for variant in variants:
                m = _D2_FORWARD_RE.search(variant["code"]) if variant["kind"] == "func" else None
                head = next((cpp[other][m.group(1)] for other in cpp if m.group(1) in cpp[other]), None) if m else None
                if head is not None and "<" not in head:
                    cpp[isa][name] = head
                    break


def _deps(code, known, self_name):
    names = set(IDENT.findall(_strip_comments(code)))
    names.discard(self_name)
    return sorted(n for n in names if n in known)


_IMM_BLOCK = re.compile(r"\bif \(__builtin_constant_p\(\w+\)\)")
_MIPP_CALL = re.compile(r"\b(mipp_\w+)\s*\(")


def _last_arg(code, open_idx):
    """Last top-level argument of the call whose `(` is at `open_idx`."""
    depth, cur = 0, ""
    for ch in code[open_idx:]:
        if ch == "(":
            depth += 1
            if depth > 1:
                cur += ch
            continue
        if ch == ")":
            depth -= 1
            if depth == 0:
                return cur.strip()
            cur += ch
            continue
        if ch == "," and depth == 1:
            cur = ""
            continue
        cur += ch
    return cur.strip()


def imm_isas(tables):
    """{function: [isa, ...]}: the ISAs on which the function has a body of its own when its
    integer parameter is an immediate (`if (__builtin_constant_p(...))`, see codegen/imm.py),
    in its own code or in a function it passes this parameter to (`slideup` calls `slide` with
    `N - s0`). Looked up in the unmasked LMUL 1 functions, for any datatype and any condition:
    on the other ISAs the same code runs with a variable and with an immediate."""
    out = {}
    for isa, symbols in tables.items():
        if isa == "interface":
            continue
        memo = {}

        def has(name, depth=0):
            if name in memo:
                return memo[name]
            memo[name] = False
            for v in symbols.get(name, []):
                if v["kind"] != "func" or "{" not in v["code"]:
                    continue
                code = v["code"]
                if _IMM_BLOCK.search(code):
                    memo[name] = True
                    break
                arg = re.search(r"\bu?int32_t\s+(\w+)\s*\)\s*$", code.split("{")[0].strip())
                if not arg or depth > 4:
                    continue
                body = code[code.index("{") + 1:]
                for call in _MIPP_CALL.finditer(body):
                    last = _last_arg(body, call.end() - 1)
                    if re.search(rf"\b{arg.group(1)}\b", last) and not _MIPP_CALL.search(last) and has(call.group(1), depth + 1):
                        memo[name] = True
                        break
                if memo[name]:
                    break
            return memo[name]

        unmasked_m1 = re.compile(rf"^mipp_{isa}_(\w+?)_(?:float64|float32|u?int(?:64|32|16|8))_m1$")
        for name in symbols:
            m = unmasked_m1.match(name)
            if m and has(name) and isa not in out.setdefault(m.group(1), []):
                out[m.group(1)].append(isa)
    return {f: isas for f, isas in out.items() if isas}


LEVEL_RE = re.compile(r"//\s*Level\s+(\d)")
# levels of the functions of each ISA computed by the last export (read by gen_mipp_api_data.py)
_LEVELS = {}


def _function_levels(tables, imports, isa):
    """
    Level of each C function of `isa` as the headers label it: the best `// Level N` of its definitions (one per
    branch of the conditions), or, for a function without one (an LMUL wrapper that calls the function of the LMUL
    below on the low and the high halves), the highest level of the functions it calls.
    """
    def lookup(name, t, seen):
        if t in seen or t not in tables:
            return []
        seen.add(t)
        found = [v for v in tables[t].get(name, []) if v["kind"] == "func"]
        for imp in imports.get(t, []):
            if found:
                break
            found = lookup(name, imp, seen)
        return found

    memo = {}

    def level(name):
        if name in memo:
            return memo[name]
        memo[name] = None  # recursion guard
        defs = lookup(name, isa, set())
        own = [int(x) for v in defs for x in LEVEL_RE.findall(v["code"])]
        if own:
            res = min(own)
        else:
            sub = []
            for v in defs:
                body = _strip_comments(v["code"][v["code"].find("{"):])
                for d in v.get("deps", []):
                    if d.startswith("mipp_") and re.search(r"\b%s\s*\(" % re.escape(d), body):
                        lv = level(d)
                        if lv is not None:
                            sub.append(lv)
            res = max(sub) if sub else None
        memo[name] = res
        return res

    prefix = f"mipp_{isa}_"
    return {name: lv for name in tables[isa] if name.startswith(prefix)
            for lv in [level(name)] if lv is not None}


def function_levels(project_root, isa):
    """{C function name: level} of `isa` (see _function_levels): from the last export of this process, otherwise from
    the tables written in docs/assets/data/algo/ ({} when they do not exist)."""
    if isa in _LEVELS:
        return _LEVELS[isa]
    out_dir = os.path.join(project_root, "docs", "assets", "data", "algo")
    tables, imports = {}, {}

    def load(t):
        path = os.path.join(out_dir, f"{t}.json")
        if t in tables or t == "interface" or not os.path.exists(path):
            return
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
        tables[t], imports[t] = payload["symbols"], [i for i in payload["imports"] if i not in ("interface", "scalar")]
        for i in imports[t]:
            load(i)
    load(isa)
    if isa not in tables:
        return {}
    _LEVELS[isa] = _function_levels(tables, imports, isa)
    return _LEVELS[isa]


def export_algo_sources(project_root, isas):
    include_dir = os.path.join(project_root, "include")
    out_dir = os.path.join(project_root, "docs", "assets", "data", "algo")
    if not os.path.isdir(os.path.join(include_dir, "mipp", "internal", "simd_ext")):
        print("[algo_sources] include/ not generated: run gen_mipp_headers.py first (skipped)")
        return None
    os.makedirs(out_dir, exist_ok=True)

    tables, imports, includes, cpp = {}, {}, {}, {}
    for isa in isas:
        if os.path.isdir(_layer_roots(include_dir, isa, "c")[0]):
            tables[isa], imports[isa], includes[isa] = parse_isa(include_dir, isa)
            cpp[isa] = parse_cpp_wrappers(include_dir, isa)
    _add_half_vector_wrappers(tables, cpp)
    # macros shared by all the ISAs (MIPP_VD_SIZE_BYTE, MIPP_LMUL_STRIDE, ...): public C interface
    iface_symbols, iface_imports = {}, set()
    parse_header(os.path.join(include_dir, "mipp", "c", "common.h"),
                 "interface", iface_symbols, iface_imports)
    tables["interface"], imports["interface"], includes["interface"], cpp["interface"] = iface_symbols, [], [], {}
    for isa in isas:
        if isa in imports:
            imports[isa] = imports[isa] + ["interface"]

    # every name an ISA can see: its own symbols and those of the ISAs it imports (transitively)
    def visible(isa, seen=None):
        seen = seen if seen is not None else set()
        if isa in seen or isa not in tables:
            return set()
        seen.add(isa)
        names = set(tables[isa])
        for imp in imports[isa]:
            names |= visible(imp, seen)
        return names

    index = {"isas": {}}
    all_names = set().union(*[set(t) for t in tables.values()])
    for isa, symbols in tables.items():
        # the shared interface refers to the macros of every ISA (MIPP_VD_SIZE_BYTE -> MIPP_AVX_VD_SIZE_BYTE)
        known = all_names if isa == "interface" else visible(isa)
        for name, variants in symbols.items():
            for v in variants:
                v["deps"] = _deps(v["code"], known, name)
        payload = {"isa": isa, "imports": imports[isa], "includes": includes[isa], "cpp": cpp[isa], "symbols": symbols}
        path = os.path.join(out_dir, f"{isa}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, separators=(",", ":"), ensure_ascii=False)
        if isa == "interface":
            index["interface"] = {"symbols": len(symbols), "bytes": os.path.getsize(path)}
            continue
        index["isas"][isa] = {"imports": imports[isa], "symbols": len(symbols), "bytes": os.path.getsize(path)}
    own_imports = {t: [i for i in imps if i not in ("interface", "scalar")] for t, imps in imports.items()}
    for isa in tables:
        if isa != "interface":
            _LEVELS[isa] = _function_levels(tables, own_imports, isa)

    # the ISA selection logic of the public C interface (MIPP_AVX, MIPP_BW, ...), evaluated by the
    # Explorer with the predefined macros of the selected compiler flags
    common = os.path.join(include_dir, "mipp", "c", "common.h")
    with open(common, encoding="utf-8") as f:
        text = f.read()
    start = text.find("#if defined(MIPP_SCALAR)")
    end = text.find("#ifndef MIPP_FLOAT_TYPEDEFS_")
    index["selection"] = text[start:end].strip() if start >= 0 and end > start else ""
    # ISAs with a body of their own for an immediate, per function (read by gen_mipp_api_data.py)
    index["imm"] = imm_isas(tables)
    with open(os.path.join(out_dir, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, indent=1)
    return index


if __name__ == "__main__":
    import sys
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    idx = export_algo_sources(root, sys.argv[1:] or ["sse", "avx", "avx512", "neon", "sve", "rvv", "scalar"])
    print(json.dumps({k: v for k, v in idx["isas"].items()}, indent=1))
