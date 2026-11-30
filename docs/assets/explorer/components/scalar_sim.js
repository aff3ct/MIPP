/**
 * MIPP API Explorer - scalar simulator of the Semantics tab: runs the shown scalar reference
 * on the values typed by the reader.
 *
 * The references are compiled for WebAssembly by the doc generator (generator/helpers_docs/simulator.py):
 * one module per register size and LMUL, 'assets/data/sim/scalar_<size>_<m1|...|d2>.wasm', which exports
 * every function under its C name. A function reads its arguments from fixed slots of the buffer of the
 * module (argument k at buffer() + (k + 1) * slot) and writes its result at buffer(); the outputs written
 * through a pointer (a register: `*vd1` of frexp, a scalar: `*s0` of argmin) in the slots after the arguments. The types and the
 * names of the arguments come from the prototype of the shown code.
 *
 * Values: decimal, 0x / 0b (the bits of the lane, IEEE 754 for the floating-point types), C hexadecimal
 * floats (0x1.8p3), nan, inf, -inf, -0. The domains of the registry ("domain", "imm") are checked on the
 * active lanes before the call: the reference is undefined behavior outside of them.
 */
import { escapeHtml, ICON_INFO, ICON_RUN } from "../explorer.config.js";

const DATA_DIR = typeof URL !== "undefined" ? new URL("../../data/sim/", import.meta.url).href : "";
const SIZES = [128, 256, 512, 1024, 2048];
const LMUL_FACTOR = { m1: 1, m2: 2, m4: 4, m8: 8, d2: 0.5 };
const BITS = { float64: 64, float32: 32, int64: 64, int32: 32, int16: 16, int8: 8, uint64: 64, uint32: 32, uint16: 16, uint8: 8 };
const LIBM_CALL = /\b(?:a?sinh?|a?cosh?|a?tanh?|atan2|exp|log|pow)f?\s*\(/;

// ---------------------------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------------------------

const isFloat = (dt) => dt.startsWith("float");
const isSigned = (dt) => dt.startsWith("int");

/** {kind: "vd" | "vm" | "s", dt, lmul} of a C type of the scalar ISA, null for an unsupported one. */
function typeInfo(t) {
  let m = /^(vd|vm)_scalar_(\w+?)_(m1|m2|m4|m8|d2)_t$/.exec(t);
  if (m && BITS[m[2]]) return { kind: m[1], dt: m[2], lmul: m[3] };
  m = /^(float32|float64|u?int(?:8|16|32|64))_t$/.exec(t);
  if (m) return { kind: "s", dt: m[1] };
  return null;
}

/** {name, ret, args: [{type, name, info}], outs: [{name, info}]} of the scalar function of `code`, or {unsupported: reason}. */
export function parseSignature(code) {
  const m = /^\s*(?:static\s+)?(?:inline\s+)?([\w ]+?)\s+(mipp_scalar_\w+)\s*\(([^)]*)\)/.exec(code || "");
  if (!m) return { unsupported: "no scalar function" };
  // the outputs written by the function through a pointer, shown after the result: a register (`regout`, the
  // exponents of frexp: `vd_scalar_int32_m1_t* vd1`) or a scalar (`valout`, the extremum of argmin: `float32_t* s0`);
  // the other pointers (`p<n>`, memory) are not simulated
  const all = m[3].split(",").map((p) => p.trim()).filter((p) => p && p !== "void");
  const isOut = (p) => {
    const o = /^([\w ]+?)\s*\*\s*(\w+)$/.exec(p);
    return !!o && !/\bconst\b/.test(o[1]) && (/^(vd|vm)_scalar_/.test(o[1].trim()) || /^s\d+$/.test(o[2]));
  };
  const outs = all.filter(isOut).map((p) => ({ name: p.split("*")[1].trim(), info: typeInfo(p.split("*")[0].trim()) }));
  const params = all.filter((p) => !isOut(p));
  if (m[1].trim() === "void" || params.some((p) => p.includes("*") || p.includes("["))) return { unsupported: "pointer" };
  const args = params.map((p) => {
    const i = p.search(/\S+$/);
    const type = p.slice(0, i).replace(/\bconst\b/g, "").trim();
    return { type, name: p.slice(i), info: typeInfo(type) };
  });
  const ret = typeInfo(m[1].trim());
  if (!ret || args.some((a) => !a.info) || outs.some((o) => !o.info)) return { unsupported: "type" };
  return { name: m[2], ret, args, outs };
}

const lanesOf = (info, size) => (info.kind === "s" ? 1 : Math.max(1, (size / BITS[info.dt]) * LMUL_FACTOR[info.lmul]));

// ---------------------------------------------------------------------------------------------
// Values: text <-> bits of a lane (BigInt, unsigned)
// ---------------------------------------------------------------------------------------------

const scratch = new DataView(new ArrayBuffer(8));

function floatToBits(x, dt) {
  if (dt === "float32") { scratch.setFloat32(0, x, true); return BigInt(scratch.getUint32(0, true)); }
  scratch.setFloat64(0, x, true);
  return scratch.getBigUint64(0, true);
}

function bitsToFloat(bits, dt) {
  if (dt === "float32") { scratch.setUint32(0, Number(bits), true); return scratch.getFloat32(0, true); }
  scratch.setBigUint64(0, bits, true);
  return scratch.getFloat64(0, true);
}

/** Value of a C hexadecimal float (0x1.8p3), NaN when malformed. */
function parseHexFloat(s) {
  const m = /^([+-]?)0x([0-9a-f]*)(?:\.([0-9a-f]*))?p([+-]?\d+)$/.exec(s);
  if (!m || !(m[2] + (m[3] || ""))) return NaN;
  const digits = BigInt("0x" + (m[2] || "0") + (m[3] || ""));
  const v = Number(digits) * Math.pow(2, parseInt(m[4], 10) - 4 * (m[3] || "").length);
  return m[1] === "-" ? -v : v;
}

/** {bits} of the text `s` in a lane of type `dt`, or {error}. */
export function parseLane(s, dt) {
  const t = String(s).trim().toLowerCase().replace(/_/g, "");
  const w = BITS[dt];
  if (!t) return { error: "empty" };
  const raw = /^0x[0-9a-f]+$/.test(t) ? BigInt(t) : /^0b[01]+$/.test(t) ? BigInt(t) : null;
  if (raw !== null) {
    return raw < (1n << BigInt(w)) ? { bits: raw } : { error: `more than ${w} bits` };
  }
  if (isFloat(dt)) {
    let x;
    if (/^[+-]?nan$/.test(t)) return { bits: dt === "float32" ? (t[0] === "-" ? 0xffc00000n : 0x7fc00000n) : (t[0] === "-" ? 0xfff8000000000000n : 0x7ff8000000000000n) };
    if (/^[+-]?inf(inity)?$/.test(t)) x = t[0] === "-" ? -Infinity : Infinity;
    else if (/^[+-]?0x/.test(t)) x = parseHexFloat(t);
    else if (/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/.test(t)) x = Number(t);
    else return { error: "not a number" };
    if (Number.isNaN(x)) return { error: "not a number" };
    return { bits: floatToBits(x, dt) };
  }
  const neg = /^-0[xb]/.test(t);
  let v;
  if (/^[+-]?\d+$/.test(t)) v = BigInt(t);
  else if (neg) v = -BigInt(t.slice(1));
  else return { error: "not an integer" };
  const lo = isSigned(dt) ? -(1n << BigInt(w - 1)) : 0n;
  const hi = isSigned(dt) ? (1n << BigInt(w - 1)) - 1n : (1n << BigInt(w)) - 1n;
  if (v < lo || v > hi) return { error: `out of the range of ${dt} [${lo}, ${hi}]` };
  return { bits: BigInt.asUintN(w, v) };
}

/** Shortest decimal text that gives back the float32 `x`. */
function shortestFloat32(x) {
  for (let p = 1; p <= 9; p++) {
    const s = x.toPrecision(p);
    if (Math.fround(Number(s)) === x) return String(Number(s));
  }
  return String(x);
}

/** Text of the bits of a lane of type `dt`, in "dec", "hex" or "bin". */
export function formatLane(bits, dt, fmt) {
  const w = BITS[dt];
  if (fmt === "hex") return "0x" + bits.toString(16).padStart(w / 4, "0");
  if (fmt === "bin") return "0b" + bits.toString(2).padStart(w, "0");
  if (!isFloat(dt)) return String(isSigned(dt) ? BigInt.asIntN(w, bits) : bits);
  const x = bitsToFloat(bits, dt);
  if (Number.isNaN(x)) return bits >> BigInt(w - 1) ? "-nan" : "nan";
  if (!Number.isFinite(x)) return x < 0 ? "-inf" : "inf";
  if (x === 0) return Object.is(x, -0) ? "-0" : "0";
  return dt === "float32" ? shortestFloat32(x) : String(x);
}

// ---------------------------------------------------------------------------------------------
// Domains ("domain" and "imm" of the registry)
// ---------------------------------------------------------------------------------------------

/** Lanes of a block of 128 bits (at most the lanes of the register). */
const blockLanes = (dt, n) => Math.min(n, 128 / BITS[dt]);

/** Error text when the lane of type `dt` (bits) is out of the rule, null otherwise. */
function checkRule(rule, bits, dt, ctx) {
  if (rule === "in_tr") {
    if (!isFloat(dt) || isFloat(ctx.retDt)) return null;
    const x = Math.trunc(bitsToFloat(bits, dt));
    const w = BITS[ctx.retDt];
    const lo = isSigned(ctx.retDt) ? -Math.pow(2, w - 1) : 0;
    const hi = isSigned(ctx.retDt) ? Math.pow(2, w - 1) : Math.pow(2, w); // exclusive
    return Number.isNaN(x) || x < lo || x >= hi ? `not representable in ${ctx.retDt}` : null;
  }
  if (rule === "lt_64" && isFloat(dt)) return null;
  const v = isSigned(dt) ? BigInt.asIntN(BITS[dt], bits) : bits;
  const limit = { lt_n: ctx.n, lt_nb: blockLanes(ctx.dt, ctx.n), lt_2n: 2 * ctx.n, lt_bits: BITS[dt], lt_64: 64 }[rule];
  if (limit === undefined) return null;
  return v < 0n || v >= BigInt(limit) ? `must be in [0, ${limit - 1}]` : null;
}

/** [lo, hi] of an immediate argument ("imm" of the registry). */
function immRange(range, dt, n) {
  const nb = blockLanes(dt, n);
  return { lt_n: [0, n - 1], le_n: [0, n], lt_nb: [0, nb - 1], le_nb: [0, nb], lt_bits: [0, BITS[dt] - 1] }[range] || null;
}

// ---------------------------------------------------------------------------------------------
// State: per card, kept across the renders of the tab
// ---------------------------------------------------------------------------------------------

let simSize = 128;
let simFmt = "dec";
const cards = new Map(); // card name -> { ctx, values: {key: [text]}, result, error }

function cardState(name) {
  if (!cards.has(name)) cards.set(name, { values: {}, result: null, error: null });
  return cards.get(name);
}

/** Context of a render: what the panel needs to draw itself again. */
function contextOf(entry, code, variant) {
  const sig = parseSignature(code);
  if (sig.unsupported) return { entry, sig };
  const first = sig.args.find((a) => a.info.kind === "vd") || { info: sig.ret.kind === "s" ? { ...sig.ret, kind: "vd", lmul: "m1" } : sig.ret };
  return { entry, sig, variant, dt: first.info.dt, lmul: first.info.lmul || "m1", libm: LIBM_CALL.test(code) };
}

const argKey = (a) => `${a.name}|${a.info.kind}|${a.info.dt}`;
const limitOf = (ctx, a, n) => {
  const rule = ctx.entry.domain && ctx.entry.domain[a.name];
  if (!rule || isFloat(a.info.dt) && rule !== "lt_n") return null;
  return { lt_n: n, lt_nb: blockLanes(ctx.dt, n), lt_2n: 2 * n, lt_bits: BITS[a.info.dt], lt_64: 64 }[rule] || null;
};

/** Default text of lane `i` of argument `a`: 0, 1, 2... (within the domain), masks one lane in two. */
function defaultLane(ctx, a, i, n, preset = "iota") {
  if (a.info.kind === "vm") {
    if (preset === "all") return "1";
    if (preset === "none") return "0";
    if (preset === "random") return Math.random() < 0.5 ? "1" : "0";
    return i % 2 === 0 ? "1" : "0";
  }
  const dt = a.info.dt;
  const limit = limitOf(ctx, a, n);
  if (preset === "special" && isFloat(dt)) {
    const special = ["0", "-0", "1", "-1", "inf", "-inf", "nan", dt === "float32" ? "3.4028235e38" : "1.7976931348623157e308",
      dt === "float32" ? "1.1754944e-38" : "2.2250738585072014e-308", dt === "float32" ? "1e-45" : "5e-324"];
    return special[i % special.length];
  }
  if (preset === "random") {
    if (limit) return String(Math.floor(Math.random() * limit));
    if (isFloat(dt)) return (Math.round((Math.random() * 20 - 10) * 100) / 100).toString();
    const w = BITS[dt];
    const span = w <= 8 ? 2n ** BigInt(w) : 201n;
    const r = BigInt(Math.floor(Math.random() * Number(span)));
    return String(isSigned(dt) ? r - span / 2n : r);
  }
  const maxIota = isFloat(dt) ? Infinity : (isSigned(dt) ? 2 ** (BITS[dt] - 1) : 2 ** BITS[dt]);
  return String(i % Math.min(limit || Infinity, maxIota));
}

/** Texts of the lanes of `a`: the ones typed before when they still make sense, the defaults otherwise. */
function laneValues(ctx, st, a, n) {
  const key = argKey(a);
  const kept = st.values[key] || [];
  const out = [];
  for (let i = 0; i < n; i++) out.push(i < kept.length ? kept[i] : inFormat(defaultLane(ctx, a, i, n), a));
  st.values[key] = out;
  return out;
}

/** A default text written in the current format (the masks stay 0 / 1). */
function inFormat(text, a) {
  if (a.info.kind === "vm" || simFmt === "dec") return text;
  const p = parseLane(text, a.info.dt);
  return p.error ? text : formatLane(p.bits, a.info.dt, simFmt);
}

function scalarValue(ctx, st, a) {
  const key = argKey(a);
  if (st.values[key] === undefined) {
    const imm = ctx.entry.imm && ctx.entry.imm.arg === a.name;
    st.values[key] = [inFormat(imm ? "1" : "2", a)];
  }
  return st.values[key];
}

// ---------------------------------------------------------------------------------------------
// Rendering
// ---------------------------------------------------------------------------------------------

function laneInput(card, key, i, text, dt) {
  const parsed = parseLane(text, dt);
  return `<label class="mipp-sim-lane${parsed.error ? " invalid" : ""}" title="${escapeHtml(parsed.error ? `Lane ${i}: ${parsed.error}` : `Lane ${i}`)}">
      <span class="mipp-sim-lane-idx">${i}</span>
      <input type="text" spellcheck="false" autocomplete="off" class="mipp-sim-input" data-sim-card="${escapeHtml(card)}" data-sim-key="${escapeHtml(key)}" data-sim-lane="${i}" data-sim-dt="${dt}" value="${escapeHtml(text)}">
    </label>`;
}

function maskInput(card, key, i, text) {
  return `<label class="mipp-sim-lane mipp-sim-mask" title="Lane ${i}: ${text === "1" ? "active" : "inactive"}">
      <span class="mipp-sim-lane-idx">${i}</span>
      <input type="checkbox" class="mipp-sim-check" data-sim-card="${escapeHtml(card)}" data-sim-key="${escapeHtml(key)}" data-sim-lane="${i}" ${text === "1" ? "checked" : ""}>
    </label>`;
}

function presetButtons(card, a) {
  const presets = a.info.kind === "vm"
    ? [["alternate", "1010…"], ["all", "All"], ["none", "None"], ["random", "Random"]]
    : [["iota", "0…N-1"], ["random", "Random"], ...(isFloat(a.info.dt) ? [["special", "Special"]] : [])];
  return presets.map(([p, label]) => `<button type="button" class="mipp-sim-preset" data-sim-card="${escapeHtml(card)}" data-sim-key="${escapeHtml(argKey(a))}" data-sim-preset="${p}">${label}</button>`).join("");
}

/**
 * Opening tag of a grid of lanes of type `dt` (`mask`: checkboxes). In Hex and Bin, a column is as
 * wide as the whole text of a lane, 0x / 0b and the digits (--mipp-sim-lane-ch characters), when
 * the card has the room: capped to the width of the grid, the input then scrolls.
 */
function lanesOpen(dt, mask = false) {
  if (mask || simFmt === "dec" || !BITS[dt]) return `<div class="mipp-sim-lanes">`;
  const chars = 2 + (simFmt === "hex" ? BITS[dt] / 4 : BITS[dt]);
  return `<div class="mipp-sim-lanes mipp-sim-lanes-fit" style="--mipp-sim-lane-ch: ${chars}">`;
}

function describe(info, n) {
  if (info.kind === "s") return info.dt;
  return `${info.kind === "vm" ? "mask of " : ""}${info.dt} × ${n}`;
}

function renderArg(card, ctx, st, a) {
  const n = lanesOf(a.info, simSize);
  const key = argKey(a);
  if (a.info.kind === "s") {
    const imm = ctx.entry.imm && ctx.entry.imm.arg === a.name;
    const r = imm ? immRange(ctx.entry.imm.range, ctx.dt, lanesOf({ kind: "vd", dt: ctx.dt, lmul: ctx.lmul }, simSize)) : null;
    return `<div class="mipp-sim-arg">
        <div class="mipp-sim-arg-head"><code>${escapeHtml(a.name)}</code><span class="mipp-sim-arg-type">${escapeHtml(a.info.dt)}${r ? `, immediate in [${r[0]}, ${r[1]}]` : ""}</span></div>
        ${lanesOpen(a.info.dt)}${laneInput(card, key, 0, scalarValue(ctx, st, a)[0], a.info.dt).replace(/<span class="mipp-sim-lane-idx">0<\/span>/, "")}</div>
      </div>`;
  }
  const values = laneValues(ctx, st, a, n);
  const rule = ctx.entry.domain && ctx.entry.domain[a.name];
  const lanes = values.map((v, i) => (a.info.kind === "vm" ? maskInput(card, key, i, v) : laneInput(card, key, i, v, a.info.dt))).join("");
  return `<div class="mipp-sim-arg">
      <div class="mipp-sim-arg-head"><code>${escapeHtml(a.name)}</code><span class="mipp-sim-arg-type">${escapeHtml(describe(a.info, n))}${rule ? `, domain <code>${escapeHtml(rule)}</code>` : ""}</span>
        <span class="mipp-sim-presets">${presetButtons(card, a)}</span></div>
      ${lanesOpen(a.info.dt, a.info.kind === "vm")}${lanes}</div>
    </div>`;
}

function renderResult(ctx, st) {
  if (st.error) return `<div class="mipp-sim-error" role="alert">${escapeHtml(st.error)}</div>`;
  const r = st.result;
  if (!r || r.name !== ctx.sig.name || r.size !== simSize) return "";
  const block = (title, info, lanes, note) => {
    const cells = lanes.map((bits, i) => {
      if (info.kind === "vm" && simFmt === "dec") {
        const on = bits !== 0n;
        return `<span class="mipp-sim-out mipp-sim-mask ${on ? "on" : "off"}" title="Lane ${i}: ${on ? "active" : "inactive"} (${formatLane(bits, info.dt, "hex")})"><span class="mipp-sim-lane-idx">${i}</span><span class="mipp-sim-out-val">${on ? "1" : "0"}</span></span>`;
      }
      const idx = info.kind === "s" ? "" : `<span class="mipp-sim-lane-idx">${i}</span>`;
      return `<span class="mipp-sim-out">${idx}<span class="mipp-sim-out-val">${escapeHtml(formatLane(bits, info.dt, simFmt))}</span></span>`;
    }).join("");
    return `<div class="mipp-sim-arg mipp-sim-result${st.flash ? " mipp-sim-flash" : ""}">
      <div class="mipp-sim-arg-head"><strong>${title}</strong><span class="mipp-sim-arg-type">${escapeHtml(describe(info, lanes.length) + note)}</span></div>
      ${lanesOpen(info.dt, info.kind === "vm" && simFmt === "dec")}${cells}</div>
    </div>`;
  };
  // the outputs written through a pointer (`*vd1` of frexp, `*s0` of argmin), after the result
  const outs = (ctx.sig.outs || []).map((o, j) =>
    block(`<code>*${escapeHtml(o.name)}</code>`, o.info, (r.outs || [])[j] || [], ", written by the function")).join("");
  return block("Result", ctx.sig.ret, r.lanes, "") + outs;
}

function renderPanel(card, ctx) {
  const st = cardState(card);
  const sizeOptions = SIZES.map((s) => `<option value="${s}" ${s === simSize ? "selected" : ""}>${s} bits</option>`).join("");
  const fmts = [["dec", "Dec"], ["hex", "Hex"], ["bin", "Bin"]].map(([f, l]) => `<button type="button" class="mipp-segment-btn ${simFmt === f ? "active" : ""}" data-sim-card="${escapeHtml(card)}" data-sim-fmt="${f}">${l}</button>`).join("");
  return `<div class="mipp-sim" data-sim-panel="${escapeHtml(card)}">
      <div class="mipp-sim-head">
        <span class="mipp-code-box-title">Simulator</span>
        <label class="mipp-sim-size">Register size
          <select class="mipp-sim-size-select" data-sim-card="${escapeHtml(card)}">${sizeOptions}</select>
        </label>
        <div class="mipp-segmented-group mipp-sim-fmt" role="group" aria-label="Number format">${fmts}</div>
      </div>
      <div class="mipp-sim-body">
        ${ctx.sig.args.map((a) => renderArg(card, ctx, st, a)).join("")}
        <div class="mipp-sim-actions">
          <button type="button" class="mipp-sim-run" data-sim-card="${escapeHtml(card)}">${ICON_RUN}<span>Evaluate</span></button>
          <span class="mipp-sim-hint">Decimal, <code>0x</code> / <code>0b</code> (bits of the lane${isFloat(ctx.dt) ? ", or a C hexadecimal float <code>0x1.8p3</code>" : ""})${isFloat(ctx.dt) ? ", <code>nan</code>, <code>inf</code>, <code>-0</code>" : ""}.</span>
        </div>
        <div class="mipp-sim-output">${renderResult(ctx, st)}</div>
        ${ctx.libm ? `<div class="mipp-sim-note">${ICON_INFO}<span>The C library calls run with the libm of musl (wasi-libc): their last bit may differ from glibc and from the SIMD implementations.</span></div>` : ""}
      </div>
    </div>`;
}

/**
 * Simulator of the Semantics tab of `entry`, under the shown `code` (variant `variant`).
 * A note instead for the functions it does not support.
 */
export function renderScalarSim(entry, code, variant) {
  bindOnce();
  const ctx = contextOf(entry, code, variant);
  if (ctx.sig.unsupported) {
    const why = ctx.sig.unsupported === "pointer"
      ? "The simulator does not support the functions that read or write memory (pointer or array argument) yet."
      : "The simulator does not support this function yet.";
    return `<div class="mipp-algo-note mipp-sim-unsupported" title="${escapeHtml(why)}"><span class="mipp-algo-note-icon">${ICON_INFO}</span><span>${escapeHtml(why)}</span></div>`;
  }
  cardState(entry.name).ctx = ctx;
  return renderPanel(entry.name, ctx);
}

function redraw(card, focus) {
  const st = cards.get(card);
  const el = document.querySelector(`.mipp-sim[data-sim-panel="${CSS.escape(card)}"]`);
  if (!st || !st.ctx || !el) return;
  el.outerHTML = renderPanel(card, st.ctx);
  st.flash = false; // the flash of an evaluation plays once, not at the next drawings (size, format)
  if (focus) {
    const again = document.querySelector(`.mipp-sim[data-sim-panel="${CSS.escape(card)}"] ${focus}`);
    if (again) again.focus();
  }
}

// ---------------------------------------------------------------------------------------------
// Evaluation
// ---------------------------------------------------------------------------------------------

let indexPromise = null;
const modules = new Map();

function loadIndex() {
  if (!indexPromise) {
    indexPromise = fetch(DATA_DIR + "index.json").then((r) => {
      if (!r.ok) throw new Error("The simulator is not built in this copy of the documentation (gen_mipp_docs.py --only simulator).");
      return r.json();
    });
    indexPromise.catch(() => { indexPromise = null; });
  }
  return indexPromise;
}

function loadModule(size, lmul) {
  const key = `${size}_${lmul}`;
  if (!modules.has(key)) {
    const p = fetch(`${DATA_DIR}scalar_${key}.wasm`)
      .then((r) => {
        if (!r.ok) throw new Error(`Unable to load the module of the simulator (${size} bits, ${lmul}): HTTP ${r.status}`);
        return r.arrayBuffer();
      })
      // no system call is used: every WASI import is a stub
      .then((buf) => WebAssembly.instantiate(buf, { wasi_snapshot_preview1: new Proxy({}, { get: () => () => 0 }) }))
      .then((res) => res.instance);
    p.catch(() => modules.delete(key));
    modules.set(key, p);
  }
  return modules.get(key);
}

function writeLane(view, offset, bits, dt) {
  const w = BITS[dt];
  if (w === 8) view.setUint8(offset, Number(bits));
  else if (w === 16) view.setUint16(offset, Number(bits), true);
  else if (w === 32) view.setUint32(offset, Number(bits), true);
  else view.setBigUint64(offset, bits, true);
}

function readLane(view, offset, dt) {
  const w = BITS[dt];
  if (w === 8) return BigInt(view.getUint8(offset));
  if (w === 16) return BigInt(view.getUint16(offset, true));
  if (w === 32) return BigInt(view.getUint32(offset, true));
  return view.getBigUint64(offset, true);
}

/** Arguments as bits, checked against the domains: {args: [[bits]]} or {error}. */
function collectArgs(ctx, st) {
  const n = lanesOf({ kind: "vd", dt: ctx.dt, lmul: ctx.lmul }, simSize);
  const maskArg = ctx.variant && ctx.variant !== "unmasked" ? ctx.sig.args.find((a) => a.name === "vm0") : null;
  const active = (i) => !maskArg || st.values[argKey(maskArg)][i] === "1";
  const out = [];
  for (const a of ctx.sig.args) {
    const texts = a.info.kind === "s" ? scalarValue(ctx, st, a) : laneValues(ctx, st, a, lanesOf(a.info, simSize));
    const bits = [];
    for (let i = 0; i < texts.length; i++) {
      if (a.info.kind === "vm") { bits.push(texts[i] === "1" ? (1n << BigInt(BITS[a.info.dt])) - 1n : 0n); continue; }
      const p = parseLane(texts[i], a.info.dt);
      const where = a.info.kind === "s" ? a.name : `${a.name}, lane ${i}`;
      if (p.error) return { error: `${where}: ${p.error}.` };
      if (a.info.kind === "s" && ctx.entry.imm && ctx.entry.imm.arg === a.name) {
        const r = immRange(ctx.entry.imm.range, ctx.dt, n);
        const v = isSigned(a.info.dt) ? BigInt.asIntN(BITS[a.info.dt], p.bits) : p.bits;
        if (r && (v < BigInt(r[0]) || v > BigInt(r[1]))) return { error: `${where}: the immediate must be in [${r[0]}, ${r[1]}] (undefined behavior otherwise).` };
      }
      const rule = ctx.entry.domain && ctx.entry.domain[a.name];
      if (rule && a.info.kind === "vd" && active(i)) {
        const err = checkRule(rule, p.bits, a.info.dt, { n, dt: ctx.dt, retDt: ctx.sig.ret.dt });
        if (err) return { error: `${where}: ${err} (undefined behavior otherwise, domain ${rule}).` };
      }
      bits.push(p.bits);
    }
    out.push(bits);
  }
  return { args: out };
}

/** Runs the reference on the values of the panel; `focus`: selector of the element focused again after the drawing. */
async function evaluate(card, focus) {
  const st = cards.get(card);
  if (!st || !st.ctx) return;
  const ctx = st.ctx;
  st.result = null;
  st.error = null;
  const c = collectArgs(ctx, st);
  if (c.error) { st.error = c.error; redraw(card, focus); return; }
  try {
    const index = await loadIndex();
    const slot = index.slot;
    // the module of the LMUL of the function: the one in its name (the result may have another one)
    const lmul = /_(m1|m2|m4|m8|d2)$/.exec(ctx.sig.name)[1];
    const inst = await loadModule(simSize, lmul);
    const fn = inst.exports[ctx.sig.name];
    if (typeof fn !== "function") throw new Error(`${ctx.sig.name} is not in the module of the simulator.`);
    const base = inst.exports.buffer();
    const view = new DataView(inst.exports.memory.buffer);
    const outs = ctx.sig.outs || [];
    new Uint8Array(inst.exports.memory.buffer, base, slot * (ctx.sig.args.length + outs.length + 1)).fill(0);
    ctx.sig.args.forEach((a, k) => {
      const w = BITS[a.info.dt] / 8;
      c.args[k].forEach((bits, i) => writeLane(view, base + (k + 1) * slot + i * w, bits, a.info.dt));
    });
    fn();
    const ret = ctx.sig.ret;
    const n = lanesOf(ret, simSize);
    const after = new DataView(inst.exports.memory.buffer);
    const lanes = [];
    for (let i = 0; i < n; i++) lanes.push(readLane(after, base + i * (BITS[ret.dt] / 8), ret.dt));
    // the lanes of each output, in the slots after the arguments
    const outVals = outs.map((o, j) => Array.from({ length: lanesOf(o.info, simSize) }, (_, i) =>
      readLane(after, base + (ctx.sig.args.length + 1 + j) * slot + i * (BITS[o.info.dt] / 8), o.info.dt)));
    st.result = { name: ctx.sig.name, size: simSize, lanes, outs: outVals };
    st.flash = true; // even when the result is the same as before: the evaluation is visible
  } catch (e) {
    st.error = e instanceof WebAssembly.RuntimeError ? `The reference stopped: ${e.message}.` : (e.message || String(e));
  }
  redraw(card, focus);
}

// ---------------------------------------------------------------------------------------------
// Events: delegated once on the document (the tab is drawn again by the Explorer)
// ---------------------------------------------------------------------------------------------

let bound = false;
function bindOnce() {
  if (bound || typeof document === "undefined") return;
  bound = true;

  document.addEventListener("input", (e) => {
    const el = e.target.closest && e.target.closest(".mipp-sim-input");
    if (!el) return;
    const st = cards.get(el.dataset.simCard);
    if (!st) return;
    const values = st.values[el.dataset.simKey];
    if (values) values[Number(el.dataset.simLane)] = el.value;
    const err = parseLane(el.value, el.dataset.simDt).error;
    const lane = el.closest(".mipp-sim-lane");
    lane.classList.toggle("invalid", Boolean(err));
    lane.title = err ? `Lane ${el.dataset.simLane}: ${err}` : `Lane ${el.dataset.simLane}`;
  });

  // Enter in a lane (value or mask) evaluates, and the same lane keeps the focus: the panel is drawn again
  document.addEventListener("keydown", (e) => {
    const el = e.target.closest && e.target.closest(".mipp-sim-input, .mipp-sim-check");
    if (!el || e.key !== "Enter") return;
    e.preventDefault();
    const cls = el.classList.contains("mipp-sim-check") ? ".mipp-sim-check" : ".mipp-sim-input";
    evaluate(el.dataset.simCard, `${cls}[data-sim-key="${CSS.escape(el.dataset.simKey)}"][data-sim-lane="${CSS.escape(el.dataset.simLane)}"]`);
  });

  document.addEventListener("change", (e) => {
    const check = e.target.closest && e.target.closest(".mipp-sim-check");
    if (check) {
      const st = cards.get(check.dataset.simCard);
      if (st && st.values[check.dataset.simKey]) st.values[check.dataset.simKey][Number(check.dataset.simLane)] = check.checked ? "1" : "0";
      check.closest(".mipp-sim-lane").title = `Lane ${check.dataset.simLane}: ${check.checked ? "active" : "inactive"}`;
      return;
    }
    const size = e.target.closest && e.target.closest(".mipp-sim-size-select");
    if (size) {
      simSize = Number(size.value);
      // every open panel follows the size
      for (const card of cards.keys()) redraw(card);
    }
  });

  document.addEventListener("click", (e) => {
    const t = e.target.closest && e.target.closest("[data-sim-card]");
    if (!t || t.tagName === "INPUT" || t.tagName === "SELECT") return;
    const card = t.dataset.simCard;
    const st = cards.get(card);
    if (!st || !st.ctx) return;
    e.stopPropagation();
    if (t.dataset.simFmt) {
      simFmt = t.dataset.simFmt;
      // the typed values are written again in the new format (the invalid ones are left as typed)
      for (const s of cards.values()) {
        for (const [key, texts] of Object.entries(s.values)) {
          const [, kind, dt] = key.split("|");
          if (kind === "vm") continue;
          s.values[key] = texts.map((x) => {
            const p = parseLane(x, dt);
            if (p.error) return x;
            const y = formatLane(p.bits, dt, simFmt);
            return parseLane(y, dt).bits === p.bits ? y : x; // kept when the text would lose bits (payload of a NaN)
          });
        }
      }
      for (const c of cards.keys()) redraw(c);
    } else if (t.dataset.simPreset) {
      const a = st.ctx.sig.args.find((x) => argKey(x) === t.dataset.simKey);
      if (a) {
        const n = lanesOf(a.info, simSize);
        st.values[t.dataset.simKey] = Array.from({ length: n }, (_, i) => inFormat(defaultLane(st.ctx, a, i, n, t.dataset.simPreset), a));
        redraw(card);
      }
    } else if (t.classList.contains("mipp-sim-run")) {
      evaluate(card);
    }
  });
}
