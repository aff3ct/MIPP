"""
Scalar simulator of the API Explorer: the scalar references (C Semantics of the Semantics tab) compiled for
WebAssembly, so that the page can run them on the values typed by the reader.

The functions are the ones of the scalar ISA of the generated headers (`mipp_scalar_<f>_<dt>[_<variant>]_<lmul>`),
called through a wrapper exported under the same name. A wrapper reads its arguments from fixed slots of a
shared buffer and writes the result in the first one: argument k at `buffer() + (k + 1) * SLOT`, the result
at `buffer()`. The page parses the prototype from the code it shows (types and names of the arguments).

One module per register size (MIPP_SCALAR_SIZE, from 128 to 2048 bits) and LMUL:
'docs/assets/data/sim/scalar_<size>_<m1|m2|m4|m8|d2>.wasm', plus 'index.json' read first by the page. The
functions with a pointer or an array argument (load, store, set, gather, scatter...) and the ones that return
nothing are left out: the page says the simulator does not support them yet.

Toolchain: clang with the WebAssembly target, wasm-ld and a WASI sysroot (wasi-libc, whose libm is the one of
musl), found in WASI_SDK_PATH (wasi-sdk) or among the usual install paths (Homebrew llvm, lld and wasi-libc,
Debian packages). Without one, the simulator is skipped with a warning.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

SIZES = [128, 256, 512, 1024, 2048]
# keys of "reference_algos" in mipp_api_details.json -> LMUL suffix of the C names
LMULS = {"1": "m1", "2": "m2", "4": "m4", "8": "m8", "-2": "d2"}
SLOT = 2048  # bytes of a slot: a register of 2048 bits with LMUL 8

# __multi3 of compiler-rt (128-bit product, used by the 64-bit mulhi), which the Homebrew toolchain does not
# provide for wasm32; a library linked after this object (wasi-sdk) is not searched for it anymore
_BUILTINS_C = r"""
typedef union { __int128 all; struct { unsigned long long low, high; } s; } mipp_ti;
__int128 __multi3(__int128 a, __int128 b) {
    mipp_ti x = {.all = a}, y = {.all = b}, r;
    unsigned long long a0 = x.s.low & 0xffffffffu, a1 = x.s.low >> 32, b0 = y.s.low & 0xffffffffu, b1 = y.s.low >> 32;
    unsigned long long t = a0 * b0, w0 = t & 0xffffffffu, k = t >> 32;
    t = a1 * b0 + k;
    unsigned long long w1 = t & 0xffffffffu, w2 = t >> 32;
    t = a0 * b1 + w1;
    k = t >> 32;
    r.s.low = (t << 32) | w0;
    r.s.high = a1 * b1 + w2 + k + x.s.high * y.s.low + x.s.low * y.s.high;
    return r.all;
}
"""

# the outputs written through a pointer: a register (`regout`: `vd_scalar_int32_m1_t* vd1` of frexp) or a scalar
# (`valout`: `float32_t* s0` of argmin / argmax); the pointers to memory (`p<n>`) are not simulated
_OUT = re.compile(r"^((?:vd|vm)_scalar_\w+|\w+)\s*\*\s*(\w+)$")


def _out_type(param):
    """The type written by an output parameter of the simulator (a register or `s<n>`), None for another one."""
    m = _OUT.match(param)
    if not m or (not m.group(1).startswith(("vd_scalar_", "vm_scalar_")) and not re.fullmatch(r"s\d+", m.group(2))):
        return None
    return m.group(1)
_SIG = re.compile(r"\A\s*(?:static\s+)?(?:inline\s+)?([\w ]+?)\s+(mipp_scalar_\w+)\s*\(([^)]*)\)", re.S)


def _supports_wasm(clang):
    try:
        out = subprocess.run([clang, "--print-targets"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "wasm32" in out


def find_toolchain():
    """{"clang", "wasm_ld", "sysroot", "libdir", "rt"} of a WebAssembly toolchain, or (None, reason)."""
    wasi_sdk = os.environ.get("WASI_SDK_PATH")
    clangs, lds, sysroots = [], [], []
    if wasi_sdk:
        clangs.append(os.path.join(wasi_sdk, "bin", "clang"))
        lds.append(os.path.join(wasi_sdk, "bin", "wasm-ld"))
        sysroots.append(os.path.join(wasi_sdk, "share", "wasi-sysroot"))
    if os.environ.get("WASI_SYSROOT"):
        sysroots.append(os.environ["WASI_SYSROOT"])
    for prefix in ("/opt/homebrew/opt", "/usr/local/opt"):
        clangs.append(os.path.join(prefix, "llvm", "bin", "clang"))
        lds.append(os.path.join(prefix, "lld", "bin", "wasm-ld"))
        lds.append(os.path.join(prefix, "llvm", "bin", "wasm-ld"))
        sysroots.append(os.path.join(prefix, "wasi-libc", "share", "wasi-sysroot"))
    sysroots += ["/usr/share/wasi-sysroot", "/usr/lib/wasi-sysroot"]
    for name in ("clang", "wasm-ld"):
        found = shutil.which(name)
        if found:
            (clangs if name == "clang" else lds).append(found)
    clangs += [shutil.which(f"clang-{v}") for v in range(25, 14, -1) if shutil.which(f"clang-{v}")]
    lds += [shutil.which(f"wasm-ld-{v}") for v in range(25, 14, -1) if shutil.which(f"wasm-ld-{v}")]

    clang = next((c for c in clangs if os.path.isfile(c) and _supports_wasm(c)), None)
    if not clang:
        return None, "no clang with the WebAssembly target (set WASI_SDK_PATH to a wasi-sdk)"
    wasm_ld = next((l for l in lds if os.path.isfile(l)), None)
    if not wasm_ld:
        return None, "no wasm-ld (wasi-sdk, or the lld package)"
    for sysroot in sysroots:
        for triple in ("wasm32-wasip1", "wasm32-wasi"):
            libdir = os.path.join(sysroot, "lib", triple)
            if os.path.isfile(os.path.join(libdir, "libc.a")):
                # compiler-rt builtins when the toolchain has them (wasi-sdk)
                try:
                    rt = subprocess.run([clang, f"--target={triple}", f"--sysroot={sysroot}", "--print-libgcc-file-name"],
                                        capture_output=True, text=True, timeout=30).stdout.strip()
                except (OSError, subprocess.SubprocessError):
                    rt = ""
                return {"clang": clang, "wasm_ld": wasm_ld, "sysroot": sysroot, "triple": triple, "libdir": libdir,
                        "rt": rt if rt and os.path.isfile(rt) else None}, None
    return None, "no WASI sysroot with libc.a (wasi-sdk, or the wasi-libc package)"


def collect_functions(details):
    """{lmul key: {C name: (return type, [argument types])}} of the scalar references of mipp_api_details.json
    that the simulator supports (no pointer or array argument, a result). The outputs written through a pointer
    (a register, `*vd1` of frexp, or a scalar `s<n>`, `*s0` of argmin) are written in the slots after the arguments:
    their argument type is ("out", T)."""
    by_lmul = {k: {} for k in LMULS}
    for entry in details.values():
        for lmul, by_dt in (entry.get("reference_algos") or {}).items():
            if lmul not in by_lmul or not isinstance(by_dt, dict):
                continue
            for by_variant in by_dt.values():
                if not isinstance(by_variant, dict):
                    continue
                for code in by_variant.values():
                    m = _SIG.search(code or "")
                    if not m:
                        continue
                    ret, name, params = m.group(1).strip(), m.group(2), m.group(3)
                    params = [p.strip() for p in params.split(",") if p.strip() and p.strip() != "void"]
                    params = [("out", _out_type(p)) if _out_type(p) else p for p in params]
                    if ret == "void" or any(isinstance(p, str) and ("*" in p or "[" in p) for p in params):
                        continue
                    by_lmul[lmul][name] = (ret, [p if isinstance(p, tuple) else p.rsplit(None, 1)[0].replace("const", "").strip()
                                                 for p in params])
    return by_lmul


def wrappers_source(functions):
    """C source of the exported wrappers of `functions` ({C name: (return type, [argument types])})."""
    lines = ['#include "mipp.h"', "#include <string.h>", "#include <stdint.h>", "",
             f"static uint8_t mipp_sim_buf[{SLOT * 8}] __attribute__((aligned(64)));",
             '__attribute__((export_name("buffer"))) uint8_t *mipp_sim_buffer(void) { return mipp_sim_buf; }', ""]
    for name, (ret, args) in sorted(functions.items()):
        # the inputs in the slots 1..n, then the output scalars in the next slots, as the Explorer reads them
        # (scalar_sim.js, parseSignature and evaluate)
        n_in = sum(1 for t in args if not isinstance(t, tuple))
        call_args, k, j = [], 0, 0
        for t in args:
            if isinstance(t, tuple):
                call_args.append(f"({t[1]} *)(mipp_sim_buf + {(n_in + 1 + j) * SLOT})")
                j += 1
            else:
                call_args.append(f"*(const {t} *)(mipp_sim_buf + {(k + 1) * SLOT})")
                k += 1
        call_args = ", ".join(call_args)
        lines.append(f'__attribute__((export_name("{name}"))) void sim_{name}(void) '
                     f"{{ {ret} r = {name}({call_args}); memcpy(mipp_sim_buf, &r, sizeof r); }}")
    return "\n".join(lines) + "\n"


def build_simulator(project_root, jobs=None):
    """Writes 'docs/assets/data/sim/' from 'docs/assets/data/mipp_api_details.json' and the generated headers.
    Returns False (with a warning) when the toolchain, the headers or the explorer data are missing."""
    out_dir = os.path.join(project_root, "docs", "assets", "data", "sim")
    details_path = os.path.join(project_root, "docs", "assets", "data", "mipp_api_details.json")
    include_dir = os.path.join(project_root, "include")
    if not os.path.isfile(details_path):
        print("[MIPP DocGen] WARNING: no mipp_api_details.json (generate the 'explorer' part first): simulator skipped.")
        return False
    if not os.path.isfile(os.path.join(include_dir, "mipp.h")):
        print("[MIPP DocGen] WARNING: no generated headers (run gen_mipp_headers.py first): simulator skipped.")
        return False
    tc, reason = find_toolchain()
    if not tc:
        print(f"[MIPP DocGen] WARNING: {reason}: simulator skipped.")
        return False
    with open(details_path, encoding="utf-8") as f:
        by_lmul = collect_functions(json.load(f))

    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir)
    with tempfile.TemporaryDirectory(prefix="mipp_sim_") as tmp:
        builtins_o = os.path.join(tmp, "builtins.o")
        with open(os.path.join(tmp, "builtins.c"), "w") as f:
            f.write(_BUILTINS_C)
        subprocess.run([tc["clang"], f"--target={tc['triple']}", "-O2", "-c", "-o", builtins_o,
                        os.path.join(tmp, "builtins.c")], check=True)
        for lmul, functions in by_lmul.items():
            with open(os.path.join(tmp, f"sim_{LMULS[lmul]}.c"), "w") as f:
                f.write(wrappers_source(functions))

        def build(size_lmul):
            size, lmul = size_lmul
            suffix = LMULS[lmul]
            src, obj = os.path.join(tmp, f"sim_{suffix}.c"), os.path.join(tmp, f"sim_{size}_{suffix}.o")
            out = os.path.join(out_dir, f"scalar_{size}_{suffix}.wasm")
            subprocess.run([tc["clang"], f"--target={tc['triple']}", f"--sysroot={tc['sysroot']}", "-Os",
                            "-DMIPP_SCALAR", f"-DMIPP_SCALAR_SIZE={size}", f"-I{include_dir}",
                            "-c", "-o", obj, src], check=True)
            libs = [os.path.join(tc["libdir"], "libc.a")]
            if os.path.isfile(os.path.join(tc["libdir"], "libm.a")):
                libs.append(os.path.join(tc["libdir"], "libm.a"))
            if tc["rt"]:
                libs.append(tc["rt"])
            subprocess.run([tc["wasm_ld"], "--no-entry", "--strip-all", "--gc-sections", "-o", out, obj, builtins_o]
                           + libs, check=True)
            return os.path.getsize(out)

        work = [(size, lmul) for size in SIZES for lmul in LMULS if by_lmul[lmul]]
        with ThreadPoolExecutor(max_workers=jobs or os.cpu_count() or 4) as pool:
            sizes = list(pool.map(build, work))

    index = {"slot": SLOT, "sizes": SIZES, "lmuls": [LMULS[k] for k in LMULS if by_lmul[k]],
             "functions": sum(len(v) for v in by_lmul.values()), "libm": "musl (wasi-libc)",
             "bytes": sum(sizes)}
    with open(os.path.join(out_dir, "index.json"), "w") as f:
        json.dump(index, f, indent=1)
    print(f"[MIPP DocGen] Simulator: {index['functions']} functions, {len(work)} modules, "
          f"{index['bytes'] / 1e6:.1f} MB (toolchain: {tc['clang']}, {tc['sysroot']})")
    return True
