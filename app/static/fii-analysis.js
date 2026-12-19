const refreshButton = document.getElementById("fii-refresh");
const statusText = document.getElementById("fii-status");
const messageText = document.getElementById("fii-message");
const presetNotice = document.getElementById("fii-preset-notice");
const body = document.getElementById("fii-analysis-body");
const detailModal = document.getElementById("fii-detail-modal");
const filtersForm = document.getElementById("fii-filters");
const applyButton = document.getElementById("fii-apply");
const clearButton = document.getElementById("fii-clear");
const saveButton = document.getElementById("fii-save");
const presetSelect = document.getElementById("fii-preset");
const prefNameInput = document.getElementById("fii-pref-name");
const prefSelect = document.getElementById("fii-pref-select");
const themeToggle = document.getElementById("theme-toggle");

const percentFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const decimalFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const moneyFormat = new Intl.NumberFormat("pt-BR", {
  style: "currency", currency: "BRL", minimumFractionDigits: 0, maximumFractionDigits: 0,
});
const POLL_INTERVAL_MS = 3000;
const STORAGE_KEY = "fii-analysis-preferences";
const MAX_PREFERENCES = 5;

const SEGMENT_LABELS = {
  galpoes: "Galpões",
  shoppings: "Shoppings",
  lajes: "Lajes",
  hibrido: "Híbrido",
  papel: "Papel",
};
const LEGACY_LABELS = {
  ate_2026: "Até 2026",
  recentes: "Recentes",
  misto: "Misto",
  indisponivel: "N/D",
};
const ELIGIBILITY_LABELS = {
  passed: "Aprovado",
  failed: "Reprovado",
  failed_missing: "N/D",
  not_applicable: "Não aplicável",
  neutral: "Sem filtros",
  unknown: "Indeterminado",
};

let pollTimer = null;
let currentItems = [];
let lastQuery = "";
let sortKey = "p_vp";
let sortDirection = "asc";

function getElementById(id) {
  return document.getElementById(id);
}

function cell(text, className, title) {
  const element = document.createElement("td");
  element.textContent = text === null || text === undefined || text === "" ? "N/D" : String(text);
  if (className) element.className = className;
  if (title) element.setAttribute("title", title);
  return element;
}

function investidor10Link(ticker) {
  const link = document.createElement("a");
  link.href = `https://investidor10.com.br/fiis/${encodeURIComponent(String(ticker).trim().toLowerCase())}/`;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.className = "ticker-link";
  link.textContent = ticker;
  link.title = `Abrir ${ticker} no Investidor10`;
  return link;
}

function formatPercent(value) {
  return value === null || value === undefined ? "N/D" : `${percentFormat.format(value)}%`;
}

function formatDecimal(value) {
  return value === null || value === undefined ? "N/D" : decimalFormat.format(value);
}

function formatMoney(value) {
  return value === null || value === undefined ? "N/D" : moneyFormat.format(value);
}

function formatCoverage(value) {
  return value === null || value === undefined ? "N/D" : `${decimalFormat.format(value)}x`;
}

function formatDateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("pt-BR", {
    dateStyle: "short", timeStyle: "short", timeZone: "America/Sao_Paulo",
  }).format(date);
}

function tooltipFor(item, key) {
  const metric = item.metrics && item.metrics[key];
  const parts = [];
  if (metric && metric.note) parts.push(metric.note);
  if (metric && metric.as_of_date) parts.push(`data-base: ${metric.as_of_date}`);
  if (metric && metric.source) parts.push(`fonte: ${metric.source}`);
  return parts.join(" · ");
}

function buildEligibility(item) {
  const wrapper = document.createElement("span");
  wrapper.className = "fii-flag";
  const flag = document.createElement("span");
  flag.textContent = item.eligibility_flag || "N/A";
  flag.className = item.eligible === true ? "badge badge-aprovada" : "badge badge-atencao";
  wrapper.appendChild(flag);

  const details = item.eligibility_details || {};
  for (const [group, status] of Object.entries(details)) {
    const reason = item.eligibility_reasons && item.eligibility_reasons[group];
    const marker = document.createElement("span");
    marker.className = `fii-flag-detail fii-flag-${status}`;
    marker.textContent = `${group}: ${ELIGIBILITY_LABELS[status] || status}`;
    if (reason) marker.setAttribute("title", reason);
    wrapper.appendChild(marker);
  }
  if (item.preset_reference) {
    const reference = document.createElement("span");
    reference.className = "badge fii-reference";
    reference.textContent = "Referência do preset";
    wrapper.appendChild(reference);
  }
  if (item.date_base_divergent) {
    const divergent = document.createElement("span");
    divergent.className = "badge fii-divergent";
    divergent.textContent = "Data-base divergente";
    divergent.setAttribute("title", (item.source_notes || []).join(" "));
    wrapper.appendChild(divergent);
  }
  return wrapper;
}

function sortValue(item, key) {
  if (key === "high_grade_pct") {
    return item.paper_metrics ? item.paper_metrics.high_grade_pct : null;
  }
  if (key === "max_cri_exposure_pct") {
    return item.paper_metrics ? item.paper_metrics.max_cri_exposure_pct : null;
  }
  if (key === "legacy_cri_cutoff_flag") {
    return item.paper_metrics ? item.paper_metrics.legacy_cri_cutoff_flag : null;
  }
  if (key === "eligibility_flag") {
    const parts = String(item.eligibility_flag || "0/0").split("/");
    return Number(parts[0]) / Math.max(1, Number(parts[1]));
  }
  return item[key];
}

function sortedItems() {
  const direction = sortDirection === "asc" ? 1 : -1;
  return [...currentItems].sort((left, right) => {
    const a = sortValue(left, sortKey);
    const b = sortValue(right, sortKey);
    const aMissing = a === null || a === undefined || a === "N/D";
    const bMissing = b === null || b === undefined || b === "N/D";
    if (aMissing && bMissing) return left.ticker.localeCompare(right.ticker, "pt-BR");
    if (aMissing) return 1;
    if (bMissing) return -1;
    const comparison = typeof a === "string" ? a.localeCompare(b, "pt-BR") : a - b;
    return comparison * direction || left.ticker.localeCompare(right.ticker, "pt-BR");
  });
}

function closeDetailModal() {
  if (!detailModal) return;
  if (typeof detailModal.close === "function") detailModal.close();
  else detailModal.open = false;
}

function openDetailModal(item) {
  if (!detailModal) return;
  const panel = document.createElement("article");
  panel.className = "panel analysis-modal-panel";

  const header = document.createElement("div");
  header.className = "analysis-modal-header";
  const title = document.createElement("h3");
  title.id = "fii-detail-title";
  const segmentName = document.createElement("span");
  segmentName.textContent = ` — ${SEGMENT_LABELS[item.segment] || item.segment}`;
  title.append(investidor10Link(item.ticker), segmentName);
  const closeButton = document.createElement("button");
  closeButton.type = "button";
  closeButton.className = "secondary-button analysis-modal-close";
  closeButton.textContent = "Fechar";
  closeButton.addEventListener("click", closeDetailModal);
  header.append(title, closeButton);

  const section = document.createElement("section");
  section.className = "analysis-section";
  const list = document.createElement("dl");
  list.className = "data-list";
  const paper = item.paper_metrics || {};
  const pairs = [
    ["P/VP", formatDecimal(item.p_vp)],
    ["Patrimônio líquido", formatMoney(item.equity_brl)],
    ["Liquidez diária", formatMoney(item.avg_daily_volume_brl)],
    ["Vacância", formatPercent(item.vacancy_pct)],
    ["Alavancagem", formatPercent(item.leverage_pct)],
    ["Cobertura de renda", formatCoverage(item.dividend_coverage_ratio)],
    ["High grade", formatPercent(paper.high_grade_pct)],
    ["Maior CRI/devedor", formatPercent(paper.max_cri_exposure_pct)],
    ["Elegibilidade", item.eligibility_flag || "N/D"],
  ];
  for (const [label, value] of pairs) {
    const row = document.createElement("div");
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    dd.textContent = value;
    row.append(dt, dd);
    list.appendChild(row);
  }
  section.appendChild(list);
  panel.append(header, section);
  detailModal.replaceChildren(panel);
  if (typeof detailModal.showModal === "function") detailModal.showModal();
  else detailModal.open = true;
}

function detailActionCell(item) {
  const td = cell("", "table-actions-cell");
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary-button table-action fii-detail-trigger";
  button.textContent = "Detalhes";
  button.setAttribute("aria-label", `Ver detalhes de ${item.ticker}`);
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    openDetailModal(item);
  });
  td.appendChild(button);
  return td;
}

function renderRows() {
  if (!body) return;
  body.replaceChildren();
  const items = sortedItems();
  if (!items.length) {
    const row = document.createElement("tr");
    const empty = cell(
      lastQuery ? "Nenhum FII atende aos filtros selecionados." : "O snapshot de FIIs ainda não foi gerado.",
    );
    empty.colSpan = 13;
    row.appendChild(empty);
    body.appendChild(row);
    return;
  }
  for (const item of items) {
    const row = document.createElement("tr");
    if (item.preset_reference) row.className = "fii-reference-row";

    const tickerCell = cell("", "ticker-badge", tooltipFor(item, "p_vp"));
    tickerCell.textContent = "";
    tickerCell.appendChild(investidor10Link(item.ticker));
    row.appendChild(tickerCell);
    row.appendChild(cell(
      SEGMENT_LABELS[item.segment] || item.segment,
      "fii-segment",
      `Classe do ativo: ${item.segment}`,
    ));
    row.appendChild(cell(formatDecimal(item.p_vp), "fii-pvp", tooltipFor(item, "p_vp")));
    row.appendChild(cell(formatMoney(item.equity_brl), "valuation-cell", tooltipFor(item, "equity_brl")));
    row.appendChild(cell(
      formatMoney(item.avg_daily_volume_brl), "valuation-cell", tooltipFor(item, "avg_daily_volume_brl"),
    ));
    row.appendChild(cell(formatPercent(item.vacancy_pct), "valuation-cell", tooltipFor(item, "vacancy_pct")));
    row.appendChild(cell(formatPercent(item.leverage_pct), "valuation-cell", tooltipFor(item, "leverage_pct")));
    row.appendChild(cell(
      formatCoverage(item.dividend_coverage_ratio), "valuation-cell", tooltipFor(item, "dividend_coverage_ratio"),
    ));
    row.appendChild(cell(
      formatPercent(item.paper_metrics && item.paper_metrics.high_grade_pct),
      "valuation-cell", tooltipFor(item, "paper.high_grade_pct"),
    ));
    row.appendChild(cell(
      formatPercent(item.paper_metrics && item.paper_metrics.max_cri_exposure_pct),
      "valuation-cell", tooltipFor(item, "paper.max_cri_exposure_pct"),
    ));
    row.appendChild(cell(
      item.paper_metrics
        ? LEGACY_LABELS[item.paper_metrics.legacy_cri_cutoff_flag] || item.paper_metrics.legacy_cri_cutoff_flag
        : "Não aplicável",
      "valuation-cell", tooltipFor(item, "paper.legacy_cri_cutoff_flag"),
    ));

    const flagCell = document.createElement("td");
    flagCell.appendChild(buildEligibility(item));
    row.appendChild(flagCell);
    row.appendChild(detailActionCell(item));
    body.appendChild(row);
  }
}

function renderStatus(data) {
  if (!statusText) return;
  const parts = [];
  if (data.status === "calculando") parts.push(`Atualizando: ${data.processados}/${data.total} FIIs`);
  else if (data.status === "pronto") parts.push(`Snapshot pronto: ${data.total_filtrados} de ${data.total} FIIs`);
  else parts.push("Snapshot ainda não gerado");
  if (data.atualizado_em) parts.push(`competência exibida às ${formatDateTime(data.atualizado_em)}`);
  statusText.textContent = parts.join(" · ");
}

function renderMessage(data) {
  if (!messageText) return;
  const avisos = Array.isArray(data.avisos) ? data.avisos : [];
  if (data.status === "pronto" && !data.itens.length && lastQuery) {
    messageText.textContent = "Nenhum FII atende aos filtros ativos. Ajuste os critérios ou limpe os filtros.";
    return;
  }
  messageText.textContent = avisos.length ? avisos.join(" ") : "";
}

function renderPresetNotice(data) {
  if (!presetNotice) return;
  const preset = data.preset;
  if (!preset) {
    presetNotice.textContent = "";
    if (typeof presetNotice.hidden === "boolean") presetNotice.hidden = true;
    return;
  }
  presetNotice.textContent = `${preset.nome}: ${preset.aviso}`;
  if (typeof presetNotice.hidden === "boolean") presetNotice.hidden = false;
}

function stopPolling() {
  if (pollTimer !== null && typeof clearTimeout === "function") clearTimeout(pollTimer);
  pollTimer = null;
}

function schedulePolling() {
  stopPolling();
  if (typeof setTimeout !== "function") return;
  pollTimer = setTimeout(() => {
    pollTimer = null;
    loadAnalysis(lastQuery);
  }, POLL_INTERVAL_MS);
}

function render(data) {
  currentItems = Array.isArray(data.itens) ? data.itens : [];
  renderStatus(data);
  renderMessage(data);
  renderPresetNotice(data);
  renderRows();
  if (data.status === "calculando") schedulePolling();
  else stopPolling();
}

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  if (!response || !response.ok) throw new Error("Não foi possível consultar a análise de FIIs.");
  return response.json();
}

async function loadAnalysis(query) {
  lastQuery = query || "";
  try {
    const data = await fetchJson(`/api/v1/fiis/analysis${lastQuery ? `?${lastQuery}` : ""}`);
    render(data);
  } catch (error) {
    stopPolling();
    if (messageText) messageText.textContent = "Não foi possível consultar a análise de FIIs agora. Tente novamente.";
    if (statusText) statusText.textContent = "";
    if (body) body.replaceChildren();
  }
}

function parseNumber(raw, label, min, max) {
  const value = String(raw || "").trim().replace(",", ".");
  if (!value) return null;
  const number = Number(value);
  if (!Number.isFinite(number) || number < min || number > max) {
    throw new Error(`${label} deve estar entre ${min} e ${max}.`);
  }
  return number;
}

function addNumberParam(params, id, name, label, min, max) {
  const element = getElementById(id);
  const value = parseNumber(element && element.value, label, min, max);
  if (value !== null) params.push(`${encodeURIComponent(name)}=${encodeURIComponent(String(value))}`);
}

function buildFilterQuery() {
  const params = [];
  const checkboxes = typeof document.querySelectorAll === "function"
    ? document.querySelectorAll('input[name="segment"]:checked')
    : [];
  for (const checkbox of checkboxes) {
    if (checkbox && checkbox.value) params.push(`segment=${encodeURIComponent(checkbox.value)}`);
  }
  addNumberParam(params, "fii-min-equity", "min_equity_brl", "Patrimônio mínimo", 0, Number.MAX_SAFE_INTEGER);
  addNumberParam(params, "fii-min-volume", "min_avg_daily_volume_brl", "Liquidez mínima", 0, Number.MAX_SAFE_INTEGER);
  addNumberParam(params, "fii-max-vacancy", "max_vacancy_pct", "Vacância máxima", 0, 100);
  addNumberParam(params, "fii-min-tenants", "min_tenants_count", "Inquilinos mínimos", 0, 1000000);
  addNumberParam(params, "fii-min-coverage", "min_dividend_coverage_ratio", "Cobertura mínima", 0, 1000);
  addNumberParam(params, "fii-min-high-grade", "min_high_grade_pct", "High grade mínimo", 0, 100);
  addNumberParam(params, "fii-max-cri", "max_cri_exposure_pct", "Maior CRI máximo", 0, 100);

  const leverage = getElementById("fii-leverage");
  if (leverage && leverage.value && leverage.value !== "todos") {
    params.push(`leverage=${encodeURIComponent(leverage.value)}`);
  }
  const legacy = getElementById("fii-legacy-cri");
  if (legacy && legacy.value && legacy.value !== "todos") {
    params.push(`legacy_cri=${encodeURIComponent(legacy.value)}`);
  }
  const underNav = getElementById("fii-under-nav");
  if (underNav && underNav.checked) params.push("under_nav_only=true");
  if (presetSelect && presetSelect.value) params.push(`preset=${encodeURIComponent(presetSelect.value)}`);
  return params.join("&");
}

function readPreferences() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.slice(0, MAX_PREFERENCES) : [];
  } catch (error) {
    return [];
  }
}

function writePreferences(preferences) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(preferences.slice(0, MAX_PREFERENCES)));
}

function refreshPreferenceSelect(selectedName) {
  if (!prefSelect) return;
  prefSelect.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "Nenhuma";
  prefSelect.appendChild(placeholder);
  for (const preference of readPreferences()) {
    const option = document.createElement("option");
    option.value = preference.name;
    option.textContent = preference.name;
    if (preference.name === selectedName) option.selected = true;
    prefSelect.appendChild(option);
  }
}

function queryToObject(query) {
  const result = {};
  for (const part of String(query || "").split("&").filter(Boolean)) {
    const [rawKey, rawValue = ""] = part.split("=");
    const key = decodeURIComponent(rawKey);
    const value = decodeURIComponent(rawValue);
    if (key === "segment") {
      if (!Array.isArray(result.segment)) result.segment = [];
      result.segment.push(value);
    } else if (["under_nav_only"].includes(key)) {
      result[key] = value === "true";
    } else if ([
      "min_equity_brl", "min_avg_daily_volume_brl", "max_vacancy_pct", "min_tenants_count",
      "min_dividend_coverage_ratio", "min_high_grade_pct", "max_cri_exposure_pct",
    ].includes(key)) {
      result[key] = Number(value);
    } else {
      result[key] = value;
    }
  }
  return result;
}

function resetFilterControls() {
  const checkboxes = typeof document.querySelectorAll === "function"
    ? document.querySelectorAll('input[name="segment"]')
    : [];
  for (const checkbox of checkboxes) checkbox.checked = false;
  for (const id of [
    "fii-min-equity", "fii-min-volume", "fii-max-vacancy", "fii-min-tenants",
    "fii-min-coverage", "fii-min-high-grade", "fii-max-cri",
  ]) {
    const element = getElementById(id);
    if (element) element.value = "";
  }
  for (const [id, value] of [
    ["fii-leverage", "todos"],
    ["fii-legacy-cri", "todos"],
    ["fii-preset", ""],
  ]) {
    const element = getElementById(id);
    if (element) {
      element.selectedIndex = 0;
      element.value = value;
    }
  }
  const underNav = getElementById("fii-under-nav");
  if (underNav) underNav.checked = false;
}

function clearActiveFilters() {
  resetFilterControls();
  if (prefSelect) prefSelect.selectedIndex = 0;
}

async function applyFilters() {
  try {
    lastQuery = buildFilterQuery();
  } catch (error) {
    if (messageText) messageText.textContent = error && error.message ? error.message : "Parâmetro de filtro inválido.";
    return;
  }
  await loadAnalysis(lastQuery);
}

async function savePreferences() {
  const name = prefNameInput ? prefNameInput.value.trim() : "";
  if (!name || name.length > 80) {
    if (messageText) messageText.textContent = "Informe um nome de até 80 caracteres.";
    return;
  }
  const filters = queryToObject(buildFilterQuery());
  try {
    await fetchJson("/api/v1/fiis/preferences", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, filters }),
    });
    const saved = readPreferences().filter((entry) => entry.name !== name);
    saved.unshift({ name, filters });
    writePreferences(saved);
    refreshPreferenceSelect(name);
    if (messageText) messageText.textContent = `Combinação “${name}” salva.`;
  } catch (error) {
    if (messageText) messageText.textContent = "Não foi possível salvar a combinação agora.";
  }
}

function applyPreference() {
  if (!prefSelect || !prefSelect.value) return;
  const selected = readPreferences().find((entry) => entry.name === prefSelect.value);
  if (!selected) return;
  const filters = selected.filters || {};
  resetFilterControls();

  const checkboxes = typeof document.querySelectorAll === "function"
    ? document.querySelectorAll('input[name="segment"]')
    : [];
  const segments = Array.isArray(filters.segment) ? filters.segment : [];
  for (const checkbox of checkboxes) checkbox.checked = segments.includes(checkbox.value);

  const inputIds = {
    min_equity_brl: "fii-min-equity",
    min_avg_daily_volume_brl: "fii-min-volume",
    max_vacancy_pct: "fii-max-vacancy",
    min_tenants_count: "fii-min-tenants",
    min_dividend_coverage_ratio: "fii-min-coverage",
    min_high_grade_pct: "fii-min-high-grade",
    max_cri_exposure_pct: "fii-max-cri",
  };
  for (const [key, id] of Object.entries(inputIds)) {
    const element = getElementById(id);
    if (element && filters[key] !== null && filters[key] !== undefined) {
      element.value = String(filters[key]);
    }
  }

  for (const [key, id] of [["leverage", "fii-leverage"], ["legacy_cri", "fii-legacy-cri"]]) {
    const element = getElementById(id);
    if (element && typeof filters[key] === "string") element.value = filters[key];
  }
  const underNav = getElementById("fii-under-nav");
  if (underNav) underNav.checked = filters.under_nav_only === true;

  applyFilters();
}

if (filtersForm && applyButton) filtersForm.addEventListener("submit", (event) => {
  if (event && typeof event.preventDefault === "function") event.preventDefault();
  applyFilters();
});
if (clearButton) clearButton.addEventListener("click", () => {
  clearActiveFilters();
  loadAnalysis("");
});
if (saveButton) saveButton.addEventListener("click", savePreferences);
if (prefSelect) prefSelect.addEventListener("change", applyPreference);
if (presetSelect) presetSelect.addEventListener("change", applyFilters);
if (refreshButton) refreshButton.addEventListener("click", async () => {
  if (messageText) messageText.textContent = "";
  try {
    const data = await fetchJson("/api/v1/fiis/analysis/refresh", { method: "POST" });
    render(data);
  } catch (error) {
    if (messageText) messageText.textContent = "Não foi possível atualizar o snapshot de FIIs agora.";
  }
});

const sortButtons = typeof document.querySelectorAll === "function"
  ? document.querySelectorAll("button[data-sort]")
  : [];
for (const button of sortButtons) {
  button.addEventListener("click", () => {
    const nextKey = button.dataset && button.dataset.sort ? button.dataset.sort : "ticker";
    if (nextKey === sortKey) sortDirection = sortDirection === "asc" ? "desc" : "asc";
    else {
      sortKey = nextKey;
      sortDirection = nextKey === "p_vp" ? "asc" : "asc";
    }
    renderRows();
  });
}

refreshPreferenceSelect();
loadAnalysis("");
