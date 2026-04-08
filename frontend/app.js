const $ = (id) => document.getElementById(id);

const state = {
  activeView: "search",
  uniSelectedIds: new Set(),
  selectedFdcIds: new Set(),
  lastUniQuery: "",
  lastReadyQuery: "",
  facets: { product_category: [], country: [], main_category: [] },
  updatesViewRemovals: {},
  reviewRemovals: {},
  updatesOffset: 0,
  updatesLimit: 50,
  updatesTotal: 0,
  reviewOffset: 0,
  reviewLimit: 50,
  reviewTotal: 0,
  aiOffset: 0,
  aiLimit: 30,
  aiTotal: 0,
  accOffset: 0,
  accLimit: 50,
  accTotal: 0,
  accSelectedIds: new Set(),
};

function parseFdcIdsText(s) {
  if (!s) return [];
  return s
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);
}

function setMeta(el, html) {
  if (!el) return;
  el.innerHTML = html || "";
}

function updateSaveEnabled() {
  const saveBtn = $("saveBtn");
  const saveCountEl = $("saveCount");
  const canSave = state.uniSelectedIds.size > 0 && state.selectedFdcIds.size > 0;
  if (saveBtn) saveBtn.disabled = !canSave;
  if (saveCountEl) saveCountEl.textContent = (state.uniSelectedIds.size > 0 && state.selectedFdcIds.size > 0) ? state.selectedFdcIds.size : "0";
}

async function apiGet(url) {
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(await res.text());
  return await res.json();
}

async function apiPost(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!res.ok) throw new Error(await res.text());
  return await res.json();
}

/** After any fdc_id change: refresh category progress + Search/Updates/Review when those tabs are active. (AI Matches / Accuracy refresh themselves after actions.) */
async function syncAfterMutation() {
  try {
    await loadProgressView();
  } catch (_) {}
  try {
    if (state.activeView === "search" && state.lastUniQuery) {
      await runUniSearch();
    }
  } catch (_) {}
  try {
    if (state.activeView === "updates") await loadUpdatesView();
  } catch (_) {}
  try {
    if (state.activeView === "review") await loadReviewView();
  } catch (_) {}
}

function buildUniQuery() {
  const q = ($("uniQuery") && $("uniQuery").value) || "";
  const excl = ($("uniExclude") && $("uniExclude").value) || "";
  const cat = ($("uniCategory") && $("uniCategory").value) || "";
  const country = ($("uniCountry") && $("uniCountry").value) || "";
  const exclCat = ($("uniExcludeCategory") && $("uniExcludeCategory").value) || "";
  let url = `/api/search/uni?q=${encodeURIComponent(q)}&limit=100&offset=0`;
  if (excl) url += `&exclude=${encodeURIComponent(excl)}`;
  if (cat) url += `&product_category=${encodeURIComponent(cat)}`;
  if (country) url += `&country=${encodeURIComponent(country)}`;
  if (exclCat) url += `&exclude_category=${encodeURIComponent(exclCat)}`;
  return url;
}

function buildReadyQuery() {
  const q = ($("readyQuery") && $("readyQuery").value) || "";
  const excl = ($("readyExclude") && $("readyExclude").value) || "";
  const cat = ($("readyCategory") && $("readyCategory").value) || "";
  const exclCat = ($("readyExcludeCategory") && $("readyExcludeCategory").value) || "";
  let url = `/api/search/ready?q=${encodeURIComponent(q)}&limit=200&offset=0`;
  if (excl) url += `&exclude=${encodeURIComponent(excl)}`;
  if (cat) url += `&main_category=${encodeURIComponent(cat)}`;
  if (exclCat) url += `&exclude_category=${encodeURIComponent(exclCat)}`;
  return url;
}

function renderUni(items) {
  const tbody = $("uniTable") && $("uniTable").querySelector("tbody");
  const empty = $("uniEmpty");
  const table = $("uniTable");
  if (!tbody) return;

  tbody.innerHTML = "";
  if (items.length === 0) {
    if (table) table.style.display = "none";
    if (empty) empty.style.display = "block";
    return;
  }
  if (table) table.style.display = "table";
  if (empty) empty.style.display = "none";

  for (const row of items) {
    const tr = document.createElement("tr");
    const fdcCount = parseFdcIdsText(row.fdc_ids).length;
    const checked = state.uniSelectedIds.has(String(row.id));

    tr.innerHTML = `
      <td class="col-check">
        <input type="checkbox" data-uni-id="${row.id}" ${checked ? "checked" : ""} />
      </td>
      <td>
        <div>${escapeHtml(row.food_name || "")}</div>
        ${row.product_category ? `<div class="item-category">${escapeHtml(row.product_category)}</div>` : ""}
      </td>
      <td class="col-gi">${row.gi ?? ""}</td>
      <td class="col-fdc mono">${fdcCount}</td>
    `;

    const cb = tr.querySelector('input[type="checkbox"]');
    const toggleUni = () => {
      const id = String(cb.getAttribute("data-uni-id"));
      if (cb.checked) state.uniSelectedIds.add(id);
      else state.uniSelectedIds.delete(id);
      updateSaveEnabled();
      toggleReadyPanel();
    };
    cb.addEventListener("change", toggleUni);

    tr.addEventListener("click", (e) => {
      if (e.target.closest('input[type="checkbox"]')) return;
      cb.checked = !cb.checked;
      toggleUni();
    });

    tbody.appendChild(tr);
  }
}

function renderReady(items) {
  const tbody = $("readyTable") && $("readyTable").querySelector("tbody");
  const readyList = $("readyList");
  const infoBox = $("readyInfoBox");
  if (!tbody) return;

  tbody.innerHTML = "";
  if (items.length === 0) {
    if (readyList) readyList.style.display = "none";
    if (infoBox) infoBox.style.display = "flex";
    return;
  }
  if (readyList) readyList.style.display = "block";
  if (infoBox) infoBox.style.display = "none";

  for (const row of items) {
    const tr = document.createElement("tr");
    const fdcId = String(row.fdc_id);
    const checked = state.selectedFdcIds.has(fdcId);
    tr.innerHTML = `
      <td class="col-check">
        <input type="checkbox" data-fdc-id="${fdcId}" ${checked ? "checked" : ""} />
      </td>
      <td>
        <div>${escapeHtml(row.food_name || "")}</div>
        ${row.main_category ? `<div class="item-category">${escapeHtml(row.main_category)}</div>` : ""}
      </td>
      <td class="col-fdc mono">${escapeHtml(fdcId)}</td>
    `;

    const cb = tr.querySelector('input[type="checkbox"]');
    const toggleReady = () => {
      const id = cb.getAttribute("data-fdc-id");
      if (cb.checked) state.selectedFdcIds.add(id);
      else state.selectedFdcIds.delete(id);
      updateSaveEnabled();
    };
    cb.addEventListener("change", toggleReady);

    tr.addEventListener("click", (e) => {
      if (e.target.closest('input[type="checkbox"]')) return;
      cb.checked = !cb.checked;
      toggleReady();
    });

    tbody.appendChild(tr);
  }
}

function toggleReadyPanel() {
  const infoBox = $("readyInfoBox");
  const readyList = $("readyList");
  if (state.uniSelectedIds.size > 0 && infoBox && readyList) {
    infoBox.style.display = "none";
    if (state.lastReadyQuery) readyList.style.display = "block";
  }
}

async function loadFacets() {
  try {
    const data = await apiGet("/api/facets");
    state.facets = data;

    const fillSelect = (sel, values) => {
      if (!sel) return;
      // Keep the first option (e.g. "All") and replace the rest.
      while (sel.options.length > 1) sel.remove(1);
      (values || []).forEach((v) => {
        const o = document.createElement("option");
        o.value = v;
        o.textContent = v;
        sel.appendChild(o);
      });
    };

    const uniCat = $("uniCategory");
    const uniCountry = $("uniCountry");
    const readyCat = $("readyCategory");
    fillSelect(uniCat, state.facets.product_category);
    const uniExclCat = $("uniExcludeCategory");
    fillSelect(uniExclCat, state.facets.product_category);
    fillSelect(uniCountry, state.facets.country);
    fillSelect(readyCat, state.facets.main_category);
    const readyExclCat = $("readyExcludeCategory");
    fillSelect(readyExclCat, state.facets.main_category);
    fillSelect($("updatesCategory"), state.facets.product_category);
    fillSelect($("reviewCategory"), state.facets.product_category);
  } catch (_) {}
}

async function runUniSearch() {
  state.lastUniQuery = ($("uniQuery") && $("uniQuery").value) || "";
  setMeta($("uniMeta"), "Searching…");

  try {
    const data = await apiGet(buildUniQuery());
    renderUni(data.items || []);
    setMeta(
      $("uniMeta"),
      `Matches: <span class="mono">${data.count}</span>. Showing <span class="mono">${(data.items || []).length}</span>. Selected: <span class="mono">${state.uniSelectedIds.size}</span>`
    );
    const countEl = $("uniCount");
    if (countEl) countEl.textContent = data.count != null ? ` ${data.count}` : "";
  } catch (e) {
    setMeta($("uniMeta"), `<span class="status-bad">Error:</span> ${escapeHtml(String(e))}`);
  }
  updateSaveEnabled();
}

async function runReadySearch() {
  state.lastReadyQuery = ($("readyQuery") && $("readyQuery").value) || "";
  setMeta($("readyMeta"), "Searching…");

  try {
    const data = await apiGet(buildReadyQuery());
    renderReady(data.items || []);
    setMeta(
      $("readyMeta"),
      `Matches: <span class="mono">${data.count}</span>. Showing <span class="mono">${(data.items || []).length}</span>. Selected: <span class="mono">${state.selectedFdcIds.size}</span>`
    );
    const countEl = $("readyCount");
    if (countEl) countEl.textContent = data.count != null ? ` ${data.count}` : "";
    const readyList = $("readyList");
    if (readyList && (data.items || []).length > 0) readyList.style.display = "block";
  } catch (e) {
    setMeta($("readyMeta"), `<span class="status-bad">Error:</span> ${escapeHtml(String(e))}`);
  }
  updateSaveEnabled();
}

async function saveSelection() {
  if (state.uniSelectedIds.size === 0 || state.selectedFdcIds.size === 0) return;

  const uniIds = Array.from(state.uniSelectedIds);
  const fdcIds = Array.from(state.selectedFdcIds);
  setMeta($("readyMeta"), "Saving to database and Excel…");

  try {
    const res = await apiPost("/api/uni/append_fdc_ids_batch", {
      uni_ids: uniIds,
      fdc_ids: fdcIds,
    });
    const updatedRows = res.updated_rows ?? 0;
    const totalAdded = res.total_added ?? 0;
    let msg = `<span class="status-ok">Saved.</span> Updated <span class="mono">${updatedRows}</span> Uni row(s) in the Excel file. Total IDs added: <span class="mono">${totalAdded}</span>.`;
    if (res.excel_error) msg += ` <span class="status-bad">Excel write: ${escapeHtml(res.excel_error)}</span>`;
    setMeta($("readyMeta"), msg);

    await syncAfterMutation();
  } catch (e) {
    setMeta($("readyMeta"), `<span class="status-bad">Save failed:</span> ${escapeHtml(String(e))}`);
  }
}

function selectAllReady() {
  const boxes = Array.from(($("readyTable") && $("readyTable").querySelectorAll('input[type="checkbox"]')) || []);
  for (const b of boxes) {
    b.checked = true;
    state.selectedFdcIds.add(String(b.getAttribute("data-fdc-id")));
  }
  updateSaveEnabled();
}

function clearReadySelection() {
  state.selectedFdcIds.clear();
  const boxes = Array.from(($("readyTable") && $("readyTable").querySelectorAll('input[type="checkbox"]')) || []);
  for (const b of boxes) b.checked = false;
  updateSaveEnabled();
}

function selectAllUni() {
  const boxes = Array.from(($("uniTable") && $("uniTable").querySelectorAll('input[type="checkbox"]')) || []);
  for (const b of boxes) {
    b.checked = true;
    state.uniSelectedIds.add(String(b.getAttribute("data-uni-id")));
  }
  updateSaveEnabled();
  toggleReadyPanel();
}

function clearUniSelection() {
  state.uniSelectedIds.clear();
  const boxes = Array.from(($("uniTable") && $("uniTable").querySelectorAll('input[type="checkbox"]')) || []);
  for (const b of boxes) b.checked = false;
  updateSaveEnabled();
}

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function showView(name) {
  state.activeView = name;
  const views = {
    search: $("searchView"),
    updates: $("updatesView"),
    review: $("reviewView"),
    aiMatches: $("aiMatchesView"),
    accuracy: $("accuracyView"),
    progress: $("progressView"),
  };
  const navs = {
    search: $("navSearch"),
    updates: $("navUpdates"),
    review: $("navReview"),
    aiMatches: $("navAiMatches"),
    accuracy: $("navAccuracy"),
    progress: $("navProgress"),
  };

  for (const [key, el] of Object.entries(views)) {
    if (el) el.style.display = key === name ? (key === "search" ? "grid" : "block") : "none";
  }
  for (const [key, el] of Object.entries(navs)) {
    if (el) el.classList.toggle("active", key === name);
  }
}

function getUpdatesRemovalCount() {
  let n = 0;
  for (const ids of Object.values(state.updatesViewRemovals)) {
    n += ids.size;
  }
  return n;
}

function updateUpdatesSaveEnabled() {
  const btn = $("updatesSaveBtn");
  const countEl = $("updatesSaveCount");
  const n = getUpdatesRemovalCount();
  if (btn) btn.disabled = n === 0;
  if (countEl) countEl.textContent = String(n);
}

function toggleUpdatesRemoval(uniId, fdcId, checked) {
  const uid = String(uniId);
  const fid = String(fdcId);
  if (!state.updatesViewRemovals[uid]) state.updatesViewRemovals[uid] = new Set();
  if (checked) state.updatesViewRemovals[uid].add(fid);
  else state.updatesViewRemovals[uid].delete(fid);
  if (state.updatesViewRemovals[uid].size === 0) delete state.updatesViewRemovals[uid];
  updateUpdatesSaveEnabled();
}

function buildUpdatesUrl() {
  const q = ($("updatesQuery") && $("updatesQuery").value) || "";
  const cat = ($("updatesCategory") && $("updatesCategory").value) || "";
  let url = `/api/uni/updated?limit=${state.updatesLimit}&offset=${state.updatesOffset}`;
  if (q) url += `&q=${encodeURIComponent(q)}`;
  if (cat) url += `&product_category=${encodeURIComponent(cat)}`;
  return url;
}

function updateUpdatesPagination() {
  const prev = $("updatesPrevBtn");
  const next = $("updatesNextBtn");
  const info = $("updatesPageInfo");
  const page = Math.floor(state.updatesOffset / state.updatesLimit) + 1;
  const totalPages = Math.max(1, Math.ceil(state.updatesTotal / state.updatesLimit));
  if (info) info.textContent = `Page ${page} / ${totalPages} (${state.updatesTotal} rows)`;
  if (prev) prev.disabled = state.updatesOffset === 0;
  if (next) next.disabled = state.updatesOffset + state.updatesLimit >= state.updatesTotal;
}

async function loadUpdatesView() {
  setMeta($("updatesMeta"), "Loading…");
  try {
    const data = await apiGet(buildUpdatesUrl());
    state.updatesTotal = data.count || 0;
    const tbody = $("updatesTable") && $("updatesTable").querySelector("tbody");
    if (tbody) {
      tbody.innerHTML = "";
      for (const row of data.items || []) {
        const uniId = row.id;
        const fdcIds = parseFdcIdsText(row.fdc_ids || "");
        const removals = state.updatesViewRemovals[String(uniId)] || new Set();

        const pills = fdcIds
          .map(
            (fid) =>
              `<label class="fdc-pill"><input type="checkbox" data-uni-id="${escapeHtml(String(uniId))}" data-fdc-id="${escapeHtml(fid)}" ${removals.has(fid) ? "checked" : ""} />${escapeHtml(fid)}</label>`
          )
          .join(" ");

        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td>${escapeHtml(row.food_name || "")}</td>
          <td class="col-gi">${row.gi ?? ""}</td>
          <td class="col-cat">${escapeHtml(row.product_category || "")}</td>
          <td class="col-country">${escapeHtml(row.country || "")}</td>
          <td class="col-fdc-wide fdc-pills">${pills || escapeHtml(row.fdc_ids || "")}</td>
        `;

        for (const cb of tr.querySelectorAll('input[type="checkbox"]')) {
          cb.addEventListener("change", () => {
            toggleUpdatesRemoval(cb.dataset.uniId, cb.dataset.fdcId, cb.checked);
          });
        }
        tbody.appendChild(tr);
      }
    }
    updateUpdatesSaveEnabled();
    const shown = (data.items || []).length;
    setMeta(
      $("updatesMeta"),
      `Showing <span class="mono">${shown}</span> rows on this page · <span class="mono">${state.updatesTotal}</span> total with fdc_ids.`
    );
    updateUpdatesPagination();
  } catch (e) {
    setMeta($("updatesMeta"), `<span class="status-bad">Error:</span> ${escapeHtml(String(e))}`);
  }
}

async function saveUpdatesRemovals() {
  const entries = Object.entries(state.updatesViewRemovals).filter(([, s]) => s && s.size > 0);
  if (entries.length === 0) return;

  setMeta($("updatesMeta"), "Saving removals…");
  try {
    for (const [uniId, ids] of entries) {
      await apiPost(`/api/uni/${uniId}/remove_fdc_ids`, {
        fdc_ids: Array.from(ids),
      });
    }
    state.updatesViewRemovals = {};
    state.updatesOffset = 0;
    await syncAfterMutation();
    setMeta($("updatesMeta"), `Removed. Refreshed list.`);
  } catch (e) {
    setMeta($("updatesMeta"), `<span class="status-bad">Save failed:</span> ${escapeHtml(String(e))}`);
  }
}

function getReviewRemovalCount() {
  let n = 0;
  for (const ids of Object.values(state.reviewRemovals)) {
    n += ids.size;
  }
  return n;
}

function updateReviewSaveEnabled() {
  const btn = $("reviewSaveBtn");
  const countEl = $("reviewSaveCount");
  const n = getReviewRemovalCount();
  if (btn) btn.disabled = n === 0;
  if (countEl) countEl.textContent = String(n);
}

function toggleReviewRemoval(uniId, fdcId, checked) {
  const uid = String(uniId);
  const fid = String(fdcId);
  if (!state.reviewRemovals[uid]) state.reviewRemovals[uid] = new Set();
  if (checked) state.reviewRemovals[uid].add(fid);
  else state.reviewRemovals[uid].delete(fid);
  if (state.reviewRemovals[uid].size === 0) delete state.reviewRemovals[uid];
  updateReviewSaveEnabled();
}

function buildReviewUrl() {
  const q = ($("reviewQuery") && $("reviewQuery").value) || "";
  const cat = ($("reviewCategory") && $("reviewCategory").value) || "";
  let url = `/api/uni/updated_with_usda?limit=${state.reviewLimit}&offset=${state.reviewOffset}`;
  if (q) url += `&q=${encodeURIComponent(q)}`;
  if (cat) url += `&product_category=${encodeURIComponent(cat)}`;
  return url;
}

function updateReviewPagination() {
  const prev = $("reviewPrevBtn");
  const next = $("reviewNextBtn");
  const info = $("reviewPageInfo");
  const page = Math.floor(state.reviewOffset / state.reviewLimit) + 1;
  const totalPages = Math.max(1, Math.ceil(state.reviewTotal / state.reviewLimit));
  if (info) info.textContent = `Page ${page} / ${totalPages} (${state.reviewTotal} rows)`;
  if (prev) prev.disabled = state.reviewOffset === 0;
  if (next) next.disabled = state.reviewOffset + state.reviewLimit >= state.reviewTotal;
}

async function loadReviewView() {
  setMeta($("reviewMeta"), "Loading USDA lookup…");
  try {
    const data = await apiGet(buildReviewUrl());
    state.reviewTotal = data.count || 0;
    const tbody = $("reviewTable") && $("reviewTable").querySelector("tbody");
    if (tbody) {
      tbody.innerHTML = "";
      for (const row of data.items || []) {
        const uniId = row.id;
        const removals = state.reviewRemovals[String(uniId)] || new Set();
        const usdaItems = Array.isArray(row.usda_items) ? row.usda_items : [];

        const itemsHtml = usdaItems
          .map((it) => {
            const fid = String(it.fdc_id || "");
            const food = String(it.food_name || "");
            return `<label class="fdc-pill review-pill"><input type="checkbox" data-uni-id="${escapeHtml(String(uniId))}" data-fdc-id="${escapeHtml(fid)}" ${removals.has(fid) ? "checked" : ""} /><span class="mono">${escapeHtml(fid)}</span> - ${escapeHtml(food)}</label>`;
          })
          .join(" ");

        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td>${escapeHtml(row.food_name || "")}</td>
          <td class="col-gi">${row.gi ?? ""}</td>
          <td class="col-cat">${escapeHtml(row.product_category || "")}</td>
          <td class="col-country">${escapeHtml(row.country || "")}</td>
          <td class="col-fdc-wide fdc-pills">${itemsHtml || `<span class="mono">${escapeHtml(row.fdc_ids || "")}</span>`}</td>
        `;

        for (const cb of tr.querySelectorAll('input[type="checkbox"]')) {
          cb.addEventListener("change", () => {
            toggleReviewRemoval(cb.dataset.uniId, cb.dataset.fdcId, cb.checked);
          });
        }
        tbody.appendChild(tr);
      }
    }
    updateReviewSaveEnabled();
    const shown = (data.items || []).length;
    setMeta(
      $("reviewMeta"),
      `Showing <span class="mono">${shown}</span> rows on this page · <span class="mono">${state.reviewTotal}</span> total updated Uni rows.`
    );
    updateReviewPagination();
  } catch (e) {
    setMeta($("reviewMeta"), `<span class="status-bad">Error:</span> ${escapeHtml(String(e))}`);
  }
}

async function saveReviewRemovals() {
  const entries = Object.entries(state.reviewRemovals).filter(([, s]) => s && s.size > 0);
  if (entries.length === 0) return;

  setMeta($("reviewMeta"), "Saving removals to Uni Sydney DB + Excel…");
  try {
    let removedCount = 0;
    for (const [uniId, ids] of entries) {
      await apiPost(`/api/uni/${uniId}/remove_fdc_ids`, {
        fdc_ids: Array.from(ids),
      });
      removedCount += ids.size;
    }
    state.reviewRemovals = {};
    state.reviewOffset = 0;
    await syncAfterMutation();
    setMeta($("reviewMeta"), `<span class="status-ok">Saved.</span> Removed <span class="mono">${removedCount}</span> fdc_id value(s).`);
  } catch (e) {
    setMeta($("reviewMeta"), `<span class="status-bad">Save failed:</span> ${escapeHtml(String(e))}`);
  }
}

function getProgressBarColor(pct) {
  if (pct >= 80) return "var(--success)";
  if (pct >= 50) return "#f59e0b";
  if (pct >= 25) return "#f97316";
  return "var(--danger)";
}

async function loadProgressView() {
  setMeta($("progressMeta"), "Loading category progress…");
  try {
    const data = await apiGet("/api/uni/category_progress");
    const cats = data.categories || [];
    const summary = data.summary || {};

    const summaryEl = $("progressSummary");
    if (summaryEl) {
      const overallPct = summary.pct_done || 0;
      summaryEl.innerHTML = `
        <div class="progress-summary-cards">
          <div class="progress-card">
            <div class="progress-card-value mono">${summary.total ?? 0}</div>
            <div class="progress-card-label">Total Rows</div>
          </div>
          <div class="progress-card progress-card-done">
            <div class="progress-card-value mono">${summary.done ?? 0}</div>
            <div class="progress-card-label">Done</div>
          </div>
          <div class="progress-card progress-card-left">
            <div class="progress-card-value mono">${summary.left ?? 0}</div>
            <div class="progress-card-label">Remaining</div>
          </div>
          <div class="progress-card">
            <div class="progress-card-value mono">${overallPct}%</div>
            <div class="progress-card-label">Overall</div>
          </div>
        </div>
        <div class="progress-overall-bar">
          <div class="progress-bar-track">
            <div class="progress-bar-fill" style="width:${overallPct}%;background:${getProgressBarColor(overallPct)}"></div>
          </div>
        </div>
      `;
    }

    const tbody = $("progressTable") && $("progressTable").querySelector("tbody");
    if (tbody) {
      tbody.innerHTML = "";
      for (const cat of cats) {
        const tr = document.createElement("tr");
        const pct = cat.pct_done || 0;
        tr.innerHTML = `
          <td><strong>${escapeHtml(cat.category)}</strong></td>
          <td class="col-num mono">${cat.total}</td>
          <td class="col-num mono">${cat.done}</td>
          <td class="col-num mono">${cat.left}</td>
          <td class="col-progress">
            <div class="progress-bar-track">
              <div class="progress-bar-fill" style="width:${pct}%;background:${getProgressBarColor(pct)}"></div>
            </div>
          </td>
          <td class="col-num mono">${pct}%</td>
        `;
        tbody.appendChild(tr);
      }
    }
    setMeta($("progressMeta"), `Showing <span class="mono">${cats.length}</span> categories.`);
  } catch (e) {
    setMeta($("progressMeta"), `<span class="status-bad">Error:</span> ${escapeHtml(String(e))}`);
  }
}

function scoreClass(score) {
  if (score >= 0.8) return "score-high";
  if (score >= 0.6) return "score-good";
  if (score >= 0.45) return "score-mid";
  return "score-low";
}

function scoreLabel(score) {
  if (score >= 0.8) return "Strong";
  if (score >= 0.6) return "Good";
  if (score >= 0.45) return "Fair";
  return "Weak";
}

async function loadAiStats() {
  try {
    const data = await apiGet("/api/ai_matches/stats");
    const el = $("aiStats");
    if (!el) return;
    el.innerHTML = `
      <div class="ai-stat-cards">
        <div class="ai-stat"><span class="ai-stat-val mono">${data.pending ?? 0}</span><span class="ai-stat-lbl">Pending</span></div>
        <div class="ai-stat ai-stat-ok"><span class="ai-stat-val mono">${data.accepted ?? 0}</span><span class="ai-stat-lbl">Accepted</span></div>
        <div class="ai-stat ai-stat-bad"><span class="ai-stat-val mono">${data.rejected ?? 0}</span><span class="ai-stat-lbl">Rejected</span></div>
      </div>
    `;
  } catch (_) {}
}

function buildAiUrl() {
  const q = ($("aiQuery") && $("aiQuery").value) || "";
  const cat = ($("aiCategory") && $("aiCategory").value) || "";
  const minScore = ($("aiMinScore") && $("aiMinScore").value) || "0";
  let url = `/api/ai_matches?status=pending&limit=${state.aiLimit}&offset=${state.aiOffset}`;
  if (q) url += `&q=${encodeURIComponent(q)}`;
  if (cat) url += `&category=${encodeURIComponent(cat)}`;
  if (parseFloat(minScore) > 0) url += `&min_score=${minScore}`;
  return url;
}

async function loadAiMatches() {
  setMeta($("aiMeta"), "Loading AI suggestions...");
  try {
    await loadAiStats();
    const data = await apiGet(buildAiUrl());
    state.aiTotal = data.count || 0;
    const items = data.items || [];
    const listEl = $("aiList");
    if (!listEl) return;
    listEl.innerHTML = "";

    if (items.length === 0) {
      listEl.innerHTML = '<div class="empty-hint">No pending AI suggestions match your filters.</div>';
      setMeta($("aiMeta"), `No results.`);
      updateAiPagination();
      return;
    }

    for (const group of items) {
      const card = document.createElement("div");
      card.className = "ai-card";
      card.dataset.uniId = group.uni_id;

      const suggestionsHtml = group.suggestions.map((s) => {
        const sc = scoreClass(s.score);
        const sl = scoreLabel(s.score);
        return `
          <div class="ai-suggestion" data-match-id="${s.match_id}">
            <label class="ai-reject-cb">
              <input type="checkbox" data-match-id="${s.match_id}" />
              <span class="ai-reject-label">Reject</span>
            </label>
            <div class="ai-suggestion-body">
              <span class="score-badge ${sc}" title="Score: ${s.score}">${s.score.toFixed(2)} ${sl}</span>
              <span class="mono">${escapeHtml(s.fdc_id)}</span>
              <span class="ai-usda-name">${escapeHtml(s.usda_food_name)}</span>
              <span class="ai-common-tokens">${escapeHtml(s.common_tokens)}</span>
            </div>
          </div>`;
      }).join("");

      card.innerHTML = `
        <div class="ai-card-header">
          <div>
            <div class="ai-uni-name">${escapeHtml(group.uni_food_name)}</div>
            <div class="ai-uni-cat">${escapeHtml(group.uni_category || "")}</div>
          </div>
          <div class="ai-card-actions">
            <button class="btn btn-secondary ai-reject-selected-btn" data-uni-id="${group.uni_id}">Reject checked</button>
            <button class="btn btn-primary ai-accept-btn" data-uni-id="${group.uni_id}">Accept remaining</button>
          </div>
        </div>
        <div class="ai-suggestions">${suggestionsHtml}</div>
      `;

      card.querySelector(".ai-accept-btn").addEventListener("click", () => acceptAiGroup(card, group));
      card.querySelector(".ai-reject-selected-btn").addEventListener("click", () => rejectCheckedInCard(card));

      listEl.appendChild(card);
    }

    const page = Math.floor(state.aiOffset / state.aiLimit) + 1;
    const totalPages = Math.ceil(state.aiTotal / state.aiLimit);
    setMeta($("aiMeta"), `Showing <span class="mono">${items.length}</span> groups (page ${page} of ${totalPages}, ${state.aiTotal} total).`);
    updateAiPagination();
  } catch (e) {
    setMeta($("aiMeta"), `<span class="status-bad">Error:</span> ${escapeHtml(String(e))}`);
  }
}

function updateAiPagination() {
  const prevBtn = $("aiPrevBtn");
  const nextBtn = $("aiNextBtn");
  const info = $("aiPageInfo");
  const page = Math.floor(state.aiOffset / state.aiLimit) + 1;
  const totalPages = Math.max(1, Math.ceil(state.aiTotal / state.aiLimit));
  if (info) info.textContent = `${page} / ${totalPages}`;
  if (prevBtn) prevBtn.disabled = state.aiOffset === 0;
  if (nextBtn) nextBtn.disabled = state.aiOffset + state.aiLimit >= state.aiTotal;
}

async function rejectCheckedInCard(card) {
  const checked = Array.from(card.querySelectorAll('.ai-reject-cb input:checked'));
  if (checked.length === 0) return;
  const ids = checked.map((cb) => parseInt(cb.dataset.matchId));
  try {
    await apiPost("/api/ai_matches/reject", { match_ids: ids });
    await loadAiMatches();
    await syncAfterMutation();
  } catch (e) {
    setMeta($("aiMeta"), `<span class="status-bad">Reject failed:</span> ${escapeHtml(String(e))}`);
  }
}


async function acceptAiGroup(card, group) {
  const rejected = new Set(
    Array.from(card.querySelectorAll('.ai-reject-cb input:checked'))
      .map((cb) => parseInt(cb.dataset.matchId))
  );

  const toReject = Array.from(rejected);
  const toAccept = group.suggestions
    .filter((s) => !rejected.has(s.match_id))
    .map((s) => s.match_id);

  if (toAccept.length === 0 && toReject.length === 0) return;

  try {
    if (toReject.length > 0) {
      await apiPost("/api/ai_matches/reject", { match_ids: toReject });
    }
    if (toAccept.length > 0) {
      await apiPost("/api/ai_matches/accept", {
        uni_id: group.uni_id,
        match_ids: toAccept,
      });
    }
    await loadAiMatches();
    await syncAfterMutation();
  } catch (e) {
    setMeta($("aiMeta"), `<span class="status-bad">Save failed:</span> ${escapeHtml(String(e))}`);
  }
}

// ─── Accuracy Review ────────────────────────────────────────

function confClass(c) {
  if (c >= 80) return "conf-high";
  if (c >= 60) return "conf-good";
  if (c >= 40) return "conf-quest";
  return "conf-low";
}

function confLabel(c) {
  if (c >= 80) return "High";
  if (c >= 60) return "Good";
  if (c >= 40) return "Questionable";
  return "Low";
}

function statusBadge(s) {
  if (s === "confirmed") return '<span class="status-badge status-confirmed">Confirmed</span>';
  if (s === "flagged") return '<span class="status-badge status-flagged">Flagged</span>';
  return '<span class="status-badge status-pending">Pending</span>';
}

async function loadAccStats() {
  try {
    const data = await apiGet("/api/accuracy_reviews/stats");
    const el = $("accStats");
    if (!el) return;
    el.innerHTML = `
      <div class="acc-stat-cards">
        <div class="acc-stat-card"><span class="acc-stat-val mono">${data.total ?? 0}</span><span class="acc-stat-lbl">Total Pairs</span></div>
        <div class="acc-stat-card acc-stat-high"><span class="acc-stat-val mono">${data.high ?? 0}</span><span class="acc-stat-lbl">High (80+)</span></div>
        <div class="acc-stat-card acc-stat-good"><span class="acc-stat-val mono">${data.good ?? 0}</span><span class="acc-stat-lbl">Good (60-79)</span></div>
        <div class="acc-stat-card acc-stat-quest"><span class="acc-stat-val mono">${data.questionable ?? 0}</span><span class="acc-stat-lbl">Questionable</span></div>
        <div class="acc-stat-card acc-stat-low"><span class="acc-stat-val mono">${data.low ?? 0}</span><span class="acc-stat-lbl">Low (&lt;40)</span></div>
        <div class="acc-stat-card acc-stat-confirmed"><span class="acc-stat-val mono">${data.confirmed ?? 0}</span><span class="acc-stat-lbl">Confirmed</span></div>
        <div class="acc-stat-card acc-stat-flagged"><span class="acc-stat-val mono">${data.flagged ?? 0}</span><span class="acc-stat-lbl">Flagged</span></div>
      </div>
    `;
  } catch (_) {}
}

function buildAccUrl() {
  const q = ($("accQuery") && $("accQuery").value) || "";
  const cat = ($("accCategory") && $("accCategory").value) || "";
  const confRange = ($("accConfidence") && $("accConfidence").value) || "0-100";
  const status = ($("accStatus") && $("accStatus").value) || "";
  const [minC, maxC] = confRange.split("-").map(Number);
  let url = `/api/accuracy_reviews?limit=${state.accLimit}&offset=${state.accOffset}`;
  url += `&min_confidence=${minC}&max_confidence=${maxC}`;
  if (q) url += `&q=${encodeURIComponent(q)}`;
  if (cat) url += `&category=${encodeURIComponent(cat)}`;
  if (status) url += `&status=${encodeURIComponent(status)}`;
  return url;
}

function updateAccSelection() {
  const n = state.accSelectedIds.size;
  const countEl = $("accSelectedCount");
  if (countEl) countEl.textContent = `${n} selected`;
  const confirmBtn = $("accConfirmSelectedBtn");
  const flagBtn = $("accFlagSelectedBtn");
  if (confirmBtn) confirmBtn.disabled = n === 0;
  if (flagBtn) flagBtn.disabled = n === 0;
}

async function loadAccuracyReviews() {
  setMeta($("accMeta"), "Loading accuracy reviews...");
  state.accSelectedIds.clear();
  updateAccSelection();
  try {
    await loadAccStats();
    const data = await apiGet(buildAccUrl());
    state.accTotal = data.count || 0;
    const items = data.items || [];
    const tbody = $("accTable") && $("accTable").querySelector("tbody");
    if (!tbody) return;
    tbody.innerHTML = "";

    if (items.length === 0) {
      tbody.innerHTML = '<tr><td colspan="6" class="empty-hint">No reviews match your filters.</td></tr>';
      setMeta($("accMeta"), "No results.");
      updateAccPagination();
      return;
    }

    for (const row of items) {
      const tr = document.createElement("tr");
      const cc = confClass(row.confidence);
      tr.innerHTML = `
        <td class="col-check">
          <input type="checkbox" data-review-id="${row.id}" />
        </td>
        <td>
          <div class="acc-food-name">${escapeHtml(row.uni_food_name)}</div>
          <div class="item-category">${escapeHtml(row.uni_category || "")}</div>
        </td>
        <td>
          <div class="acc-usda-name">${escapeHtml(row.usda_food_name)}</div>
          <div class="item-category">${escapeHtml(row.usda_category || "")} &middot; <span class="mono">${escapeHtml(row.fdc_id)}</span></div>
        </td>
        <td class="col-conf">
          <span class="conf-badge ${cc}">${row.confidence}% ${confLabel(row.confidence)}</span>
        </td>
        <td class="col-reason"><span class="acc-reason">${escapeHtml(row.reason || "")}</span></td>
        <td class="col-status-sm">${statusBadge(row.status)}</td>
      `;

      const cb = tr.querySelector('input[type="checkbox"]');
      cb.addEventListener("change", () => {
        const rid = parseInt(cb.dataset.reviewId);
        if (cb.checked) state.accSelectedIds.add(rid);
        else state.accSelectedIds.delete(rid);
        updateAccSelection();
      });
      tbody.appendChild(tr);
    }

    const page = Math.floor(state.accOffset / state.accLimit) + 1;
    const totalPages = Math.ceil(state.accTotal / state.accLimit);
    setMeta($("accMeta"), `Showing <span class="mono">${items.length}</span> of <span class="mono">${state.accTotal}</span> pairs (page ${page}/${totalPages}).`);
    updateAccPagination();
  } catch (e) {
    setMeta($("accMeta"), `<span class="status-bad">Error:</span> ${escapeHtml(String(e))}`);
  }
}

function updateAccPagination() {
  const prev = $("accPrevBtn");
  const next = $("accNextBtn");
  const info = $("accPageInfo");
  const page = Math.floor(state.accOffset / state.accLimit) + 1;
  const totalPages = Math.max(1, Math.ceil(state.accTotal / state.accLimit));
  if (info) info.textContent = `${page} / ${totalPages}`;
  if (prev) prev.disabled = state.accOffset === 0;
  if (next) next.disabled = state.accOffset + state.accLimit >= state.accTotal;
}

async function confirmSelectedAcc() {
  const ids = Array.from(state.accSelectedIds);
  if (ids.length === 0) return;
  try {
    await apiPost("/api/accuracy_reviews/confirm", { review_ids: ids });
    await loadAccuracyReviews();
    await syncAfterMutation();
  } catch (e) {
    setMeta($("accMeta"), `<span class="status-bad">Error:</span> ${escapeHtml(String(e))}`);
  }
}

async function flagSelectedAcc() {
  const ids = Array.from(state.accSelectedIds);
  if (ids.length === 0) return;
  try {
    await apiPost("/api/accuracy_reviews/flag", { review_ids: ids });
    await loadAccuracyReviews();
    await syncAfterMutation();
  } catch (e) {
    setMeta($("accMeta"), `<span class="status-bad">Error:</span> ${escapeHtml(String(e))}`);
  }
}

async function removeFlaggedAcc() {
  if (!confirm("This will REMOVE all flagged fdc_ids from the UNI Sydney database and Excel. Continue?")) return;
  try {
    const res = await apiPost("/api/accuracy_reviews/remove_flagged", {});
    setMeta($("accMeta"), `<span class="status-ok">Removed ${res.removed ?? 0} flagged fdc_id(s) from database.</span>`);
    await loadAccuracyReviews();
    await syncAfterMutation();
  } catch (e) {
    setMeta($("accMeta"), `<span class="status-bad">Error:</span> ${escapeHtml(String(e))}`);
  }
}

function populateAccCategoryFilter() {
  const sel = $("accCategory");
  if (!sel || !state.facets.product_category) return;
  if (sel.options.length > 1) return;
  for (const c of state.facets.product_category) {
    const o = document.createElement("option");
    o.value = c;
    o.textContent = c;
    sel.appendChild(o);
  }
}

function populateAiCategoryFilter() {
  const sel = $("aiCategory");
  if (!sel || !state.facets.product_category) return;
  const existing = sel.options.length;
  if (existing > 1) return;
  for (const c of state.facets.product_category) {
    const o = document.createElement("option");
    o.value = c;
    o.textContent = c;
    sel.appendChild(o);
  }
}

function wire() {
  // Ensure category dropdowns fill reliably before user navigates.
  loadFacets();

  if ($("uniSearchBtn")) $("uniSearchBtn").addEventListener("click", runUniSearch);
  if ($("readySearchBtn")) $("readySearchBtn").addEventListener("click", runReadySearch);
  if ($("selectAllUniBtn")) $("selectAllUniBtn").addEventListener("click", selectAllUni);
  if ($("clearUniBtn")) $("clearUniBtn").addEventListener("click", clearUniSelection);
  if ($("selectAllReadyBtn")) $("selectAllReadyBtn").addEventListener("click", selectAllReady);
  if ($("clearReadyBtn")) $("clearReadyBtn").addEventListener("click", clearReadySelection);
  if ($("saveBtn")) $("saveBtn").addEventListener("click", saveSelection);

  if ($("uniQuery")) $("uniQuery").addEventListener("keydown", (e) => { if (e.key === "Enter") runUniSearch(); });
  if ($("readyQuery")) $("readyQuery").addEventListener("keydown", (e) => { if (e.key === "Enter") runReadySearch(); });

  if ($("uniCategory")) $("uniCategory").addEventListener("change", runUniSearch);
  if ($("uniCountry")) $("uniCountry").addEventListener("change", runUniSearch);
  if ($("uniExcludeCategory")) $("uniExcludeCategory").addEventListener("change", runUniSearch);
  if ($("readyCategory")) $("readyCategory").addEventListener("change", runReadySearch);
  if ($("readyExcludeCategory")) $("readyExcludeCategory").addEventListener("change", runReadySearch);

  if ($("navSearch")) $("navSearch").addEventListener("click", (e) => { e.preventDefault(); showView("search"); });
  if ($("navUpdates")) $("navUpdates").addEventListener("click", (e) => {
    e.preventDefault();
    showView("updates");
    loadFacets();
    loadUpdatesView();
  });
  if ($("navReview")) $("navReview").addEventListener("click", (e) => {
    e.preventDefault();
    showView("review");
    loadFacets();
    loadReviewView();
  });
  if ($("navAiMatches")) $("navAiMatches").addEventListener("click", (e) => { e.preventDefault(); showView("aiMatches"); populateAiCategoryFilter(); state.aiOffset = 0; loadAiMatches(); });
  if ($("navAccuracy")) $("navAccuracy").addEventListener("click", (e) => { e.preventDefault(); showView("accuracy"); populateAccCategoryFilter(); state.accOffset = 0; loadAccuracyReviews(); });
  if ($("navProgress")) $("navProgress").addEventListener("click", (e) => { e.preventDefault(); showView("progress"); loadProgressView(); });

  if ($("aiSearchBtn")) $("aiSearchBtn").addEventListener("click", () => { state.aiOffset = 0; loadAiMatches(); });
  if ($("aiQuery")) $("aiQuery").addEventListener("keydown", (e) => { if (e.key === "Enter") { state.aiOffset = 0; loadAiMatches(); } });
  if ($("aiCategory")) $("aiCategory").addEventListener("change", () => { state.aiOffset = 0; loadAiMatches(); });
  if ($("aiMinScore")) $("aiMinScore").addEventListener("change", () => { state.aiOffset = 0; loadAiMatches(); });
  if ($("aiPrevBtn")) $("aiPrevBtn").addEventListener("click", () => { state.aiOffset = Math.max(0, state.aiOffset - state.aiLimit); loadAiMatches(); });
  if ($("aiNextBtn")) $("aiNextBtn").addEventListener("click", () => { state.aiOffset += state.aiLimit; loadAiMatches(); });

  if ($("updatesSearchBtn")) $("updatesSearchBtn").addEventListener("click", () => { state.updatesOffset = 0; loadUpdatesView(); });
  if ($("updatesSaveBtn")) $("updatesSaveBtn").addEventListener("click", saveUpdatesRemovals);
  if ($("updatesQuery")) $("updatesQuery").addEventListener("keydown", (e) => { if (e.key === "Enter") { state.updatesOffset = 0; loadUpdatesView(); } });
  if ($("updatesCategory")) $("updatesCategory").addEventListener("change", () => { state.updatesOffset = 0; loadUpdatesView(); });
  if ($("updatesPrevBtn")) $("updatesPrevBtn").addEventListener("click", () => { state.updatesOffset = Math.max(0, state.updatesOffset - state.updatesLimit); loadUpdatesView(); });
  if ($("updatesNextBtn")) $("updatesNextBtn").addEventListener("click", () => { state.updatesOffset += state.updatesLimit; loadUpdatesView(); });

  if ($("reviewSearchBtn")) $("reviewSearchBtn").addEventListener("click", () => { state.reviewOffset = 0; loadReviewView(); });
  if ($("reviewSaveBtn")) $("reviewSaveBtn").addEventListener("click", saveReviewRemovals);
  if ($("reviewQuery")) $("reviewQuery").addEventListener("keydown", (e) => { if (e.key === "Enter") { state.reviewOffset = 0; loadReviewView(); } });
  if ($("reviewCategory")) $("reviewCategory").addEventListener("change", () => { state.reviewOffset = 0; loadReviewView(); });
  if ($("reviewPrevBtn")) $("reviewPrevBtn").addEventListener("click", () => { state.reviewOffset = Math.max(0, state.reviewOffset - state.reviewLimit); loadReviewView(); });
  if ($("reviewNextBtn")) $("reviewNextBtn").addEventListener("click", () => { state.reviewOffset += state.reviewLimit; loadReviewView(); });

  if ($("accSearchBtn")) $("accSearchBtn").addEventListener("click", () => { state.accOffset = 0; loadAccuracyReviews(); });
  if ($("accQuery")) $("accQuery").addEventListener("keydown", (e) => { if (e.key === "Enter") { state.accOffset = 0; loadAccuracyReviews(); } });
  if ($("accCategory")) $("accCategory").addEventListener("change", () => { state.accOffset = 0; loadAccuracyReviews(); });
  if ($("accConfidence")) $("accConfidence").addEventListener("change", () => { state.accOffset = 0; loadAccuracyReviews(); });
  if ($("accStatus")) $("accStatus").addEventListener("change", () => { state.accOffset = 0; loadAccuracyReviews(); });
  if ($("accPrevBtn")) $("accPrevBtn").addEventListener("click", () => { state.accOffset = Math.max(0, state.accOffset - state.accLimit); loadAccuracyReviews(); });
  if ($("accNextBtn")) $("accNextBtn").addEventListener("click", () => { state.accOffset += state.accLimit; loadAccuracyReviews(); });
  if ($("accConfirmSelectedBtn")) $("accConfirmSelectedBtn").addEventListener("click", confirmSelectedAcc);
  if ($("accFlagSelectedBtn")) $("accFlagSelectedBtn").addEventListener("click", flagSelectedAcc);
  if ($("accRemoveFlaggedBtn")) $("accRemoveFlaggedBtn").addEventListener("click", removeFlaggedAcc);
  if ($("accSelectAll")) $("accSelectAll").addEventListener("change", (e) => {
    const boxes = Array.from(($("accTable") && $("accTable").querySelectorAll('tbody input[type="checkbox"]')) || []);
    for (const b of boxes) {
      b.checked = e.target.checked;
      const rid = parseInt(b.dataset.reviewId);
      if (e.target.checked) state.accSelectedIds.add(rid);
      else state.accSelectedIds.delete(rid);
    }
    updateAccSelection();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    const active = document.activeElement;
    if (active && (active.id === "uniQuery" || active.id === "readyQuery")) return;
    if (state.uniSelectedIds.size > 0 && state.selectedFdcIds.size > 0) saveSelection();
  });

  updateSaveEnabled();
}

wire();
