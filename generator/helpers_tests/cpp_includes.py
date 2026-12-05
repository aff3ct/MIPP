"""
Headers of the C++ tests (C++ Functional and C++ Object APIs) written by the dedicated test modules (dot, strided,
interleaved, perm, indexed).

The reference of a C++ test is the same API on the registers of the scalar ISA (`vd<T, LMUL, mipp::ISA::SCALAR>`,
`Vd<T, LMUL, mipp::ISA::SCALAR>`, that every target allows: `mipp/cpp/scalar/...`, the C++ headers give both C++
APIs). Its calls are written as the tested ones, with the same function names.

The tests written through the templates (tests_builder.py, dialect_adapters.py) include the headers of the functions
they call. The dedicated modules write their body first: they put `CPP_INCLUDES` where the headers go, and
`resolve_includes` replaces it with the headers of the functions the body calls, for the target and for the scalar
ISA. Including `mipp.hpp` (and, for the Object API, every category of the scalar ISA) instead takes up to 6 GB of
memory per test file with clang-20 (2 GB for `mipp.hpp` alone).
"""
import re
from typing import List

import registry

# Placeholder of the headers in the lines of a C++ test
CPP_INCLUDES = "// @MIPP_CPP_INCLUDES@"

# Functions that the body may use without naming them: behind the members of the Object classes, Vd(const T*)
# (loadu), Vd(T) (set1), Vm(bool) (set1_k), Vd(const T*, aligned) (load), operator[] (get, get_k), the conversions
# (tovd, tovm), Vm(const bool*) (set_k), and the stores of the results (store, storeu)
_MEMBER_FUNCS = ("get", "get_k", "load", "loadu", "set1", "set1_k", "set_k", "store", "storeu", "tovd", "tovm")

_CALL_RE = re.compile(r"\bmipp::(\w+)")
_SUFFIX_RE = re.compile(r"_(obj|u?int(8|16|32|64)|float(32|64))$")


def includes_placeholder() -> List[str]:
    """The headers of a C++ test, resolved by `resolve_includes` once the body is written."""
    return [CPP_INCLUDES]


def resolve_includes(lines: List[str]) -> List[str]:
    """Replaces `CPP_INCLUDES` with the headers of the functions called by `lines` (coarse, per function), for the
    scalar ISA (the reference) and for the target."""
    if CPP_INCLUDES not in lines:
        return lines
    names = set(_CALL_RE.findall("\n".join(lines))) | set(_MEMBER_FUNCS)
    # The names of a function whose type cannot be deduced: <fn>_obj in the Object API (loadu_strided_obj<T, LMUL>),
    # <fn>_<type> in the C++ Functional API (dot2_int32, wmul_int64: the type of the result)
    names |= {_SUFFIX_RE.sub("", n) for n in names}
    funcs = sorted(n for n in names if n in registry.interfaces)
    includes = [f"#include <mipp/cpp/scalar/fun/{f}.hpp>" for f in funcs] + [f"#include <mipp/cpp/fun/{f}.hpp>" for f in funcs]
    i = lines.index(CPP_INCLUDES)
    return lines[:i] + includes + lines[i + 1:]
