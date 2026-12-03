/**
 * MIPP API Explorer - Data Fetching & Dynamic Indexing
 */

export let apiData = [];
export let apiMetadata = {
  isas: {},
  datatypes: {},
  datatype_groups: {},
  mask_modes: {},
  levels: {},
  categories: [],
  primitives: []
};

export let ALL_SIMD_EXTS = [];
export let SIMD_EXT_DISPLAY_NAMES = {};
export let ALL_CATEGORIES = [];
export let ALL_LEVELS = [0, 1, 2, 3];
export let LEVEL_DESCRIPTIONS = {};

export function matchesDatatype(dt, selectedTypes) {
  if (!dt || !selectedTypes || selectedTypes.length === 0) return false;
  if (selectedTypes.includes(dt)) return true;
  if (dt.includes(",")) {
    return dt.split(",").some((p) => selectedTypes.includes(p.trim()));
  }
  return false;
}

export let ALL_DATATYPES = [
  { id: "float64", label: "float64", group: "floats" },
  { id: "float32", label: "float32", group: "floats" },
  { id: "int64", label: "int64", group: "signed" },
  { id: "int32", label: "int32", group: "signed" },
  { id: "int16", label: "int16", group: "signed" },
  { id: "int8", label: "int8", group: "signed" },
  { id: "uint64", label: "uint64", group: "unsigned" },
  { id: "uint32", label: "uint32", group: "unsigned" },
  { id: "uint16", label: "uint16", group: "unsigned" },
  { id: "uint8", label: "uint8", group: "unsigned" },
];

export let DATATYPE_GROUPS = {
  floats:   { id: "floats",   label: "Floats",   types: ["float64", "float32"] },
  signed:   { id: "signed",   label: "Signed",   types: ["int64", "int32", "int16", "int8"] },
  unsigned: { id: "unsigned", label: "Unsigned", types: ["uint64", "uint32", "uint16", "uint8"] },
};

export let ALL_MASK_MODES = ["unmasked", "maskm", "maskz", "masks"];
export let MASK_MODES_INFO = {
  unmasked: { id: "unmasked", label: "unmasked", badge_class: "mask-unmasked", description: "Unpredicated standard vector operation", obj_support: true },
  maskm:    { id: "maskm",    label: "maskm",    badge_class: "mask-maskm",    description: "Merge-masked: inactive lanes keep the first operand", obj_support: true },
  maskz:    { id: "maskz",    label: "maskz",    badge_class: "mask-maskz",    description: "Predicated execution with zeroing for false lanes", obj_support: true },
  masks:    { id: "masks",    label: "masks",    badge_class: "mask-masks",    description: "Predicated execution with explicit fallback source register", obj_support: true },
};

// The API index lists the variants of a function with their short names (`variants`: "u", "m", "z", "s").
// Returns the flags object used by the components: { unmasked, mask, maskz, masks } (true when supported).
const VARIANT_TO_MODE = { u: "unmasked", m: "maskm", z: "maskz", s: "masks" };
export function maskSupportOf(entry) {
  const flags = {};
  for (const v of (entry && entry.variants) || []) {
    if (VARIANT_TO_MODE[v]) flags[VARIANT_TO_MODE[v]] = true;
  }
  return flags;
}

// The functions that change the LMUL (lo, hi, combine, wcvt, ncvt) do not exist for every LMUL: the
// index gives the LMULs where they are defined (`prototypes.defined_lmuls`). Absent: defined everywhere.
export function isLmulUndefined(entry, lmulKey) {
  const defined = entry && entry.prototypes && entry.prototypes.defined_lmuls;
  return Array.isArray(defined) && !defined.includes(String(lmulKey));
}

export function undefinedLmulNotice(entry, lmulKey) {
  const label = String(lmulKey) === "-2" ? "LMUL=1/2 (d2)" : `LMUL=${lmulKey}`;
  const defined = ((entry.prototypes && entry.prototypes.defined_lmuls) || [])
    .map((l) => (String(l) === "-2" ? "1/2" : l))
    .join(", ");
  return `
    <div class="mipp-lmul-undefined" style="padding: 0.75rem 1rem; border-left: 3px solid #f59e0b; background: var(--md-default-bg-color--lighter, #f1f5f9); border-radius: 6px; font-size: 0.88rem;">
      <strong><code>${entry.name}</code> is not defined for ${label}.</strong>
      The result would be in an LMUL that does not exist.
      Defined for LMUL: ${defined || "none"}.
    </div>`;
}

export let DT_INFO = {};
export let allPrimitiveNamesDesc = [];

// Dynamically extracted intrinsic prefixes from JSON
export let DYNAMIC_INTRINSIC_PREFIXES = [];

export function isIntrinsicPrefixTyped(q) {
  if (!q || q.length < 2) return false;
  const qLow = q.trim().toLowerCase();
  for (const p of DYNAMIC_INTRINSIC_PREFIXES) {
    if (p === "v") {
      // For single letter 'v', require at least 3 characters (e.g. vadd, vbsl, vneg, vfmsub)
      if (qLow.startsWith("v") && qLow.length >= 3) return true;
    } else {
      if (qLow.startsWith(p) || p.startsWith(qLow)) return true;
    }
  }
  return false;
}

// Reverse Intrinsic Index: intrinsic_name_lower -> Set of primitive names
export const INTRINSIC_INDEX = new Map();

export async function loadApiData() {
  if (apiData.length > 0) return apiData;

  // Resolved from this module (assets/explorer/data.js), so it does not depend on
  // the page URL nor on the site base path (e.g. /MIPP/ on GitHub Pages).
  // "no-cache" revalidates with the server (ETag / Last-Modified): the file is
  // downloaded again only when it changed, otherwise the browser cache answers.
  const dataUrl = new URL("../data/mipp_api_index.json", import.meta.url).href;

  let resp;
  try {
    resp = await fetch(dataUrl, { cache: "no-cache" });
  } catch (err) {
    throw new Error(`Unable to load ${dataUrl}: ${err.message}`);
  }
  if (!resp.ok) throw new Error(`Unable to load ${dataUrl}: HTTP ${resp.status}`);

  // Content-Length is the size on the wire: with gzip / brotli it is smaller than
  // the decoded stream, so only show a percentage for an uncompressed response.
  const contentLength = parseInt(resp.headers.get("content-length") || "0", 10);
  const totalBytes = resp.headers.get("content-encoding") ? 0 : contentLength;
  const fillEl = document.getElementById("mipp-load-progress-fill");
  const textEl = document.getElementById("mipp-load-progress-text");
  const mb = (n) => (n / (1024 * 1024)).toFixed(1);
  // Unknown total size: animated bar instead of a bar stuck at 0%
  if (totalBytes === 0 && fillEl) {
    fillEl.style.width = "";
    fillEl.classList.add("mipp-loading-bar-fill--indeterminate");
  }

  let rawObj;
  if (resp.body && window.ReadableStream) {
    const reader = resp.body.getReader();
    let loadedBytes = 0;
    const chunks = [];
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      loadedBytes += value.length;
      if (totalBytes > 0) {
        const pct = Math.min(100, Math.round((loadedBytes / totalBytes) * 100));
        if (fillEl) fillEl.style.width = `${pct}%`;
        if (textEl) textEl.textContent = `${pct}% (${mb(loadedBytes)} MB / ${mb(totalBytes)} MB)`;
      } else if (textEl) {
        textEl.textContent = `${mb(loadedBytes)} MB`;
      }
    }
    const allChunks = new Uint8Array(loadedBytes);
    let pos = 0;
    for (const chunk of chunks) {
      allChunks.set(chunk, pos);
      pos += chunk.length;
    }
    rawObj = JSON.parse(new TextDecoder("utf-8").decode(allChunks));
  } else {
    rawObj = await resp.json();
  }

  if (Array.isArray(rawObj)) {
    apiData = rawObj;
    apiMetadata = { primitives: rawObj, isas: {}, datatypes: {}, levels: {} };
  } else {
    apiData = rawObj.primitives || [];
    apiMetadata = rawObj;
  }
  initApiDataIndexes(apiData, apiMetadata);
  return apiData;
}

// Details of the functions (scalar reference, scalar macros, test specification),
// in a separate file (generator/gen_mipp_api_data.py, API_DETAIL_FIELDS): only read
// once a card tab or the Algorithm modal is opened, so loaded after the first
// display. Merged into the entries of apiData; apiDetailsLoaded tells the views
// whether to show them or a loading note.
export let apiDetailsLoaded = false;
let apiDetailsPromise = null;

export function loadApiDetails() {
  if (apiDetailsPromise) return apiDetailsPromise;
  const detailsUrl = new URL("../data/mipp_api_details.json", import.meta.url).href;
  apiDetailsPromise = fetch(detailsUrl, { cache: "no-cache" })
    .then((resp) => {
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      return resp.json();
    })
    .then((details) => {
      // "scalar_macros" of a function: the names of the macros of its scalar references, whose
      // definitions are written once in the index (apiMetadata.scalar_macros)
      const macroDefs = (apiMetadata && apiMetadata.scalar_macros) || {};
      for (const entry of apiData) {
        if (details[entry.name]) Object.assign(entry, details[entry.name]);
        if (Array.isArray(entry.scalar_macros)) {
          entry.scalar_macros = Object.fromEntries(
            entry.scalar_macros.filter((n) => macroDefs[n]).map((n) => [n, macroDefs[n]]));
        }
      }
      apiDetailsLoaded = true;
      return apiData;
    })
    .catch((err) => {
      apiDetailsPromise = null; // allow a later retry
      throw new Error(`Unable to load ${detailsUrl}: ${err.message}`);
    });
  return apiDetailsPromise;
}

export function initApiDataIndexes(data, metadata = null) {
  if (data && Array.isArray(data)) apiData = data;
  if (metadata) apiMetadata = metadata;
  const rawExts = metadata && (metadata.simd_exts || metadata.isas);
  if (rawExts && Object.keys(rawExts).length > 0) {
    // Exception for the explorer UI: do not display the "scalar" pseudo-extension
    ALL_SIMD_EXTS = Object.keys(rawExts).filter((id) => id.toLowerCase() !== "scalar");
    SIMD_EXT_DISPLAY_NAMES = {};
    for (const [id, meta] of Object.entries(rawExts)) {
      if (id.toLowerCase() === "scalar") continue;
      SIMD_EXT_DISPLAY_NAMES[id] = meta.label || id.toUpperCase();
    }
  }

  if (metadata && metadata.datatypes && Object.keys(metadata.datatypes).length > 0) {
    ALL_DATATYPES = Object.entries(metadata.datatypes).map(([id, info]) => ({
      id,
      label: info.label || id,
      group: info.group || "general"
    }));
    DT_INFO = metadata.datatypes;
  }

  if (metadata && metadata.datatype_groups && Object.keys(metadata.datatype_groups).length > 0) {
    DATATYPE_GROUPS = metadata.datatype_groups;
  }

  if (metadata && metadata.mask_modes && Object.keys(metadata.mask_modes).length > 0) {
    ALL_MASK_MODES = Object.keys(metadata.mask_modes);
    MASK_MODES_INFO = metadata.mask_modes;
  }

  if (metadata && metadata.levels && Object.keys(metadata.levels).length > 0) {
    LEVEL_DESCRIPTIONS = {};
    for (const [lvl, info] of Object.entries(metadata.levels)) {
      LEVEL_DESCRIPTIONS[lvl] = info.name;
    }
  }

  if (metadata && metadata.categories && Array.isArray(metadata.categories) && metadata.categories.length > 0) {
    ALL_CATEGORIES = [...metadata.categories];
  } else if (data && Array.isArray(data)) {
    ALL_CATEGORIES = Array.from(new Set(data.flatMap((e) => e.categories || [e.category]).filter(Boolean))).sort();
  }

  if (!data || !Array.isArray(data)) return;
  allPrimitiveNamesDesc = data.map((e) => e.name.toLowerCase()).sort((a, b) => b.length - a.length);

  // Dynamically extract intrinsic prefixes from metadata and all entry intrinsics
  const prefixSet = new Set();

  if (metadata && metadata.isas) {
    for (const [isa, meta] of Object.entries(metadata.isas)) {
      if (meta.datatypes) {
        for (const dt of Object.values(meta.datatypes)) {
          if (dt.reg) {
            const mX86 = dt.reg.match(/^__m(\d+)/);
            if (mX86) {
              const bits = mX86[1];
              if (bits === "128") {
                prefixSet.add("_mm_");
                prefixSet.add("_mm");
              } else {
                prefixSet.add(`_mm${bits}_`);
                prefixSet.add(`_mm${bits}`);
                prefixSet.add("_mm");
              }
            }
            if (dt.reg.startsWith("sv")) {
              prefixSet.add("sv_");
              prefixSet.add("sv");
            }
          }
        }
      }
      if (meta.define) {
        const mRiscv = meta.define.match(/__(riscv)_[a-z0-9_]+/);
        if (mRiscv) {
          prefixSet.add(`__${mRiscv[1]}_`);
          prefixSet.add(`__${mRiscv[1]}`);
        }
      }
    }
  }

  // Build Reverse Hardware Intrinsics & C99 Names Index
  INTRINSIC_INDEX.clear();
  for (const entry of data) {
    if (!entry._c99_names) {
      const set = new Set();
      if (entry.prototypes && entry.prototypes.c99) {
        const m = entry.prototypes.c99.match(/\b(mipp_[a-zA-Z0-9_]+)\(/);
        if (m) set.add(m[1].toLowerCase());
      }
      if (entry.prototypes && entry.prototypes.c99_samples) {
        for (const lmul in entry.prototypes.c99_samples) {
          const lmulObj = entry.prototypes.c99_samples[lmul];
          if (!lmulObj || typeof lmulObj !== "object") continue;
          for (const mask in lmulObj) {
            const protos = lmulObj[mask];
            if (!Array.isArray(protos)) continue;
            for (const p of protos) {
              const m = p.match(/\b(mipp_[a-zA-Z0-9_]+)\(/);
              if (m) set.add(m[1].toLowerCase());
            }
          }
        }
      }
      entry._c99_names = Array.from(set);
    }

    // Populate INTRINSIC_INDEX and dynamic prefixes from vendor_intrinsics_reverse_index
    if (Array.isArray(entry.vendor_intrinsics_reverse_index)) {
      for (const intr of entry.vendor_intrinsics_reverse_index) {
        const clean = intr.trim().toLowerCase();
        if (clean) {
          if (!INTRINSIC_INDEX.has(clean)) {
            INTRINSIC_INDEX.set(clean, new Set());
          }
          INTRINSIC_INDEX.get(clean).add(entry.name);

          // Extract prefix from intrinsic name dynamically
          if (clean.startsWith("__")) {
            const m = clean.match(/^(__[a-z0-9]+_)/);
            if (m) {
              prefixSet.add(m[1]);
              prefixSet.add(m[1].slice(0, -1));
            }
          } else if (clean.startsWith("_")) {
            const m = clean.match(/^(_[a-z0-9]+_)/);
            if (m) {
              prefixSet.add(m[1]);
              prefixSet.add(m[1].slice(0, -1));
              const base = m[1].match(/^(_[a-z]+)/);
              if (base) prefixSet.add(base[1]);
            }
          } else if (clean.startsWith("sv")) {
            prefixSet.add("sv");
            prefixSet.add("sv_");
          } else if (clean.startsWith("v")) {
            const m = clean.match(/^(v[a-z0-9]+?q_)/);
            if (m) prefixSet.add(m[1]);
            prefixSet.add("v");
          }
        }
      }
    }


    if (entry.isa_support) {
      for (const [isa, support] of Object.entries(entry.isa_support)) {
        if (support.intrinsics) {
          for (const intr of support.intrinsics) {
            const clean = intr.trim().toLowerCase();
            if (clean) {
              if (!INTRINSIC_INDEX.has(clean)) {
                INTRINSIC_INDEX.set(clean, new Set());
              }
              INTRINSIC_INDEX.get(clean).add(entry.name);
            }
          }
        }
      }
    }
  }

  DYNAMIC_INTRINSIC_PREFIXES = Array.from(prefixSet).sort((a, b) => b.length - a.length);
}

/**
 * Key of a feature flag in the state of the Algorithm modal (`algoModalData.features`). The
 * identifiers are unique within an ISA only (FMA is a flag of SSE, AVX and NEON, with its own
 * default on each): the state is kept per ISA. The selected tier of an ISA is under its name.
 */
export const flagKey = (isa, id) => `${isa}:${id}`;

/**
 * Level of the function of `info` (its `isa_support` for one ISA) for a datatype, a mask variant
 * and an LMUL, as the generated headers label it: the level of LMUL 1 (`by_datatype`,
 * `masked_by_datatype`), unless `levels_by_lmul` / `masked_levels_by_lmul` give another one for
 * this LMUL (an LMUL wrapper has the level of the function it calls).
 */
export function levelAt(info, dt, mask, lmulKey) {
  const lk = String(lmulKey);
  if (!mask || mask === "unmasked") {
    const atLmul = info.levels_by_lmul && info.levels_by_lmul[lk];
    if (atLmul && atLmul[dt] !== undefined) return atLmul[dt];
    if (info.by_datatype && info.by_datatype[dt] !== undefined) return info.by_datatype[dt];
    return info.overall_level !== undefined ? info.overall_level : 3;
  }
  const atLmul = info.masked_levels_by_lmul && info.masked_levels_by_lmul[lk] && info.masked_levels_by_lmul[lk][mask];
  if (atLmul && atLmul[dt] !== undefined) return atLmul[dt];
  const masked = info.masked_by_datatype ? info.masked_by_datatype[mask] : null;
  return masked && masked[dt] !== undefined ? masked[dt] : 2;
}

/**
 * Features of the ISA that the level of `info` (`isa_support` of one ISA) requires for `dt`:
 * { ids, any }, `any` when one of them is enough (`required_features_mode`: a condition
 * `defined(A) || defined(B)`), otherwise all of them are needed.
 */
export function requiredFeaturesOf(info, dt) {
  const req = info && info.required_features ? info.required_features[dt] : null;
  const ids = [].concat(req || []);
  const any = Boolean(info && info.required_features_mode && info.required_features_mode[dt] === "any" && ids.length > 1);
  return { ids, any };
}

/** Label of a feature of an ISA (`AVX-512VL` for `AVX512VL`), its identifier when unknown. */
export function featureLabel(isa, id) {
  const items = (apiMetadata.isas && apiMetadata.isas[isa] && apiMetadata.isas[isa].features && apiMetadata.isas[isa].features.items) || [];
  const item = items.find((it) => it.id === id);
  return item ? (item.label || item.id) : id;
}

/**
 * State of the features of every ISA when the Algorithm modal opens: the defaults, plus on
 * `currentIsa` the features a level requires (`reqFeature`: identifiers, as an array or separated
 * by commas).
 */
export function getDefaultFeaturesForModal(reqFeature = null, currentIsa = null) {
  const features = {};
  if (apiMetadata && apiMetadata.isas) {
    for (const [isaName, isaMeta] of Object.entries(apiMetadata.isas)) {
      const fMeta = isaMeta.features;
      if (!fMeta || !Array.isArray(fMeta.items)) continue;
      const isHierarchy = fMeta.mode === "hierarchy";
      const isMixed = fMeta.mode === "mixed";
      const tierItems = fMeta.items.filter((it) => isHierarchy || (isMixed && it.type === "tier"));
      const flagItems = fMeta.items.filter((it) => it.type === "flag" || (!isHierarchy && !isMixed));

      if (tierItems.length > 0) {
        const defaultTier = fMeta.default || (tierItems.length ? tierItems[tierItems.length - 1].id : "");
        features[isaName] = defaultTier;
      }
      if (flagItems.length > 0) {
        for (const it of flagItems) {
          features[flagKey(isaName, it.id)] = (it.default !== false);
        }
      }
    }
  }
  const required = [].concat(reqFeature || []).flatMap((id) => String(id).split(",")).filter(Boolean);
  for (const id of currentIsa ? required : []) {
    features[flagKey(currentIsa, id)] = true;
    const fMeta = apiMetadata && apiMetadata.isas && apiMetadata.isas[currentIsa] && apiMetadata.isas[currentIsa].features;
    if (fMeta && (fMeta.mode === "hierarchy" || fMeta.mode === "mixed")) {
      const tierItems = (fMeta.items || []).filter((it) => fMeta.mode === "hierarchy" || it.type === "tier");
      if (tierItems.some((it) => it.id === id)) features[currentIsa] = id;
    }
  }
  return features;
}
