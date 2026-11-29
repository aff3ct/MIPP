"""
Name and Prototype Builder Module
Constructs standard function names, C++ signatures, templates, and call arguments
for the MIPP generators.
"""
import sys
import os

# Import tools module to avoid circular dependency at load-time
import tools

# Functions that only take a pointer and return a register: the C++ functions are specializations of a template
# <T, LMUL, ISA> (the LMUL cannot be deduced from the arguments), like the set functions.
# loadu_strided: a load whose second argument is the stride
LOAD_FUNCS = ("load", "loadu", "loadu_unzip", "loadu_strided", "loadu_ff")


def lmul_suffix(lmul, isa_name=True):
    """
    Suffix of the name of a type or of a function for a given LMUL (`_m2`, `_d2`...).

    Inside an ISA (isa_name=True) there is no level without suffix: LMUL 0 (no LMUL) is the LMUL 1 level and is
    written `_m1`. The names without suffix are the aliases of the `_m1` ones (see `build_func_name_short(alias=True)`)
    and the default names of the public C layer (isa_name=False), where LMUL 0 stays without suffix.
    """
    lmul = int(lmul) if lmul else 0
    if lmul > 0:
        return "_m" + str(lmul)
    if lmul < 0:
        return "_d" + str(-lmul)
    return "_m1" if isa_name else ""

def build_reg(datatype, isa, lmul=0, isa_name=True, cpp=False):
    if cpp:
        str_reg = "vd"
        str_reg += "<" + datatype["cstd"]
        if lmul:
            str_reg += "," + str(int(lmul))
        if isa_name:
            str_reg += "," + isa["name"].upper()
        else:
            str_reg += ",DEFAULT_ISA"
        str_reg += ">"
        return str_reg
    else:
        str_reg = "vd_"
        if isa_name:
            str_reg += isa["name"] + "_"
        str_reg += datatype["category"] + str(datatype["n_bits"])
        str_reg += lmul_suffix(lmul, isa_name)
        str_reg += "_t"
        return str_reg

def build_msk(datatype, isa, lmul=0, isa_name=True, cpp=False):
    if cpp:
        str_msk = "vm"
        str_msk += "<" + datatype["cstd"]
        if lmul:
            str_msk += "," + str(int(lmul))
        if isa_name:
            str_msk += "," + isa["name"].upper()
        else:
            str_msk += ",DEFAULT_ISA"
        str_msk += ">"
        return str_msk
    else:
        str_msk = "vm_"
        if isa_name:
            str_msk += isa["name"] + "_"
        str_msk += datatype["category"] + str(datatype["n_bits"])
        str_msk += lmul_suffix(lmul, isa_name)
        str_msk += "_t"
        return str_msk

# build class Vd and Vm
def build_Reg(datatype, isa, lmul=0, isa_name=True, cpp=True):
    if cpp:
        str_reg = "Vd <T "
        if lmul:
            str_reg += "," + str(int(lmul))
        str_reg += ">"
        return str_reg
    else:
        str_reg = "Vd_"
        if isa_name:
            str_reg += isa["name"] + "_"
        str_reg += datatype["category"] + str(datatype["n_bits"])
        if lmul:
            str_reg += "_m" + str(int(lmul))
        str_reg += "_t"
        return str_reg

def build_Msk(datatype, isa, lmul=0, isa_name=True, cpp=False):
    if cpp:
        str_msk = "Vm"
        if isa_name:
            str_msk += "_"+isa["name"]
        str_msk += "<T " 
        if lmul:
            str_msk += "," + str(int(lmul))
        str_msk += ">"
        return str_msk
    else:
        str_msk = "Vm_"
        if isa_name:
            str_msk += isa["name"] + "_"
        str_msk += datatype["category"] + str(datatype["n_bits"])
        if lmul:
            str_msk += "_m" + str(int(lmul))
        str_msk += "_t"
        return str_msk
        
def build_val(datatype, isa, lmul=0):
    return datatype["category"] + str(datatype["n_bits"]) + "_t"

def build_ptr(datatype, isa, lmul=0):
    return datatype["category"] + str(datatype["n_bits"]) + "_t*"

def build_N(datatype, isa, lmul=0, isa_name=True):
    if isa_name:
        isa_name_upper = isa["name"].upper()+"_"
    else:
        isa_name_upper=""
    
    str_N = "MIPP_"+isa_name_upper+"N_" + datatype["category"].upper() + str(datatype["n_bits"]).upper()
    if lmul:
        str_N += tools.lmul_to_str(lmul).upper()
    return str_N

# LMULs known by the generator, from the smallest to the largest (-2 is 'd2', half of m1).
# Whether an ISA actually provides the LMUL is checked elsewhere (lmul_availability).
LMUL_LADDER = [-2, 1, 2, 4, 8]
_LMUL_FIXED = {"d2": -2, "m1": 1, "m2": 2, "m4": 4, "m8": 8}

def resolve_ret_lmul(ret, lmul):
    """
    LMUL of the returned register of a prototype ("lmul" key of "ret": "same" (default),
    "down", "up" or a fixed LMUL such as "m1"), for a function whose arguments have the LMUL
    `lmul` (0 means "no LMUL", e.g. the scalar ISA: returned unchanged).
    Returns None when the resulting LMUL does not exist (no "down" from the smallest LMUL, no
    "up" from the largest one): the function is then not defined for this LMUL.
    """
    mode = ret.get("lmul", "same")
    if mode == "same" or not lmul:
        return lmul
    if mode in _LMUL_FIXED:
        return _LMUL_FIXED[mode]
    lmul = int(lmul)
    if lmul not in LMUL_LADDER:
        return None
    idx = LMUL_LADDER.index(lmul) + (1 if mode == "up" else -1)
    if idx < 0 or idx >= len(LMUL_LADDER):
        return None
    return LMUL_LADDER[idx]

def proto_arg_names(proto):
    """Names of the parameters as given by build_proto (vd0, vd1, vm0, s0, p0, ...)."""
    prefix = {"reg": "vd", "regout": "vd", "msk": "vm", "val": "s", "valout": "s", "ptr": "p"}
    count = {}
    names = []
    for arg in proto["args"]:
        pre = prefix.get(arg["type"])
        if pre is None:
            continue
        names.append(pre + str(count.get(pre, 0)))
        count[pre] = count.get(pre, 0) + 1
    return names

def changes_lmul(proto):
    """True if the returned register of the prototype has an LMUL different from the arguments' one."""
    return proto["ret"].get("lmul", "same") != "same"

def is_widening(proto):
    """
    True for the conversions to a wider type (wcvt): one register argument and an LMUL of the result
    one step above. Their elements keep their order, the result being the same lanes in a bigger
    register, so they are built from halves (see tools.isa_provides_lmul).
    """
    return (proto["ret"].get("lmul", "same") == "up" and proto["ret"].get("changes_type", False)
            and proto["ret"]["type"] == "reg")

def is_narrowing(proto):
    """True for the conversions to a narrower type (ncvt): the inverse of is_widening."""
    return (proto["ret"].get("lmul", "same") == "down" and proto["ret"].get("changes_type", False)
            and proto["ret"]["type"] == "reg")

def is_defined_for_lmul(proto, lmul):
    """
    False if the prototype changes the LMUL and is not defined for `lmul` (the resulting LMUL
    does not exist, or there is no LMUL at all: lmul=0 is the base level of an ISA).
    """
    if int(lmul) == -2 and proto.get("ldiv", True) is False:
        # prototype without half-vector version
        return False
    if not changes_lmul(proto):
        return True
    return bool(lmul) and resolve_ret_lmul(proto["ret"], lmul) is not None

# ---------------------------------------------------------------------------------------------------------------------
# Datatype and LMUL of a return value or an argument
# ---------------------------------------------------------------------------------------------------------------------
# A function is generated for a datatype, or a pair of datatypes "dt_par,dt_ret" (conversions; data and index of
# gather / scatter). By default, the arguments have the datatype dt_par and the return value dt_ret. `fixeddatatype`
# changes it: a datatype (`int32` for a shift count), a category (`uint`: the unsigned type of the size of dt_par),
# `par` (dt_par, for the result of gather) or `ret` (dt_ret, for the index of gather and scatter).

def resolve_param_datatype(param, dt_par, dt_ret, is_ret=False):
    """Datatype (dict of tools.datatypes) of a return value (is_ret=True) or of an argument of a prototype."""
    fd = param.get("fixeddatatype", False)
    if not fd:
        return tools.datatypes[dt_ret if is_ret else dt_par]
    if fd == "par":
        return tools.datatypes[dt_par]
    if fd == "ret":
        return tools.datatypes[dt_ret]
    if fd not in tools.datatypes and fd in tools.all_categories:
        return tools.datatypes[fd + str(get_dt_par_size(dt_par))]
    return tools.datatypes[fd]

def mask_datatype(proto, dt_par, dt_ret=None):
    """
    Datatype (dict of tools.datatypes) of the mask (and of `vdsrc`) of the masked variants: the one of the returned
    register (dot2 / dot4: the accumulator, of 32-bit lanes; gather: the data), otherwise the one of the function.
    """
    ret = proto.get("ret") or {}
    if ret.get("type") == "reg":
        return resolve_param_datatype(ret, dt_par, dt_ret or dt_par, is_ret=True)
    return tools.datatypes[dt_par]

def resolve_arg_lmul(arg, lmul, dt_par, dt_ret):
    """
    LMUL of an argument when the function is generated for the LMUL `lmul`. `"lmul": "ratio"` (index of gather /
    scatter): the index has one lane per lane of the data, so its LMUL is lmul * size(dt_ret) / size(dt_par) (an
    index of 32 bits for 64-bit data: half the LMUL). Returns None when this LMUL does not exist (no d4, no m16).
    """
    if arg.get("lmul", "same") != "ratio":
        return lmul
    l = 1 if int(lmul) in (0, 1) else int(lmul)
    num, den = tools.datatypes[dt_ret]["n_bits"], tools.datatypes[dt_par]["n_bits"]
    # LMUL as a fraction: d2 is 1/2
    f_num, f_den = (1, -l) if l < 0 else (l, 1)
    f_num, f_den = f_num * num, f_den * den
    if f_num >= f_den:
        if f_num % f_den:
            return None
        r = f_num // f_den
        if r not in (1, 2, 4, 8):
            return None
        return (0 if int(lmul) == 0 and r == 1 else r)
    if f_den % f_num or f_den // f_num != 2:
        return None
    return -2

def is_defined_for_dt_lmul(proto, dt, lmul):
    """
    Whether a function with this prototype exists for the datatype (or pair "dt_par,dt_ret") `dt` at the LMUL `lmul`:
    always, except for an argument of LMUL `ratio` (index of gather / scatter of another width than the data), whose
    LMUL must exist (no d4, no m16), and which is not generated for the half-vectors (the d2 of the data is a register
    of the sub-ISA or of the ISA itself, whose functions take an index of the same width).
    """
    if int(lmul) == -2 and proto.get("ldiv", True) is False:
        return False
    parts = [x.strip() for x in str(dt).split(",")]
    dt_par, dt_ret = (parts[0], parts[1]) if len(parts) > 1 else (parts[0], parts[0])
    for arg in proto["args"]:
        if arg.get("lmul", "same") != "ratio":
            continue
        l = resolve_arg_lmul(arg, lmul, dt_par, dt_ret)
        if l is None:
            return False
        if int(lmul) == -2 and tools.datatypes[dt_par]["n_bits"] != tools.datatypes[dt_ret]["n_bits"]:
            return False
    return True

def build_type(type_str, datatype, isa, lmul=0, isa_name=True, cpp=False):
    if type_str:
        if type_str in ("reg", "regout"):
            # regout: a register written by the function (pointer in C, reference in C++, see build_proto)
            return build_reg(datatype, isa, lmul, isa_name, cpp)
        elif type_str == "msk":
            return build_msk(datatype, isa, lmul, isa_name, cpp)
        elif type_str == "val":
            return build_val(datatype, isa)
        elif type_str in ("ptr", "valout"):
            # valout: a scalar written by the function through a pointer, NULL when the caller does not want it
            return build_ptr(datatype, isa)
        elif type_str == "Nele":
            return datatype["cstd"]
        elif type_str == "vindex":
            same_size_integer_datatype = tools.find_one_data_types_from({"n_bits": datatype["n_bits"], "category": "int"})
            return build_reg(same_size_integer_datatype, isa, lmul, isa_name, cpp)
        else:
            print("error: type should be reg, msk, val, ptr, Nele or vindex")
            exit(-1)
    else:
        return "void"

# for object layer
def build_class_type(type_str, datatype, isa, lmul=0, isa_name=True, cpp=False):
    if type_str:
        if type_str in ("reg", "regout"):
            return build_Reg(datatype, isa, lmul, isa_name, cpp)
        elif type_str == "msk":
            return build_Msk(datatype, isa, lmul, isa_name, cpp)
        elif type_str == "val":
            return build_val(datatype, isa)
        elif type_str in ("ptr", "valout"):
            return build_ptr(datatype, isa, {}, isa_name)
    else:
        return "void"

def lmul_specialized(proto):
    n_lmul_spe = 0
    for arg in proto["args"]:
        if arg["type"] in ("reg", "regout", "msk") and not arg["fixeddatatype"]:
            n_lmul_spe = n_lmul_spe + 1
    return n_lmul_spe

def type_specialized(proto):
    n_type_spe = 0
    for arg in proto["args"]:
        if not arg["fixeddatatype"]:
            n_type_spe = n_type_spe + 1
    return n_type_spe

def get_dt_par_size(dt_par):
    if dt_par in tools.datatypes:
        return tools.datatypes[dt_par]["n_bits"]
    else:
        print(f"error: data type {dt_par} not found in datatypes")
        exit(-1)

# Build prototype of set0
def build_proto_set0(dt_ret, isa, func_name, lmul=0, isa_name=True, cpp=False, masked_version=False):
    func_name = func_name.replace("_masks", "").replace("_maskz", "").replace("_mask", "")
    isa_type = "DEFAULT_ISA"
    if isa_name:
        isa_type = isa["name"].upper()
    template = f"<{dt_ret}_t, {lmul}, {isa_type}>"
    if func_name == "set0":
        reg_type = "vd"
    elif func_name == "set0_k":
        reg_type = "vm"
    else:
        reg_type = "vd"

    # masked template form (no template<>)
    if masked_version:
        if masked_version == "mask":
            template = f"<M, {dt_ret}_t, {lmul}, {isa_type}>"
        elif masked_version == "maskz":
            template = f"<Z, {dt_ret}_t, {lmul}, {isa_type}>"
        elif masked_version == "masks":
            template = f"<S, {dt_ret}_t, {lmul}, {isa_type}>"
        else:
            print("error: masked_version should be mask, maskz or masks")
            exit(-1)

        # set0 has no other args, but masked forms still take vm0 (and maybe vdsrc)
        if masked_version in ("mask", "maskz"):
            return f"inline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}(const vm<{dt_ret}_t,{lmul}, {isa_type}> vm0"
        elif masked_version == "masks":
            return f"inline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}(const vm<{dt_ret}_t,{lmul}, {isa_type}> vm0, const {reg_type}<{dt_ret}_t,{lmul}, {isa_type}> vdsrc"

    # unmasked (unchanged)
    return f"template <>\ninline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}("


# Build prototype of set
def build_proto_set(dt_ret, isa, func_name, lmul=0, isa_name=True, cpp=False, masked_version=False):
    func_name = func_name.replace("_masks", "").replace("_maskz", "").replace("_mask", "")
    isa_type = "DEFAULT_ISA"
    if isa_name:
        isa_type = isa["name"].upper()
    dt_par = None
    template = f"<{dt_ret}_t, {lmul}, {isa_type}>"
    if func_name == "set":
        dt_par = f"{dt_ret}_t"
        reg_type = "vd"
    elif func_name == "set_k":
        # C++: a bool per lane (the C function takes an int32_t array, converted by the body)
        dt_par = "bool" if cpp else "int32_t"
        reg_type = "vm"
    else:
        # keep fallback sane
        dt_par = f"{dt_ret}_t"
        reg_type = "vd"

    if masked_version:
        if masked_version == "mask":
            template = f"<M, {dt_ret}_t, {lmul}, {isa_type}>"
        elif masked_version == "maskz":
            template = f"<Z, {dt_ret}_t, {lmul}, {isa_type}>"
        elif masked_version == "masks":
            template = f"<S, {dt_ret}_t, {lmul}, {isa_type}>"
        else:
            print("error: masked_version should be mask, maskz or masks")
            exit(-1)


        if masked_version in ("mask", "maskz"):
            return (
                f"inline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}("
                f"const vm<{dt_par},{lmul}, {isa_type}> vm0, "
                f"const {dt_par} vals[N<{dt_ret}_t, {lmul}, {isa_type}>()]"
            )
        elif masked_version == "masks":
            return (
                f"inline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}("
                f"const vm<{dt_par},{lmul}, {isa_type}> vm0, "
                f"const vd<{dt_par},{lmul}, {isa_type}> vdsrc, "
                f"const {dt_par} vals[N<{dt_ret}_t, {lmul}, {isa_type}>()]"
            )

    # unmasked (unchanged)
    return f"template <>\ninline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}(const {dt_par} vals[N<{dt_ret}_t, {lmul}, {isa_type}>()]"


def build_proto_set1(dt_ret, isa, func_name, lmul=0, isa_name=True, cpp=False, masked_version=False):
    func_name = func_name.replace("_masks", "").replace("_maskz", "").replace("_mask", "")
    isa_type = "DEFAULT_ISA"
    if isa_name:
        isa_type = isa["name"].upper()
    template = f"<{dt_ret}_t, {lmul}, {isa_type}>"
    if func_name == "set1":
        dt_par = f"{dt_ret}_t"
        reg_type = "vd"
    elif func_name == "set1_k":
        dt_par = "bool" if cpp else "int32_t"
        reg_type = "vm"
    elif func_name == "firstn":
        dt_par = "int32_t"
        reg_type = "vm"
    else:
        dt_par = f"{dt_ret}_t"
        reg_type = "vd"

    if masked_version:
        if masked_version == "mask":
            template = f"<M, {dt_ret}_t, {lmul}, {isa_type}>"
        elif masked_version == "maskz":
            template = f"<Z, {dt_ret}_t, {lmul}, {isa_type}>"
        elif masked_version == "masks":
            template = f"<S, {dt_ret}_t, {lmul}, {isa_type}>"
        else:
            print("error: masked_version should be mask, maskz or masks")
            exit(-1)

        if masked_version in ("mask", "maskz"):
            return (
                f"inline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}("
                f"const vm<{dt_par},{lmul}, {isa_type}> vm0, "
                f"const {dt_par} s0"
            )
        elif masked_version == "masks":
            return (
                f"inline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}("
                f"const vm<{dt_par},{lmul}, {isa_type}> vm0, "
                f"const vd<{dt_par},{lmul}, {isa_type}> vdsrc, "
                f"const {dt_par} s0"
            )

    # unmasked (unchanged)
    return f"template <>\ninline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}(const {dt_par} s0"

def build_proto_load(dt_ret, isa, func_name, lmul=0, isa_name=True, cpp=False, masked_version=False):
    func_name = func_name.replace("_masks", "").replace("_maskz", "").replace("_mask", "")
    isa_type = "DEFAULT_ISA"
    if isa_name:
        isa_type = isa["name"].upper()
    if func_name in LOAD_FUNCS:
        dt_par = f"{dt_ret}_t"
        template = f"<{dt_ret}_t, {lmul}, {isa_type}>"
        if masked_version:
            if masked_version == "mask" :
                template = f"<M, {dt_ret}_t, {lmul}, {isa_type}>"
            elif masked_version == "maskz" :
                template = f"<Z, {dt_ret}_t, {lmul}, {isa_type}>"
            elif masked_version == "masks" :
                template = f"<S, {dt_ret}_t, {lmul}, {isa_type}>"
            else :
                print("error: masked_version should be mask, maskz or masks")
                exit(-1)
        reg_type = "vd"
  
    if masked_version:
        if masked_version == "mask" :
            ret = f"inline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}(const vm<{dt_par},{lmul}, {isa_type}> vm0, const {dt_par}* p0"
        elif masked_version == "maskz" :
            ret = f"inline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}(const vm<{dt_par},{lmul}, {isa_type}> vm0, const {dt_par}* p0"
        elif masked_version == "masks" :
            ret = f"inline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}(const vm<{dt_par},{lmul}, {isa_type}> vm0, const vd<{dt_par},{lmul}, {isa_type}> vdsrc, const {dt_par}* p0"
        else : 
            print("error: masked_version should be mask, maskz or masks")
            exit(-1)
    else :
        ret = f"template <>\ninline {reg_type}<{dt_ret}_t, {lmul}, {isa_type}> {func_name}{template}(const {dt_par}* p0"
    if func_name == "loadu_strided":
        ret += ", const int32_t s0"
    elif func_name == "loadu_ff":
        ret += ", int32_t* s0"
    return  ret

def _idx_lmul_str(dt_par, dt_ret, lmul):
    """LMUL of the index register of gather / scatter (pair "data,index") for the data LMUL `lmul`."""
    l = resolve_arg_lmul({"lmul": "ratio"}, lmul, dt_par, dt_ret)
    return str(1 if l == 0 else l)

def build_proto_gather(dt_par, dt_ret, isa, func_name, lmul=1, isa_name=False, cpp=False, masked_version=False):
    """
    C++ masked gather: vd<T, LMUL> gather<V, T, T_IDX, LMUL>(vm0, [vdsrc,] const T* p0, idx). The pair is
    "data,index" (dt_par, dt_ret); the mask has the type of the data, the index its own LMUL (`"lmul": "ratio"`).
    """
    func_name = func_name.replace("_masks", "").replace("_maskz", "").replace("_mask", "")
    isa_type = isa["name"].upper() if isa_name else "DEFAULT_ISA"
    t, t_idx, l_idx = f"{dt_par}_t", f"{dt_ret}_t", _idx_lmul_str(dt_par, dt_ret, lmul)
    letters = {"mask": "M", "maskz": "Z", "masks": "S"}
    if masked_version not in letters:
        print("error: Unmasked gather proto should be built by build_proto, masked_version should be mask, maskz or masks.")
        sys.exit(1)
        exit(-1)
    template = f"<{letters[masked_version]}, {t}, {t_idx}, {lmul}, {isa_type}>"
    p = f"inline vd<{t}, {lmul}, {isa_type}> {func_name}{template}(const vm<{t},{lmul}, {isa_type}> vm0"
    if masked_version == "masks":
        p += f", const vd<{t},{lmul}, {isa_type}> vdsrc"
    return p + f", const {t}* p0, const vd<{t_idx},{l_idx}, {isa_type}> vd0"

def build_proto_scatter(dt_par, dt_ret, isa, func_name, lmul=1, isa_name=False, cpp=False, masked_version=False):
    """C++ masked scatter: void scatter<V, T, T_IDX, LMUL>(vm0, T* p0, idx, vd1), as build_proto_gather."""
    func_name = func_name.replace("_masks", "").replace("_maskz", "").replace("_mask", "")
    isa_type = isa["name"].upper() if isa_name else "DEFAULT_ISA"
    t, t_idx, l_idx = f"{dt_par}_t", f"{dt_ret}_t", _idx_lmul_str(dt_par, dt_ret, lmul)
    letters = {"mask": "M", "maskz": "Z", "masks": "S"}
    if masked_version not in letters:
        print("error: Unmasked scatter proto should be built by build_proto, masked_version should be mask, maskz or masks.")
        sys.exit(1)
        exit(-1)
    template = f"<{letters[masked_version]}, {t}, {t_idx}, {lmul}, {isa_type}>"
    p = f"inline void {func_name}{template}(const vm<{t},{lmul}, {isa_type}> vm0"
    if masked_version == "masks":
        p += f", const vd<{t},{lmul}, {isa_type}> vdsrc"
    return p + f", {t}* p0, const vd<{t_idx},{l_idx}, {isa_type}> vd0, const vd<{t},{lmul}, {isa_type}> vd1"

#function message error set functions
def gen_set_func_error(func_name, file):
    if func_name == "set":
        print(f"template <typename T, int LMUL=1, ISA ISA_TYPE=DEFAULT_ISA> inline vd<T, LMUL, ISA_TYPE> {func_name}(const T[N<T, LMUL, ISA_TYPE>()]);", file=file)
    if func_name in ("set1", "iota"):
        print(f"template <typename T, int LMUL=1, ISA ISA_TYPE=DEFAULT_ISA> inline vd<T, LMUL, ISA_TYPE> {func_name}(const T);", file=file)
    if func_name == "set0":
        print(f"template <typename T, int LMUL=1, ISA ISA_TYPE=DEFAULT_ISA> inline vd<T, LMUL, ISA_TYPE> {func_name}();", file=file)
    if func_name == "set_k":
        print(f"template <typename T, int LMUL=1, ISA ISA_TYPE=DEFAULT_ISA> inline vm<T, LMUL, ISA_TYPE> {func_name}(const bool[N<T, LMUL, ISA_TYPE>()]);", file=file)
    if func_name == "set0_k":
        print(f"template <typename T, int LMUL=1, ISA ISA_TYPE=DEFAULT_ISA> inline vm<T, LMUL, ISA_TYPE> {func_name}();", file=file)
    if func_name == "set1_k":
        print(f"template <typename T, int LMUL=1, ISA ISA_TYPE=DEFAULT_ISA> inline vm<T, LMUL, ISA_TYPE> {func_name}(const bool s0);", file=file)
    if func_name == "firstn":
        print(f"template <typename T, int LMUL=1, ISA ISA_TYPE=DEFAULT_ISA> inline vm<T, LMUL, ISA_TYPE> {func_name}(const int32_t s0);", file=file)
    if func_name in LOAD_FUNCS:
        stride = {"loadu_strided": ", const int32_t s0", "loadu_ff": ", int32_t* s0 = nullptr"}.get(func_name, "")
        print(f"template <typename T, int LMUL=1, ISA ISA_TYPE=DEFAULT_ISA> inline vd<T, LMUL, ISA_TYPE> {func_name}(const T* p0{stride});", file=file)

def build_proto(proto, dt_par, dt_ret, isa, func_name, lmul=0, isa_name=True, cpp=False, masked_version=False,
                defaults=False):
    """`defaults`: C++ declarations that are not explicit specializations, whose `valout` default to nullptr."""
    #build proto for set functions
    if func_name in ("set0", "set0_k"):
        return  build_proto_set0(dt_ret, isa, func_name, lmul=lmul, isa_name=isa_name, cpp=cpp, masked_version=masked_version) +')'
    if func_name == "set" or func_name =="set_k":
        return  build_proto_set(dt_ret, isa, func_name, lmul=lmul, isa_name=isa_name, cpp=cpp, masked_version=masked_version) +')'
    if func_name in ("set1_k", "set1", "firstn", "iota"):
        return  build_proto_set1(dt_ret, isa, func_name, lmul=lmul, isa_name=isa_name, cpp=cpp, masked_version=masked_version) +')'
    if func_name in LOAD_FUNCS:
        return  build_proto_load(dt_ret, isa, func_name, lmul=lmul, isa_name=isa_name, cpp=cpp, masked_version=masked_version) +')'
    if "gather" in func_name and masked_version and cpp:
        return  build_proto_gather(dt_par, dt_ret, isa, func_name, lmul=lmul, isa_name=isa_name, cpp=cpp, masked_version=masked_version) +')'
    if "scatter" in func_name and masked_version and cpp:
        return  build_proto_scatter(dt_par, dt_ret, isa, func_name, lmul=lmul, isa_name=isa_name, cpp=cpp, masked_version=masked_version) +')'

    realdatatype = resolve_param_datatype(proto["ret"], dt_par, dt_ret, is_ret=True)

    ret_type = build_type(proto["ret"]["type"], realdatatype, isa, resolve_ret_lmul(proto["ret"], lmul), isa_name, cpp)
    if cpp and proto.get("cpp_ret"):
        # `cpp_ret` of the registry: bool for the tests of masks, whose C function returns an int32_t
        ret_type = proto["cpp_ret"]
    p = "inline " + ret_type + " " + func_name + "("
    cnt_reg = 0
    cnt_msk = 0
    cnt_val = 0
    cnt_ptr = 0
    is_first = True
    
    #add vm0 as first argument for masked version of function
    if masked_version:
        # the mask has the datatype of the result (gather / scatter: the one of the data, dot2 / dot4: the one of
        # the accumulator)
        msk_dt = mask_datatype(proto, dt_par, dt_ret)

        if masked_version == "mask" or masked_version == "maskz":
            p += "const " + build_msk(msk_dt, isa, lmul, isa_name, cpp) + " vm0"
        elif masked_version == "masks" :
            p += "const " + build_msk(msk_dt, isa, lmul, isa_name, cpp) + " vm0"
            p += ", const " + build_reg(msk_dt, isa, lmul, isa_name, cpp) + " vdsrc"
        cnt_msk = cnt_msk + 1		
        is_first = False

    for arg in proto["args"]:
        if not is_first:
            p += ", "
        realdatatype = resolve_param_datatype(arg, dt_par, dt_ret)
        if arg["charac"] == "RO":
            p += "const "
        p += build_type(arg["type"], realdatatype, isa, resolve_arg_lmul(arg, lmul, dt_par, dt_ret), isa_name, cpp)
        if arg["type"] == "reg":
            p += " vd" + str(cnt_reg)
            cnt_reg = cnt_reg + 1
        elif arg["type"] == "regout":
            # a register written by the function: a pointer in C, a reference in C++
            p += ("& vd" if cpp else "* vd") + str(cnt_reg)
            cnt_reg = cnt_reg + 1
        elif arg["type"] == "msk":
            p += " vm" + str(cnt_msk)
            cnt_msk = cnt_msk + 1
        elif arg["type"] == "val":
            p += " s" + str(cnt_val)
            cnt_val = cnt_val + 1
        elif arg["type"] == "valout":
            p += " s" + str(cnt_val) + (" = nullptr" if cpp and defaults else "")
            cnt_val = cnt_val + 1
        elif arg["type"] == "ptr":
            p += " p" + str(cnt_ptr)
            cnt_ptr = cnt_ptr + 1
        elif arg["type"] == "Nele":
            p += " vals["+build_N(tools.datatypes[dt_par],isa,lmul,isa_name)+"]"
        elif arg["type"] == "vindex":
            p += " vi"
        is_first = False

    # In C (before C23), `f()` is not a prototype: declare parameterless functions `f(void)`
    if is_first and not cpp:
        p += "void"

    return p + ")"

# For layer object
def build_proto_object(proto, dt_par, dt_ret, isa, func_name, lmul=0, isa_name=False, cpp=False):
    realdatatype = resolve_param_datatype(proto["ret"], dt_par, dt_ret, is_ret=True)
    p = build_class_type(proto["ret"]["type"], realdatatype, isa, resolve_ret_lmul(proto["ret"], lmul), isa_name, cpp) + " " + func_name + "(" 
    
    cnt_reg = 0
    cnt_msk = 0
    cnt_val = 0
    cnt_ptr = 0
    is_first = True
    for arg in proto["args"]:
        if not is_first:
            p += ","

        realdatatype = resolve_param_datatype(arg, dt_par, dt_ret)
        if arg["charac"] == "RO":
            p += " const "

        p += build_class_type(arg["type"], realdatatype, isa, resolve_arg_lmul(arg, lmul, dt_par, dt_ret), isa_name, cpp)
        if arg["type"] == "reg":
            p += " vd" + str(cnt_reg)
            cnt_reg = cnt_reg + 1
        elif arg["type"] == "regout":
            p += "& vd" + str(cnt_reg)
            cnt_reg = cnt_reg + 1
        elif arg["type"] == "msk":
            p += " vm" + str(cnt_msk)
            cnt_msk = cnt_msk + 1
        elif arg["type"] == "val":
            p += " s" + str(cnt_val)
            cnt_val = cnt_val + 1
        elif arg["type"] == "valout":
            p += " s" + str(cnt_val) + " = nullptr"
            cnt_val = cnt_val + 1
        elif arg["type"] == "ptr":
            p += " p" + str(cnt_ptr)
            cnt_ptr = cnt_ptr + 1
        elif arg["type"] == "vindex":
            p += " vi"
        is_first = False

    return p + ")"

def build_call(proto, dt_par, dt_ret, isa, func_name, lmul=0, isa_name=True, masked_version=False, cpp=False):
    """
    Call of `func_name` with the parameters of the prototype (the body of a wrapper). `cpp`: the call of the C function
    from a C++ function, whose output registers (`regout`) are references (`&vd0` passed to the C pointer).
    """
    p = ""
    if (proto["ret"]["type"]):
        p += "return "
    p += func_name + "("
    cnt_reg = 0
    cnt_msk = 0
    cnt_val = 0
    cnt_ptr = 0
    is_first = True
 
    if masked_version:
        if masked_version == "mask" or masked_version == "maskz":
            p += "vm0"
        elif masked_version == "masks" :
            p += "vm0, vdsrc"
        cnt_msk = cnt_msk + 1		
        is_first = False
    for arg in proto["args"]:
        if not is_first:
            p += ", "
        if arg["type"] == "reg":
            p += "vd" + str(cnt_reg)
            cnt_reg = cnt_reg + 1
        elif arg["type"] == "regout":
            p += ("&vd" if cpp else "vd") + str(cnt_reg)
            cnt_reg = cnt_reg + 1
        elif arg["type"] == "msk":
            p += "vm" + str(cnt_msk)
            cnt_msk = cnt_msk + 1
        elif arg["type"] in ("val", "valout"):
            p += "s" + str(cnt_val)
            cnt_val = cnt_val + 1
        elif arg["type"] == "ptr":
            p += "p" + str(cnt_ptr)
            cnt_ptr = cnt_ptr + 1
        elif arg["type"] == "Nele":
            p += "vals"
        elif arg["type"] == "vindex":
            p += " vi"
        is_first = False
    return p + ")"

def _half(part):
    """Half of a software LMUL group: `lo` (part 1) or `hi` (part 2)."""
    return "lo" if int(part) == 1 else "hi"


# build call function  
def _build_call_lmul(proto, dt_par, dt_ret, isa, func_name, lmul, part, masked_version=False, isa_name=True):
    p = ""
    if proto["ret"]["type"] == "reg":
        p += "res." + _half(part) + " = "
    elif proto["ret"]["type"] == "msk":
        p += "msk." + _half(part) + " = "
  
    p += func_name + "("
    cnt_reg = 0
    cnt_msk = 0
    cnt_val = 0
    cnt_ptr = 0
    is_first = True
 
    if masked_version:
        if masked_version == "mask" or masked_version == "maskz":
            p += "vm0." + _half(part)
        elif masked_version == "masks" :
            p += "vm0." + _half(part) + ", vdsrc." + _half(part)
        cnt_msk = cnt_msk + 1		
        is_first = False

    for arg in proto["args"]:
        if not is_first:
            p += ", "
        if arg["type"] == "reg" and arg.get("lmul", "same") == "ratio":
            # index of gather / scatter: half of the register of its own LMUL (2 * lmul for the whole data)
            idx_lmul = resolve_arg_lmul(arg, 2 * int(lmul), dt_par, dt_ret)
            if idx_lmul >= 2:
                p += "vd" + str(cnt_reg) + "." + _half(part)
            else:
                # a register of LMUL 1 (or less): its lower / upper half with lo / hi
                half = "lo" if int(part) == 1 else "hi"
                p += build_func_name_short(isa, dt_ret, half, isa_name, lmul=idx_lmul) + "(vd" + str(cnt_reg) + ")"
            cnt_reg = cnt_reg + 1
        elif arg["type"] == "reg":
            p += "vd" + str(cnt_reg) + "." + _half(part)
            cnt_reg = cnt_reg + 1
        elif arg["type"] == "regout":
            p += "&vd" + str(cnt_reg) + "->" + _half(part)
            cnt_reg = cnt_reg + 1
        elif arg["type"] == "msk":
            p += "vm" + str(cnt_msk) + "." + _half(part)
            cnt_msk = cnt_msk + 1
        elif arg["type"] in ("val", "valout"):
            p += "s" + str(cnt_val)
            cnt_val = cnt_val + 1
        elif arg["type"] == "ptr":
            if "offset_lmul" not in arg or arg["offset_lmul"] == True:
                p += "p" + str(cnt_ptr) + " + " + str(int(part-1)) + "*MIPP_LMUL_STRIDE(sizeof(*p" + str(cnt_ptr) + "), " + str(int(lmul)) +")"
            elif "offset_lmul" in arg and arg["offset_lmul"] == False:
                p += "p" + str(cnt_ptr)
            elif arg.get("offset_lmul") == "stride":
                # loadu_strided / storeu_strided: the lanes of the second half start s0 elements per lane further
                p += "p" + str(cnt_ptr) + " + " + str(int(part-1)) + "*MIPP_LMUL_STRIDE(sizeof(*p" + str(cnt_ptr) + "), " + str(int(lmul)) + ") * (int64_t)s0"
            cnt_ptr = cnt_ptr + 1
        elif arg["type"] == "Nele":
            p += "vals"
        is_first = False
    return p + ")"

def build_call_lmul(proto, dt_par, dt_ret, isa, func_name, lmul=2, isa_name=True, masked_version=False):
    lmul_2 = int(lmul / 2)
    str_code = ""
    realdatatype = resolve_param_datatype(proto["ret"], dt_par, dt_ret, is_ret=True)
    if proto["ret"]["type"] == "reg":
        str_code += "\t" + build_type(proto["ret"]["type"], realdatatype, isa, resolve_ret_lmul(proto["ret"], lmul), isa_name) + " res;\n"
    elif proto["ret"]["type"] == "msk":
        str_code += "\t" + build_type(proto["ret"]["type"], realdatatype, isa, resolve_ret_lmul(proto["ret"], lmul), isa_name) + " msk;\n"
    
    str_code += "\t" + _build_call_lmul(proto, dt_par, dt_ret, isa, func_name, lmul_2, 1, masked_version=masked_version, isa_name=isa_name) + ";\n"
    str_code += "\t" + _build_call_lmul(proto, dt_par, dt_ret, isa, func_name, lmul_2, 2, masked_version=masked_version, isa_name=isa_name) + ";"
    if proto["ret"]["type"] == "reg":
        str_code += "\n\t" + "return res;"
    elif proto["ret"]["type"] == "msk":
        str_code += "\n\t" + "return msk;"
    return str_code

# Build other functions build_func_name_short & build_cpp_func_name_short
def build_func_name_short(isa, dt, mipp_name, isa_name=True, lmul=0, masked_version=False, alias=False):
    param_type = tools.datatypes[dt]["category"] + str(tools.datatypes[dt]["n_bits"])
    lmul_str = "" if alias else lmul_suffix(lmul, isa_name)

    mask_str = ""
    if masked_version:
        mask_str = "_" + masked_version

    if isa_name:
        return "mipp_" + isa["name"] + "_" + mipp_name + "_" +  param_type + mask_str + lmul_str
    else:
        return "mipp_" + mipp_name + "_" +  param_type + mask_str + lmul_str

def build_cpp_func_name_short(proto, dt_ret, mipp_name, masked_version=False):
    if type_specialized(proto):
        mipp_name = mipp_name.replace("_mz", "")
        mipp_name = mipp_name.replace("_m", "")
        mipp_name = mipp_name.replace("_k", "")
        return mipp_name
    else:
        return mipp_name 

# Build cast's functions build_func_name & build_cpp_func_name
def build_func_name(isa, dt_par, dt_ret, mipp_name, isa_name=True, lmul=0, masked_version=False, alias=False):
    param_type = tools.datatypes[dt_par]["category"] + str(tools.datatypes[dt_par]["n_bits"])
    return_type = tools.datatypes[dt_ret]["category"] + str(tools.datatypes[dt_ret]["n_bits"])
    lmul_str = "" if alias else lmul_suffix(lmul, isa_name)
    mask_str = ""
    if masked_version:
        mask_str = "_" + masked_version

    if isa_name:
        return "mipp_" + isa["name"] + "_" + mipp_name + "_" + param_type + "_" + return_type + mask_str + lmul_str
    else:
        return "mipp_" + mipp_name + "_" + param_type + "_" + return_type + mask_str + lmul_str

def build_cpp_func_name(dt_ret, mipp_name, masked_version=False):
    mipp_name = mipp_name.replace("_mz", "")
    mipp_name = mipp_name.replace("_m", "")
    mipp_name = mipp_name.replace("_k", "")
    return_type = tools.datatypes[dt_ret]["category"] + str(tools.datatypes[dt_ret]["n_bits"])
    return mipp_name + "_" + return_type

def build_func_name_internal(isa, dt, dt_par, dt_ret, f, masked_version=False, lmul=0):
    if len(dt.split(',')) <= 1:
        return build_func_name_short(isa, dt_par, f, True, masked_version=masked_version, lmul=lmul)
    else:
        return build_func_name(isa, dt_par, dt_ret, f, True, masked_version=masked_version, lmul=lmul)
