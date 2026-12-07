"""
Tables of the measured accuracy and speed of the math functions, for docs/user/math_accuracy.md.

They are rendered from the JSON files written by the program tests/ulp/ulp.cpp (one file per target,
tests/ulp/results/<name>.json for the accuracy, tests/ulp/results/speed/<name>.json for the speed): the
measurements are made on the machines, never during the build of the documentation.
"""
import glob
import json
import os

# Order of the columns (file stems); the other files are appended in alphabetical order
TARGET_ORDER = ["sse2", "sse42", "avx2fma", "avx512", "neon-m1-clang", "neon-m1-gcc", "armv7", "sve2", "rvv"]

ISA_LABELS = {"SSE": "SSE", "AVX": "AVX", "AVX512": "AVX-512", "NEON": "NEON", "SVE": "SVE", "RVV": "RVV",
              "SCALAR": "Scalar"}

# Rows, in this order (the functions missing from the results are skipped)
APPROX = ["exp", "expm1", "pow2", "log", "log2", "log10", "log1p", "pow", "sin", "cos", "tan", "asin", "acos",
          "atan", "atan2", "sinh", "cosh", "tanh", "asinh", "acosh", "atanh", "cbrt", "sqrt", "hypot", "erf"]
ESTIMATES = ["rcp", "rsqrt"]
EXACT = ["abs", "neg", "floor", "ceil", "trunc", "round", "roundeven", "copysign", "xorsign", "getexp", "ldexp",
         "frexp"]

# Mismatches on NaN, infinities and the sign of zero
MISMATCH_NAMES = {"nan": "NaN", "inf": "infinity", "zero_sign": "sign of zero"}


def load_results(results_dir):
    """{stem: data} of the JSON files of results_dir, in the column order."""
    runs = {}
    for path in glob.glob(os.path.join(results_dir, "*.json")):
        with open(path, "r", encoding="utf-8") as f:
            runs[os.path.splitext(os.path.basename(path))[0]] = json.load(f)
    order = [s for s in TARGET_ORDER if s in runs] + sorted(s for s in runs if s not in TARGET_ORDER)
    return [(s, runs[s]) for s in order]


def _column_title(target):
    isa = ISA_LABELS.get(target["isa"], target["isa"])
    flags = target.get("flags", "")
    if target["isa"] == "NEON" and "armv7" in flags:
        isa = "NEON ARMv7"
    if target["isa"] == "SSE" and "sse4" in flags:
        isa = "SSE4.2"
    elif target["isa"] == "SSE":
        isa = "SSE2"
    if target["isa"] == "AVX" and target.get("fma"):
        isa = "AVX2 + FMA"
    compiler = target.get("compiler", "").split(" (")[0]
    compiler = " ".join(compiler.split()[:2])
    sub = [target.get("machine", ""), compiler]
    return isa + "<br><small>" + ", ".join(s for s in sub if s and s != "unknown") + "</small>"


def _fmt(v):
    if v == 0:
        return "0"
    if v >= 100:
        return f"{v:.2g}" if v < 1e4 else f"{v:.1e}".replace("e+0", "e").replace("e+", "e")
    return f"{v:.2f}"


def _mismatches(stats, ftz):
    """Mismatches with the C library: on NaN, infinities and the sign of zero; with a subnormal input too,
    unless the target flushes the subnormals to zero (then expected, marked by z)."""
    m = dict(stats.get("mismatches", {}))
    if not ftz:
        m["subnormal_input"] = stats.get("subnormal_input", {}).get("mismatches", 0)
    return {k: n for k, n in m.items() if n}


def _mismatch_note(stats, ftz):
    m = _mismatches(stats, ftz)
    if not m:
        return ""
    names = dict(MISMATCH_NAMES, subnormal_input="with a subnormal input")
    return ' <span title="mismatches with the C library: ' + ", ".join(f"{n} {names[k]}" for k, n in m.items()) + '">⚠</span>'


def _cell(result, kind, ftz):
    if result is None:
        return "—"
    m = result["mipp"]
    libm = result.get("libm")
    if kind == "estimate":
        # the precision of the instruction of the target, given on the page of the function (an estimate may
        # also give 0 or infinity near the ends of the range: its worst case says nothing)
        return "estimate"
    # on a target that flushes the subnormals to zero, the error on the normal inputs and results, the rest
    # being marked by z; elsewhere, the error on every result
    val = m["max_ulp_normal"] if ftz else m["max_ulp"]
    text = _fmt(val)
    if ftz and (m["max_ulp"] > val or m.get("subnormal_input", {}).get("mismatches", 0)):
        text += "<sup>z</sup>"
    if libm is not None and kind == "approx":
        text += f" <small>({_fmt(libm['max_ulp_normal'] if ftz else libm['max_ulp'])})</small>"
    return text + _mismatch_note(m, ftz)


def _table(runs, dtype):
    cols = [(s, d) for s, d in runs if any(r["type"] == dtype for r in d["results"])]
    if not cols:
        return ""
    idx = {s: {r["function"]: r for r in d["results"] if r["type"] == dtype} for s, d in cols}
    ftz = {s: d["target"].get("ftz", False) for s, d in cols}
    head = "| Function | " + " | ".join(_column_title(d["target"]) for _, d in cols) + " |"
    lines = [head, "| :--- | " + " | ".join(["---:"] * len(cols)) + " |"]
    for fn in APPROX:
        if any(fn in idx[s] for s, _ in cols):
            lines.append(f"| `{fn}` | " + " | ".join(_cell(idx[s].get(fn), "approx", ftz[s]) for s, _ in cols) + " |")
    for fn in ESTIMATES:
        if any(fn in idx[s] for s, _ in cols):
            lines.append(f"| `{fn}` | " + " | ".join(_cell(idx[s].get(fn), "estimate", ftz[s]) for s, _ in cols) + " |")
    exact = [fn for fn in EXACT if any(fn in idx[s] for s, _ in cols)]
    if exact:
        ok, other = [], []
        for fn in exact:
            res = [idx[s].get(fn) for s, _ in cols]
            if all(r is None or ((r["mipp"]["max_ulp_normal"] if ftz[s] else r["mipp"]["max_ulp"]) <= 0.5
                                 and not _mismatches(r["mipp"], ftz[s])) for r, (s, _) in zip(res, cols)):
                ok.append(fn)
            else:
                other.append(fn)
        for fn in other:
            lines.append(f"| `{fn}` | " + " | ".join(_cell(idx[s].get(fn), "exact", ftz[s]) for s, _ in cols) + " |")
        if ok:
            lines.append("| " + ", ".join(f"`{fn}`" for fn in ok) + " | " +
                         " | ".join(["exact"] * len(cols)) + " |")
    return "\n".join(lines) + "\n"


def _domains(runs):
    """Sentence on the inputs tested, per target."""
    f32 = []
    f64 = []
    for _, d in runs:
        title = _column_title(d["target"]).split("<br>")[0]
        o = d.get("options", {})
        stride = o.get("f32_stride", 1)
        f32.append(f"{title}: " + ("every input" if stride == 1 else f"one input out of {stride}"))
        if any(r["type"] == "float64" for r in d["results"]):
            f64.append(f"{title}: {o.get('f64_samples', 0):,} samples, reference {d['target'].get('f64_reference', '?')}"
                       .replace(",", " "))
    return f32, f64


def render_math_accuracy(project_root):
    results_dir = os.path.join(project_root, "tests", "ulp", "results")
    runs = load_results(results_dir)
    head = "<!-- Generated by generator/gen_mipp_docs.py --only includes, from tests/ulp/results/*.json. Do not edit. -->\n\n"
    if not runs:
        return head + "*No measurement in `tests/ulp/results/`.*\n"
    f32, f64 = _domains(runs)
    out = [head]
    out.append("### `float32`\n\n")
    out.append(_table(runs, "float32"))
    out.append("\nInputs of the functions of one argument: " + "; ".join(f32) + ".\n")
    out.append("\n### `float64`\n\n")
    out.append(_table(runs, "float64"))
    out.append("\nInputs: " + "; ".join(f64) + ".\n")
    commits = sorted({d["target"].get("mipp_commit", "?") for _, d in runs})
    dates = sorted({d["target"].get("date", "?") for _, d in runs})
    out.append(f"\nMeasured on MIPP {', '.join(commits)}, {', '.join(dates)}.\n")
    return "".join(out)


# ---------------------------------------------------------------------------------------------------------------
# Speed (ulp --speed)
# ---------------------------------------------------------------------------------------------------------------

def _ratio(r):
    return "×" + (f"{r:.0f}" if r >= 100 else f"{r:.2g}")


def _ns(v):
    return f"{v:.2g}" if v < 10 else f"{v:.0f}"


def _speed_cell(result):
    """Speed-up of MIPP over the scalar loop on the C library, then, in parentheses, over the vectorized C
    library (below 1: the vectorized C library is faster); the times are in the title."""
    if result is None:
        return "—"
    mipp, libm, vec = result["mipp_ns"], result["libm_ns"], result.get("veclib_ns")
    title = f"MIPP {_ns(mipp)} ns, C library {_ns(libm)} ns"
    text = _ratio(libm / mipp)
    if vec is not None:
        title += f", vectorized C library {_ns(vec)} ns"
        text += f" <small>({_ratio(vec / mipp)})</small>"
    return f'<span title="{title} per element">{text}</span>'


def _speed_table(runs, dtype):
    cols = [(s, d) for s, d in runs if any(r["type"] == dtype for r in d["results"])]
    if not cols:
        return ""
    idx = {s: {r["function"]: r for r in d["results"] if r["type"] == dtype} for s, d in cols}
    head = "| Function | " + " | ".join(_column_title(d["target"]) for _, d in cols) + " |"
    lines = [head, "| :--- | " + " | ".join(["---:"] * len(cols)) + " |"]
    for fn in APPROX:
        if any(fn in idx[s] for s, _ in cols):
            lines.append(f"| `{fn}` | " + " | ".join(_speed_cell(idx[s].get(fn)) for s, _ in cols) + " |")
    return "\n".join(lines) + "\n"


def render_math_speed(project_root):
    runs = load_results(os.path.join(project_root, "tests", "ulp", "results", "speed"))
    head = "<!-- Generated by generator/gen_mipp_docs.py --only includes, from tests/ulp/results/speed/*.json. Do not edit. -->\n\n"
    if not runs:
        return head + "*No measurement in `tests/ulp/results/speed/`.*\n"
    out = [head]
    out.append("### `float32`\n\n")
    out.append(_speed_table(runs, "float32"))
    out.append("\n### `float64`\n\n")
    out.append(_speed_table(runs, "float64"))
    # the vectorized C library of each target, the targets with the same one grouped
    libs = {}
    for _, d in runs:
        title = _column_title(d["target"]).replace("<br><small>", " (").replace("</small>", ")")
        libs.setdefault(d.get("speed", {}).get("veclib") or "none", []).append(title)
    out.append("\nVectorized C library: " + "; ".join(f"{', '.join(t)}: {lib}" for lib, t in libs.items()) + ".\n")
    commits = sorted({d["target"].get("mipp_commit", "?") for _, d in runs})
    dates = sorted({d["target"].get("date", "?") for _, d in runs})
    out.append(f"\nMeasured on MIPP {', '.join(commits)}, {', '.join(dates)}.\n")
    return "".join(out)
