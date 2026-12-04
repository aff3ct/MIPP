"""
Headers of the reference in the generated tests of the C++ Object API.

The reference of a test of the Object API is the same API on the classes of the scalar ISA
(`Vd<T, LMUL, mipp::ISA::SCALAR>`, that every target allows: `mipp/cpp/scalar/...`, the C++ headers give both C++ APIs). Its calls are written as the
tested ones: the type, the LMUL and the ISA are deduced from the classes.

The tests written through the templates (tests_builder.py, dialect_adapters.py) include the headers of the functions
they call; the test modules of this directory that include `mipp.hpp` use the helper below.
"""
from typing import List

import registry


def scalar_object_includes() -> List[str]:
    """C++ Object API of the scalar ISA, to include after `mipp.hpp`."""
    return [f"#include <mipp/cpp/scalar/cat/{cat}.hpp>" for cat in sorted(registry.categories)]
