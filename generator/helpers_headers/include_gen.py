"""
Include Generator Module
Manages output directories and file creation, tracking preprocessor wrappers,
headers formatting, and dependency generation structures.
"""
from name_builder import LOAD_FUNCS
import os, re, tempfile, shutil, io

# mipp_<isa>_<fn>_<datatype>[_<datatype>][_maskm|_maskz|_masks]_<lmul>( : call to another C atom in an emitted body.
# The name has one datatype (name_builder.build_func_name_short), or the datatype of the parameters then the one of
# the result when they differ (name_builder.build_func_name: cvt, gather, scatter...). No function name of the
# registry has a datatype in it, so the lazy <fn> stops before the first datatype.
_DT_RE = r"(?:float(?:32|64)|u?int(?:8|16|32|64))"
_CALL_RE = re.compile(rf"\bmipp_([a-z0-9]+)_([a-z0-9_]+?)(?:_{_DT_RE}){{1,2}}(?:_(maskm|maskz|masks))?_(m[1248]|d2)\(")

from tools import *
from registry import *

# Headers that this run already reached. The manager appends to its headers and reads them back to add their
# prefix: the first access to a header drops the file that a previous run left (`--no-clean`), so that the run only
# appends to what it wrote itself. Reset by each IncludeManager.
_started_paths = set()

def _start_file(full_path):
    """Removes `full_path` the first time this run reaches it."""
    key = os.path.abspath(full_path)
    if key not in _started_paths:
        _started_paths.add(key)
        if os.path.exists(key):
            os.remove(key)

# (a header that this run rewrites from scratch, with open(..., "w"), is marked the same way)

def _open_append(full_path):
    """Opens a header of this run to append to it (and read it back)."""
    _start_file(full_path)
    return open(full_path, "a+", encoding="utf-8", newline="")

# WIP : This is not actually implemented **YET**
# dependencies mode in : 
# function_header -> each function lives in it's own header, dependencies are included in that header.
# category_header -> each category (category) lives in a header, functions are defined in that header, dependencies are included in that header.
#   for instance, all functions in the "arithmetic" category would be defined in arithmetic.h and include their dependencies.
# single_header -> all functions live in a single header, dependencies are included in that header.

# The helpers 
def normalize_variant(variant):
    if not variant or variant in ("no_mask", "u"):
        return "u"
    if variant in ("maskm", "m"):
        return "m"
    if variant in ("maskz", "z"):
        return "z"
    if variant in ("masks", "s"):
        return "s"
    return "u"

def normalize_lmul(lmul):
    if lmul in (0, 1, "0", "1", "m1"):
        return "m1"
    if isinstance(lmul, int):
        if lmul > 1:
            return f"m{lmul}"
        elif lmul < 0:
            return f"d{abs(lmul)}"
    if isinstance(lmul, str):
        if lmul.startswith(("m", "d")):
            return lmul
        try:
            val = int(lmul)
            return normalize_lmul(val)
        except ValueError:
            pass
    return "m1"

def _get_include_name(func, layer=""):
    if layer in ("cpp", "obj", "templates") or layer.endswith(("_cpp", "_obj")):
        return f"{func}.hpp"
    else:
        return f"{func}.h"

# -------------------------------------------------------------------------------------------------
# Paths of the headers
# -------------------------------------------------------------------------------------------------
# Each header is written at its final path, the one that the includes name (relative to include/):
#
# layer                    functions                                       common header
# "c", "cpp"               mipp/{c,cpp}/fun/                               mipp/c/common.h, mipp/cpp/common.hpp
# "scalar", "scalar_cpp"   mipp/{c,cpp}/scalar/fun/                        mipp/{c,cpp}/scalar/common.h(pp)
# "<isa>", "<isa>_cpp"     mipp/internal/simd_ext/<isa>/{c,cpp}/functions/  mipp/internal/simd_ext/<isa>/{c,cpp}/common.h(pp)
# "templates"              mipp/internal/templates/cpp/functions/         mipp/internal/templates/cpp/common.hpp
#
# then `[<category>/][<variant>/][<lmul>/]<function>.h(pp)`: the headers in mipp/internal/ have one directory per
# category, the public ones do not (their names are unique). The interface layers ("c", "cpp") dispatch to the target,
# the layers of the scalar ISA are its public headers, the C layers of the other ISAs stay internal and their C++
# layers are pasted in the C++ interface headers once every header is written (publish_headers() in
# gen_mipp_headers.py). The C++ Object API is in the C++ headers: an Object layer ("obj", "<isa>_obj") has the paths
# of its C++ layer, and its headers are appended to the C++ ones (append_object_api).

# ISA whose layers are public headers (mipp/{c,cpp}/scalar/): the generated tests take them as reference
PUBLISHED_ISA = "scalar"

def _cpp_layer_of(layer):
    """The C++ layer whose headers receive the Object layer `layer` ("obj" -> "cpp", "<isa>_obj" -> "<isa>_cpp");
    any other layer is returned as is."""
    if layer == "obj":
        return "cpp"
    if layer.endswith("_obj"):
        return layer[:-4] + "_cpp"
    return layer

def is_object_layer(layer):
    """True for a layer of the C++ Object API ("obj", "<isa>_obj"), whose headers go into the C++ ones."""
    return layer == "obj" or layer.endswith("_obj")

def isa_public_root(isa, api):
    """
    Root of the public headers of the functions of one ISA, `mipp/<api>/<isa>/fun` (api: "c" or "cpp"): the layers of
    the scalar ISA themselves, and with `--multi-isa-headers` the headers of the other ISAs (generate_isa_public_headers
    and _inline_isa_layers in gen_mipp_headers.py).
    """
    return f"mipp/{api}/{isa}/fun"

def isa_guard_header(isa):
    """Guard of the public headers of an ISA, `mipp/c/require_<isa>.h` (gen_mipp_headers.isa_guard)."""
    return f"mipp/c/require_{isa}.h"

def layer_root(layer):
    """Directory of the headers of the functions of a layer, relative to include/ (see the table above)."""
    layer = _cpp_layer_of(layer)
    if layer in ("c", "cpp"):
        return f"mipp/{layer}/fun"
    if layer == "templates":
        return "mipp/internal/templates/cpp/functions"
    isa, api = (layer[:-4], "cpp") if layer.endswith("_cpp") else (layer, "c")
    if isa == PUBLISHED_ISA:
        return isa_public_root(isa, api)
    return f"mipp/internal/simd_ext/{isa}/{api}/functions"

def is_internal_layer(layer):
    """True for a layer whose headers are in mipp/internal/: one directory per category under its root."""
    return layer_root(layer).startswith("mipp/internal/")

def layer_dir(layer):
    """Directory of the common header and of the glue header of a layer: the parent of its root."""
    return layer_root(layer).rsplit("/", 1)[0]

def function_header(layer, func, variant=None, lmul=None):
    """
    Header of the function `func` in `layer`, relative to include/: `<root>/[<category>/][<variant>/][<lmul>/]<func>`
    (the category for the internal layers only). With a variant ("u", "m", "z", "s") and an LMUL ("m1", ..., "d2"):
    the atom of the fine granularity; with one of them: the umbrella of a variant or of an LMUL; with none: the umbrella
    of the function (fine), or its only header (coarse).
    """
    parts = [layer_root(layer)]
    if is_internal_layer(layer):
        parts.append(_match_category(func))
    parts += [part for part in (variant, lmul) if part]
    return "/".join(parts + [_get_include_name(func, layer)])

def common_header(layer):
    """Common header of a layer, relative to include/. The Vd and Vm classes of the Object API are the same for every
    ISA: the common header of every Object layer is the one of the C++ interface (mipp/cpp/common.hpp)."""
    if is_object_layer(layer):
        layer = "cpp"
    return f"{layer_dir(layer)}/{_get_include_name('common', layer)}"

def header_guard(layer):
    """Include that the headers of the functions of `layer` have right after their `#pragma once`: the guard
    mipp/c/require_scalar.h of the public headers of the scalar ISA (the ISA detection of the common header), none for
    the other layers."""
    layer = _cpp_layer_of(layer)
    isa = layer[:-4] if layer.endswith("_cpp") else layer
    return isa_guard_header(isa) if isa == PUBLISHED_ISA else None

def pragma_once(layer):
    """First lines of a header of a function of `layer`: `#pragma once`, then its guard (header_guard)."""
    guard = header_guard(layer)
    return "#pragma once\n" + (f'#include "{guard}"\n' if guard else "")

def _include_sort_key(path):
    """
    Sort key of the includes that a header gathers from several layers: the group of the layer (the interfaces, then
    the ISAs by name, then the templates), its API, the category of the function, then the rest of the path. It does
    not depend on the directory where a layer is published: the public headers of the scalar ISA sort with the other
    ISAs, and by category although their path has none.
    """
    parts = path.split("/")
    if len(parts) < 3 or parts[0] != "mipp":
        return ("", path)
    if parts[1] == "internal":
        # mipp/internal/simd_ext/<isa>/<api>/... or mipp/internal/templates/cpp/...
        if parts[2] == "simd_ext":
            group, isa, api, rest = "simd_ext", parts[3], parts[4], parts[5:]
        else:
            group, isa, api, rest = parts[2], "", parts[3], parts[4:]
        # functions/<category>/<rest>, or the common header
        category, rest = (rest[1], rest[2:]) if rest[0] == "functions" else ("", rest)
    else:
        # mipp/<api>/[<isa>/]fun/<rest>, or the common header mipp/<api>/[<isa>/]common.h(pp)
        api = parts[1]
        isa = parts[2] if len(parts) > 3 and parts[2] != "fun" else ""
        group, rest = ("simd_ext" if isa else "interfaces"), parts[3 if isa else 2:]
        category, rest = ((_match_category(os.path.splitext(rest[-1])[0]), rest[1:]) if rest[0] == "fun"
                          else ("", rest))
    return (group, isa, api, category, "/".join(rest))

def _get_include_path(func, layer):
    if layer == "":
        # (no layer: relative to the directory of a layer)
        return "common.h" if func == "common" else f"functions/{_match_category(func)}/{_get_include_name(func, layer)}"
    return common_header(layer) if func == "common" else function_header(layer, func)

_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*"([^"]+)"\s*$')

def append_object_api(root, path, text):
    """
    The C++ Object API is in the C++ headers: appends the header `text` of the Object API to the C++ header `path`
    (relative to the include directory `root`), after a blank line and a `// C++ Object API` comment, without its
    `#pragma once` and without its include of `path` (the Object functions call the C++ ones of the same header). A
    header that only includes other headers (an umbrella) adds nothing: its C++ twin includes the same functions.
    """
    lines = text.split("\n")
    code = [l for l in lines if l.strip() and not l.strip().startswith(("#pragma once", "#include", "//"))]
    if not code:
        return
    keep = [l for l in lines if l.strip() != "#pragma once"
            and not ((m := _INCLUDE_RE.match(l)) and m.group(1) == path)]
    full_path = os.path.join(root, path)
    if os.path.exists(full_path):
        with open(full_path, encoding="utf-8") as f:
            old = f.read()
        text = old.rstrip("\n") + "\n\n// C++ Object API\n" + "\n".join(keep).strip("\n") + "\n"
    else:
        text = "#pragma once\n" + "\n".join(keep)
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    with open(full_path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _match_category(func):
    """
    Main category of a function (registry.main_category): the subdirectory of its headers, even when it is listed in
    several categories.
    """
    return main_category(func)

def _get_implem_status_requirements_all_dt_keys(funcs, f):
    """
    gets the union of all requirements for all dt_keys in implem_status for a given function. 
    no side effects on funcs[f]["implem_status"].
    """
    requirements = {}
    if "implem_status" in funcs[f]:
        for dt_key in funcs[f]["implem_status"]:
            for implem in funcs[f]["implem_status"][dt_key]:
                if "requirements" in implem and implem["requirements"]:
                    for req in implem["requirements"]:
                        requirements[req] = implem["requirements"][req]
    return requirements


def _get_dependencies_regular_category_header(func, interfaces, layer="c"):
    
    requirements = _get_implem_status_requirements_all_dt_keys(interfaces, func)
    for req in requirements:
        if req in interfaces:
            req_concept = _match_category(req)
            req_include_name = _get_include_name(req_concept, layer)
            requirements[req] = req_include_name
    return requirements
    
def _get_dependencies_mask_category_header(func, interfaces, mask_kind, layer="c"):
    requirements = _get_implem_status_requirements_mask_dt_keys(interfaces, func, mask_kind)
    for req in requirements:
        if req in interfaces:
            req_concept = _match_category(req)
            req_include_name = _get_include_name(req_concept, layer)
            requirements[req] = req_include_name
    return requirements


def _get_dependencies_regular_single_header(func, interfaces, layer="c"):
    print("Stub, not done :(")
    return

def _get_dependencies_mask_single_header(func, interfaces, mask_kind, layer="c"):
    print("Stub, not done :(")
    return   

def _get_dependencies_regular(func, interfaces, layer="c", mode="function_header"):
    # path is functions/func.h and dependencies are in the requirements key of interfaces[func]["implem_status"] for all dt_keys.
    
    if mode == "category_header":
        return _get_dependencies_regular_category_header(func, interfaces, layer=layer)
    elif mode == "single_header":
        return _get_dependencies_regular_single_header(func, interfaces, layer=layer)
    
    if func not in interfaces:
        return {}
    requirements = _get_implem_status_requirements_all_dt_keys(interfaces, func)
    
    for req in requirements:
        if req in interfaces:
            req_concept = _match_category(req)
            req_include_name = _get_include_path(req, layer)
            requirements[req] = req_include_name
    return requirements

def _get_all_dt_keys_masked(funcs, f, mask_kind):
    """
    returns all dt_keys for a given function and mask kind. 
    
    """
    dt_keys = []
    if "variants" in funcs[f] and is_supported_mask_kind(funcs[f]["variants"], mask_kind):
        #dt keys live in implem_status_masked
        # print(f"Function {f} supports mask kind {mask_kind}, checking implem_status_masked for dt_keys")
        if "implem_status_masked" in funcs[f] :
            for dt_key in funcs[f]["implem_status_masked"]:
                
                dt_keys.append(dt_key)
    # print(f"Function {f} supports mask kind {mask_kind}, dt_keys found: {dt_keys}")
    return dt_keys

def _get_implem_status_requirements_mask_dt_keys(funcs, f, mask_kind, mode="function_header"):
    """
    returns the list of func that are required by the implementations of f for a given mask_kind for every dt_key. 
    Simple getter, doesn't modify anything.
    """
    requirements = {}

    for dt_key in _get_all_dt_keys_masked(funcs, f, mask_kind):
        bucket = get_masked_bucket(funcs, f, dt_key, mask_kind)

        if bucket is not None:
            for implem in bucket:
                if "requirements" in implem and implem["requirements"]:
                    for req in implem["requirements"]:
                        requirements[req] = implem["requirements"][req]
    return requirements

def _get_dependencies_mask(func, interfaces, mask_kind, layer="c", mode="function_header"):
    
    # path is functions/func.h and dependencies are in the requirements key of interfaces[func]["implem_status"] for all dt_keys and mask_kind.
    if func not in interfaces:
        return {}

    if mode == "category_header":
        return _get_dependencies_mask_category_header(func, interfaces, mask_kind, layer=layer)
    elif mode == "single_header":
        return _get_dependencies_mask_single_header(func, interfaces, mask_kind, layer=layer)

    requirements = _get_implem_status_requirements_mask_dt_keys(interfaces, func, mask_kind)
    for req in requirements:
        if req in interfaces:
            req_include_name = _get_include_path(req, layer)
            requirements[req] = req_include_name
    return requirements
                             


def _get_dependencies(func, interfaces, lmul=0, mask_kind="", layer="", mode="function_header"):
    """
    using the requirements key in interfaces, get the list of dependencies for a given func.
    
    n.b if the func is masked requirements are stored differently. 
    We will also assume that lmul functions additionnaly require lmul/2 versions of 
    the function (even though this is not the case for RVV)
    
    no support for ldiv atm
    """
    
    if func == "common":
        return set()
    
    dependencies = set()
    
    common_include = _get_include_path("common", layer)
    dependencies.add(common_include)
    
    #print(f"Getting dependencies for {func} in layer {layer} with lmul {lmul} and mask kind {mask_kind}")

    regular_deps = _get_dependencies_regular(func, interfaces, layer=layer, mode=mode)
    # remove duplicates
    # set_regular_deps = set(regular_deps.values())
    for dep in regular_deps:
        if dep == func:
            continue
        dependencies.add(regular_deps[dep])
    
    masked_deps = _get_dependencies_mask(func, interfaces, mask_kind, layer=layer, mode=mode)
    # remove duplicates
    # set_regular_deps = set(regular_deps.values())

    for dep in masked_deps:
        if dep == func:
            continue
        dependencies.add(masked_deps[dep])

    if mode == "function_header":
        if func in dependencies:
            dependencies.remove(func)
    elif mode == "category_header":
        category = _match_category(func)
        include_name = _get_include_name(category, layer)
        if include_name in dependencies:
            dependencies.remove(include_name)

    return dependencies
    

class IncludePath:
    # ONE include path and it's dependencies
    # is_common used to specify if it's not a func header for instance w macros / struct definitions that are shared.
    def __init__(self, func, layer,mode="function_header"):
        self.func = func
        self.layer = layer
        if mode == "function_header":
            self.name = _get_include_name(func, layer)
        elif mode == "category_header":
            category = _match_category(func)
            self.name = _get_include_name(category, layer)
            print(f"IncludePath for func {func} in layer {layer} with mode {mode} has name {self.name}")
        elif mode == "single_header":
            print("Stub, not done :(")
        self.dependencies = set()
        self.file = None
        self._is_prefixed = False
        self.mode = mode
        
    def resolve_dependencies(self, interfaces,  lmul, mask_kind, layer):
        #get regular dependencies
        deps = _get_dependencies(self.func, interfaces, lmul=lmul, mask_kind=mask_kind, layer=layer, mode=self.mode)
        for dep in deps:
            self.dependencies.add(dep)
    
    def _get_full_path(self, root):
        """Path of the header, `root` being the include directory."""
        if self.func == "common":
            return f"{root}/{common_header(self.layer)}"
        return f"{root}/{function_header(self.layer, self.func)}"

    def get_fd(self, root):
        if self.mode == "function_header":
            full_path = self._get_full_path(root)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)

            if self.file is None:
                self.file = _open_append(full_path)

            return self.file
        elif self.mode == "category_header":
            full_path = f"{root}/{layer_dir(self.layer)}/{self.name}"
            os.makedirs(os.path.dirname(full_path), exist_ok=True)

            if self.file is None:
                self.file = _open_append(full_path)

            return self.file
        elif self.mode == "single_header":
            print("Stub, not done :(")

    def close_fd(self):
        if self.file is not None:
            self.file.close()
            self.file = None
            
    def write_prefix(self, root):
        if self._is_prefixed:
            return

        full_path = self._get_full_path(root)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)

        # Ensure current generated body is on disk
        if self.file is not None:
            self.file.flush()
            self.file.seek(0)

        # Read current contents (from the same handle if present, otherwise from disk)
        if self.file is not None:
            old = self.file.read()
            self.file.close()
            self.file = None
        else:
            _start_file(full_path)
            try:
                with open(full_path, "r", encoding="utf-8", newline="") as f:
                    old = f.read()
            except FileNotFoundError:
                old = ""

        # Extract forward declarations (lines like "static inline ... ;")
        # and move them before the #include directives to break circular deps.
        fwd_decls = []
        body_lines = []
        for line in old.split("\n"):
            stripped = line.strip()
            if (stripped.startswith("static inline ") and stripped.endswith(";")
                    and "{" not in stripped):
                fwd_decls.append(line)
            else:
                body_lines.append(line)

        # Remove any leading empty lines from body_lines to prevent double blank lines after includes
        while body_lines and body_lines[0].strip() == "":
            body_lines.pop(0)

        # sort dependencies to ensure deterministic order in includes
        dep_list = sorted(self.dependencies, key=_include_sort_key)

        common_deps = [dep for dep in dep_list if dep.endswith("common.h") or dep.endswith("common.hpp")]
        other_deps = [dep for dep in dep_list if not (dep.endswith("common.h") or dep.endswith("common.hpp"))]

        # Build prefix
        prefix = pragma_once(self.layer) + "\n"
        for dep in common_deps:
            prefix += f'#include "{dep}"\n'
        if common_deps:
            prefix += "\n"

        # Forward declarations first (before other includes to break circular deps)
        if fwd_decls:
            for decl in fwd_decls:
                prefix += decl + "\n"
            prefix += "\n"

        for dep in other_deps:
            prefix += f'#include "{dep}"\n'

        # Rewrite file from scratch with prefix + remaining body
        _started_paths.add(os.path.abspath(full_path))
        with open(full_path, "w", encoding="utf-8", newline="") as f:
            f.write(prefix)
            if body_lines:
                f.write("\n" + "\n".join(body_lines))
        # Reopen for further appends
        self.file = _open_append(full_path)
        self._is_prefixed = True

    
    def write_custom_prefix(self, custom_prefix, root, mode="function_header"):
        if mode == "function_header":
            full_path = self._get_full_path(root)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)

            # Ensure current generated body is on disk
            if self.file is not None:
                self.file.flush()
                self.file.seek(0)

            # Read current contents (from the same handle if present, otherwise from disk)
            if self.file is not None:
                old = self.file.read()
                self.file.close()
                self.file = None
            else:
                _start_file(full_path)
                try:
                    with open(full_path, "r", encoding="utf-8", newline="") as f:
                        old = f.read()
                except FileNotFoundError:
                    old = ""

            # Build prefix
            prefix = custom_prefix + "\n"

            # Rewrite file from scratch with prefix + old
            _started_paths.add(os.path.abspath(full_path))
            with open(full_path, "w", encoding="utf-8", newline="") as f:
                f.write(prefix)
                f.write(old)
            # Reopen for further appends
            self.file = _open_append(full_path)
        elif mode == "category_header":
            category = _match_category(self.func)
            full_path = f"{root}/{layer_dir(self.layer)}/{category}.h"
            os.makedirs(os.path.dirname(full_path), exist_ok=True)

            # Ensure current generated body is on disk
            if self.file is not None:
                self.file.flush()
                self.file.seek(0)

            # Read current contents (from the same handle if present, otherwise from disk)
            if self.file is not None:
                old = self.file.read()
                self.file.close()
                self.file = None
            else:
                _start_file(full_path)
                try:
                    with open(full_path, "r", encoding="utf-8", newline="") as f:
                        old = f.read()
                except FileNotFoundError:
                    old = ""

            # Build prefix
            prefix = custom_prefix + "\n"

            # Rewrite file from scratch with prefix + old
            _started_paths.add(os.path.abspath(full_path))
            with open(full_path, "w", encoding="utf-8", newline="") as f:
                f.write(prefix)
                f.write(old)
            # Reopen for further appends
            self.file = _open_append(full_path)
            self._is_prefixed = True

class IncludeCategory:
    # a category of includes for a given category. For instance, all functions in the "arithmetic" category would be in the same category.
    def __init__(self, category, layer):
        self.category = category
        self.name = _get_include_name(category, layer)
        self.includes = {} #key is func name, value is IncludePath object
        self.file = None
        self.dependencies = set()
        self.functions = set()
        self._is_prefixed = False
    def get_functions(self, interfaces):
        for func in interfaces:
            if _match_category(func) == self.category:
                self.functions.add(func)
    
    def add_includes(self, interfaces, layer):
        self.get_functions(interfaces)
        for func in self.functions:
            include_path = IncludePath(func, layer, mode="category_header")
            include_path.resolve_dependencies(interfaces, lmul=0, mask_kind="", layer=layer)
            self.includes[func] = include_path
            for dep in include_path.dependencies:
                self.dependencies.add(dep)
    
    def get_sorted_includes(self):
        sorted_includes = []
        visited = set()

        def visit(func):
            if func in visited:
                return
            visited.add(func)
            for dep in self.includes[func].dependencies:
                dep_func = dep.split("/")[-1].split(".")[0] # get func name from path
                if dep_func in self.includes:
                    visit(dep_func)
            sorted_includes.append(func)

        for func in self.includes:
            visit(func)

        return sorted_includes
    
    def get_fd(self, base_dir):
        full_path = f"{base_dir}/{self.name}"
        os.makedirs(os.path.dirname(full_path), exist_ok=True)

        if self.file is None:
            self.file = _open_append(full_path)
        return self.file

    def resolve_dependencies(self, interfaces, lmul=0, mask_kind="", layer=""):
        for func in self.includes:
            include_path = self.includes[func]
            include_path.resolve_dependencies(interfaces, lmul=lmul, mask_kind=mask_kind, layer=layer)
            for dep in include_path.dependencies:
                self.dependencies.add(dep)

    def write_prefix(self, base_dir):
        if self._is_prefixed:
            return

        full_path = f"{base_dir}/{self.name}"
        os.makedirs(os.path.dirname(full_path), exist_ok=True)

        # Ensure current generated body is on disk
        if self.file is not None:
            self.file.flush()
            self.file.seek(0)

        # Read current contents (from the same handle if present, otherwise from disk)
        if self.file is not None:
            old = self.file.read()
            self.file.close()
            self.file = None
        else:
            _start_file(full_path)
            try:
                with open(full_path, "r", encoding="utf-8", newline="") as f:
                    old = f.read()
            except FileNotFoundError:
                old = ""

        # Build prefix
        prefix = "#pragma once\n"
        for dep in self.dependencies:
            prefix += f'#include "{dep}"\n'
        prefix += "\n"

        # Rewrite file from scratch with prefix + old
        _started_paths.add(os.path.abspath(full_path))
        with open(full_path, "w", encoding="utf-8", newline="") as f:
            f.write(prefix)
            f.write(old)
        # Reopen for further appends
        self.file = _open_append(full_path)
        self._is_prefixed = True
    def close_fd(self):
        if self.file is not None:
            self.file.close()
            self.file = None
    
    def write_custom_prefix(self, custom_prefix, base_dir):
        full_path = f"{base_dir}/{self.name}"
        os.makedirs(os.path.dirname(full_path), exist_ok=True)

        # Ensure current generated body is on disk
        if self.file is not None:
            self.file.flush()
            self.file.seek(0)

        # Read current contents (from the same handle if present, otherwise from disk)
        if self.file is not None:
            old = self.file.read()
            self.file.close()
            self.file = None
        else:
            _start_file(full_path)
            try:
                with open(full_path, "r", encoding="utf-8", newline="") as f:
                    old = f.read()
            except FileNotFoundError:
                old = ""

        # Build prefix
        prefix = custom_prefix + "\n"

        # Rewrite file from scratch with prefix + old
        _started_paths.add(os.path.abspath(full_path))
        with open(full_path, "w", encoding="utf-8", newline="") as f:
            f.write(prefix)
            f.write(old)
        # Reopen for further appends
        self.file = _open_append(full_path)
        self._is_prefixed = True
    
class IncludeLayer:
    # all the includes path for 1 layer (simd_ext, c, cpp, obj) and their dependencies.
    def __init__(self, layer_name="", mode="function_header"):
        self.layer_name = layer_name
        self.includes = {} #key is func name, value is IncludePath object
        self.dir = None
        self.mode = mode

        if mode == "category_header":
            self.categories = {} #key is category name, value is IncludeCategory object
    
    def add_includes(self, func, interfaces, categories):
        if self.mode == "function_header" :
            if func not in self.includes:
                include_path = IncludePath(func, self.layer_name, mode=self.mode)
                include_path.resolve_dependencies(interfaces, lmul=0, mask_kind="", layer=self.layer_name)
                self.includes[func] = include_path
        elif self.mode == "category_header": # code not checked, just a stub for now
            category = _match_category(func)
            if category not in self.categories:
                include_category = IncludeCategory(category, self.layer_name)
                include_category.add_includes(interfaces, self.layer_name)
                self.categories[category] = include_category
                for dep in include_category.dependencies:
                    self.includes[dep] = IncludePath(dep.split("/")[-1].split(".")[0], self.layer_name, mode=self.mode)
                    self.includes[dep].dependencies = set() #
    
    def set_fd(self, base_dir):
        # get file descriptor for each include path. We will need it to write the files later.
        # also add common.h in the layer and common.h as a dependency for all the other includes in the layer.
        for func in self.includes:
            if func != "common":
                self.includes[func].dependencies.add(f"{self.layer_name}/common.h")
            self.includes[func].get_fd(base_dir, mode=self.mode)
            
    def get_sorted_includes(self):
        # returns the include paths sorted by dependencies order. 
        # we can then write the files in this order to ensure that dependencies are written before the files that depend on them.
        sorted_includes = []
        visited = set()

        def visit(func):
            if func in visited:
                return
            visited.add(func)
            for dep in self.includes[func].dependencies:
                dep_func = dep.split("/")[-1].split(".")[0] # get func name from path
                if dep_func in self.includes:
                    visit(dep_func)
            sorted_includes.append(func)

        for func in self.includes:
            visit(func)

        return sorted_includes
        

class IncludeManager:
    # all the include layers
    def __init__(self, isa_list, base_dir="../include", mode="function_header", granularity="coarse",
                 multi_isa_headers=False):
        self.layers = {} #key is layer name, value is IncludeLayer object
        self.base_dir = base_dir
        self.mode = mode
        self.granularity = granularity
        # gen_mipp_headers.py --multi-isa-headers: the public headers of each ISA include the umbrellas of its layers
        self.multi_isa_headers = multi_isa_headers
        self.isa_list = isa_list
        self.atomic_files = {} # (layer_name, func, variant, lmul) -> dict
        self.emitted_atomics = {} # layer_name -> dict(func -> set((variant, lmul)))
        self.call_deps = {} # (layer_name, func, variant, lmul) -> set((callee_func, callee_variant, callee_lmul))
        # headers of the Object layers, appended to the C++ ones when the layer is closed:
        # layer_name -> {path of the C++ header: (C++ layer, func, buffer)}
        self.object_buffers = {}
        _started_paths.clear()

        for layer in ["c", "cpp", "obj", "scalar", "templates"]:
            self.layers[layer] = IncludeLayer(layer, mode=mode)
        for isa in isa_list:
            self.layers[isa] = IncludeLayer(isa, mode=mode)
        for isa in isa_list:
            for name in (isa + "_cpp", isa + "_obj"):
                self.layers[name] = IncludeLayer(name, mode=mode)
        
        for layer in self.layers:
            for func in ["common"] + list(interfaces.keys()):
                self.layers[layer].add_includes(func, interfaces, categories)

    def add_call_dependency(self, layer_name, func, variant, lmul, callee_func, callee_variant="u", callee_lmul="m1"):
        """Records that the code emitted for (func, variant, lmul) calls (callee_func, callee_variant, callee_lmul)."""
        key = (layer_name, func, normalize_variant(variant), normalize_lmul(lmul))
        self.call_deps.setdefault(key, set()).add((callee_func, normalize_variant(callee_variant), normalize_lmul(callee_lmul)))

    def set_isa_configs(self, isas_dict):
        if not hasattr(self, "_isa_configs"):
            self._isa_configs = {}
        for name, cfg in isas_dict.items():
            self._isa_configs[name] = cfg
            self._isa_configs[f"{name}_cpp"] = cfg

    def get_isa_config(self, isa_name):
        if not hasattr(self, "_isa_configs"):
            self._isa_configs = {}
        if isa_name not in self._isa_configs:
            if isa_name in ("scalar", "scalar_cpp"):
                from registry import scalar_isa
                self._isa_configs[isa_name] = scalar_isa
            else:
                clean_name = isa_name[:-4] if isa_name.endswith("_cpp") else isa_name
                try:
                    from tools import load_isa_config
                    self._isa_configs[isa_name] = load_isa_config(clean_name)[0]
                except Exception:
                    self._isa_configs[isa_name] = {}
        return self._isa_configs[isa_name]

    def _get_layer_dir(self, layer_name):
        """Directory of the common header and of the glue header of a layer (layer_dir), in the include directory."""
        return f"{self.base_dir}/{layer_dir(layer_name)}"

    def get_fd(self, layer_name, func, variant=None, lmul=None):
        if is_object_layer(layer_name):
            return self._get_object_buffer(layer_name, func, variant, lmul)
        if self.granularity == "coarse" or func == "common" or layer_name == "templates":
            if self.mode == "function_header":
                if layer_name in self.layers:
                    layer = self.layers[layer_name]
                    if func in layer.includes:
                        return layer.includes[func].get_fd(self.base_dir)
            elif self.mode == "category_header":
                if layer_name in self.layers:
                    layer = self.layers[layer_name]
                    category = _match_category(func)
                    target_dir = self._get_layer_dir(layer_name)

                    if category in layer.categories:
                        return layer.categories[category].get_fd(target_dir)
            return None
        elif self.granularity == "fine":
            v = normalize_variant(variant)
            l = normalize_lmul(lmul)
            return self._get_atomic_fd(layer_name, func, v, l)

    def _get_object_buffer(self, layer_name, func, variant, lmul):
        """
        The C++ Object API is in the C++ headers: a header of an Object layer is written in a buffer, appended to the
        C++ header of the same path when the layer is closed (close_layer_fds, append_object_api). The common header
        of the Object API (the Vd and Vm classes) goes into the one of the C++ interface.
        """
        if func == "common":
            cpp_layer, path = "cpp", common_header(layer_name)
        else:
            cpp_layer = _cpp_layer_of(layer_name)
            if self.granularity == "fine":
                path = function_header(layer_name, func, normalize_variant(variant), normalize_lmul(lmul))
            else:
                path = function_header(layer_name, func)
        buffers = self.object_buffers.setdefault(layer_name, {})
        if path not in buffers:
            buffers[path] = (cpp_layer, func, io.StringIO())
        return buffers[path][2]

    def _get_atomic_fd(self, layer_name, func, v, l):
        key = (layer_name, func, v, l)
        if key in self.atomic_files and self.atomic_files[key]["file"] is not None:
            return self.atomic_files[key]["file"]

        category = _match_category(func)
        ext = os.path.splitext(_get_include_name(func, layer_name))[1]
        full_path = f"{self.base_dir}/{function_header(layer_name, func, v, l)}"

        buf = io.StringIO()
        if key not in self.atomic_files:
            self.atomic_files[key] = {
                "file": buf,
                "full_path": full_path,
                "layer": layer_name,
                "func": func,
                "variant": v,
                "lmul": l,
                "category": category,
                "ext": ext,
                "dependencies": set(),
                "_is_prefixed": False
            }
        else:
            self.atomic_files[key]["file"] = buf

        if layer_name not in self.emitted_atomics:
            self.emitted_atomics[layer_name] = {}
        if func not in self.emitted_atomics[layer_name]:
            self.emitted_atomics[layer_name][func] = set()
        self.emitted_atomics[layer_name][func].add((v, l))

        return buf

    def set_atomic_forward(self, layer_name, func, variant, lmul, include, comment):
        """
        Makes the atom (func, variant, lmul) of the layer a header that only includes `include` (after the common
        header of the layer): its functions are the ones of that header. `comment` says why.
        """
        v, l = normalize_variant(variant), normalize_lmul(lmul)
        self._get_atomic_fd(layer_name, func, v, l)
        self.atomic_files[(layer_name, func, v, l)]["forward"] = (include, comment)

    def add_atomic_conditional_include(self, layer_name, func, variant, lmul, condition, include, comment):
        """
        Makes the atom (func, variant, lmul) of the layer include `include` when the preprocessor `condition` holds,
        after its other includes. `comment` says why.
        """
        v, l = normalize_variant(variant), normalize_lmul(lmul)
        self._get_atomic_fd(layer_name, func, v, l)
        includes = self.atomic_files[(layer_name, func, v, l)].setdefault("conditional_includes", [])
        if (condition, include, comment) not in includes:
            includes.append((condition, include, comment))

    def resolve_all_dependencies(self, layer_name, funcs):
        if self.granularity == "coarse":
            if self.mode == "function_header":
                for func in self.layers[layer_name].includes:
                    if func == "common":
                        continue

                    include_path = self.layers[layer_name].includes[func]
                    include_path.resolve_dependencies(funcs, lmul=0, mask_kind="", layer=layer_name)
                    for mask in ["maskm", "maskz", "masks"]:
                        include_path.resolve_dependencies(funcs, lmul=0, mask_kind=mask, layer=layer_name)

                    # Sub-ISA dependency (for ldiv wrappers built on the sub_isa registers)
                    layer_cfg = self.get_isa_config(layer_name)
                    if uses_sub_isa_ldiv(layer_cfg):
                        include_path.dependencies.add(function_header(layer_cfg["sub_isa"], func))

                    # Functions called by the d2 functions built on the masks of the register (sw_ldiv_type: mask)
                    for (k_layer, k_func, _k_v, _k_l), callees in self.call_deps.items():
                        if k_layer == layer_name and k_func == func:
                            for (c_func, _c_v, _c_l) in callees:
                                if c_func != func:
                                    include_path.dependencies.add(function_header(layer_name, c_func))

                    # Auto-scalar fallback requires the scalar variant to be included
                    if not self.get_isa_config(layer_name).get("is_scalar", False) and layer_name not in ("c", "cpp"):
                        include_path.dependencies.add(function_header("scalar", func))
                        isa_cfg = self.get_isa_config(layer_name)
                        proto = funcs[func].get("proto", {}) if funcs and func in funcs else {}
                        has_msk_arg = (
                            (funcs[func]["variants"].is_any_mask() if "variants" in funcs[func] else False) if funcs and func in funcs else False
                            or any(arg.get("type") == "msk" for arg in proto.get("args", []))
                        )
                        ret_is_msk = (proto.get("ret", {}).get("type") == "msk")

                        needs_scalar_tovm = (
                            func == "tovm"
                            or (isa_cfg.get("hw_mask", False) and not isa_cfg.get("hw_mask_is_bitfield", False) and has_msk_arg)
                        )
                        needs_scalar_tovd = (
                            func == "tovd"
                            or (isa_cfg.get("hw_mask", False) and ret_is_msk and not (isa_cfg.get("hw_mask_is_bitfield", False) and func in ("tovd", "tovm", "cast_k")))
                        )

                        if needs_scalar_tovm:
                            include_path.dependencies.add(function_header("scalar", "tovm"))
                        if needs_scalar_tovd:
                            include_path.dependencies.add(function_header("scalar", "tovd"))
                    include_path.write_prefix(self.base_dir)

            elif self.mode == "category_header":
                for category in self.layers[layer_name].categories:
                    include_category = self.layers[layer_name].categories[category]
                    include_category.resolve_dependencies(funcs, lmul=0, mask_kind="", layer=layer_name)
                    for mask in ["maskm", "maskz", "masks"]:
                        include_category.resolve_dependencies(funcs, lmul=0, mask_kind=mask, layer=layer_name)
                    include_category.write_prefix(self._get_layer_dir(layer_name))

        elif self.granularity == "fine":
            common_include = common_header(layer_name)

            for key, item in list(self.atomic_files.items()):
                if key[0] != layer_name:
                    continue
                func = item["func"]
                v = item["variant"]
                l = item["lmul"]

                item["dependencies"].add(common_include)

                if item.get("forward"):
                    # the functions are the ones of another header: nothing of this layer to depend on
                    self._write_atomic_prefix(item)
                    continue

                if layer_name.endswith("_cpp"):
                    isa = layer_name[:-4]
                    # Corresponding C atomic header
                    item["dependencies"].add(function_header(isa, func, v, l))
                    # The U specializations (mask ignored) of masked files call the unmasked C kernel
                    if v in ("m", "z", "s"):
                        item["dependencies"].add(function_header(isa, func, "u", l))
                    # Generic template if masked or set
                    if v in ("m", "z", "s") or func in ["set0", "set0_k", "set", "set_k", "set1", "set1_k", "iota", "firstn"] + list(LOAD_FUNCS):
                        item["dependencies"].add(function_header("templates", func))
                elif layer_name not in ("c", "cpp"):
                    # C SIMD / Scalar ISA layer
                    isa_cfg = self.get_isa_config(layer_name)
                    is_scalar = bool(isa_cfg.get("is_scalar", False))
                    sw_lmuls = [int(x) for x in isa_cfg.get("sw_lmul", []) if int(x) > 0]
                    sub_isa = isa_cfg.get("sub_isa") if uses_sub_isa_ldiv(isa_cfg) else None
                    has_hw_mask = bool(isa_cfg.get("hw_mask", False))

                    # Determine if this file is a pure software LMUL wrapper or sub-ISA wrapper
                    l_val = int(l[1:]) if l.startswith("m") else 0
                    is_sw_lmul = (l_val in sw_lmuls and l_val > 1)
                    is_sub_isa_wrapper = (l == "d2" and (bool(sub_isa) or uses_mask_ldiv(isa_cfg)))
                    is_horizontal = funcs[func].get("horizontal", False) if funcs and func in funcs else False
                    # lo / hi / combine: plain access to the halves, no fallback to other functions
                    is_changing = bool(funcs) and func in funcs and changes_lmul(funcs[func]["proto"])
                    is_sw_wrapper = (is_sw_lmul and not is_horizontal) or is_sub_isa_wrapper or is_changing

                    # Rule 1: Software LMUL hierarchy (only if this LMUL is software-emulated). Not for the
                    # functions that change the LMUL: they declare what they call (call_deps).
                    if is_changing:
                        pass
                    elif 8 in sw_lmuls and l == "m8":
                        item["dependencies"].add(function_header(layer_name, func, v, "m4"))
                    if is_changing:
                        pass
                    elif 4 in sw_lmuls and l == "m4":
                        item["dependencies"].add(function_header(layer_name, func, v, "m2"))
                    if is_changing:
                        pass
                    elif 2 in sw_lmuls and l == "m2":
                        item["dependencies"].add(function_header(layer_name, func, v, "m1"))

                    # Sub-ISA ldiv wrapper dependency (only when d2 is built on the sub_isa registers)
                    if l == "d2" and sub_isa:
                        item["dependencies"].add(function_header(sub_isa, func, v, "m1"))

                    # d2 functions built on the masks of the register: the LMUL 1 functions they call
                    for (c_func, c_v, c_l) in self.call_deps.get((layer_name, func, v, l), ()):
                        item["dependencies"].add(function_header(layer_name, c_func, c_v, c_l))
                    # ... and the d2 function of the scalar ISA, for the functions that move lanes across the register
                    # (ldiv_mask._lane_crossing_body)
                    if (l == "d2" and uses_mask_ldiv(isa_cfg) and not isa_cfg.get("is_scalar", False) and funcs
                            and func in funcs and funcs[func].get("lane_crossing", False)):
                        item["dependencies"].add(function_header("scalar", func, "u", "d2"))

                    if not is_sw_wrapper:
                        # Rule 2: Mask dependencies (derived generically from JSON templates via candidate resolver)
                        if v in ("m", "z", "s"):
                            mkind = "maskm" if v == "m" else ("maskz" if v == "z" else "masks")
                            m_deps = _get_dependencies_mask(func, funcs, mkind, layer=layer_name) if funcs else {}
                            for req in m_deps:
                                item["dependencies"].add(function_header(layer_name, req, "u", l))
                        else:
                            # Regular dependencies from funcs (only for unmasked variant "u")
                            reg_deps = _get_dependencies_regular(func, funcs, layer=layer_name) if funcs else {}
                            for req in reg_deps:
                                if req != func:
                                    item["dependencies"].add(function_header(layer_name, req, "u", l))

                        # Rule 3: Auto-scalar fallback (governed by is_scalar from JSON)
                        if not is_scalar:
                            item["dependencies"].add(function_header("scalar", func, v, l))
                            super_isa = isa_cfg.get("super_isa")
                            has_super_d2 = uses_sub_isa_ldiv(super_isa)
                            if has_super_d2:
                                item["dependencies"].add(function_header("scalar", func, v, "d2"))

                            proto = funcs[func].get("proto", {}) if funcs and func in funcs else {}
                            has_msk_arg = (
                                v in ("m", "z", "s")
                                or any(arg.get("type") == "msk" for arg in proto.get("args", []))
                            )
                            ret_is_msk = (proto.get("ret", {}).get("type") == "msk")

                            needs_scalar_tovm = (
                                func == "tovm"
                                or (isa_cfg.get("hw_mask", False) and not isa_cfg.get("hw_mask_is_bitfield", False) and has_msk_arg)
                            )
                            needs_scalar_tovd = (
                                func == "tovd"
                                or (isa_cfg.get("hw_mask", False) and ret_is_msk and not (isa_cfg.get("hw_mask_is_bitfield", False) and func in ("tovd", "tovm", "cast_k")))
                            )

                            if needs_scalar_tovm:
                                item["dependencies"].add(function_header("scalar", "tovm", "u", l))
                                if has_super_d2:
                                    item["dependencies"].add(function_header("scalar", "tovm", "u", "d2"))
                            if needs_scalar_tovd:
                                item["dependencies"].add(function_header("scalar", "tovd", "u", l))
                                if has_super_d2:
                                    item["dependencies"].add(function_header("scalar", "tovd", "u", "d2"))

                    # Rule 4: dependencies deduced from the emitted body. Emulated implementations call
                    # other atoms (other variant / other LMUL, e.g. add masks m1 from hadd maskz m2) that
                    # the name-based resolvers above do not capture.
                    buf = item.get("file")
                    if buf is not None and hasattr(buf, "getvalue"):
                        for m in _CALL_RE.finditer(buf.getvalue()):
                            c_isa, c_fn, c_mask, c_l = m.groups()
                            if c_isa != layer_name:
                                continue
                            c_v = normalize_variant(c_mask) if c_mask else "u"
                            if (c_fn, c_v, c_l) == (func, v, l):
                                continue
                            if (layer_name, c_fn, c_v, c_l) in self.atomic_files:
                                item["dependencies"].add(function_header(layer_name, c_fn, c_v, c_l))

                self._write_atomic_prefix(item)

            self.generate_umbrella_headers(layer_name)

    @staticmethod
    def _is_empty_atomic(text):
        """True if an atomic header has nothing but its boilerplate (comments, #pragma once, common include)."""
        for line in text.split("\n"):
            t = line.strip()
            if not t or t.startswith("//") or t == "#pragma once":
                continue
            if t.startswith("#include") and (t.endswith('common.h"') or t.endswith('common.hpp"')):
                continue
            return False
        return True

    def _drop_empty_atomic(self, item):
        """Forgets an atomic header with no content: no file, no inclusion by the umbrella headers."""
        item["_is_prefixed"] = True
        item["_empty"] = True
        if item.get("file") is not None:
            item["file"].close()
            item["file"] = None
        funcs_map = self.emitted_atomics.get(item["layer"], {})
        pairs = funcs_map.get(item["func"])
        if pairs is not None:
            pairs.discard((item["variant"], item["lmul"]))
            if not pairs:
                del funcs_map[item["func"]]

    def _write_atomic_prefix(self, item):
        if item.get("_is_prefixed", False):
            return
        full_path = item["full_path"]
        if item["file"] is not None:
            if hasattr(item["file"], "getvalue"):
                old = item["file"].getvalue()
            else:
                item["file"].flush()
                item["file"].seek(0)
                old = item["file"].read()
            item["file"].close()
            item["file"] = None
        else:
            _start_file(full_path)
            try:
                with open(full_path, "r", encoding="utf-8", newline="") as f:
                    old = f.read()
            except FileNotFoundError:
                old = ""

        if item.get("forward"):
            include, comment = item["forward"]
            common = "".join(f'#include "{dep}"\n' for dep in sorted(item["dependencies"], key=_include_sort_key))
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            _started_paths.add(os.path.abspath(full_path))
            with open(full_path, "w", encoding="utf-8", newline="") as f:
                f.write(f"{pragma_once(item['layer'])}// MIPP atomic: {item['func']} [{item['layer']}/{item['variant']}/{item['lmul']}]\n\n"
                        f"{common}\n// {comment}\n#include \"{include}\"\n")
            item["file"] = None
            item["_is_prefixed"] = True
            return

        if self._is_empty_atomic(old):
            # nothing to emit (e.g. wcvt / combine for m8, lo / hi for d2): no empty header
            self._drop_empty_atomic(item)
            return

        # Separate forward declarations and body lines
        fwd_decls = []
        body_lines = []
        for line in old.split("\n"):
            stripped = line.strip()
            if (stripped.startswith("static inline ") or stripped.startswith("static ")) and stripped.endswith(";") and "{" not in stripped:
                fwd_decls.append(line)
            else:
                body_lines.append(line)

        while body_lines and body_lines[0].strip() == "":
            body_lines.pop(0)

        dep_list = sorted(item["dependencies"], key=_include_sort_key)
        common_deps = [dep for dep in dep_list if dep.endswith("common.h") or dep.endswith("common.hpp")]
        other_deps = [dep for dep in dep_list if not (dep.endswith("common.h") or dep.endswith("common.hpp"))]

        prefix = f"{pragma_once(item['layer'])}// MIPP atomic: {item['func']} [{item['layer']}/{item['variant']}/{item['lmul']}]\n\n"
        for dep in common_deps:
            prefix += f'#include "{dep}"\n'
        if common_deps:
            prefix += "\n"

        if fwd_decls:
            for decl in fwd_decls:
                prefix += decl + "\n"
            prefix += "\n"

        for dep in other_deps:
            prefix += f'#include "{dep}"\n'
        if other_deps:
            prefix += "\n"

        for condition, include, comment in item.get("conditional_includes", []):
            prefix += f'// {comment}\n#if {condition}\n#include "{include}"\n#endif\n\n'

        if item["layer"].endswith("_cpp"):
            prefix += "namespace mipp {\n\n"

        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        _started_paths.add(os.path.abspath(full_path))
        with open(full_path, "w", encoding="utf-8", newline="") as f:
            f.write(prefix)
            if body_lines:
                f.write("\n".join(body_lines))
            if item["layer"].endswith("_cpp"):
                f.write("\n}\n")

        item["file"] = None
        item["_is_prefixed"] = True

    def _isa_umbrellas_unused(self, layer_name):
        """True for a layer of an ISA other than the scalar one, in fine granularity, without --multi-isa-headers:
        its umbrella headers (function, variant, LMUL) and its glue header mipp_<isa>.h are included by nobody (the
        interface headers include the atomic headers of the target, and only the public headers of the scalar ISA
        include the umbrellas of its layers), so they are not written."""
        if self.granularity != "fine" or self.multi_isa_headers:
            return False
        isa = layer_name[:-4] if layer_name.endswith(("_cpp", "_obj")) else layer_name
        return isa in self.isa_list and isa != PUBLISHED_ISA

    def generate_umbrella_headers(self, layer_name):
        for item in list(self.atomic_files.values()):
            if (item["layer"] == layer_name and not item.get("_is_prefixed", False) and not item.get("forward")
                    and item.get("file") is not None and hasattr(item["file"], "getvalue")
                    and self._is_empty_atomic(item["file"].getvalue())):
                self._drop_empty_atomic(item)
        if self._isa_umbrellas_unused(layer_name):
            return
        funcs_map = self.emitted_atomics.get(layer_name, {})
        common_include = common_header(layer_name)

        def write(path, title, includes):
            full_path = f"{self.base_dir}/{path}"
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            _started_paths.add(os.path.abspath(full_path))
            with open(full_path, "w", encoding="utf-8", newline="") as f:
                f.write(f"{pragma_once(layer_name)}// MIPP {title}\n\n")
                f.write(f'#include "{common_include}"\n\n')
                f.write("".join(f'#include "{inc}"\n' for inc in includes))

        for func, vl_pairs in funcs_map.items():
            emitted_variants = sorted(list(set(v for v, l in vl_pairs)))
            emitted_lmuls = sorted(list(set(l for v, l in vl_pairs)))

            # 1. Variant umbrellas: [<cat>/]<v>/<func>, the atoms of the variant
            for v in emitted_variants:
                lmuls_for_v = [l for ev, l in vl_pairs if ev == v]
                write(function_header(layer_name, func, variant=v), f"variant umbrella: {func} [{v}]",
                      [function_header(layer_name, func, v, l) for l in LMUL_DIRS if l in lmuls_for_v])

            # 2. LMUL umbrellas: [<cat>/]<l>/<func>, the atoms of the LMUL
            for l in emitted_lmuls:
                vars_for_l = [v for v, el in vl_pairs if el == l]
                write(function_header(layer_name, func, lmul=l), f"LMUL umbrella: {func} [{l}]",
                      [function_header(layer_name, func, v, l) for v in ["u", "m", "z", "s"] if v in vars_for_l])

            # 3. Top-level function umbrella: [<cat>/]<func>, the umbrellas of the variants
            write(function_header(layer_name, func), f"function umbrella: {func}",
                  [function_header(layer_name, func, variant=v) for v in ["u", "m", "z", "s"] if v in emitted_variants])

    def close_fd(self, layer_name, func):
        if layer_name in self.layers:
            layer = self.layers[layer_name]
            if func in layer.includes:
                layer.includes[func].close_fd()

    def close_layer_fds(self, layer_name):
        # Object layer: its headers are appended to the C++ ones, closed first (a coarse C++ header can still be open)
        for path, (cpp_layer, func, buf) in self.object_buffers.pop(layer_name, {}).items():
            self.close_fd(cpp_layer, func)
            append_object_api(self.base_dir, path, buf.getvalue())
        if layer_name in self.layers:
            layer = self.layers[layer_name]
            for func in layer.includes:
                layer.includes[func].close_fd()
        for key, item in list(self.atomic_files.items()):
            if key[0] == layer_name:
                if item["file"] is not None:
                    if hasattr(item["file"], "getvalue"):
                        content = item["file"].getvalue()
                        if content and not item.get("_is_prefixed", False):
                            os.makedirs(os.path.dirname(item["full_path"]), exist_ok=True)
                            _started_paths.add(os.path.abspath(item["full_path"]))
                            with open(item["full_path"], "w", encoding="utf-8", newline="") as f:
                                f.write(content)
                    item["file"].close()
                    item["file"] = None

    def get_layer(self, layer_name):
        if layer_name in self.layers:
            return self.layers[layer_name]
        return None


    def create_glue_file(self, layer_name, file_path):
        if self._isa_umbrellas_unused(layer_name):
            return
        target_dir = self._get_layer_dir(layer_name)
        target_path = f"{target_dir}/{os.path.basename(file_path)}"
        os.makedirs(target_dir, exist_ok=True)

        if self.mode == "function_header":
            if layer_name in self.layers:
                layer = self.layers[layer_name]
                # Fine-grained mode: an umbrella header only exists for the functions the ISA provides
                emitted = self.emitted_atomics.get(layer_name)
                # next to the directory of the functions of an internal layer (relative includes); the public headers
                # of a published layer are included by their public path
                relative = is_internal_layer(layer_name)
                _started_paths.add(os.path.abspath(target_path))
                with open(target_path, "w", encoding="utf-8", newline="") as f:
                    f.write("#pragma once\n")
                    for func in layer.includes:
                        include_path = layer.includes[func]
                        if func != "common":
                            if emitted is not None and func not in emitted:
                                continue
                            header = function_header(layer_name, func)
                            if relative:
                                header = os.path.relpath(header, layer_dir(layer_name)).replace(os.sep, "/")
                            f.write(f'#include "{header}"\n')
                        else :
                            f.write(f'#include "{include_path.name}"\n')
        elif self.mode == "category_header":
            if layer_name in self.layers:
                layer = self.layers[layer_name]
                _started_paths.add(os.path.abspath(target_path))
                with open(target_path, "w", encoding="utf-8", newline="") as f:
                    f.write("#pragma once\n")
                    for category in layer.categories:
                        include_category = layer.categories[category]
                        if category != "common":
                            f.write(f'#include "functions/{include_category.name}"\n')
                        else :
                            f.write(f'#include "{include_category.name}"\n')
    
    def write_custom_prefix(self, layer_name, func, custom_prefix):
        target_dir = self._get_layer_dir(layer_name)
        if self.mode == "function_header":
            if layer_name in self.layers:
                layer = self.layers[layer_name]
                if func in layer.includes:
                    layer.includes[func].write_custom_prefix(custom_prefix, self.base_dir, mode=self.mode)
        elif self.mode == "category_header":
            if layer_name in self.layers:
                layer = self.layers[layer_name]
                category = func
                if category in layer.categories:
                    layer.categories[category].write_custom_prefix(custom_prefix, target_dir)
                    layer.categories[category].write_custom_prefix(custom_prefix, f"{target_dir}/functions")

def generate_mipp_h(include_manager=None):
    from jinja2 import Template, StrictUndefined
    from registry import interfaces

    file = open("../include/mipp.h", "w")

    template_file = f"""#ifndef MIPP_H_
#define MIPP_H_
#include "{common_header("scalar")}"
#include "{common_header("c")}"
"""

    include_list = ""
    for func in interfaces:
        include_list += f'#include "{function_header("c", func)}"\n'
    # hand-written utilities (aligned allocation, printing): utils_generator.py
    include_list += '#include "mipp/c/utils.h"\n'
    # transpositions of an array of registers (ziplo/ziphi steps): utils_generator.py
    include_list += '#include "mipp/c/transpose.h"\n'
    postfix = """#endif /* MIPP_H_ */"""

    template_file += include_list + "\n" + postfix

    j2_template = Template(template_file, undefined=StrictUndefined)
    print(j2_template.render(), file=file)
    file.close()
