/**
 * MIPP API Explorer - Card Component
 * Manages primitive card rendering and structural tab transitions.
 */
import { escapeHtml, ICON_CHEVRON, ICON_COPY, ICON_WARNING, ICON_WARNING_SM } from "../explorer.config.js";
import { formatCppObjProto, highlightCpp, renderDescription, typesetMath } from "../syntax.js";
import { immTargetsSentence } from "./imm_tooltip.js";
import { ALL_MASK_MODES, maskSupportOf } from "../data.js";
import { state, syncUrlHash, setFocusedCard } from "../state.js";
import { renderTabHw } from "./tab_hw.js";
import { renderTabProto } from "./tab_proto.js";
import { renderTabAlgos } from "./tab_algos.js";
import { renderTabSpecs } from "./tab_specs.js";

export function getActivePrototype(entry) {
  const lmulKey = state.lmul;
  const protoData = entry.prototypes;
  if (!protoData) return "";

  const activeDts = (entry.datatypes || []).filter((dt) => state.selectedTypes.includes(dt));
  if (state.flavor === "c99") {
    if (entry.prototypes && entry.prototypes.c99_samples && entry.prototypes.c99_samples[lmulKey]) {
      const maskSamples = entry.prototypes.c99_samples[lmulKey];
      const selectedMask = state.maskVariant || "unmasked";
      const list = maskSamples[selectedMask] || maskSamples["unmasked"];
      if (Array.isArray(list)) {
        if (activeDts.length > 0) {
          const match = list.find((sig) => activeDts.some((dt) => sig.includes(`_${dt}`) || sig.includes(`<${dt}`)));
          if (match) return match;
        }
        return list[0] || "";
      }
    }
    return protoData.c99 || "";
  }

  const cppSamples = (entry.prototypes && entry.prototypes.cpp_samples) || entry.cpp_samples;
  if (state.flavor === "cpp" && cppSamples && cppSamples[lmulKey]) {
    const sample = cppSamples[lmulKey];
    if (typeof sample === "object" && sample !== null) {
      const selectedMask = state.maskVariant || "unmasked";
      return sample[selectedMask] || sample["unmasked"] || Object.values(sample)[0] || "";
    } else if (Array.isArray(sample)) {
      return sample[0] || "";
    }
    return String(sample);
  }

  const objSamples = (entry.prototypes && (entry.prototypes.obj_samples || entry.prototypes.cpp_obj_samples)) || entry.obj_samples || entry.cpp_obj_samples;
  if (state.flavor === "obj" || state.flavor === "cpp_obj") {
    let sample = (objSamples && (objSamples[lmulKey] || objSamples["1"])) || protoData.obj || protoData.cpp_obj || "";
    if (typeof sample === "object" && sample !== null) {
      sample = sample[state.maskVariant || "unmasked"] || sample["unmasked"] || Object.values(sample)[0] || "";
    } else if (Array.isArray(sample)) {
      sample = sample[0] || "";
    }
    return formatCppObjProto(String(sample), lmulKey);
  }

  return protoData[state.flavor] || protoData.cpp || protoData.c99 || "";
}

export function renderTabContent(entry, activeTab) {
  if (entry.utility) return renderUtilityProto(entry);
  if (activeTab === "hw") return renderTabHw(entry);
  if (activeTab === "scalar") return renderTabAlgos(entry);
  if (activeTab === "specs") return renderTabSpecs(entry);
  return renderTabProto(entry);
}

const API_TITLES = { c99: "C API", cpp: "C++ Functional API", obj: "C++ Object API" };
const MONO_HEADERS = { c99: "mipp.h", cpp: "mipp.hpp", obj: "mipp_obj.hpp" };

/**
 * Prototypes tab of a utility (category "utilities", written by hand outside the registry): its
 * signatures in the API selected by the toolbar, its header, or the APIs that have it.
 */
function renderUtilityProto(entry) {
  const { apis, headers } = entry.utility;
  const flavor = API_TITLES[state.flavor] ? state.flavor : "cpp";
  const sigs = apis[flavor] || [];
  const others = Object.keys(API_TITLES).filter((api) => (apis[api] || []).length > 0);
  const codeText = sigs.join("\n");
  const headersText = headers[flavor] && headers[flavor] !== MONO_HEADERS[flavor]
    ? `#include <${MONO_HEADERS[flavor]}>\n// or\n#include <${headers[flavor]}>`
    : `#include <${MONO_HEADERS[flavor]}>`;
  const codeBox = (title, text) => `
      <div class="mipp-proto-group" style="margin-bottom: 0.75rem;">
        <div class="mipp-code-box">
          <div class="mipp-code-box-header">
            <div class="mipp-code-box-header-left"><span class="mipp-code-box-title">${title}</span></div>
            <button class="mipp-icon-btn copy-proto-btn" data-copy="${escapeHtml(text)}" title="Copy">${ICON_COPY}</button>
          </div>
          <pre><code>${highlightCpp(text)}</code></pre>
        </div>
      </div>`;
  return sigs.length > 0
    ? codeBox(API_TITLES[flavor], codeText) + codeBox("Headers", headersText)
    : `<p class="mipp-utility-absent">Not in the ${API_TITLES[flavor]}: available in the ${others.map((api) => API_TITLES[api]).join(", ")}.</p>`;
}

/**
 * Body of a utility: the Prototypes tab only (no hardware matrix, no scalar reference, no
 * verification specs: not implemented per ISA), and the link to the user documentation.
 */
function renderUtilityDetails(entry) {
  return `
    <div class="mipp-card-body">
      <nav class="mipp-card-tabs" role="tablist">
        <button class="mipp-card-tab-btn active" data-tab="proto" data-card-tab="proto" data-target-card="${escapeHtml(entry.name)}" data-card="${escapeHtml(entry.name)}">
          Prototypes
        </button>
        <a class="mipp-card-spec-link" href="${escapeHtml(entry.doc_url)}"
           title="Section of the user documentation on ${escapeHtml(entry.label)}">Documentation →</a>
      </nav>
      <div class="mipp-tab-pane" id="tab-content-${escapeHtml(entry.name)}">${renderUtilityProto(entry)}</div>
    </div>
  `;
}

export function renderCardExpandedDetails(entry) {
  if (entry.utility) return renderUtilityDetails(entry);
  const activeTab = state.cardTabs[entry.name] || "proto";
  const maskSupport = maskSupportOf(entry);
  const availableVariants = ALL_MASK_MODES.filter((m) => m === "unmasked" || maskSupport[m]);
  const isUnsupported = Boolean(entry._unsupportedVariant) || (
    state.maskVariant &&
    state.maskVariant !== "unmasked" &&
    !maskSupport[state.maskVariant]
  );

  const warningBanner = isUnsupported
    ? `
      <div class="mipp-unsupported-variant-banner" role="alert">
        <span class="mipp-unsupported-icon">${ICON_WARNING}</span>
        <span class="mipp-unsupported-text">
          This primitive does not support the selected variant "<strong>${escapeHtml(state.maskVariant)}</strong>". Available variants: <strong>${escapeHtml(availableVariants.join(", "))}</strong>.
        </span>
      </div>
    `
    : "";

  return `
    <div class="mipp-card-body">
      ${warningBanner}

      <!-- Internal Tab Navigation: Prototypes before Hardware Matrix -->
      <nav class="mipp-card-tabs" role="tablist">
        <button class="mipp-card-tab-btn ${activeTab === "proto" ? "active" : ""}" data-tab="proto" data-card-tab="proto" data-target-card="${escapeHtml(entry.name)}" data-card="${escapeHtml(entry.name)}">
          Prototypes
        </button>
        <button class="mipp-card-tab-btn ${activeTab === "hw" ? "active" : ""}" data-tab="hw" data-card-tab="hw" data-target-card="${escapeHtml(entry.name)}" data-card="${escapeHtml(entry.name)}">
          Hardware Matrix
        </button>
        <button class="mipp-card-tab-btn ${activeTab === "scalar" ? "active" : ""}" data-tab="scalar" data-card-tab="scalar" data-target-card="${escapeHtml(entry.name)}" data-card="${escapeHtml(entry.name)}">
          Semantics
        </button>
        <button class="mipp-card-tab-btn ${activeTab === "specs" ? "active" : ""}" data-tab="specs" data-card-tab="specs" data-target-card="${escapeHtml(entry.name)}" data-card="${escapeHtml(entry.name)}">
          Verification Specs
        </button>
        <a class="mipp-card-spec-link" href="../funcs_support/${encodeURIComponent(entry.category)}/${encodeURIComponent(entry.form_of || entry.name)}/"
           title="Specification page of ${escapeHtml(entry.name)} in the documentation">Full reference →</a>
      </nav>

      <div class="mipp-tab-pane" id="tab-content-${escapeHtml(entry.name)}">
        ${renderTabContent(entry, activeTab)}
      </div>
    </div>
  `;
}

export function computeOptimisticLevel(entry, ext) {
  const sup = entry.isa_support ? entry.isa_support[ext] : null;
  if (!sup) return "na";

  const numLmul = Number(state.lmul) || 1;
  const isHalfLmul = state.lmul === "-2";
  const currentLmulVal = isHalfLmul ? -2 : numLmul;
  const hwLmuls = sup.hw_lmul || [1];
  const isLmulEmulated = currentLmulVal !== 1 && !hwLmuls.includes(currentLmulVal);

  // Active datatypes
  const allDts = entry.datatypes || [];
  const selectedDts = allDts.filter((dt) => (state.selectedTypes || []).includes(dt));
  const dtsToConsider = selectedDts.length > 0 ? selectedDts : allDts;

  // Active mask mode
  const activeMask = state.maskVariant || "unmasked";

  if (dtsToConsider.length === 0) {
    let lvl = sup.overall_level !== undefined ? sup.overall_level : "na";
    if (lvl !== "na" && isLmulEmulated && lvl < 2) lvl = 2;
    return lvl;
  }

  const levels = [];
  for (const dt of dtsToConsider) {
    let lvl;
    if (activeMask === "unmasked") {
      lvl = (sup.by_datatype && sup.by_datatype[dt] !== undefined)
        ? sup.by_datatype[dt]
        : (sup.overall_level !== undefined ? sup.overall_level : 3);
    } else {
      const maskedDict = sup.masked_by_datatype ? sup.masked_by_datatype[activeMask] : null;
      lvl = (maskedDict && maskedDict[dt] !== undefined)
        ? maskedDict[dt]
        : 2;
    }
    if (isLmulEmulated && lvl < 2) {
      lvl = 2;
    }
    levels.push(lvl);
  }

  if (levels.length === 0) return "na";
  const bestLvl = Math.min(...levels);
  return bestLvl > 3 ? "na" : bestLvl;
}

/**
 * Selector of the scalar forms of a function (vv / vs / sv...), empty for a function without
 * forms. One letter per operand: v, a vector; s, a scalar of the element type, used for
 * every lane. `attr`: the data attribute that carries the name of the entry of each form.
 */
export function renderFormSelector(entry, attr) {
  const forms = entry.forms || [];
  if (forms.length < 2) return "";
  const what = (f) => f.form.split("").map((c) => (c === "v" ? "vector" : "scalar")).join(", ");
  return `
    <span class="mipp-form-selector" role="group" aria-label="Scalar form">
      ${forms.map((f) => `<button type="button" class="mipp-form-btn ${f.name === entry.name ? "active" : ""}" ${attr}="${escapeHtml(f.name)}" title="Form ${escapeHtml(f.form)}: ${what(f)} (C function mipp_${escapeHtml(f.name)}_...)">${escapeHtml(f.form)}</button>`).join("")}
    </span>`;
}

export function renderCard(entry, matchedIntrinsic = null, matchedC99 = null) {
  const isExpanded = state.expandedCards.has(entry.name);
  const isCompared = state.compareSet.has(entry.name);
  const maskSupport = maskSupportOf(entry);
  const isUnsupported = Boolean(entry._unsupportedVariant) || (
    state.maskVariant &&
    state.maskVariant !== "unmasked" &&
    !maskSupport[state.maskVariant]
  );

  const VARIANT_LETTERS = { unmasked: "U", maskm: "M", maskz: "Z", masks: "S" };
  const VARIANT_TITLES = {
    unmasked: "Unmasked (U)",
    maskm: "Merge-Masked (M)",
    maskz: "Zero-Masked (Z)",
    masks: "Source-Masked (S)"
  };
  const supportedVariants = ALL_MASK_MODES.filter(
    (m) => m === "unmasked" || maskSupport[m]
  );
  const globalVariant = state.maskVariant || "unmasked";

  const isUtility = Boolean(entry.utility);
  const variantBadgesHtml = isUtility ? "" : `
    <div class="mipp-card-variant-badges">
      ${supportedVariants.map((m) => {
        const isActive = m === globalVariant;
        return `<span class="mipp-variant-sq-badge ${isActive ? "active" : ""}" title="${VARIANT_TITLES[m] || m}">${VARIANT_LETTERS[m]}</span>`;
      }).join("")}
    </div>
  `;

  return `
    <article class="mipp-card ${isExpanded ? "expanded" : ""} ${isUnsupported ? "unsupported-variant-pinned" : ""}" data-card-name="${escapeHtml(entry.name)}" id="card-${escapeHtml(entry.name)}">
      <!-- Card Header -->
      <div class="mipp-card-header" data-card-name="${escapeHtml(entry.name)}">
        <div class="mipp-card-top-row">
          <div class="mipp-card-title-group">
            ${isUtility ? "" : `<label class="mipp-checkbox-item" style="margin-right: 0.2rem;" onclick="event.stopPropagation();">
              <input type="checkbox" data-compare="${escapeHtml(entry.name)}" data-compare-name="${escapeHtml(entry.name)}" ${isCompared ? "checked" : ""} title="Add to comparison">
            </label>`}
            <span class="mipp-card-name">${escapeHtml(entry.label || entry.form_of || entry.name)}</span>
            ${(entry.categories || [entry.category]).map((c) => `<span class="mipp-cat-badge">${escapeHtml(c)}</span>`).join("")}
            ${renderFormSelector(entry, "data-card-form")}
            ${variantBadgesHtml}
            ${entry.imm
              ? `<span class="mipp-imm-badge" title="${escapeHtml(`The integer parameter ${entry.imm.arg} (${entry.imm.text.replace(/\bS\b/g, entry.imm.arg)}) is a variable or an immediate (a value known at compile time). ${immTargetsSentence(entry.imm)}`)}">imm</span>`
              : ""
            }
            ${matchedIntrinsic
              ? `<span class="mipp-matched-chip" title="Matched vendor hardware intrinsic">Intrinsic: ${escapeHtml(matchedIntrinsic)}</span>`
              : ""
            }
            ${matchedC99 && matchedC99 !== entry.name && matchedC99 !== `mipp_${entry.name}`
              ? `<span class="mipp-matched-chip" title="Matched C API function">C: ${escapeHtml(matchedC99)}</span>`
              : ""
            }
            ${isUnsupported
              ? `<span class="mipp-matched-chip mipp-warning-chip" title="Selected variant '${escapeHtml(state.maskVariant)}' is not supported by this primitive (pinned view)">${ICON_WARNING_SM} ${escapeHtml(state.maskVariant)} unsupported</span>`
              : ""
            }
          </div>

          <button
            class="mipp-toggle-details-btn ${isExpanded ? "is-expanded" : ""}"
            data-toggle-card="${escapeHtml(entry.name)}"
            title="${isExpanded ? "Collapse details" : "Expand details"}"
            aria-label="${isExpanded ? "Collapse details" : "Expand details"}"
            aria-expanded="${isExpanded ? "true" : "false"}"
          >
            ${ICON_CHEVRON}
          </button>
        </div>

        <p class="mipp-card-desc">${renderDescription(entry.description)}</p>
      </div>

      <!-- Card Body (Tabs with smooth slide transition) -->
      <div class="mipp-card-expandable ${isExpanded ? "open" : ""}">
        <div class="mipp-card-expandable-inner">
          ${isExpanded ? renderCardExpandedDetails(entry) : ""}
        </div>
      </div>
    </article>
  `;
}

export function switchCardTab(cardEl, entry, targetTab) {
  state.cardTabs[entry.name] = targetTab;
  setFocusedCard(entry.name);

  if (targetTab === "scalar" && !state.cardScalarTypes[entry.name]) {
    const activeDts = (entry.datatypes || []).filter((dt) => state.selectedTypes.includes(dt));
    const dtsToDisplay = activeDts.length > 0 ? activeDts : (entry.datatypes || []);
    state.cardScalarTypes[entry.name] = dtsToDisplay[0] || "float32";
  }

  syncUrlHash(true);

  // 1. Update active class on tab buttons without destroying the tabs nav container
  const tabsNav = cardEl.querySelector(".mipp-card-tabs");
  if (tabsNav) {
    tabsNav.querySelectorAll(".mipp-card-tab-btn").forEach((btn) => {
      const tab = btn.getAttribute("data-tab") || btn.getAttribute("data-card-tab");
      if (tab === targetTab) {
        btn.classList.add("active");
      } else {
        btn.classList.remove("active");
      }
    });
  }

  // 2. Replace only the tab pane content
  const tabContent = cardEl.querySelector(`#tab-content-${entry.name}`);
  if (tabContent) {
    tabContent.innerHTML = renderTabContent(entry, targetTab);
    // formula of the scalar reference, note of the immediate argument
    typesetMath(Array.from(tabContent.querySelectorAll(".arithmatex")));
  }
}
