"""
Dialect Adapters for MIPP Test Generation.
Provides abstract base and concrete implementations for C, C++, and C++ Obj dialects.

Responsibility: pure syntax/expression formatting only.
  - Each method formats a single expression for a given dialect.
  - No file I/O, no template access, no structural logic.
"""

from abc import ABC, abstractmethod
from typing import List

import registry
from tools import obj_func_name


class DialectAdapter(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        pass

    # --- Type formatting ---

    @abstractmethod
    def format_reg_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        """Return the register vector type for this dialect (e.g. 'auto', 'vd_float32_t')."""
        pass

    @abstractmethod
    def format_msk_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        """Return the mask register type."""
        pass

    @abstractmethod
    def format_scalar_reg_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        """Return the scalar register type."""
        pass

    @abstractmethod
    def format_scalar_msk_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        """Return the scalar mask register type."""
        pass

    # --- Load / set_k expressions ---

    @abstractmethod
    def format_load(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        """Return the full load expression: 'mipp_load_float32(ptr)' or 'mipp::load<T>(ptr)'."""
        pass

    @abstractmethod
    def format_scalar_load(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        """Return the scalar load expression."""
        pass

    @abstractmethod
    def format_set_k(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        """Return the mask-set expression."""
        pass

    @abstractmethod
    def format_scalar_set_k(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        """Return the scalar mask-set expression."""
        pass

    # --- Get expressions ---

    @abstractmethod
    def format_get(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        """Return the element-get expression: 'mipp_get_float32(r, i)' or 'mipp::get(r, i)'."""
        pass

    @abstractmethod
    def format_scalar_get(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        """Return the scalar element-get expression."""
        pass

    @abstractmethod
    def format_get_k(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        """Return the mask-get expression."""
        pass

    @abstractmethod
    def format_scalar_get_k(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        """Return the scalar mask-get expression."""
        pass

    # --- Function call expressions ---

    @abstractmethod
    def format_N(self, dt_type: str) -> str:
        """Return the register-size expression for this dialect, e.g. 'mipp::N<T>()'."""
        pass

    @abstractmethod
    def format_func_call(self, func_name: str, dt_ext: str, args_str: str, lmul_suffix: str = "", mkind: str = "") -> str:
        """Return the full SIMD function call expression."""
        pass

    @abstractmethod
    def format_scalar_func_call(self, func_name: str, dt_ext: str, args_str: str, lmul_suffix: str = "", mkind: str = "") -> str:
        """Return the full scalar function call expression."""
        pass


class CppDialectAdapter(DialectAdapter):
    @property
    def name(self) -> str:
        return "cpp"

    def cpp_type(self, dt_ext: str) -> str:
        """Map MIPP datatype string to C++ scalar type."""
        if not dt_ext or dt_ext == "T":
            return "T"
        type_map = {
            "int32": "int32_t", "int64": "int64_t", "int16": "int16_t", "int8": "int8_t",
            "uint32": "uint32_t", "uint64": "uint64_t", "uint16": "uint16_t", "uint8": "uint8_t",
            "float32": "float", "float64": "double"
        }
        return type_map.get(dt_ext, dt_ext)

    def _coeff(self, lmul_suffix: str) -> str:
        if not lmul_suffix or lmul_suffix in ("", "m0", "m1"):
            return "1"
        if lmul_suffix.startswith("m"):
            return lmul_suffix[1:]
        if lmul_suffix.startswith("d"):
            return f"-{lmul_suffix[1:]}"
        return lmul_suffix  # pass-through for template param strings (e.g. "LMUL")

    def format_reg_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        return "auto"

    def format_msk_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        return "auto"

    def format_scalar_reg_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        return "auto"

    def format_scalar_msk_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        return "auto"

    def format_load(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        coeff = self._coeff(lmul_suffix)
        if coeff != "1":
            return f"mipp::load<T, {coeff}>({ptr_name})"
        return f"mipp::load<T>({ptr_name})"

    def format_scalar_load(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        coeff = self._coeff(lmul_suffix)
        if coeff != "1":
            return f"mipp::load<T, {coeff}, mipp::ISA::SCALAR>({ptr_name})"
        return f"mipp::load<T, 1, mipp::ISA::SCALAR>({ptr_name})"

    def format_set_k(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        t_str = self.cpp_type(dt_ext)
        coeff = self._coeff(lmul_suffix)
        if coeff != "1":
            return f"mipp::set_k<{t_str}, {coeff}>({ptr_name})"
        return f"mipp::set_k<{t_str}>({ptr_name})"

    def format_scalar_set_k(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        t_str = self.cpp_type(dt_ext)
        coeff = self._coeff(lmul_suffix)
        if coeff != "1":
            return f"mipp::set_k<{t_str}, {coeff}, mipp::ISA::SCALAR>({ptr_name})"
        return f"mipp::set_k<{t_str}, 1, mipp::ISA::SCALAR>({ptr_name})"

    def format_get(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"mipp::get({reg_name}, {index_expr})"

    def format_scalar_get(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"mipp::get({reg_name}, {index_expr})"

    def format_get_k(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"mipp::get({reg_name}, {index_expr})"

    def format_scalar_get_k(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"mipp::get({reg_name}, {index_expr})"

    def format_func_call(self, func_name: str, dt_ext: str, args_str: str, lmul_suffix: str = "", mkind: str = "") -> str:
        fname = func_name
        if fname in ("andb_k", "orb_k", "xorb_k", "notb_k", "andnb_k"):
            fname = fname[:-2]
        coeff = self._coeff(lmul_suffix)
        if mkind == "maskm":
            return f"mipp::{fname}<mipp::M, T, {coeff}>({args_str})"
        elif mkind == "maskz":
            return f"mipp::{fname}<mipp::Z, T, {coeff}>({args_str})"
        elif mkind == "masks":
            return f"mipp::{fname}<mipp::S, T, {coeff}>({args_str})"
        if fname in ("cast", "cast_k", "cvt", "wcvt", "cvtceil", "cvtfloor", "cvtround", "cvtroundeven", "wpadd"):
            base_fname = "cast" if fname == "cast_k" else fname
            dt_dst = dt_ext.split(",")[-1].split("_")[-1]
            return f"mipp::{base_fname}_{dt_dst}({args_str})"
        if fname in ("set", "set_k", "set1", "set1_k", "set0", "set0_k", "iota", "firstn", "load", "loadu", "loadu_unzip"):
            if coeff != "1":
                return f"mipp::{fname}<T, {coeff}>({args_str})"
            return f"mipp::{fname}<T>({args_str})"
        return f"mipp::{fname}({args_str})"

    def format_scalar_func_call(self, func_name: str, dt_ext: str, args_str: str, lmul_suffix: str = "", mkind: str = "") -> str:
        fname = func_name
        if fname in ("andb_k", "orb_k", "xorb_k", "notb_k", "andnb_k"):
            fname = fname[:-2]
        coeff = self._coeff(lmul_suffix)
        if mkind == "maskm":
            return f"mipp::{fname}<mipp::M, T, {coeff}, mipp::ISA::SCALAR>({args_str})"
        elif mkind == "maskz":
            return f"mipp::{fname}<mipp::Z, T, {coeff}, mipp::ISA::SCALAR>({args_str})"
        elif mkind == "masks":
            return f"mipp::{fname}<mipp::S, T, {coeff}, mipp::ISA::SCALAR>({args_str})"
        if fname in ("cast", "cast_k", "cvt", "wcvt", "cvtceil", "cvtfloor", "cvtround", "cvtroundeven", "wpadd"):
            base_fname = "cast" if fname == "cast_k" else fname
            dt_dst = dt_ext.split(",")[-1].split("_")[-1]
            return f"mipp::{base_fname}_{dt_dst}({args_str})"
        if fname in ("set", "set_k", "set1", "set1_k", "set0", "set0_k", "iota", "firstn", "load", "loadu", "loadu_unzip"):
            return f"mipp::{fname}<T, {coeff}, mipp::ISA::SCALAR>({args_str})"
        return f"mipp::{fname}({args_str})"

    def format_N(self, dt_type: str) -> str:
        return f"mipp::N<{dt_type}>()"


class CDialectAdapter(DialectAdapter):
    @property
    def name(self) -> str:
        return "c"

    def _suffix(self, lmul_suffix: str) -> str:
        return f"_{lmul_suffix}" if lmul_suffix and lmul_suffix not in ("", "m0") else ""

    def format_reg_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"vd_{dt_ext}{self._suffix(lmul_suffix)}_t"

    def format_msk_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"vm_{dt_ext}{self._suffix(lmul_suffix)}_t"

    def format_scalar_reg_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"vd_scalar_{dt_ext}{self._suffix(lmul_suffix)}_t"

    def format_scalar_msk_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"vm_scalar_{dt_ext}{self._suffix(lmul_suffix)}_t"

    def format_load(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        return f"mipp_load_{dt_ext}{self._suffix(lmul_suffix)}({ptr_name})"

    def format_scalar_load(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        return f"mipp_scalar_load_{dt_ext}{self._suffix(lmul_suffix)}({ptr_name})"

    def format_set_k(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        return f"mipp_set_k_{dt_ext}{self._suffix(lmul_suffix)}({ptr_name})"

    def format_scalar_set_k(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        return f"mipp_scalar_set_k_{dt_ext}{self._suffix(lmul_suffix)}({ptr_name})"

    def format_get(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"mipp_get_{dt_ext}{self._suffix(lmul_suffix)}({reg_name}, {index_expr})"

    def format_scalar_get(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"mipp_scalar_get_{dt_ext}{self._suffix(lmul_suffix)}({reg_name}, {index_expr})"

    def format_get_k(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"mipp_get_k_{dt_ext}{self._suffix(lmul_suffix)}({reg_name}, {index_expr})"

    def format_scalar_get_k(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"mipp_scalar_get_k_{dt_ext}{self._suffix(lmul_suffix)}({reg_name}, {index_expr})"

    def format_func_call(self, func_name: str, dt_ext: str, args_str: str, lmul_suffix: str = "", mkind: str = "") -> str:
        sfx = self._suffix(lmul_suffix)
        if mkind in ("maskm", "maskz", "masks"):
            return f"mipp_{func_name}_{dt_ext}_{mkind}{sfx}({args_str})"
        return f"mipp_{func_name}_{dt_ext}{sfx}({args_str})"

    def format_scalar_func_call(self, func_name: str, dt_ext: str, args_str: str, lmul_suffix: str = "", mkind: str = "") -> str:
        sfx = self._suffix(lmul_suffix)
        if mkind in ("maskm", "maskz", "masks"):
            return f"mipp_scalar_{func_name}_{dt_ext}_{mkind}{sfx}({args_str})"
        return f"mipp_scalar_{func_name}_{dt_ext}{sfx}({args_str})"

    def format_N(self, dt_type: str) -> str:
        return ""  # not applicable in C dialect


class CppObjDialectAdapter(DialectAdapter):
    @property
    def name(self) -> str:
        return "obj"

    def _coeff(self, lmul_suffix: str) -> str:
        if not lmul_suffix or lmul_suffix in ("", "m0", "m1"):
            return "1"
        if lmul_suffix.startswith("m"):
            return lmul_suffix[1:]
        if lmul_suffix.startswith("d"):
            return f"-{lmul_suffix[1:]}"
        return lmul_suffix  # pass-through for template param strings (e.g. "LMUL")

    def format_reg_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        coeff = self._coeff(lmul_suffix)
        if coeff != "1":
            return f"mipp::Vd<T, {coeff}>"
        return "mipp::Vd<T>"

    def format_msk_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        coeff = self._coeff(lmul_suffix)
        if coeff != "1":
            return f"mipp::Vm<T, {coeff}>"
        return "mipp::Vm<T>"

    def format_scalar_reg_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        return "auto"

    def format_scalar_msk_type(self, dt_ext: str, lmul_suffix: str = "") -> str:
        return "auto"

    def format_load(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        coeff = self._coeff(lmul_suffix)
        if coeff != "1":
            return f"mipp::Vd<T, {coeff}>({ptr_name})"
        return f"mipp::Vd<T>({ptr_name})"

    def format_scalar_load(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        coeff = self._coeff(lmul_suffix)
        if coeff != "1":
            return f"mipp::load<T, {coeff}, mipp::ISA::SCALAR>({ptr_name})"
        return f"mipp::load<T, 1, mipp::ISA::SCALAR>({ptr_name})"

    def format_set_k(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        coeff = self._coeff(lmul_suffix)
        if coeff != "1":
            return f"mipp::Vm<T, {coeff}>({ptr_name})"
        return f"mipp::Vm<T>({ptr_name})"

    def format_scalar_set_k(self, dt_ext: str, ptr_name: str, lmul_suffix: str = "") -> str:
        coeff = self._coeff(lmul_suffix)
        if coeff != "1":
            return f"mipp::set_k<T, {coeff}, mipp::ISA::SCALAR>({ptr_name})"
        return f"mipp::set_k<T, 1, mipp::ISA::SCALAR>({ptr_name})"

    def format_get(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"{reg_name}[{index_expr}]"

    def format_scalar_get(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"mipp::get({reg_name}, {index_expr})"

    def format_get_k(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"{reg_name}[{index_expr}]"

    def format_scalar_get_k(self, reg_name: str, index_expr: str, dt_ext: str, lmul_suffix: str = "") -> str:
        return f"mipp::get({reg_name}, {index_expr})"

    def format_func_call(self, func_name: str, dt_ext: str, args_str: str, lmul_suffix: str = "", mkind: str = "") -> str:
        parts = [p.strip() for p in args_str.split(",") if p.strip()]
        iface = registry.interfaces[func_name]

        # Operators for unmasked calls (`"operator"` of the registry: the first one when the function has several)
        operators = iface.get("operator")
        if mkind in ("", "unmasked") and operators:
            if len(parts) == 2:
                return f"{parts[0]} {operators[0]} {parts[1]}"
            if len(parts) == 1:
                return f"{operators[0]}{parts[0]}"

        # Name in the Object API (`_obj` suffix of the loads and of the initializers)
        fname = obj_func_name(func_name, iface)

        mk_map = {"maskm": "mipp::M", "maskz": "mipp::Z", "masks": "mipp::S"}
        if mkind in mk_map:
            return f"mipp::{fname}<{mk_map[mkind]}>({args_str})"

        return f"mipp::{fname}({args_str})"

    def format_scalar_func_call(self, func_name: str, dt_ext: str, args_str: str, lmul_suffix: str = "", mkind: str = "") -> str:
        mk_map = {"maskm": "mipp::M", "maskz": "mipp::Z", "masks": "mipp::S"}
        if mkind in mk_map:
            return f"mipp::{func_name}<{mk_map[mkind]}, T, LMUL, mipp::ISA::SCALAR>({args_str})"
        return f"mipp::{func_name}({args_str})"

    def format_N(self, dt_type: str) -> str:
        return f"mipp::N<{dt_type}>()"
