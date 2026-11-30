/**
 * MIPP API Explorer - Reactive State & URL Synchronization
 */
import { VALID_CARD_TABS } from "./explorer.config.js";
import { ALL_SIMD_EXTS, ALL_CATEGORIES, ALL_DATATYPES, ALL_MASK_MODES, ALL_LEVELS, getDefaultFeaturesForModal, apiMetadata, flagKey } from "./data.js";

export const state = {
  query: "",
  searchField: "all", // 'all' | 'name' | 'desc' | 'proto' | 'hw'
  flavor: "cpp", // 'c99' | 'cpp' | 'obj'
  lmul: "1", // '1' | '2' | '4' | '8' | '-2'
  fontSize: (typeof localStorage !== "undefined" && typeof localStorage.getItem === "function" ? localStorage.getItem("mipp_font_size") : null) || (typeof window !== "undefined" && window.innerWidth <= 768 ? "sm" : "md"),
  selectedSimdExts: [...ALL_SIMD_EXTS],
  selectedLevels: [0, 1, 2, 3],
  intersectionMode: false, // false: Union (∪), true: Intersection (∩)
  selectedCategories: [],
  selectedTypes: [],
  maskVariant: "unmasked", // 'unmasked' | 'maskm' | 'maskz' | 'masks'
  get selectedMaskModes() {
    return [this.maskVariant || "unmasked"];
  },
  set selectedMaskModes(val) {
    if (Array.isArray(val)) {
      this.maskVariant = val.find((x) => x !== "unmasked") || val[0] || "unmasked";
    } else if (typeof val === "string") {
      this.maskVariant = val;
    } else {
      this.maskVariant = "unmasked";
    }
  },
  selectedExtensionTypes: [],
  expandedCards: new Set(),
  openedCardsOrder: [], // Array tracking order in which cards were opened
  focusedCard: null, // Card name currently focused in URL
  compareSet: new Set(),
  compareModalOpen: false,
  algoModalOpen: false,
  algoModalData: null, // { entry, simdExt, dt, mask, lmul }
  // Compare ISAs view of the Algorithm modal: size given by the user to the box of an ISA
  // (isa -> { w, h } in pixels). The order of the boxes is algoModalData.compareIsas (URL: algo_cmp).
  compareBoxSizes: {},
  cardTabs: {}, // cardName -> "hw" | "proto" | "scalar" | "specs" | "flat"
  cardFlatState: {}, // cardName -> { simdExt, dt, mask, lmul, scalarSize, defines }
  // Scalar form shown by the card of a function: function name -> name of the entry of the
  // selected form (add -> add_vs). The cards are named after the entry they show, so the URL
  // (focus, open, cmp) gives the form as well.
  cardForm: {},
  cardHwMask: {}, // cardName -> "unmasked" | "maskm" | "maskz" | "masks"
  cardScalarTypes: {},
  cardScalarVariants: {},
  cardTestVariants: {},
};

export function setFocusedCard(cardName) {
  if (cardName) {
    state.expandedCards.add(cardName);
    state.openedCardsOrder = [cardName, ...state.openedCardsOrder.filter((c) => c !== cardName)];
    state.focusedCard = cardName;
  } else {
    state.focusedCard = null;
  }
}

export function closeCard(cardName) {
  state.expandedCards.delete(cardName);
  state.openedCardsOrder = state.openedCardsOrder.filter((c) => c !== cardName);
  if (state.focusedCard === cardName) {
    const nextFocus = state.openedCardsOrder.find((c) => state.expandedCards.has(c)) || null;
    state.focusedCard = nextFocus;
  }
}

export function syncUrlHash(replace = false) {
  const params = new URLSearchParams();
  if (state.query && state.query.trim()) params.set("q", state.query.trim());
  if (state.searchField && state.searchField !== "all") params.set("field", state.searchField);
  if (state.flavor && state.flavor !== "cpp") params.set("flavor", state.flavor);
  if (state.lmul && state.lmul !== "1") params.set("lmul", state.lmul);

  const extsList = ALL_SIMD_EXTS;
  if (state.selectedSimdExts && state.selectedSimdExts.length < extsList.length) {
    params.set("simd_ext", state.selectedSimdExts.join(","));
  }
  if (state.selectedCategories && state.selectedCategories.length < ALL_CATEGORIES.length) {
    params.set("cat", state.selectedCategories.join(","));
  }
  if (state.selectedTypes && state.selectedTypes.length < ALL_DATATYPES.length) {
    params.set("types", state.selectedTypes.join(","));
  }
  if (state.maskVariant && state.maskVariant !== "unmasked") {
    params.set("mask", state.maskVariant);
  }
  if (state.selectedLevels && state.selectedLevels.length < 4) {
    params.set("lvl", state.selectedLevels.join(","));
  }
  if (state.intersectionMode) params.set("inter", "1");

  const activeFocus = (state.focusedCard && state.expandedCards.has(state.focusedCard))
    ? state.focusedCard
    : (state.openedCardsOrder.find((c) => state.expandedCards.has(c)) || null);

  if (activeFocus && state.expandedCards.has(activeFocus)) {
    params.set("focus", activeFocus);
    const activeTab = state.cardTabs[activeFocus] || "proto";
    params.set("tab", activeTab);

    if (activeTab === "scalar") {
      const dt = state.cardScalarTypes[activeFocus] || "float32";
      params.set("scalar_dt", dt);
    } else if (activeTab === "specs") {
      const mask = state.cardTestVariants[activeFocus] || "unmasked";
      params.set("spec_mask", mask);
    } else if (activeTab === "hw") {
      const hwMask = state.cardHwMask[activeFocus] || "unmasked";
      if (hwMask !== "unmasked") {
        params.set("hw_mask", hwMask);
      }
    }
  }

  // The other expanded cards, in opening order: name:tab[:sub-state of the tab]
  const others = state.openedCardsOrder.filter((c) => c !== activeFocus && state.expandedCards.has(c));
  if (others.length) {
    params.set("open", others.map((c) => {
      const tab = state.cardTabs[c] || "proto";
      const sub = tab === "scalar" ? state.cardScalarTypes[c]
        : tab === "specs" ? state.cardTestVariants[c]
        : tab === "hw" && state.cardHwMask[c] && state.cardHwMask[c] !== "unmasked" ? state.cardHwMask[c]
        : "";
      return sub ? `${c}:${tab}:${sub}` : `${c}:${tab}`;
    }).join(","));
  }

  // Comparison: selected functions and modal
  if (state.compareSet.size) params.set("cmp", [...state.compareSet].join(","));
  if (state.compareModalOpen) params.set("cmp_open", "1");

  // Algo Modal state serialization
  if (state.algoModalOpen && state.algoModalData) {
    const mData = state.algoModalData;
    const func = mData.entry ? mData.entry.name : mData.funcName;
    if (func) {
      params.set("algo_func", func);
      params.set("algo_isa", mData.simdExt || mData.isa || "avx");
      if (mData.dt) params.set("algo_dt", mData.dt);
      if (mData.mask && mData.mask !== "unmasked") params.set("algo_mask", mData.mask);
      if (mData.lmul && mData.lmul !== "1") params.set("algo_lmul", mData.lmul);
      if (mData.view && mData.view !== "abstract") params.set("algo_view", mData.view);
      // immediate argument: "dispatch", or the value of the constant (the dynamic body by default)
      if (mData.imm !== undefined && mData.imm !== null && mData.imm !== "var") params.set("algo_imm", String(mData.imm));
      if (mData.compareIsas && mData.compareIsas.length) params.set("algo_cmp", mData.compareIsas.join(","));
      if (mData.scalarSize && mData.scalarSize !== 256) params.set("algo_scalarsize", String(mData.scalarSize));
      // view of the Dependencies box, when chosen (the default depends on the width of the screen)
      if (["dag", "tree", "text"].includes(mData.depsView)) params.set("algo_deps", mData.depsView);
      if (mData.features) {
        const currentIsa = mData.simdExt || mData.isa || "avx";
        const isaMeta = apiMetadata && apiMetadata.isas ? apiMetadata.isas[currentIsa] : null;
        if (isaMeta && isaMeta.features) {
          const fMeta = isaMeta.features;
          if (fMeta.mode === "hierarchy" || fMeta.mode === "mixed") {
            const selectedTier = mData.features[currentIsa];
            const defaultTier = fMeta.default || (fMeta.items && fMeta.items.length ? fMeta.items[fMeta.items.length - 1].id : "");
            if (selectedTier && selectedTier !== defaultTier) {
              params.set("algo_target", selectedTier);
            }
          }

          // Flags: only inspect flags belonging to the current ISA and serialize diffs against defaults
          const flagItems = (fMeta.items || []).filter(
            (it) => it.type === "flag" || (fMeta.mode !== "hierarchy" && fMeta.mode !== "mixed")
          );
          const disabled = [];
          const enabled = [];
          for (const item of flagItems) {
            const isDef = item.default !== false;
            const currentVal = mData.features[flagKey(currentIsa, item.id)];
            if (isDef && currentVal === false) {
              disabled.push(item.id);
            } else if (!isDef && currentVal === true) {
              enabled.push(item.id);
            }
          }
          if (disabled.length > 0) {
            params.set("algo_dis", disabled.join(","));
          }
          if (enabled.length > 0) {
            params.set("algo_en", enabled.join(","));
          }
        }
      }
    }
  }

  const newHash = params.toString() ? `#${params.toString()}` : "";
  const newUrl = window.location.pathname + window.location.search + newHash;
  if (replace) {
    window.history.replaceState(null, "", newUrl);
  } else {
    window.history.pushState(null, "", newUrl);
  }
}

export function readUrlHash(allSimdExts, allCategories, allDatatypes, allMaskModes) {
  const hash = window.location.hash.slice(1);
  if (!hash) return;
  try {
    const params = new URLSearchParams(hash);
    if (params.has("q")) state.query = params.get("q");
    if (params.has("field")) state.searchField = params.get("field");
    if (params.has("flavor")) {
      const f = params.get("flavor");
      state.flavor = f === "cpp_obj" ? "obj" : f;
    }
    if (params.has("lmul")) state.lmul = params.get("lmul");

    if (params.has("simd_ext")) {
      const raw = params.get("simd_ext");
      const exts = raw.split(",").filter((x) => ALL_SIMD_EXTS.includes(x));
      state.selectedSimdExts = exts.length > 0 ? exts : [...ALL_SIMD_EXTS];
    } else {
      state.selectedSimdExts = [...ALL_SIMD_EXTS];
    }
    if (params.has("lvl")) {
      const lvls = params.get("lvl").split(",").map(Number).filter((n) => [0, 1, 2, 3].includes(n));
      state.selectedLevels = lvls;
    }
    if (params.has("inter")) {
      state.intersectionMode = params.get("inter") === "1";
    }
    if (params.has("cat")) {
      state.selectedCategories = params.get("cat").split(",").filter((c) => ALL_CATEGORIES.includes(c));
    }
    if (params.has("types")) {
      state.selectedTypes = params.get("types").split(",").filter((t) => ALL_DATATYPES.some((d) => d.id === t));
    }
    const rawMask = params.get("mask") || params.get("masks");
    if (rawMask) {
      if (rawMask.includes(",")) {
        const parts = rawMask.split(",").filter((x) => ALL_MASK_MODES.includes(x));
        state.maskVariant = parts.find((x) => x !== "unmasked") || parts[0] || "unmasked";
      } else if (ALL_MASK_MODES.includes(rawMask)) {
        state.maskVariant = rawMask;
      } else {
        state.maskVariant = "unmasked";
      }
    } else {
      state.maskVariant = "unmasked";
    }
    if (params.has("focus")) {
      const focusName = params.get("focus");
      state.expandedCards.add(focusName);
      setFocusedCard(focusName);
      if (params.has("tab")) {
        const tab = params.get("tab");
        if (VALID_CARD_TABS.includes(tab)) {
          state.cardTabs[focusName] = tab;
        } else if (tab === "flat" || tab === "example") {
          state.cardTabs[focusName] = "proto";
        }
      }
      if (params.has("scalar_dt")) {
        state.cardScalarTypes[focusName] = params.get("scalar_dt");
      }
      if (params.has("spec_mask")) {
        state.cardTestVariants[focusName] = params.get("spec_mask");
      }
      if (params.has("hw_mask")) {
        const m = params.get("hw_mask");
        if (ALL_MASK_MODES.includes(m) || m === "unmasked") {
          state.cardHwMask[focusName] = m;
        }
      }
    }

    // The other expanded cards (after the focused one, in opening order)
    if (params.has("open")) {
      for (const item of params.get("open").split(",")) {
        const [name, tab, sub] = item.split(":");
        if (!name || state.expandedCards.has(name)) continue;
        state.expandedCards.add(name);
        state.openedCardsOrder.push(name);
        if (VALID_CARD_TABS.includes(tab)) state.cardTabs[name] = tab;
        if (sub && tab === "scalar") state.cardScalarTypes[name] = sub;
        if (sub && tab === "specs") state.cardTestVariants[name] = sub;
        if (sub && tab === "hw" && ALL_MASK_MODES.includes(sub)) state.cardHwMask[name] = sub;
      }
    }

    // Comparison
    if (params.has("cmp")) {
      state.compareSet = new Set(params.get("cmp").split(",").filter(Boolean).slice(0, 3));
    }
    state.compareModalOpen = params.get("cmp_open") === "1" && state.compareSet.size >= 2;

    // Restore Algo Modal state
    if (params.has("algo_func")) {
      state.algoModalOpen = true;
      const funcName = params.get("algo_func");
      const isa = params.get("algo_isa") || "avx";
      const dt = params.get("algo_dt") || null;
      const mask = params.get("algo_mask") || "unmasked";
      const lmul = params.get("algo_lmul") || "1";
      const view = params.get("algo_view") || "abstract";
      const scalarSize = params.has("algo_scalarsize") ? parseInt(params.get("algo_scalarsize"), 10) : 256;
      const disabledList = params.has("algo_dis") ? params.get("algo_dis").split(",") : [];
      const enabledList = params.has("algo_en") ? params.get("algo_en").split(",") : [];

      const features = getDefaultFeaturesForModal();
      if (params.has("algo_target")) {
        const target = params.get("algo_target");
        features[isa] = target;
      }
      for (const d of disabledList) {
        if (d) features[flagKey(isa, d)] = false;
      }
      for (const e of enabledList) {
        if (e) features[flagKey(isa, e)] = true;
      }

      state.algoModalData = {
        funcName: funcName,
        isa: isa,
        simdExt: isa,
        dt: dt,
        mask: mask,
        lmul: lmul,
        view: view,
        imm: params.get("algo_imm") || "var",
        scalarSize: scalarSize,
        features: features
      };
      if (params.has("algo_cmp")) {
        state.algoModalData.compareIsas = params.get("algo_cmp").split(",").filter(Boolean);
      }
      if (["dag", "tree", "text"].includes(params.get("algo_deps"))) {
        state.algoModalData.depsView = params.get("algo_deps");
      }
    }
  } catch (err) {
    console.warn("Failed to parse URL hash:", err);
  }
}
