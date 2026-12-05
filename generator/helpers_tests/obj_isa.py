"""
Headers of the generated tests of the C++ Object API.

The reference of a test of the Object API is the same API on the classes of the scalar ISA
(`Vd<T, LMUL, mipp::ISA::SCALAR>`, that every target allows: `mipp/cpp/scalar/...`, the C++ headers give both C++ APIs). Its calls are written as the
tested ones: the type, the LMUL and the ISA are deduced from the classes.

The tests written through the templates (tests_builder.py, dialect_adapters.py) include the headers of the functions
they call. The test modules of this directory (dot, strided, interleaved, perm, indexed) write their body first: they
put `OBJ_INCLUDES` where the headers go, and `resolve_object_includes` replaces it with the headers of the functions
the body calls, for the target and for the scalar ISA. Including `mipp.hpp` and every category of the scalar ISA
instead takes about 6 GB of memory per test file with clang-20 (2 GB for `mipp.hpp` alone).
"""
import re
from typing import List

import registry

# Placeholder of the headers in the lines of a test of the Object API
OBJ_INCLUDES = "// @MIPP_OBJ_INCLUDES@"

# Functions behind the members of the classes, that the body does not name: Vd(const T*) (loadu), Vd(T) (set1),
# Vm(bool) (set1_k), Vd(const T*, aligned) (load), operator[] (get, get_k), the conversions (tovd, tovm), Vm(const bool*)
# (set_k), and the stores of the results (store, storeu)
_MEMBER_FUNCS = ("get", "get_k", "load", "loadu", "set1", "set1_k", "set_k", "store", "storeu", "tovd", "tovm")

_CALL_RE = re.compile(r"\bmipp::(\w+)")


def object_includes_placeholder(dialect: str) -> List[str]:
    """The headers of a test module: `mipp.hpp` for the C++ Functional API, the placeholder for the Object API."""
    return [OBJ_INCLUDES] if dialect == "obj" else ["#include <mipp.hpp>"]


def resolve_object_includes(lines: List[str]) -> List[str]:
    """Replaces `OBJ_INCLUDES` with the headers of the functions called by `lines` (coarse, per function), for the
    scalar ISA (the reference) and for the target."""
    if OBJ_INCLUDES not in lines:
        return lines
    names = set(_CALL_RE.findall("\n".join(lines))) | set(_MEMBER_FUNCS)
    # <fn>_obj: the Object API name of a function whose type cannot be deduced (loadu_strided_obj<T, LMUL>)
    names |= {n[:-len("_obj")] for n in names if n.endswith("_obj")}
    funcs = sorted(n for n in names if n in registry.interfaces)
    includes = [f"#include <mipp/cpp/scalar/fun/{f}.hpp>" for f in funcs] + [f"#include <mipp/cpp/fun/{f}.hpp>" for f in funcs]
    i = lines.index(OBJ_INCLUDES)
    return lines[:i] + includes + lines[i + 1:]
