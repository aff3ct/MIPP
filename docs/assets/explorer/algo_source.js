/**
 * MIPP API Explorer - real source code of the "Algorithm" modal.
 *
 * The code shown in the modal is not rebuilt from templates: it is taken from the generated MIPP
 * headers, exported per ISA by generator/helpers_docs/algo_sources.py (assets/data/algo/<isa>.json):
 * every macro, type and function, with its preprocessor conditions and its dependencies.
 *
 * - buildFlatCode(): the self-contained C code of one function (the function and the transitive
 *   closure of what it uses, for the selected compiler flags) and a `test` function that calls it
 *   in a loop: its assembly shows that the MIPP calls compile to the bare instructions. With
 *   { verify: true }, a `main` runs it and compares with the scalar reference of MIPP.
 * - buildAbstractCode(): the same function written with the C++ Functional API (mipp::vd<T, LMUL>,
 *   mipp::add(...)), with the level of each MIPP function it calls.
 */

// Resolved from this module, whatever the base path of the site (URL is missing in some test runtimes)
const DATA_DIR = typeof URL !== "undefined" ? new URL("../data/algo/", import.meta.url).href : "";

// ---------------------------------------------------------------------------------------------
// Data loading
// ---------------------------------------------------------------------------------------------
// `onProgress(bytes)`: the decoded bytes received so far. The sizes of index.json are the decoded
// sizes, so the progress is exact even when the server compresses the files.
let loader = async (file, onProgress) => {
  const resp = await fetch(DATA_DIR + file, { cache: "no-cache" });
  if (!resp.ok) throw new Error(`Unable to load ${DATA_DIR + file}: HTTP ${resp.status}`);
  if (!onProgress || !resp.body || typeof resp.body.getReader !== "function") return resp.json();
  const reader = resp.body.getReader();
  const chunks = [];
  let received = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    received += value.length;
    onProgress(received);
  }
  const bytes = new Uint8Array(received);
  let at = 0;
  for (const c of chunks) { bytes.set(c, at); at += c.length; }
  return JSON.parse(new TextDecoder().decode(bytes));
};
/** Replaces the loader (tests outside the browser): fn(file, onProgress), onProgress is optional. */
export function setAlgoLoader(fn) { loader = fn; }

const tables = new Map(); // isa -> table (or Promise)
const received = new Map(); // isa -> bytes received while its table loads
const progressListeners = new Set();
let indexData = null;

/** Calls `fn()` whenever bytes of a table arrive. Returns the function that unsubscribes. */
export function onAlgoProgress(fn) {
  progressListeners.add(fn);
  return () => progressListeners.delete(fn);
}

async function loadTable(isa) {
  if (!tables.has(isa)) {
    const onProgress = (n) => { received.set(isa, n); progressListeners.forEach((fn) => fn()); };
    tables.set(isa, loader(`${isa}.json`, onProgress).then(
      (t) => { tables.set(isa, t); return t; },
      (err) => { tables.delete(isa); received.delete(isa); throw err; }, // tried again next time
    ));
  }
  return tables.get(isa);
}

/** The tables an ISA needs (itself and the ISAs it imports, transitively), from index.json. */
function neededTables(isa) {
  const out = [];
  const visit = (name) => {
    if (out.includes(name)) return;
    out.push(name);
    const meta = indexData && indexData.isas ? indexData.isas[name] : null;
    for (const imp of (meta && meta.imports) || []) visit(imp);
  };
  visit(isa);
  return out;
}

function tableBytes(name) {
  if (!indexData) return 0;
  const meta = name === "interface" ? indexData.interface : (indexData.isas || {})[name];
  return (meta && meta.bytes) || 0;
}

/**
 * Progress of the loading of the tables of an ISA: { tables, loaded, total } (decoded bytes), or
 * null before index.json (the sizes are not known yet).
 */
export function algoLoadProgress(isa) {
  if (!indexData) return null;
  const names = neededTables(isa);
  let loaded = 0;
  let total = 0;
  for (const name of names) {
    const size = tableBytes(name);
    const t = tables.get(name);
    total += size;
    loaded += t && !(t instanceof Promise) ? size : Math.min(size, received.get(name) || 0);
  }
  return { tables: names, loaded, total };
}

/** Loads the table of an ISA and of the ISAs it imports. Resolves to the ordered list of tables. */
export async function loadAlgoSources(isa) {
  if (!indexData) indexData = await loader("index.json");
  // all the tables at once (the order of the list is set below); a failure is reported by `visit`
  for (const name of neededTables(isa)) loadTable(name).catch(() => {});
  const order = [];
  const visit = async (name) => {
    if (order.some((t) => t.isa === name)) return;
    const t = await loadTable(name);
    order.push(t);
    for (const imp of t.imports || []) await visit(imp);
  };
  await visit(isa);
  return order;
}

/** The tables already loaded for an ISA, or null (synchronous access for the renderer). */
export function getLoadedSources(isa) {
  if (!indexData) return null;
  const order = [];
  const visit = (name) => {
    if (order.some((t) => t.isa === name)) return true;
    const t = tables.get(name);
    if (!t || t instanceof Promise) return false;
    order.push(t);
    return (t.imports || []).every(visit);
  };
  return visit(isa) ? order : null;
}

// ---------------------------------------------------------------------------------------------
// Preprocessor (conditions only: macros are not expanded in the shown code)
// ---------------------------------------------------------------------------------------------
function tokenize(expr) {
  const re = /\s*(defined|[A-Za-z_]\w*|0[xX][0-9a-fA-F]+|\d+[uUlL]*|&&|\|\||==|!=|>=|<=|<<|>>|[()!<>+\-*\/%])/y;
  const out = [];
  let m;
  re.lastIndex = 0;
  while (re.lastIndex < expr.length && (m = re.exec(expr))) out.push(m[1]);
  return out;
}

/** Evaluates a #if expression. `macros`: Map name -> value (string), undefined names are 0. */
export function evalCondition(expr, macros, depth = 0) {
  const toks = tokenize(String(expr));
  let i = 0;
  const peek = () => toks[i];
  const next = () => toks[i++];
  const valueOf = (name) => {
    if (!macros.has(name)) return 0;
    const v = String(macros.get(name)).trim();
    if (v === "") return 1;
    if (depth > 8) return 0;
    return evalCondition(v, macros, depth + 1);
  };
  const primary = () => {
    const t = next();
    if (t === "(") { const v = or(); next(); return v; }
    if (t === "!") return primary() ? 0 : 1;
    if (t === "-") return -primary();
    if (t === "defined") {
      let name = next();
      if (name === "(") { name = next(); next(); }
      return macros.has(name) ? 1 : 0;
    }
    if (t === undefined) return 0;
    if (/^\d/.test(t)) return parseInt(t, /^0[xX]/.test(t) ? 16 : 10);
    return valueOf(t);
  };
  const mul = () => { let v = primary(); while (["*", "/", "%"].includes(peek())) { const o = next(); const r = primary(); v = o === "*" ? v * r : o === "/" ? (r ? Math.trunc(v / r) : 0) : (r ? v % r : 0); } return v; };
  const add = () => { let v = mul(); while (["+", "-"].includes(peek())) { const o = next(); const r = mul(); v = o === "+" ? v + r : v - r; } return v; };
  const shift = () => { let v = add(); while (["<<", ">>"].includes(peek())) { const o = next(); const r = add(); v = o === "<<" ? v << r : v >> r; } return v; };
  const rel = () => { let v = shift(); while (["<", ">", "<=", ">="].includes(peek())) { const o = next(); const r = shift(); v = (o === "<" ? v < r : o === ">" ? v > r : o === "<=" ? v <= r : v >= r) ? 1 : 0; } return v; };
  const eq = () => { let v = rel(); while (["==", "!="].includes(peek())) { const o = next(); const r = rel(); v = (o === "==" ? v === r : v !== r) ? 1 : 0; } return v; };
  const and = () => { let v = eq(); while (peek() === "&&") { next(); const r = eq(); v = v && r ? 1 : 0; } return v; };
  const or = () => { let v = and(); while (peek() === "||") { next(); const r = and(); v = v || r ? 1 : 0; } return v; };
  return or();
}

/**
 * Keeps the lines of the active branches of `text` (#if / #ifdef / #ifndef / #elif / #else / #endif),
 * applies the #define / #undef of the active branches to `macros` and drops #error lines.
 */
export function preprocess(text, macros, { keepDefines = true } = {}) {
  const out = [];
  const stack = []; // { active, taken, parentActive }
  const isActive = () => stack.every((s) => s.active);
  const lines = text.split("\n");
  for (let k = 0; k < lines.length; k++) {
    let line = lines[k];
    const m = line.match(/^\s*#\s*(\w+)\s*(.*)$/);
    if (!m) { if (isActive()) out.push(line); continue; }
    const [, kw, rest0] = m;
    const rest = rest0.replace(/\/\/.*$/, "").replace(/\/\*.*?\*\//g, "").trim();
    if (kw === "if" || kw === "ifdef" || kw === "ifndef") {
      const parent = isActive();
      const c = kw === "if" ? evalCondition(rest, macros) : (kw === "ifdef" ? macros.has(rest) : !macros.has(rest));
      stack.push({ active: parent && !!c, taken: !!c, parent });
    } else if (kw === "elif") {
      const s = stack[stack.length - 1];
      const c = !s.taken && evalCondition(rest, macros);
      s.active = s.parent && !!c;
      s.taken = s.taken || !!c;
    } else if (kw === "else") {
      const s = stack[stack.length - 1];
      s.active = s.parent && !s.taken;
      s.taken = true;
    } else if (kw === "endif") {
      stack.pop();
    } else if (!isActive()) {
      continue;
    } else if (kw === "define") {
      let full = line;
      while (full.endsWith("\\") && k + 1 < lines.length) full += "\n" + lines[++k];
      const d = full.match(/^\s*#\s*define\s+(\w+)(\([^)]*\))?\s*([\s\S]*)$/);
      if (d && !d[2]) macros.set(d[1], d[3].replace(/\\\n/g, " ").replace(/\/\/.*$/, "").trim());
      else if (d) macros.set(d[1], "1");
      if (keepDefines) out.push(full);
    } else if (kw === "undef") {
      macros.delete(rest);
    } else if (kw === "error" || kw === "warning") {
      continue;
    } else {
      out.push(line);
    }
  }
  return out.join("\n");
}

// ---------------------------------------------------------------------------------------------
// Predefined macros of a target (what the compiler defines for the selected flags)
// ---------------------------------------------------------------------------------------------
const X86_CHAIN = ["__SSE__", "__SSE2__", "__SSE3__", "__SSSE3__", "__SSE4_1__", "__SSE4_2__", "__AVX__", "__AVX2__"];
const X86_FLAGS = {
  "-msse": 0, "-msse2": 1, "-msse3": 2, "-mssse3": 3, "-msse4.1": 4, "-msse4.2": 5, "-mavx": 6, "-mavx2": 7,
};

/**
 * Macros defined by the compiler for `options` (e.g. "-O3 -mavx2 -mfma") and the MIPP macros
 * derived from them (MIPP_AVX, MIPP_BW, ...). `overrides`: {define: bool} for the features that
 * have no compiler flag (e.g. __ARM_FEATURE_DIRECTED_ROUNDING).
 */
export function targetMacros(isa, options, simdWidth = 256, overrides = {}) {
  const m = new Map();
  const toks = String(options || "").split(/\s+/).filter(Boolean);
  const arch = (toks.find((t) => t.startsWith("-march=")) || "").slice(7);
  const set = (k, v = "1") => m.set(k, String(v));
  if (["sse", "avx", "avx512"].includes(isa) || (isa === "scalar" && !arch.startsWith("arm") && !arch.startsWith("rv"))) {
    set("__x86_64__"); set("__SSE__"); set("__SSE2__");
    let level = 1;
    for (const t of toks) {
      if (X86_FLAGS[t] !== undefined) level = Math.max(level, X86_FLAGS[t]);
      if (t.startsWith("-mavx512")) level = Math.max(level, 7);
      if (t === "-mfma" || t.startsWith("-mavx512")) set("__FMA__");
      if (t === "-mfma") level = Math.max(level, 6); // FMA3 is VEX-encoded: the compiler enables AVX
      const a5 = t.match(/^-mavx512(\w+)$/);
      if (a5) { set("__AVX512F__"); set(`__AVX512${a5[1].toUpperCase()}__`); }
      if (/^-mavx512vbmi2?$/.test(t)) set("__AVX512BW__"); // VBMI and VBMI2 enable BW
      if (t === "-mavxvnni") { set("__AVXVNNI__"); level = Math.max(level, 7); } // VEX encoded: implies AVX2
      if (t === "-mavxvnniint8") { set("__AVXVNNIINT8__"); level = Math.max(level, 7); }
      if (t === "-mavxvnniint16") { set("__AVXVNNIINT16__"); level = Math.max(level, 7); }
      if (t === "-mavx10.2") { // AVX10.2 includes AVX-512 F, BW, DQ, VL and VNNI (as GCC and Clang define them)
        ["__AVX10_2__", "__AVX512F__", "__AVX512BW__", "__AVX512DQ__", "__AVX512VL__", "__AVX512VNNI__"].forEach((k) => set(k));
        set("__FMA__"); level = Math.max(level, 7);
      }
    }
    for (let k = 0; k <= level; k++) set(X86_CHAIN[k]);
  } else if (isa === "neon" || isa === "sve") {
    if (arch.startsWith("armv7")) {
      if (toks.some((t) => t.startsWith("-mfpu=neon"))) { set("__ARM_NEON"); set("__ARM_NEON__"); }
      if (toks.some((t) => t === "-mfpu=neon-vfpv4")) set("__ARM_FEATURE_FMA");
    } else {
      set("__aarch64__"); set("__ARM_NEON"); set("__ARM_FEATURE_FMA"); set("__ARM_FEATURE_DIRECTED_ROUNDING");
      // complex number instructions (FCMLA, FCADD): Armv8.3-A and later
      const v = arch.match(/^armv(\d+)(?:\.(\d+))?/);
      if (v && (Number(v[1]) > 8 || Number(v[2] || 0) >= 3)) set("__ARM_FEATURE_COMPLEX");
      // dot product (SDOT, UDOT): +dotprod, mandatory from Armv8.4-A
      if (/\+dotprod/.test(arch) || (v && (Number(v[1]) > 8 || Number(v[2] || 0) >= 4))) set("__ARM_FEATURE_DOTPROD");
    }
    if (/\+sve/.test(arch)) {
      set("__ARM_FEATURE_SVE");
      const bits = toks.find((t) => t.startsWith("-msve-vector-bits="));
      set("__ARM_FEATURE_SVE_BITS", bits ? bits.split("=")[1] : simdWidth);
    }
    if (/\+sve2/.test(arch)) set("__ARM_FEATURE_SVE2");
  } else if (isa === "rvv") {
    set("__riscv"); set("__riscv_vector"); set("__riscv_v_intrinsic", "12000");
    const zvl = arch.match(/zvl(\d+)b/);
    set("__riscv_v_fixed_vlen", zvl ? zvl[1] : simdWidth);
    set("__riscv_v_elen", "64"); set("__riscv_v_elen_fp", "64");
    if (/_zvbb/.test(arch)) set("__riscv_zvbb"); // vector bit-manipulation: vrev8, vclz, vcpop...
    set("__clang__"); // the compiler of the Explorer for RVV is Clang (rvv_explorer.json)
  }
  for (const t of toks) {
    const d = t.match(/^-D(\w+)(?:=(.*))?$/);
    if (d) set(d[1], d[2] !== undefined ? d[2] : "1");
  }
  // RVV half-vectors (d2): the representation chosen with -D, else the hardware one, the default of
  // rvv/c/common.h (every d2 function is under one of these macros)
  const rvvLdiv = ["MIPP_RVV_LDIV_HW", "MIPP_RVV_LDIV_VL", "MIPP_RVV_LDIV_HYBRID"];
  if (isa === "rvv" && !rvvLdiv.some((k) => m.has(k))) set("MIPP_RVV_LDIV_HW");
  // defined by GCC and clang at any optimization level but -O0: guards the dispatch of the
  // immediate versions (see the views of applyImm)
  if (toks.some((t) => /^-O([1-9sgz]|fast)$/.test(t))) set("__OPTIMIZE__");
  // Features switched off that have no compiler flag (NEON directed rounding, ...). On x86
  // every macro comes from the flags: a flag that is off defines nothing, and what another
  // flag implies stays (-mavx512vl defines __FMA__ and __AVX2__ whatever the FMA and AVX2 flags)
  const x86 = ["sse", "avx", "avx512"].includes(isa);
  for (const [k, v] of Object.entries(x86 ? {} : (overrides || {}))) {
    if (!k.startsWith("__")) continue;
    if (v === false) m.delete(k);
  }
  // MIPP selection logic (public C interface): MIPP_AVX, MIPP_BW, MIPP_64BIT, ...
  if (indexData && indexData.selection) preprocess(indexData.selection, m, { keepDefines: false });
  return m;
}

// ---------------------------------------------------------------------------------------------
// Symbol resolution and closure
// ---------------------------------------------------------------------------------------------
function resolve(name, sources, macros) {
  for (const t of sources) {
    const variants = t.symbols[name];
    if (!variants) continue;
    for (const v of variants) {
      if (v.cond.every((c) => evalCondition(c, macros))) return { name, table: t.isa, ...v };
    }
  }
  return null;
}

/** Symbols needed by `roots`, dependencies first. Missing names are returned apart. */
export function closure(roots, sources, macros) {
  const order = [];
  const state = new Map(); // name -> 1 (visiting) | 2 (done)
  const missing = new Set();
  const cyclic = new Set();
  const visit = (name) => {
    const st = state.get(name);
    if (st === 2) return;
    if (st === 1) { cyclic.add(name); return; }
    const sym = resolve(name, sources, macros);
    if (!sym) {
      if (!macros.has(name)) missing.add(name); // e.g. MIPP_SCALAR_SIZE, given by -DMIPP_SCALAR_SIZE=...
      state.set(name, 2);
      return;
    }
    state.set(name, 1);
    let deps = sym.deps || [];
    if (sym.kind !== "macro" && (/^\s*#/m.test(sym.code) || (macros.imm && sym.kind === "func"))) {
      // nested #if in a body: only the dependencies of the active branches (and of the view of
      // the immediate dispatch, which also passes the constant on to the functions it calls)
      sym.clean = cleanCode(sym, macros);
      const used = new Set(sym.clean.replace(/\/\/[^\n]*/g, "").match(/[A-Za-z_]\w*/g) || []);
      deps = deps.filter((d) => used.has(d));
    }
    for (const d of deps) visit(d);
    state.set(name, 2);
    order.push(sym);
  };
  roots.forEach(visit);
  return { order, missing: [...missing], cyclic: [...cyclic] };
}

const LEVEL_RE = /\/\/\s*Level\s+(\d)\s*\(([^)]*)\)/;
const LEVEL_NAMES = ["Level 0 (Native Hardware)", "Level 1 (Dedicated Emulation)", "Level 2 (Generic Emulation)", "Level 3 (Scalar Fallback)"];

export function levelOf(code) {
  const m = String(code || "").match(LEVEL_RE);
  return m ? { level: Number(m[1]), label: m[2] } : null;
}

/** Level of a body by its kind (sourceOf): the wrappers have none, they take the level of what they call. */
const KIND_LEVEL = { native: 0, dedicated: 1, composition: 2, fallback: 3, scalar: 0, lanewise: null, wrapper: null };

/**
 * Effective level of a function for the selected flags: the highest level among its own body and
 * the functions it calls (recursively), computed from the code that is really used. The `// Level N`
 * comments of the headers are not used for this: they give the level of the body itself in each branch
 * of the conditions (a composition is Level 2 even when a function it calls is a scalar fallback, and
 * an LMUL wrapper has none).
 */
export function effectiveLevel(rootName, sources, macros, memo = new Map()) {
  if (memo.has(rootName)) return memo.get(rootName);
  memo.set(rootName, 0); // recursion guard
  const sym = resolve(rootName, sources, macros);
  if (!sym || sym.kind !== "func") { memo.set(rootName, 0); return 0; }
  const code = cleanCode(sym, macros);
  const p = String(rootName).match(/_(maskm|maskz|masks)_(?:m\d|d2)$/);
  const src = sourceOf(code, sym.table, p ? p[1] : "unmasked");
  const own = src.level !== undefined ? src.level : KIND_LEVEL[src.kind];
  let lv = own === null || own === undefined ? 0 : own;
  if (sym.table !== "scalar" || rootName.startsWith("mipp_scalar_")) {
    const body = code.split("{").slice(1).join("{").replace(/\/\/[^\n]*/g, "");
    for (const d of sym.deps || []) {
      if (!new RegExp(`\\b${d}\\s*\\(`).test(body)) continue;
      const ds = resolve(d, sources, macros);
      if (!ds || ds.kind !== "func") continue;
      // the scalar code called by a fallback does not lower or raise it: the fallback is Level 3
      if (ds.table === "scalar" && !rootName.startsWith("mipp_scalar_")) continue;
      lv = Math.max(lv, effectiveLevel(d, sources, macros, memo));
    }
  }
  memo.set(rootName, lv);
  return lv;
}

// ---------------------------------------------------------------------------------------------
// Names
// ---------------------------------------------------------------------------------------------
/** Suffix of the variant `mask` ("unmasked", "maskm", "maskz" or "masks") in a C name: "", "_maskm", "_maskz", "_masks". */
export function variantSuffix(mask) { return mask && mask !== "unmasked" ? `_${mask}` : ""; }
export function lmulSuffix(lmul) {
  const l = String(lmul);
  return l === "-2" || l === "0.5" ? "d2" : `m${Number(l) || 1}`;
}
/** C name of a function: mipp_<isa>_<func>_<dt(s)>[_<variant>]_<lmul>. */
export function cFunctionName(isa, func, dt, mask, lmul) {
  return `mipp_${isa}_${func}_${dt.replace(/\s*,\s*/g, "_")}${variantSuffix(mask)}_${lmulSuffix(lmul)}`;
}

const C_TYPES = {
  float64: "float64_t", float32: "float32_t", int64: "int64_t", int32: "int32_t", int16: "int16_t", int8: "int8_t",
  uint64: "uint64_t", uint32: "uint32_t", uint16: "uint16_t", uint8: "uint8_t",
};
const REG_TYPE_RE = /^(vd|vm)_(\w+?)_(float64|float32|u?int64|u?int32|u?int16|u?int8)(?:_(m\d|d2))?_t$/;

/** {kind: vd|vm, isa, dt, lmul} of a register type name, following the typedef aliases. */
function regInfo(typeName) {
  const m = String(typeName).match(REG_TYPE_RE);
  if (!m) return null;
  return { kind: m[1], isa: m[2], dt: m[3], lsuf: m[4] || "m1" };
}

function parseSignature(code) {
  const head = code.split("{")[0].replace(/\/\/[^\n]*/g, "").replace(/\s+/g, " ").trim();
  // `static inline`, or `static MIPP_FORCE_INLINE` (the functions with an immediate version)
  const m = head.match(/^(?:static\s+)?(?:(?:inline|MIPP_FORCE_INLINE)\s+)?(.+?)\s*\b(\w+)\s*\((.*)\)$/);
  if (!m) return null;
  const params = m[3].trim() && m[3].trim() !== "void" ? m[3].split(",").map((p) => {
    const s = p.trim();
    const arr = s.match(/^(.*?)(\w+)\s*\[([^\]]*)\]$/);
    if (arr) return { type: arr[1].replace(/\bconst\b/, "").trim(), name: arr[2], isConst: /\bconst\b/.test(s), isArray: true, arrayLen: arr[3], isPtr: true };
    const pm = s.match(/^(.*?)(\w+)$/);
    const type = pm[1].trim();
    return { type: type.replace(/\bconst\b/g, "").replace(/\s+/g, " ").trim(), name: pm[2], isConst: /\bconst\b/.test(type), isPtr: type.includes("*") };
  }) : [];
  return { ret: m[1].replace(/\bconst\b/, "").trim(), name: m[2], params };
}

// ---------------------------------------------------------------------------------------------
// Flat C code
// ---------------------------------------------------------------------------------------------
/**
 * Code of a symbol for the selected flags, with the `// Level N (...)` comment of a function set to
 * its effective level for these flags (the headers give the level of the body itself, see effectiveLevel()).
 */
function shownCode(sym, sources, macros, memo) {
  const code = cleanCode(sym, macros);
  if (sym.kind !== "func" || !LEVEL_RE.test(code)) return code;
  if (sym.table === "scalar" && !sym.name.startsWith("mipp_scalar_")) return code;
  const lv = effectiveLevel(sym.name, sources, macros, memo);
  return code.replace(/\/\/\s*Level\s+\d\s*\([^)]*\)/, `// ${LEVEL_NAMES[lv]}`);
}

function cleanCode(sym, macros) {
  if (sym.kind === "macro") return sym.code.replace(/^\s+#/, "#");
  if (sym.clean !== undefined) return sym.clean;
  // nested conditions of the function bodies (e.g. #if defined(MIPP_AVX512) in a scalar fallback)
  const code = preprocess(sym.code, new Map(macros), { keepDefines: true });
  return macros.imm && sym.kind === "func" ? applyImm(sym.name, code, macros.imm) : code;
}

// ---------------------------------------------------------------------------------------------
// Immediate versions (`"imm"` of the registry, generator/helpers_headers/codegen/imm.py)
// ---------------------------------------------------------------------------------------------
// The integer parameter of these functions is a variable or a value known at compile time, an
// immediate. Their body starts with a block used in the second case:
//
//     if (__builtin_constant_p(s0)) { // immediate when s0 is a constant: vpalignr
//         switch (s0) { case 0: {...} case 1: {...} ... default: break; }
//     }
//
// (a switch of immediate bodies for the LMUL 1 functions; for the LMUL above, a body that
// calls the LMUL 1 function on the registers two by two). The dynamic body follows. Three
// views of such a function (cfg.imm.mode):
//   - "var" (default): the parameter is a variable, the dynamic body (the block reduced to
//     one comment line);
//   - "const": the parameter is the immediate cfg.imm.value, the body selected for it, alone;
//   - "dispatch": the code of the headers, with the whole block.

/** View of the immediate argument for a build: null for a function without one. */
function immState(cfg, rootName, sources, macros) {
  const im = cfg.imm;
  if (!im || !im.arg) return null;
  const mode = im.mode === "const" || im.mode === "dispatch" ? im.mode : "var";
  // constant received by each function: the root, then the functions it passes its argument to
  return { arg: im.arg, mode, sources, macros, consts: new Map(mode === "const" ? [[rootName, Number(im.value) || 0]] : []) };
}

/** `const <type> name = expr;` declarations of a function body: name -> expr. */
function localConsts(code) {
  const out = new Map();
  const re = /^\s*const\s+[\w\s]+?\b(\w+)\s*=\s*([^;]+);/gm;
  let m;
  while ((m = re.exec(code)) !== null) out.set(m[1], m[2]);
  return out;
}

/**
 * Value of an integer C expression made of numbers, sizeof of the element types, integer casts,
 * `?:`, the constants of the headers (MIPP_AVX_N_FLOAT32...) and `locals` (name -> expression):
 * what a function passes on when its parameter is an immediate (`N - s0`). NaN when it cannot
 * be computed.
 */
function evalIntExpr(expr, locals, sources, macros, depth = 0) {
  if (depth > 10) return NaN;
  let e = String(expr).replace(/\/\/[^\n]*/g, "");
  e = e.replace(/\bsizeof\s*\(\s*(\w+)\s*\)/g, (all, t) => {
    const dt = Object.keys(C_TYPES).find((k) => C_TYPES[k] === t);
    return dt ? String(BITS(dt) / 8) : all;
  });
  e = e.replace(/\(\s*(?:const\s+)?(?:u?int(?:8|16|32|64)_t|size_t|int|unsigned|long)\s*\)/g, "");
  let changed = false;
  e = e.replace(/\b[A-Za-z_]\w*\b/g, (id) => {
    let v = locals.has(id) ? locals.get(id) : null;
    if (v === null) {
      const sym = resolve(id, sources, macros);
      const d = sym && sym.kind === "macro" ? sym.code.match(/^\s*#\s*define\s+\w+[ \t]+([^\n]*)/) : null;
      if (d) v = d[1].replace(/\/\/.*$/, "").replace(/\/\*.*?\*\//g, "").trim();
    }
    if (v === null || v === "") return id;
    changed = true;
    return `(${v})`;
  });
  if (/[A-Za-z_]/.test(e.replace(/\b0[xX][0-9a-fA-F]+\b/g, ""))) return changed ? evalIntExpr(e, locals, sources, macros, depth + 1) : NaN;
  // numbers and operators only: the parentheses from the innermost, each one a `c ? a : b`
  // or a plain expression
  const ternary = (s) => {
    const q = s.indexOf("?");
    if (q < 0) return evalCondition(s, new Map());
    let nest = 0, colon = -1;
    for (let i = q + 1; i < s.length; i++) {
      if (s[i] === "?") nest++;
      else if (s[i] === ":") { if (nest === 0) { colon = i; break; } nest--; }
    }
    if (colon < 0) return NaN;
    return evalCondition(s.slice(0, q), new Map()) ? ternary(s.slice(q + 1, colon)) : ternary(s.slice(colon + 1));
  };
  for (let guard = 0; guard < 64 && /\([^()]*\)/.test(e); guard++) {
    e = e.replace(/\(([^()]*)\)/, (all, inner) => {
      const x = ternary(inner);
      return Number.isFinite(x) ? ` ${x} ` : " NaN "; // a negative value stays a unary minus
    });
    if (/NaN/.test(e)) return NaN;
  }
  const v = ternary(e);
  return Number.isFinite(v) ? Math.trunc(v) : NaN;
}

/**
 * Constant received by a function called with `argExpr` when the parameter `imm.arg` of the
 * caller (whose code is `code`) is the immediate `k`: `k` when the parameter is passed as it
 * is, the value of the expression otherwise (`N - s0`), NaN when it cannot be computed.
 */
function passedImm(argExpr, k, code, imm) {
  if (argExpr === imm.arg) return k;
  const locals = localConsts(code);
  locals.set(imm.arg, String(k));
  return evalIntExpr(argExpr, locals, imm.sources, imm.macros);
}

/** The block of a function body: { start, end, arg, instr, cases: Map(value -> lines) | null, body }. */
function parseImmBlock(code) {
  const lines = code.split("\n");
  const start = lines.findIndex((l) => /^\tif \(__builtin_constant_p\(\w+\)\) \{/.test(l));
  if (start < 0) return null;
  const head = lines[start].match(/^\tif \(__builtin_constant_p\((\w+)\)\) \{\s*(?:\/\/\s*(.*))?$/);
  let end = start + 1;
  while (end < lines.length && lines[end] !== "\t}") end++;
  if (!head || end >= lines.length) return null;
  const inner = lines.slice(start + 1, end);
  let cases = null;
  if (inner.some((l) => /^\t\tswitch \(/.test(l))) {
    cases = new Map();
    let cur = null;
    for (const l of inner) {
      const c = l.match(/^\t\tcase (-?\d+): \{$/);
      if (c) { cur = []; cases.set(Number(c[1]), cur); continue; }
      if (l === "\t\t}") { cur = null; continue; } // end of a case, or of the switch
      if (cur) cur.push(l.replace(/^\t\t/, ""));
    }
  }
  const instr = head[2] ? head[2].replace(/^.*constant:\s*/, "") : "";
  return { lines, start, end, arg: head[1], instr, cases, body: cases ? null : inner.map((l) => l.replace(/^\t/, "")) };
}

/** Top-level arguments of the call that starts at the `(` of index `open`. */
function callArgsAt(code, open) {
  const args = [];
  let depth = 0, cur = "";
  for (let i = open; i < code.length; i++) {
    const ch = code[i];
    if (ch === "(") { if (depth++ > 0) cur += ch; continue; }
    if (ch === ")") { if (--depth === 0) { args.push(cur.trim()); return args; } cur += ch; continue; }
    if (ch === "," && depth === 1) { args.push(cur.trim()); cur = ""; continue; }
    cur += ch;
  }
  return args;
}

/** Code of the function `name` in the view `imm` of its immediate block. */
function applyImm(name, code, imm) {
  const b = parseImmBlock(code);
  const k = imm.consts.get(name);
  let out = code;
  if (b && imm.mode !== "dispatch") {
    const L = b.lines;
    const selected = k === undefined ? null : (b.cases ? b.cases.get(k) : b.body);
    if (selected) {
      const what = b.cases ? `body of this value${b.instr ? ` (${b.instr})` : ""}` : "the LMUL 1 function on the registers two by two";
      out = L.slice(0, b.start).concat([`\t// ${b.arg} = ${k} (immediate): ${what}`], selected, ["}"]).join("\n");
    } else {
      const note = k !== undefined
        ? `${b.arg} = ${k} (immediate): no body for this value, the dynamic body`
        : (b.cases
          ? `${b.arg} immediate: one of ${b.cases.size} bodies${b.instr ? ` (${b.instr})` : ""}, selected at compile time`
          : `${b.arg} immediate: the LMUL 1 function on the registers two by two, selected at compile time`);
      out = L.slice(0, b.start).concat([`\t// ${note}`], L.slice(b.end + 1)).join("\n");
    }
  }
  if (k !== undefined) {
    // the functions that receive the parameter receive a constant too: the same one, or the
    // value of the expression it is part of (slideup calls slide with N - s0)
    const call = /\b(mipp_\w+)\s*\(/g;
    const body = out.slice(out.indexOf("{") + 1);
    const uses = new RegExp(`\\b${imm.arg}\\b`);
    let m;
    while ((m = call.exec(body)) !== null) {
      const args = callArgsAt(body, m.index + m[0].length - 1);
      const last = args.length ? args[args.length - 1] : "";
      if (!uses.test(last) || /\bmipp_\w+\s*\(/.test(last) || imm.consts.has(m[1])) continue;
      const v = passedImm(last, k, body, imm);
      if (Number.isFinite(v)) imm.consts.set(m[1], v);
    }
  }
  return out;
}

/**
 * Constants the selector of the Algorithm modal can offer for `cfg`: the values of the immediate
 * bodies of the function (or of the function it passes its argument to), `null` when every value
 * of the range is accepted (body of a constant without a switch), `undefined` when the function
 * has no code of its own for a constant with these flags.
 */
export function immChoices(sources, cfg) {
  if (!cfg.imm || !cfg.imm.arg) return undefined;
  const macros = targetMacros(cfg.isa, cfg.options, cfg.simdWidth, cfg.overrides);
  const arg = cfg.imm.arg;
  const seen = new Set();
  const look = (name, depth) => {
    if (seen.has(name) || depth > 4) return undefined;
    seen.add(name);
    const sym = resolve(name, sources, macros);
    if (!sym || sym.kind !== "func") return undefined;
    const code = preprocess(sym.code, new Map(macros), { keepDefines: true });
    const b = parseImmBlock(code);
    if (b) return b.cases ? { values: [...b.cases.keys()].sort((x, y) => x - y), instr: b.instr } : { values: null, instr: "" };
    const call = /\b(mipp_\w+)\s*\(/g;
    const body = code.slice(code.indexOf("{") + 1);
    const uses = new RegExp(`\\b${arg}\\b`);
    let m;
    while ((m = call.exec(body)) !== null) {
      const args = callArgsAt(body, m.index + m[0].length - 1);
      const last = args.length ? args[args.length - 1] : "";
      if (!uses.test(last) || /\bmipp_\w+\s*\(/.test(last)) continue;
      const r = look(m[1], depth + 1);
      // passed through an expression (N - s0): the values are the ones of the range
      if (r) return last === arg ? r : { values: null, instr: r.instr };
    }
    return undefined;
  };
  return look(cFunctionName(cfg.isa, cfg.func, cfg.dt, cfg.mask, cfg.lmul), 0);
}

function parseDomain(entry, dt, mask) {
  const specs = entry.test_specs && entry.test_specs.variants;
  const v = specs && (specs[mask] || specs.unmasked);
  const key = dt.replace(/\s+/g, "");
  const row = v && Array.isArray(v.rows)
    ? (v.rows.find((r) => String(r.datatype).replace(/\s+/g, "") === key)
      || v.rows.find((r) => String(r.datatype).startsWith(key.split(",")[0])))
    : null;
  // bounds of the first input in the test (default branch), null when the whole range of the type is used
  const range = row && Array.isArray(row.ranges) ? row.ranges[0] : null;
  let lo = range ? Number(range[0]) : null, hi = range ? Number(range[1]) : null;
  // a conversion to an unsigned type is undefined in C for negative values
  const [from, to] = key.split(",");
  if (to && to.startsWith("u") && from.startsWith("float")) { lo = Math.max(lo === null ? 0 : lo, 0); hi = hi === null ? 100 : hi; }
  return {
    lo, hi,
    exact: !row || row.exact !== false,
    maskPattern: (v && v.mask_pattern) || "uniform_bool",
  };
}

const IS_FLOAT = (dt) => dt.startsWith("float");
const BITS = (dt) => Number(dt.match(/\d+/)[0]);

function valueLiteral(dt, i, dom, salt) {
  // deterministic values in the test domain of the function
  const frac = ((i * 0.6180339887 + salt * 0.3819660113) % 1 + 1) % 1;
  if (IS_FLOAT(dt)) {
    const lo = dom.lo !== null ? dom.lo : -8, hi = dom.hi !== null ? dom.hi : 8;
    const v = Math.round((lo + (hi - lo) * frac) * 1000) / 1000;
    const s = String(v).includes(".") || String(v).includes("e") ? String(v) : `${v}.0`;
    return dt === "float32" ? `${s}f` : s;
  }
  const unsigned = dt.startsWith("u");
  const bits = BITS(dt);
  let lo = dom.lo !== null ? dom.lo : (unsigned ? 0 : -100), hi = dom.hi !== null ? dom.hi : 100;
  if (bits === 8) { lo = Math.max(lo, unsigned ? 0 : -100); hi = Math.min(hi, unsigned ? 200 : 100); }
  return String(Math.round(lo + (hi - lo) * frac));
}

function printfOf(dt) {
  if (IS_FLOAT(dt)) return { fmt: "%g", cast: "(double)" };
  if (dt.startsWith("u")) return { fmt: "%llu", cast: "(unsigned long long)" };
  return { fmt: "%lld", cast: "(long long)" };
}

/**
 * Self-contained C code of one function of MIPP: the function and everything it uses, then a
 * `test` function that calls it in a loop (its assembly shows the inlining).
 * cfg: { isa, func, dt, mask, lmul, options, simdWidth, overrides, compilerLabel }
 * opts.verify: also emit a `main` that runs `test` once and compares the result with the scalar
 * reference of MIPP (the "Run" link of the modal and the automatic checks).
 * Returns { code, missing, rootFound, level, effectiveLevel, rootName }.
 */
export function buildFlatCode(entry, sources, cfg, opts = {}) {
  const verify = Boolean(opts.verify);
  const { isa, func, dt, mask, lmul } = cfg;
  const macros = targetMacros(isa, cfg.options, cfg.simdWidth, cfg.overrides);
  const rootName = cFunctionName(isa, func, dt, mask, lmul);
  macros.imm = immState(cfg, rootName, sources, macros);
  // with a constant, `test` passes it: the argument is not one of its parameters
  const immConst = macros.imm && macros.imm.mode === "const" ? macros.imm.consts.get(rootName) : undefined;
  const isImmParam = (p) => immConst !== undefined && p.name === macros.imm.arg && !p.isPtr && !regInfo(p.type);
  const root = resolve(rootName, sources, macros);
  if (!root) {
    return { code: `// ${rootName} is not defined for these compiler flags.\n`, missing: [rootName], rootFound: false };
  }
  const sig = parseSignature(root.code);
  const withRef = isa !== "scalar";
  const refName = withRef ? rootName.replace(`mipp_${isa}_`, "mipp_scalar_") : null;
  const refSym = refName ? resolve(refName, sources, macros) : null;

  // main() needs set_k for the mask parameters
  const helperRoots = [];
  for (const p of sig.params) {
    const ri = regInfo(p.type);
    if (ri && ri.kind === "vm") {
      helperRoots.push(`mipp_${ri.isa}_set_k_${ri.dt}_${ri.lsuf}`);
      if (refSym) helperRoots.push(`mipp_scalar_set_k_${ri.dt}_${ri.lsuf}`);
    }
  }
  const retInfo = regInfo(sig.ret);
  if (retInfo && retInfo.kind === "vm") {
    helperRoots.push(`mipp_${retInfo.isa}_get_k_${retInfo.dt}_${retInfo.lsuf}`);
    if (refSym) helperRoots.push(`mipp_scalar_get_k_${retInfo.dt}_${retInfo.lsuf}`);
  }
  const nMacro = (ri) => `MIPP_${ri.isa.toUpperCase()}_N_${ri.dt.toUpperCase()}_${ri.lsuf.toUpperCase()}`;
  for (const p of sig.params.concat([{ type: sig.ret }])) {
    // the lane counts of the registers, also of the ones written through a pointer (frexp, loadu_unzip2)
    const ri = regInfo(p.type) || (p.isPtr ? regInfo(p.type.replace("*", "").trim()) : null);
    if (ri) helperRoots.push(nMacro(ri));
  }

  const lvMemo = new Map();
  const effective = effectiveLevel(rootName, sources, macros, lvMemo);
  // lane counts used by `test` to move the pointers of the memory functions
  const strideFor = (base) => {
    const reg = sig.params.concat([{ type: sig.ret }]).map((p) => regInfo(p.type)).find((ri) => ri && C_TYPES[ri.dt] === base);
    return reg ? nMacro(reg) : null;
  };
  const strideRoots = sig.params.filter((p) => p.isPtr && !p.isArray && !regInfo(p.type))
    .map((p) => strideFor(p.type.replace("*", "").trim())).filter(Boolean);
  const shown = closure([rootName, ...strideRoots], sources, macros);
  const shownNames = new Set(shown.order.map((x) => x.name));
  const extra = verify
    ? closure([...(refSym ? [refName] : []), ...helperRoots, "float32_t", "float64_t"], sources, macros)
    : { order: [], missing: [], cyclic: [] };
  extra.order = extra.order.filter((x) => !shownNames.has(x.name));
  const missing = [...new Set([...shown.missing, ...extra.missing])];

  const includesOf = (order, base) => {
    const out = [...base];
    for (const t of sources) {
      if (!order.some((x) => x.table === t.isa)) continue;
      for (const inc of t.includes || []) if (!inc.includes("mipp/") && !out.includes(inc)) out.push(inc);
    }
    return out;
  };
  const includes = includesOf(shown.order, []);
  if (!includes.includes("<stdint.h>")) includes.push("<stdint.h>");
  if (!includes.includes("<string.h>") && shown.order.some((x) => /\bmemcpy\s*\(/.test(x.code))) includes.push("<string.h>");

  const L = [];
  const lvl = levelOf(root.code);
  L.push("// =============================================================================");
  L.push(`// MIPP: ${rootName}`);
  L.push(`// ${isa.toUpperCase()} | ${dt} | ${mask} | LMUL ${lmul} | ${LEVEL_NAMES[effective]}`);
  if (cfg.compilerLabel) L.push(`// Compiler: ${cfg.compilerLabel}`);
  L.push("//");
  L.push("// The code of the MIPP headers for these flags: the function and everything it uses.");
  if (effective < 3) {
    L.push("// In the assembly of `test`, the MIPP calls are inlined: the loop only contains the");
    L.push("// instructions of the operation (MIPP has no run-time overhead).");
  } else {
    L.push("// This combination uses a scalar fallback (Level 3): a loop over the elements, that the");
    L.push("// compiler may keep as a function call in `test` instead of inlining it.");
  }
  L.push("// =============================================================================");
  L.push("");
  includes.forEach((inc) => L.push(`#include ${inc}`));
  L.push("");

  const emit = (order, titles) => {
    const groups = { macro: [], type: [], decl: [], func: [] };
    for (const x of order) (groups[x.kind] || groups.decl).push(x);
    const section = (title, syms) => {
      if (!syms.length) return;
      L.push(`// ---- ${title} ${"-".repeat(Math.max(4, 74 - title.length))}`);
      for (const x of syms) {
        L.push(shownCode(x, sources, macros, lvMemo));
        if (x.kind === "func" || x.code.includes("\n")) L.push("");
      }
      if (L[L.length - 1] !== "") L.push("");
    };
    section(titles.macro, groups.macro);
    section(titles.type, groups.type.concat(groups.decl));
    section(titles.scalar, groups.func.filter((x) => x.table === "scalar" && isa !== "scalar"));
    section(titles.func, groups.func.filter((x) => x.table !== "scalar" || isa === "scalar"));
  };
  if (shown.cyclic.length) {
    L.push("// ---- Declarations (mutually recursive functions) ------------------------");
    shown.order.filter((x) => x.kind === "func" && shown.cyclic.includes(x.name)).forEach((x) => L.push(x.code.split("{")[0].trim() + ";"));
    L.push("");
  }
  emit(shown.order, { macro: "Constants", type: "Types", scalar: "Scalar fallback (MIPP scalar target)", func: `${isa.toUpperCase()} implementation` });

  // ---- test: the function in a loop -----------------------------------------------------------
  const tparams = [];
  const targs = [];
  if (sig.ret !== "void") tparams.push(`${sig.ret}* res`);
  sig.params.forEach((p) => {
    const ri = regInfo(p.type);
    if (ri) { tparams.push(`const ${p.type}* ${p.name}`); targs.push(`${p.name}[i]`); return; }
    if (p.isPtr) {
      const base = p.type.replace("*", "").trim();
      const stride = p.isArray ? p.arrayLen : strideFor(base);
      tparams.push(`${p.isConst ? "const " : ""}${base}* ${p.name}`);
      targs.push(stride ? `${p.name} + i * ${stride}` : p.name);
      return;
    }
    if (isImmParam(p)) { targs.push(String(immConst)); return; }
    tparams.push(`${p.isConst ? "const " : ""}${p.type} ${p.name}`);
    targs.push(p.name);
  });
  tparams.push("int n");
  const call = `${rootName}(${targs.join(", ")})`;
  L.push("// ---- Test function: look at its assembly ------------------------------------");
  const tsig = `void test(${tparams.join(", ")}) {`;
  L.push(tsig.length <= 100 ? tsig : `void test(${tparams.join(",\n          ")}) {`);
  L.push("\tfor (int i = 0; i < n; i++)");
  L.push(sig.ret === "void" ? `\t\t${call};` : `\t\tres[i] = ${call};`);
  L.push("}");

  if (!verify) {
    const code = L.join("\n") + "\n";
    return { code, missing, rootFound: true, level: lvl, effectiveLevel: effective, rootName, cyclic: shown.cyclic };
  }

  // ---- verification: scalar reference and main (not shown in the API Explorer) ----------------
  L.push("");
  L.push("// =============================================================================");
  L.push("// Verification: runs `test` once and compares with the scalar reference of MIPP");
  L.push("// =============================================================================");
  for (const inc of includesOf(extra.order, ["<stdio.h>", "<math.h>", "<string.h>"])) {
    if (!includes.includes(inc)) L.push(`#include ${inc}`);
  }
  L.push("");
  emit(extra.order, { macro: "Constants (verification)", type: "Types (verification)", scalar: "Scalar reference", func: `${isa.toUpperCase()} helpers (verification)` });

  // ---- main -----------------------------------------------------------------------------------
  const dom = parseDomain(entry, dt, mask);
  const M = [];
  const decls = [];
  const callArgs = [];
  const refArgs = [];
  const SHOW = 8;
  // registers written by the function through a pointer (`vd_*_t* vd1`: the exponents of frexp, the fields of
  // loadu_unzip2...): a register of `main` (and one of the reference), compared after the call
  const regOut = (p) => p.isPtr && !p.isConst ? regInfo(p.type.replace("*", "").trim()) : null;
  const regOuts = [];
  // a register with a domain in the registry (`domain`: the indices of permute, the shift counts of lshift...)
  // takes its values in it: outside, the result is undefined, as for the scalar simulator (scalar_sim.js)
  const dataReg = sig.params.map((q) => regInfo(q.type)).find((ri) => ri && ri.kind === "vd");
  const domainLimit = (p, ri) => {
    const rule = entry.domain && entry.domain[p.name];
    if (!rule || (IS_FLOAT(ri.dt) && rule !== "lt_n")) return null;
    const n = nMacro(dataReg || ri), block = 128 / BITS((dataReg || ri).dt);
    return { lt_n: n, lt_nb: `(${n} < ${block} ? ${n} : ${block})`, lt_2n: `(2 * ${n})`, lt_bits: String(BITS(ri.dt)), lt_64: "64" }[rule] || null;
  };
  const show = (label, arr, ri, n) => {
    const { fmt, cast } = printfOf(ri.dt);
    M.push(`\tprintf("${label.padEnd(10)}=");`);
    M.push(`\tfor (int i = 0; i < ${n} && i < ${SHOW}; i++) printf(" ${fmt}", ${cast}${arr}[i]);`);
    M.push(`\tprintf("%s\\n", ${n} > ${SHOW} ? " ..." : "");`);
  };
  sig.params.forEach((p, idx) => {
    const ri = regInfo(p.type);
    if (ri && ri.kind === "vd") {
      const ct = C_TYPES[ri.dt], n = nMacro(ri);
      // sized as the register type: a half-vector by mask fills a whole register
      decls.push(`\t${ct} in_${p.name}[sizeof(${p.type}) / sizeof(${ct})] = {0};`);
      const limit = domainLimit(p, ri);
      decls.push(limit
        ? `\tfor (int i = 0; i < ${n}; i++) in_${p.name}[i] = (${ct})((i * 5 + ${idx * 3}) % ${limit});`
        : `\tfor (int i = 0; i < ${n}; i++) in_${p.name}[i] = (${ct})vals_${ri.dt}[(i + ${idx * 3}) % 16];`);
      decls.push(`\t${p.type} ${p.name}; memcpy(&${p.name}, in_${p.name}, sizeof(${p.name}));`);
      if (refSym) {
        const rt = p.type.replace(`_${ri.isa}_`, "_scalar_");
        decls.push(`\t${rt} ref_${p.name}; memcpy(&ref_${p.name}, in_${p.name}, sizeof(ref_${p.name}));`);
        refArgs.push(`ref_${p.name}`);
      }
      callArgs.push(`&${p.name}`);
      show(p.name, `in_${p.name}`, ri, n);
    } else if (ri && ri.kind === "vm") {
      const n = nMacro(ri);
      decls.push(`\tint32_t bits_${p.name}[${n}];`);
      decls.push(`\tfor (int i = 0; i < ${n}; i++) bits_${p.name}[i] = (i % 3) != 1;`);
      decls.push(`\t${p.type} ${p.name} = mipp_${ri.isa}_set_k_${ri.dt}_${ri.lsuf}(bits_${p.name});`);
      if (refSym) {
        decls.push(`\t${p.type.replace(`_${ri.isa}_`, "_scalar_")} ref_${p.name} = mipp_scalar_set_k_${ri.dt}_${ri.lsuf}(bits_${p.name});`);
        refArgs.push(`ref_${p.name}`);
      }
      callArgs.push(`&${p.name}`);
      M.push(`\tprintf("${p.name.padEnd(10)}=");`);
      M.push(`\tfor (int i = 0; i < ${n} && i < ${SHOW}; i++) printf(" %d", (int)bits_${p.name}[i]);`);
      M.push(`\tprintf("%s\\n", ${n} > ${SHOW} ? " ..." : "");`);
    } else if (regOut(p)) {
      const base = p.type.replace("*", "").trim();
      decls.push(`\t${base} ${p.name}; memset(&${p.name}, 0, sizeof(${p.name}));`);
      callArgs.push(`&${p.name}`);
      if (refSym) {
        const rt = base.replace(`_${regOut(p).isa}_`, "_scalar_");
        decls.push(`\t${rt} ref_${p.name}; memset(&ref_${p.name}, 0, sizeof(ref_${p.name}));`);
        refArgs.push(`&ref_${p.name}`);
      }
      regOuts.push(p);
    } else if (p.isPtr) {
      const base = p.type.replace("*", "").trim();
      const pdt = Object.keys(C_TYPES).find((k) => C_TYPES[k] === base) || "int32";
      const n = "4096";
      decls.push(`\tstatic ${base} buf_${p.name}[${n}];`);
      decls.push(`\tfor (int i = 0; i < ${n}; i++) buf_${p.name}[i] = (${base})vals_${pdt}[i % 16];`);
      if (refSym && !p.isConst) decls.push(`\tstatic ${base} refbuf_${p.name}[${n}]; memcpy(refbuf_${p.name}, buf_${p.name}, sizeof(refbuf_${p.name}));`);
      if (p.isArray && /idx|index/i.test(p.name) === false && pdt.startsWith("u")) { /* index arrays use the values below */ }
      callArgs.push(`buf_${p.name}`);
      refArgs.push(refSym && !p.isConst ? `refbuf_${p.name}` : `buf_${p.name}`);
    } else {
      // scalar parameter: a small value (shift amount, lane index, broadcast value)
      const base = p.type;
      const pdt = Object.keys(C_TYPES).find((k) => C_TYPES[k] === base);
      const reg = sig.params.map((q) => regInfo(q.type)).find(Boolean);
      const lit = pdt && IS_FLOAT(pdt) ? valueLiteral(pdt, 1, dom, 0)
        : (base === "uint32_t" && reg ? `(${nMacro(reg)} > 1 ? 1 : 0)` : "1"); // lane index: in the register
      // the constant of `test` (not one of its parameters), also given to the scalar reference
      decls.push(`\t${base} ${p.name} = ${isImmParam(p) ? immConst : lit};`);
      if (!isImmParam(p)) callArgs.push(p.name);
      refArgs.push(p.name);
    }
  });

  const valTables = [];
  const usedDts = new Set();
  sig.params.concat([{ type: sig.ret }]).forEach((p) => {
    const ri = regInfo(p.type);
    if (ri) usedDts.add(ri.dt);
    const base = String(p.type || "").replace("*", "").trim();
    const pdt = Object.keys(C_TYPES).find((k) => C_TYPES[k] === base);
    if (pdt) usedDts.add(pdt);
  });
  for (const d of usedDts) {
    const vals = Array.from({ length: 16 }, (_, i) => valueLiteral(d, i, d === dt.split(",")[0].trim() ? dom : { lo: null, hi: null }, BITS(d)));
    valTables.push(`\tstatic const ${C_TYPES[d]} vals_${d}[16] = {${vals.join(", ")}};`);
  }

  L.push("int main(void) {");
  valTables.forEach((l) => L.push(l));
  decls.forEach((l) => L.push(l));
  L.push(...M.splice(0)); // the inputs
  const tolerance = dom.exact ? "0" : (dt.startsWith("float64") ? "1e-9" : "1e-3");
  const cmp = (a, b, ri) => IS_FLOAT(ri.dt)
    ? `(fabs((double)${a} - (double)${b}) > ${tolerance} * (1.0 + fabs((double)${b})))`
    : `(${a} != ${b})`;
  // the registers written through a pointer: shown, and compared with the ones of the reference (`errors`)
  const regOutChecks = () => {
    const R = [];
    for (const p of regOuts) {
      const ri = regOut(p), ct = C_TYPES[ri.dt], n = nMacro(ri);
      R.push(`\t${ct} out_${p.name}[sizeof(${p.name}) / sizeof(${ct})]; memcpy(out_${p.name}, &${p.name}, sizeof(out_${p.name}));`);
      show(`*${p.name}`, `out_${p.name}`, ri, n);
      R.push(...M.splice(0));
      if (refSym) {
        R.push(`\t${ct} exp_${p.name}[sizeof(ref_${p.name}) / sizeof(${ct})]; memcpy(exp_${p.name}, &ref_${p.name}, sizeof(exp_${p.name}));`);
        R.push(`\tfor (int i = 0; i < ${n}; i++) errors += ${cmp(`out_${p.name}[i]`, `exp_${p.name}[i]`, ri)};`);
      }
    }
    return R;
  };
  if (sig.ret === "void") {
    L.push(`\ttest(${[...callArgs, "1"].join(", ")});`);
    const out = sig.params.find((p) => p.isPtr && !p.isConst && !regInfo(p.type) && !regOut(p));
    if (out) {
      const base = out.type.replace("*", "").trim();
      const pdt = Object.keys(C_TYPES).find((k) => C_TYPES[k] === base) || "int32";
      const ri = { dt: pdt };
      const regP = sig.params.find((p) => regInfo(p.type));
      const n = regP ? nMacro(regInfo(regP.type)) : "8";
      show(`${out.name} (out)`.slice(0, 10), `buf_${out.name}`, ri, n);
      if (refSym) {
        L.push(...M.splice(0));
        L.push(`\t${refName}(${refArgs.join(", ")});`);
        L.push(`\tint errors = 0;`);
        L.push(`\tfor (int i = 0; i < 4096; i++) errors += ${cmp(`buf_${out.name}[i]`, `refbuf_${out.name}[i]`, ri)};`);
        L.push(...regOutChecks());
        L.push(`\tprintf("%s\\n", errors ? "MISMATCH with the scalar reference" : "OK: same result as the scalar reference");`);
        L.push(`\treturn errors != 0;`);
      } else {
        L.push(...M.splice(0));
        L.push(...regOutChecks());
        L.push(`\treturn 0;`);
      }
    } else if (regOuts.length && refSym) {
      // registers written by the function only (loadu_unzip2...)
      L.push(...M.splice(0));
      L.push(`\t${refName}(${refArgs.join(", ")});`);
      L.push(`\tint errors = 0;`);
      L.push(...regOutChecks());
      L.push(`\tprintf("%s\\n", errors ? "MISMATCH with the scalar reference" : "OK: same result as the scalar reference");`);
      L.push(`\treturn errors != 0;`);
    } else {
      L.push(...M.splice(0));
      L.push(...regOutChecks());
      L.push(`\treturn 0;`);
    }
  } else if (retInfo && retInfo.kind === "vd") {
    const ct = C_TYPES[retInfo.dt], n = nMacro(retInfo);
    L.push(`\t${sig.ret} res;`);
    L.push(`\ttest(${["&res", ...callArgs, "1"].join(", ")});`);
    L.push(`\t${ct} out[sizeof(${sig.ret}) / sizeof(${ct})]; memcpy(out, &res, sizeof(out));`);
    show("result", "out", retInfo, n);
    L.push(...M.splice(0));
    if (refSym) {
      L.push(`\t${sig.ret.replace(`_${retInfo.isa}_`, "_scalar_")} ref = ${refName}(${refArgs.join(", ")});`);
      L.push(`\t${ct} expected[${n}]; memcpy(expected, &ref, sizeof(expected));`);
      show("reference", "expected", retInfo, n);
      L.push(...M.splice(0));
      L.push(`\tint errors = 0;`);
      L.push(`\tfor (int i = 0; i < ${n}; i++) errors += ${cmp("out[i]", "expected[i]", retInfo)};`);
      L.push(...regOutChecks());
      L.push(`\tprintf("%s\\n", errors ? "MISMATCH with the scalar reference" : "OK: same result as the scalar reference");`);
      L.push(`\treturn errors != 0;`);
    } else {
      L.push(...regOutChecks());
      L.push(`\treturn 0;`);
    }
  } else if (retInfo && retInfo.kind === "vm") {
    const n = nMacro(retInfo);
    L.push(`\t${sig.ret} res;`);
    L.push(`\ttest(${["&res", ...callArgs, "1"].join(", ")});`);
    L.push(...M.splice(0));
    L.push(`\tint errors = 0;`);
    L.push(`\tprintf("result    =");`);
    if (refSym) L.push(`\t${sig.ret.replace(`_${retInfo.isa}_`, "_scalar_")} ref = ${refName}(${refArgs.join(", ")});`);
    L.push(`\tfor (int i = 0; i < ${n}; i++) {`);
    L.push(`\t\tint lane = mipp_${retInfo.isa}_get_k_${retInfo.dt}_${retInfo.lsuf}(res, i) != 0;`);
    if (refSym) L.push(`\t\terrors += lane != (mipp_scalar_get_k_${retInfo.dt}_${retInfo.lsuf}(ref, i) != 0);`);
    L.push(`\t\tif (i < ${SHOW}) printf(" %d", lane);`);
    L.push(`\t}`);
    L.push(`\tprintf("%s\\n", ${n} > ${SHOW} ? " ..." : "");`);
    L.push(...regOutChecks());
    if (refSym) {
      L.push(`\tprintf("%s\\n", errors ? "MISMATCH with the scalar reference" : "OK: same result as the scalar reference");`);
      L.push(`\treturn errors != 0;`);
    } else L.push(`\treturn 0;`);
  } else {
    const rdt = Object.keys(C_TYPES).find((k) => C_TYPES[k] === sig.ret) || "int32";
    const { fmt, cast } = printfOf(rdt);
    L.push(...M.splice(0));
    L.push(`\t${sig.ret} res;`);
    L.push(`\ttest(${["&res", ...callArgs, "1"].join(", ")});`);
    L.push(`\tprintf("result    = ${fmt}\\n", ${cast}res);`);
    if (refSym) {
      L.push(`\t${sig.ret} expected = ${refName}(${refArgs.join(", ")});`);
      L.push(`\tprintf("reference = ${fmt}\\n", ${cast}expected);`);
      L.push(`\tint errors = ${cmp("res", "expected", { dt: rdt })};`);
      L.push(...regOutChecks());
      L.push(`\tprintf("%s\\n", errors ? "MISMATCH with the scalar reference" : "OK: same result as the scalar reference");`);
      L.push(`\treturn errors != 0;`);
    } else L.push(`\treturn 0;`);
  }
  L.push("}");
  const code = L.join("\n") + "\n";
  return { code, missing, rootFound: true, level: lvl, effectiveLevel: effective, rootName, cyclic: shown.cyclic };
}

// ---------------------------------------------------------------------------------------------
// Abstract C++ view (C++ Functional API)
// ---------------------------------------------------------------------------------------------
function cppType(typeName, isa) {
  const ri = regInfo(typeName);
  if (!ri || ri.isa !== isa) return null; // other ISAs (scalar fallback, SSE half-vectors of AVX): C API
  const l = ri.lsuf === "d2" ? "-2" : ri.lsuf.slice(1);
  return `mipp::${ri.kind}<${C_TYPES[ri.dt]}, ${l}>`;
}

/** Top-level arguments of a call (the text between its parentheses). */
function splitArgs(args) {
  const out = [];
  let depth = 0, cur = "";
  for (const c of args) {
    if (c === "(" || c === "[" || c === "{") depth++;
    else if (c === ")" || c === "]" || c === "}") depth--;
    if (c === "," && depth === 0) { out.push(cur); cur = ""; } else cur += c;
  }
  if (cur.trim() || out.length) out.push(cur);
  return out;
}

/** Replaces each call `name(args)` matched by `re` (global, on the name) by rename(name, args). */
function replaceCalls(code, re, rename) {
  let out = "";
  let last = 0;
  re.lastIndex = 0;
  let m;
  while ((m = re.exec(code))) {
    const name = m[0];
    let k = m.index + name.length;
    while (code[k] === " ") k++;
    if (code[k] !== "(") continue;
    let depth = 0, j = k;
    for (; j < code.length; j++) {
      if (code[j] === "(") depth++;
      else if (code[j] === ")" && --depth === 0) break;
    }
    const args = replaceCalls(code.slice(k + 1, j), new RegExp(re.source, "g"), rename);
    out += code.slice(last, m.index) + rename(name, args);
    last = j + 1;
    re.lastIndex = j + 1;
  }
  return out + code.slice(last);
}

/**
 * The function written with the C++ Functional API: types mipp::vd<T, LMUL> / mipp::vm<T, LMUL>
 * (the registers keep their C members: .vd, .vm, .lo, .hi), calls mipp::<name>(...), the registers
 * written by the function as references. The functions and types of another ISA (scalar fallback,
 * SSE half-vectors of AVX) keep their C names. The code compiles with #include <mipp.hpp> when the
 * flags select the ISA of the code (mipp::vd<T, LMUL> is the register of the selected ISA).
 * Returns { code, calls: [{cpp, cName, level}] }.
 */
export function buildAbstractCode(entry, sources, cfg) {
  const { isa, func, dt, mask, lmul } = cfg;
  const macros = targetMacros(isa, cfg.options, cfg.simdWidth, cfg.overrides);
  const rootName = cFunctionName(isa, func, dt, mask, lmul);
  const root = resolve(rootName, sources, macros);
  macros.imm = immState(cfg, rootName, sources, macros);
  if (!root) return { code: `// ${rootName} is not defined for these compiler flags.`, calls: [], rootFound: false };
  const cppMap = Object.assign({}, ...sources.map((t) => t.cpp || {}));
  const body = shownCode(root, sources, macros, new Map());
  const calls = [];
  const seen = new Set();
  const isaFn = new RegExp(`\\bmipp_${isa}_\\w+\\b(?=\\s*\\()`, "g");

  // registers written through a pointer (`vd_*_t* vd1`: the exponents of frexp, the fields of
  // loadu_unzip2): references in the C++ API, `*vd1` / `(*vd1)` / `vd1->` become `vd1` / `vd1.`
  const sig = parseSignature(root.code) || { params: [] };
  const outRegs = sig.params.filter((p) => p.isPtr && !p.isConst && cppType(p.type.replace("*", "").trim(), isa)).map((p) => p.name);
  let code = body;
  const [sigHead, ...rest] = code.split("{");
  let headCode = sigHead, bodyCode = rest.join("{");
  for (const v of outRegs) {
    headCode = headCode.replace(new RegExp(`\\*\\s*${v}\\b`), `& ${v}`);
    bodyCode = bodyCode.replace(new RegExp(`\\(\\s*\\*\\s*${v}\\s*\\)`, "g"), v)
      .replace(new RegExp(`(^|[^\\w)\\]])\\*\\s*${v}\\b`, "gm"), `$1${v}`)
      .replace(new RegExp(`\\b${v}\\s*->`, "g"), `${v}.`);
  }
  code = rest.length ? `${headCode}{${bodyCode}` : code;
  // the registers of the code (parameters and locals), passed by reference to the C++ API
  const regVars = new Set([...sig.params.filter((p) => regInfo(p.type)).map((p) => p.name), ...outRegs]);
  for (const m of code.matchAll(/\b(v[dm]_\w+?_t)\s+(\w+(?:\s*,\s*\w+)*)\s*[;=]/g)) {
    if (regInfo(m[1])) m[2].split(",").forEach((v) => regVars.add(v.trim()));
  }
  const byRef = (a) => {
    const m = a.match(/^(\s*)&\s*(\w+)\b/);
    return m && regVars.has(m[2]) ? a.replace(/^(\s*)&\s*/, "$1") : a;
  };
  code = code.replace(/\b(v[dm]_\w+?_t)\b/g, (t) => cppType(t, isa) || t);
  // signature: name of the C++ API without template arguments
  const head = cppMap[rootName] ? cppMap[rootName].replace(/<.*$/, "") : func;
  // on the scalar target the body calls the C math library (EXPD -> exp): do not shadow it
  const LIBM = /^(exp|exp2|log|log2|log10|pow|sqrt|cbrt|sin|cos|tan|asin|acos|atan|atan2|sinh|cosh|tanh|asinh|acosh|atanh|erf|round|trunc|floor|ceil|fmod|abs|fabs|min|max)$/;
  const base = isa === "scalar" && LIBM.test(head) ? `${head}_scalar` : head;
  const defName = `${base}${variantSuffix(mask)}`;
  code = code.replace(new RegExp(`\\b${rootName}\\b`), defName);
  code = code.replace(/^static\s+(?:inline|MIPP_FORCE_INLINE)\s+/, "");
  // calls of the target ISA -> C++ Functional API. LMUL 1 is the default template argument; a call
  // whose template arguments keep a comma is parenthesized (it may be an argument of an intrinsic
  // that is a macro, e.g. _mm512_mask_i64gather_epi64).
  const cppCall = (name) => {
    let c = cppMap[name];
    if (!c) return null;
    // the mask variant is a constant of the namespace: mipp::add<mipp::M, float32_t>
    c = c.replace(/,\s*1>$/, ">").replace(/<([MZSU])\b/, "<mipp::$1");
    return `mipp::${c}`;
  };
  code = replaceCalls(code, isaFn, (name, args) => {
    if (name === rootName) return `${defName}(${args})`;
    const cpp = cppCall(name);
    if (!seen.has(name)) {
      seen.add(name);
      const sym = resolve(name, sources, macros);
      calls.push({ cName: name, cpp: cpp || name, level: sym ? effectiveLevel(name, sources, macros) : null });
    }
    // a C function receives the address of a register written through a pointer
    if (!cpp) return `${name}(${splitArgs(args).map((a) => (outRegs.includes(a.trim()) ? a.replace(a.trim(), `&${a.trim()}`) : a)).join(",")})`;
    const cppArgs = splitArgs(args).map(byRef).join(",");
    return /<[^>]*,[^>]*>/.test(cpp) ? `(${cpp}(${cppArgs}))` : `${cpp}(${cppArgs})`;
  });
  // functions of the other ISAs (scalar fallback, SSE half-vectors of AVX) keep their C name, and
  // receive the address of a register written through a pointer
  if (outRegs.length) {
    code = replaceCalls(code, /\bmipp_\w+(?=\s*\()/g, (name, args) =>
      `${name}(${splitArgs(args).map((a) => (outRegs.includes(a.trim()) ? a.replace(a.trim(), `&${a.trim()}`) : a)).join(",")})`);
  }
  for (const m of code.matchAll(/\bmipp_(\w+?)_\w+(?=\s*\()/g)) {
    if (seen.has(m[0]) || m[0] === defName) continue;
    seen.add(m[0]);
    const other = m[1];
    const sym = resolve(m[0], sources, macros);
    const lv = other === "scalar" ? 3 : (sym ? effectiveLevel(m[0], sources, macros) : null);
    calls.push({ cName: m[0], cpp: m[0], level: lv, scalar: other === "scalar", foreign: other });
  }
  return {
    code, calls, rootFound: true, level: levelOf(root.code), effectiveLevel: effectiveLevel(rootName, sources, macros), rootName, cppName: head,
    tree: callTree(rootName, sources, macros), graph: callGraph(rootName, sources, macros), source: sourceOf(cleanCode(root, macros), root.table, mask),
  };
}

// ---------------------------------------------------------------------------------------------
// Call tree, names and sources (navigation in the Algorithm modal)
// ---------------------------------------------------------------------------------------------
const C_NAME_RE = /^mipp_([a-z0-9]+)_(\w+?)_((?:float|u?int)\d+(?:_(?:float|u?int)\d+)?)(?:_(maskm|maskz|masks))?_(m\d|d2)$/;

/** {isa, func, dt (Explorer format: "float32" or "float32,int32"), mask, lmul ("1", "2", "-2")} */
export function parseCName(name) {
  const m = String(name).match(C_NAME_RE);
  if (!m) return null;
  return {
    isa: m[1], func: m[2], dt: m[3].replace(/_(?=(?:float|u?int)\d)/, ","), mask: m[4] || "unmasked",
    lmul: m[5] === "d2" ? "-2" : m[5].slice(1),
  };
}

/**
 * Functions called by a function, recursively: { cName, table, own, ownLabel, effective, children,
 * repeated, calls }. `own` is the level of the function itself (its `// Level N` comment, null for
 * the software LMUL wrappers), `effective` the highest level of everything it uses, `calls` the
 * number of times the parent calls it.
 */
export function callTree(rootName, sources, macros, maxDepth = 6) {
  const seen = new Set();
  const memo = new Map(); // effective levels, shared by the nodes
  const node = (name, depth) => {
    const sym = resolve(name, sources, macros);
    if (!sym || sym.kind !== "func") return null;
    const code = cleanCode(sym, macros);
    const own = levelOf(code);
    const isScalarRef = sym.table === "scalar" && !rootName.startsWith("mipp_scalar_");
    const p = parseCName(name);
    const n = {
      cName: name, table: sym.table, own: own ? own.level : null, ownLabel: own ? own.label : null,
      kind: sourceOf(code, sym.table, p ? p.mask : "unmasked").kind,
      effective: isScalarRef ? null : effectiveLevel(name, sources, macros, memo), children: [], repeated: seen.has(name),
    };
    if (n.repeated || depth >= maxDepth) return n;
    seen.add(name);
    const body = code.replace(/\/\/[^\n]*/g, "");
    // each function called once, in the order of the code; `calls`: how many times (an LMUL
    // wrapper calls the function of the LMUL below twice, on the low and the high halves)
    const calls = (sym.deps || [])
      .map((d) => {
        const re = new RegExp(`\\b${d}\\s*\\(`, "g");
        return { d, at: body.search(re), count: (body.match(re) || []).length };
      })
      .filter((x) => x.at >= 0)
      .sort((a, b) => a.at - b.at);
    for (const { d, count } of calls) {
      const c = node(d, depth + 1);
      if (c) {
        c.calls = count;
        n.children.push(c);
      }
    }
    return n;
  };
  return node(rootName, 0);
}

/**
 * The call graph of a function: every function it uses, once each (no depth limit).
 * { nodes: [{ cName, table, own, ownLabel, kind, effective }] (the root first), edges: [[caller, callee,
 * number of calls]] }
 */
export function callGraph(rootName, sources, macros) {
  const root = callTree(rootName, sources, macros, Infinity);
  const nodes = new Map();
  const edges = new Map();
  const walk = (n) => {
    if (!nodes.has(n.cName)) {
      const { cName, table, own, ownLabel, kind, effective } = n;
      nodes.set(n.cName, { cName, table, own, ownLabel, kind, effective });
    }
    for (const c of n.children) {
      edges.set(`${n.cName} ${c.cName}`, [n.cName, c.cName, c.calls || 1]);
      walk(c);
    }
  };
  if (root) walk(root);
  return { nodes: [...nodes.values()], edges: [...edges.values()] };
}

/** The call tree of the function of a configuration (same cfg as buildFlatCode). */
export function buildCallTree(sources, cfg) {
  const macros = targetMacros(cfg.isa, cfg.options, cfg.simdWidth, cfg.overrides);
  const rootName = cFunctionName(cfg.isa, cfg.func, cfg.dt, cfg.mask, cfg.lmul);
  macros.imm = immState(cfg, rootName, sources, macros);
  return callTree(rootName, sources, macros);
}

const INTRINSIC_RE = /\b(_mm\d*_\w+|__riscv_\w+|sv[a-z0-9_]+|v[a-z0-9]+q?_[a-z0-9_]+|_cvt\w+|__builtin_\w+)\s*\(/;

/**
 * What the body of a function is, from its code (the `// Level N` comment of the headers gives the
 * effective level, not the kind of the body):
 * { kind: native | dedicated | composition | fallback | lanewise | wrapper | scalar, path, what }.
 * `path` is the generator file that produces it (from the root of the repository).
 */
export function sourceOf(code, table, mask) {
  const lv = levelOf(code);
  const text = (String(code).match(/\/\/\s*Level[^\n]*/) || [""])[0];
  const body = String(code).split("{").slice(1).join("{").replace(/\/\/[^\n]*/g, "");
  if (table === "scalar") return { kind: "scalar", path: "generator/helpers_headers/registry_scalar_implems.json", what: "scalar reference" };
  if (/\(immediate\): body of this value/.test(code)) {
    // The registry gives no level to an immediate body: Level 0 when it is one instruction
    // (reinterpretations aside, they emit none), Level 1 for a sequence
    const calls = (body.match(new RegExp(INTRINSIC_RE.source, "g")) || [])
      .filter((c) => !/^(_mm\d*_cast|_mm\d*_undefined|v?reinterpret|svreinterpret|__builtin_)/.test(c));
    return { kind: "immediate", level: calls.length <= 1 ? 0 : 1, path: `generator/simd_ext/${table}/${table}_imm_implems.json`, what: "immediate body (templates: _imm_templates.json)" };
  }
  if (!lv) return { kind: "wrapper", path: "generator/helpers_headers/codegen/lmul_orchestrator.py", what: "software LMUL wrapper: one call per register of the LMUL below" };
  if (/lane-wise|half of the software LMUL|each half of the result/.test(text)) {
    return { kind: "lanewise", path: "generator/helpers_headers/codegen/ldiv_mask.py", what: "generated from the LMUL 1 function" };
  }
  if (/\bmipp_scalar_\w+\s*\(/.test(body) && /\bmemcpy\s*\(/.test(body)) {
    return { kind: "fallback", path: "generator/helpers_headers/codegen/emit_helpers.py", what: "scalar fallback: copies the registers and calls the scalar reference" };
  }
  const intrinsics = INTRINSIC_RE.test(body);
  // the templates of the functions that change the LMUL: the generator writes the level of each rendered body
  // (a single vwmul of RVV is Level 0, a sequence of intrinsics Level 1)
  if (/software LMUL specific/.test(text)) {
    return { kind: "dedicated", level: lv.level, path: `generator/simd_ext/${table}/${table}_sw_lmul.json`, what: "software LMUL template of the ISA" };
  }
  if (/half-vector specific/.test(text)) {
    return intrinsics
      ? { kind: "dedicated", level: lv.level, path: `generator/simd_ext/${table}/${table}_ldiv_mask.json`, what: "half-vector template of the ISA" }
      : { kind: "composition", level: lv.level, path: "generator/helpers_headers/generic_ldiv_mask.json", what: "generic half-vector template" };
  }
  if (!intrinsics && /\bmipp_\w+\s*\(/.test(body)) {
    return mask && mask !== "unmasked"
      ? { kind: "composition", path: "generator/helpers_headers/generic_emu_implems_mask.json", what: "generic emulation of the masked variants (templates: generic_emu_templates_mask.json)" }
      : { kind: "composition", path: "generator/helpers_headers/generic_emu_implems.json", what: "generic emulation (templates: generic_emu_templates.json)" };
  }
  if (lv.level === 1 || /\bmipp_\w+\s*\(/.test(body)) {
    return { kind: "dedicated", path: `generator/simd_ext/${table}/${table}_emu_implems.json`, what: "dedicated emulation (templates: _emu_templates.json)" };
  }
  return { kind: "native", path: `generator/simd_ext/${table}/${table}_native_implems.json`, what: "native implementation (templates: _native_templates.json)" };
}
