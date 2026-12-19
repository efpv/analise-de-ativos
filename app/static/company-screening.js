const refreshButton = document.getElementById("company-screening-refresh");
const statusText = document.getElementById("company-screening-status");
const messageText = document.getElementById("company-screening-message");
const body = document.getElementById("company-screening-body");
const filtersForm = document.getElementById("company-filters");
const filterApplyButton = document.getElementById("company-filter-apply");
const filterClearButton = document.getElementById("company-filter-clear");

const sectorSelect = document.getElementById("company-sector");
const segmentSelect = document.getElementById("company-segment");
const scoreMinInput = document.getElementById("company-score-min");
const roeMinInput = document.getElementById("company-roe-min");
const roicMinInput = document.getElementById("company-roic-min");
const plMaxInput = document.getElementById("company-pl-max");
const pvpMaxInput = document.getElementById("company-pvp-max");
const marginMinInput = document.getElementById("company-margin-min");
const debtMaxInput = document.getElementById("company-debt-max");
const dyMinInput = document.getElementById("company-dy-min");
const cagrMinInput = document.getElementById("company-cagr-min");
const cashYieldMinInput = document.getElementById("company-cash-yield-min");
const onlyApprovedInput = document.getElementById("company-only-approved");
const showBazinInput = document.getElementById("company-show-bazin");
const valuationHeaders = [
  "company-col-preco-teto",
  "company-col-cash-yield",
  "company-col-margem",
].map((id) => document.getElementById(id)).filter(Boolean);

const summaryTotalCard = document.getElementById("company-summary-total");
const summaryApprovedCard = document.getElementById("company-summary-approved");
const summaryBestCard = document.getElementById("company-summary-best");
const summaryAverageCard = document.getElementById("company-summary-average");

const exportCsvButton = document.getElementById("company-export-csv");
const exportXlsxButton = document.getElementById("company-export-xlsx");
const exportPdfButton = document.getElementById("company-export-pdf");
const detailModal = document.getElementById("company-detail-modal");

const percentFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const scoreFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const decimalFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const currencyFormat = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const POLL_INTERVAL_MS = 3000;

const STATUS_LABELS = {
  excelente: "Excelente",
  bom: "Bom",
  regular: "Regular",
  ruim: "Ruim",
  indisponivel: "Indisponível",
};

const SCORE_LABELS = {
  excelente: "Excelente",
  muito_boa: "Muito Boa",
  boa: "Boa",
  regular: "Regular",
  fraca: "Fraca",
  indisponivel: "Indisponível",
};

const VALUATION_STATUS_LABELS = {
  barata: "✅ Barata",
  justa: "⚠️ Justa",
  cara: "🔴 Cara",
  indisponivel: "Indisponível",
};

const ROE_ORIGIN_LABELS = {
  ttm_pl_recente: "TTM / PL consolidado recente",
  anual_pl_recente: "último exercício / PL",
  yahoo: "metodologia do provedor",
  demonstrativo: "demonstrativo",
  indisponivel: "indisponível",
};

function formatRoeOrigin(origem, dataBase) {
  const label = ROE_ORIGIN_LABELS[origem] || origem || "indisponível";
  return dataBase ? `${label} · ${dataBase}` : label;
}

const FILTER_INPUTS = [
  { name: "setor", element: sectorSelect, kind: "select", defaultValue: "" },
  { name: "segmento", element: segmentSelect, kind: "select", defaultValue: "" },
  { name: "score_min", element: scoreMinInput, kind: "min", defaultValue: "0", min: 0, max: 100, label: "Score mínimo" },
  { name: "roe_min", element: roeMinInput, kind: "min", defaultValue: "0", min: -100, max: 100, label: "ROE mínimo" },
  { name: "roic_min", element: roicMinInput, kind: "min", defaultValue: "0", min: -100, max: 100, label: "ROIC mínimo" },
  { name: "pl_max", element: plMaxInput, kind: "max", defaultValue: "30", min: 0, max: 100, strictMin: true, label: "P/L máximo" },
  { name: "p_vp_max", element: pvpMaxInput, kind: "max", defaultValue: "10", min: 0, max: 50, strictMin: true, label: "P/VP máximo" },
  { name: "margem_liquida_min", element: marginMinInput, kind: "min", defaultValue: "0", min: -100, max: 100, label: "Margem líquida mínima" },
  { name: "divida_liquida_ebitda_max", element: debtMaxInput, kind: "max", defaultValue: "10", min: -100, max: 100, label: "Dívida/EBITDA máxima" },
  { name: "dy_min", element: dyMinInput, kind: "min", defaultValue: "0", min: 0, max: 100, label: "Dividend Yield mínimo" },
  { name: "cagr_min", element: cagrMinInput, kind: "min", defaultValue: "0", min: -100, max: 100, label: "CAGR mínimo" },
  { name: "cash_yield_min", element: cashYieldMinInput, kind: "min", defaultValue: "0", min: 0, max: 100, label: "Cash Yield mínimo" },
  { name: "somente_aprovadas", element: onlyApprovedInput, kind: "checkbox", defaultValue: false, label: "Somente aprovadas" },
];

let pollTimer = null;
let currentItems = [];
let emptyText = "O ranking ainda não foi gerado.";
let sortKey = "score";
let sortDirection = "desc";
let lastFocusedElement = null;

function cell(text, className) {
  const element = document.createElement("td");
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

function investidor10Link(ticker) {
  const link = document.createElement("a");
  link.href = `https://investidor10.com.br/acoes/${encodeURIComponent(String(ticker).trim().toLowerCase())}/`;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.className = "ticker-link";
  link.textContent = ticker;
  link.title = `Abrir ${ticker} no Investidor10`;
  return link;
}

function tickerCell(ticker) {
  const td = cell("", "ticker-cell");
  const link = investidor10Link(ticker);
  link.addEventListener("click", (event) => event.stopPropagation());
  td.appendChild(link);
  return td;
}

function formatPercent(value) {
  return value === null || value === undefined ? "—" : `${percentFormat.format(value)}%`;
}

function formatDecimal(value) {
  return value === null || value === undefined ? "—" : decimalFormat.format(value);
}

function formatCurrency(value) {
  return value === null || value === undefined ? "—" : currencyFormat.format(value);
}

function formatCompactMarketCap(value) {
  if (value === null || value === undefined) return "—";
  const abs = Math.abs(value);
  if (abs >= 1_000_000_000) return `R$ ${percentFormat.format(value / 1_000_000_000)} bi`;
  if (abs >= 1_000_000) return `R$ ${percentFormat.format(value / 1_000_000)} mi`;
  return currencyFormat.format(value);
}

function syncRangeOutput(input) {
  if (!input || typeof document.querySelector !== "function") return;
  const output = document.querySelector(`output[for="${input.id}"]`);
  if (output) output.textContent = String(input.value || "");
}

function valuationColumnsVisible() {
  return !!(showBazinInput && showBazinInput.checked);
}

function applyValuationColumnVisibility() {
  const visible = valuationColumnsVisible();
  for (const header of valuationHeaders) header.hidden = !visible;
}

function buildFilterQuery() {
  const params = [];
  for (const cfg of FILTER_INPUTS) {
    if (!cfg.element) continue;
    if (cfg.kind === "checkbox") {
      if (cfg.element.checked) params.push(`${encodeURIComponent(cfg.name)}=true`);
      continue;
    }
    const raw = String(cfg.element.value || "").trim();
    if (!raw || raw === cfg.defaultValue) continue;
    if (cfg.kind === "select") {
      params.push(`${encodeURIComponent(cfg.name)}=${encodeURIComponent(raw)}`);
      continue;
    }
    const num = Number(raw.replace(",", "."));
    if (!Number.isFinite(num) || (cfg.strictMin ? num <= cfg.min : num < cfg.min) || num > cfg.max) {
      const boundText = cfg.strictMin ? `maior que ${cfg.min} e até ${cfg.max}` : `entre ${cfg.min} e ${cfg.max}`;
      throw new Error(`${cfg.label} deve estar ${boundText}.`);
    }
    params.push(`${encodeURIComponent(cfg.name)}=${encodeURIComponent(String(num))}`);
  }
  return params.join("&");
}

function updateBrowserUrl(query) {
  if (typeof window === "undefined" || !window.history || typeof window.history.replaceState !== "function") {
    return;
  }
  const basePath = window.location
    ? window.location.pathname === "/" ? "/empresas" : window.location.pathname
    : "/empresas";
  const nextUrl = query ? `${basePath}?${query}` : basePath;
  window.history.replaceState(null, "", nextUrl);
}

function sortedItems() {
  const direction = sortDirection === "asc" ? 1 : -1;
  return [...currentItems].sort((a, b) => {
    const left = a[sortKey];
    const right = b[sortKey];
    const leftMissing = left === null || left === undefined;
    const rightMissing = right === null || right === undefined;
    if (leftMissing && rightMissing) return a.posicao - b.posicao;
    if (leftMissing) return 1;
    if (rightMissing) return -1;
    const cmp = typeof left === "string" ? left.localeCompare(right, "pt-BR") : left - right;
    return cmp * direction || a.posicao - b.posicao;
  });
}

function setSummaryCard(card, title, value, context, titleAttr, ticker) {
  if (!card) return;
  const titleEl = document.createElement("p");
  titleEl.textContent = title;
  const valueEl = document.createElement("strong");
  if (ticker) {
    const suffix = document.createElement("span");
    suffix.textContent = value.slice(ticker.length);
    valueEl.append(investidor10Link(ticker), suffix);
  } else {
    valueEl.textContent = value;
  }
  if (titleAttr) valueEl.title = titleAttr;
  const subEl = document.createElement("span");
  subEl.className = "rate-label";
  subEl.textContent = context;
  card.replaceChildren(titleEl, valueEl, subEl);
}

function renderSummary(data) {
  const resumo = data.resumo || {};
  const isEmpty = data.status === "vazio";
  if (isEmpty) {
    setSummaryCard(summaryTotalCard, "Total de Empresas Analisadas", "—", "Sem dados no filtro atual");
    setSummaryCard(summaryApprovedCard, "Empresas Aprovadas", "—", "Sem dados no filtro atual");
    setSummaryCard(summaryBestCard, "Melhor Score", "—", "Sem dados no filtro atual");
    setSummaryCard(summaryAverageCard, "Média do Mercado", "—", "Sem dados no filtro atual");
    return;
  }

  const totalAnalisados = resumo.total_analisados ?? data.total_analisados ?? 0;
  const totalEmpresas = data.total_empresas ?? totalAnalisados;
  setSummaryCard(
    summaryTotalCard,
    "Total de Empresas Analisadas",
    String(totalAnalisados),
    `de ${totalEmpresas} empresas no universo`,
  );

  const totalAprovados = resumo.total_aprovados ?? data.total_aprovados ?? 0;
  const totalElegiveis = data.total_elegiveis ?? 0;
  setSummaryCard(
    summaryApprovedCard,
    "Empresas Aprovadas",
    String(totalAprovados),
    `de ${totalElegiveis} elegíveis`,
  );

  const best = resumo.melhor_score;
  if (best) {
    setSummaryCard(
      summaryBestCard,
      "Melhor Score",
      `${best.ticker} · ${scoreFormat.format(best.score)}`,
      best.empresa,
      undefined,
      best.ticker,
    );
  } else {
    setSummaryCard(summaryBestCard, "Melhor Score", "—", "Sem dados no filtro atual");
  }

  const avg = resumo.media_score;
  if (avg !== null && avg !== undefined) {
    setSummaryCard(
      summaryAverageCard,
      "Média do Mercado",
      String(Math.round(avg)),
      `Média exata: ${scoreFormat.format(avg)}`,
      `Média do mercado: ${scoreFormat.format(avg)}`,
    );
  } else {
    setSummaryCard(summaryAverageCard, "Média do Mercado", "—", "Sem dados no filtro atual");
  }
}

function populateSelect(select, values) {
  if (!select) return;
  const previous = select.value;
  const options = [];
  const allOpt = document.createElement("option");
  allOpt.value = "";
  allOpt.textContent = "Todos";
  options.push(allOpt);
  for (const value of values || []) {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = value;
    options.push(opt);
  }
  select.replaceChildren(...options);
  if (previous && (values || []).includes(previous)) {
    select.value = previous;
  } else {
    select.value = "";
  }
}

function renderFacets(facetas) {
  const data = facetas || {};
  populateSelect(sectorSelect, data.setores || []);
  populateSelect(segmentSelect, data.segmentos || []);
}

function scoreCell(item) {
  const td = cell("");
  const badge = document.createElement("span");
  const slug = item.classificacao.replace(/_/g, "-");
  badge.className = `score-badge score-${slug}`;
  const label = SCORE_LABELS[item.classificacao] || item.classificacao;
  badge.textContent = item.score === null || item.score === undefined
    ? "—"
    : `${scoreFormat.format(item.score)} · ${label}`;
  td.appendChild(badge);
  return td;
}

function companyCell(item) {
  const td = cell("", "company-name");
  const nameSpan = document.createElement("span");
  nameSpan.textContent = item.empresa;
  td.appendChild(nameSpan);
  if (item.aprovado) {
    const badge = document.createElement("span");
    badge.className = "badge badge-aprovado";
    badge.textContent = "Empresa de Qualidade";
    td.appendChild(badge);
  }
  return td;
}

function detailActionCell(item) {
  const td = cell("", "table-actions-cell");
  const detailBtn = document.createElement("button");
  detailBtn.type = "button";
  detailBtn.className = "secondary-button table-action company-detail-trigger";
  detailBtn.textContent = "Detalhes";
  detailBtn.setAttribute("aria-label", `Ver detalhes de ${item.ticker}`);
  detailBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    openDetailModal(item);
  });
  td.appendChild(detailBtn);
  return td;
}

function indicatorCell(formatted, status, title) {
  const td = cell(formatted, `indicator indicator-${status}`);
  if (title) td.title = title;
  return td;
}

function cagrCell(item) {
  const hasWindow = item.cagr_ano_inicial && item.cagr_ano_final && item.cagr_janela_anos;
  const windowText = hasWindow ? `${item.cagr_ano_inicial}–${item.cagr_ano_final} (${item.cagr_janela_anos}a)` : "";
  const formatted = item.cagr_lucros === null || item.cagr_lucros === undefined
    ? "—"
    : hasWindow
      ? `${percentFormat.format(item.cagr_lucros)}% (${item.cagr_janela_anos}a)`
      : formatPercent(item.cagr_lucros);
  const statusLabel = STATUS_LABELS[item.status_cagr] || item.status_cagr;
  const title = windowText ? `${statusLabel} · ${windowText}` : statusLabel;
  return indicatorCell(formatted, item.status_cagr, title);
}

function addModalSection(container, title, pairs) {
  const section = document.createElement("section");
  section.className = "analysis-section";
  const heading = document.createElement("h4");
  heading.textContent = title;
  section.appendChild(heading);

  const list = document.createElement("dl");
  list.className = "data-list";
  for (const [label, value] of pairs) {
    const row = document.createElement("div");
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    if (label === "Ticker") dd.appendChild(investidor10Link(value));
    else dd.textContent = value;
    row.append(dt, dd);
    list.appendChild(row);
  }
  section.appendChild(list);
  container.appendChild(section);
}

function addModalListSection(container, title, entries) {
  if (!entries || !entries.length) return;
  const section = document.createElement("section");
  section.className = "analysis-section";
  const heading = document.createElement("h4");
  heading.textContent = title;
  const list = document.createElement("ul");
  for (const text of entries) {
    const li = document.createElement("li");
    li.textContent = text;
    list.appendChild(li);
  }
  section.append(heading, list);
  container.appendChild(section);
}

function closeDetailModal() {
  if (!detailModal) return;
  if (typeof detailModal.close === "function" && detailModal.open) {
    detailModal.close();
  } else {
    detailModal.open = false;
    detailModal.removeAttribute("open");
  }
  if (lastFocusedElement && typeof lastFocusedElement.focus === "function") {
    lastFocusedElement.focus();
  }
}

function openDetailModal(item) {
  if (!detailModal) return;
  lastFocusedElement = typeof document.activeElement === "object" ? document.activeElement : null;

  const panel = document.createElement("div");
  panel.className = "panel analysis-modal-panel";

  const header = document.createElement("div");
  header.className = "analysis-modal-header";
  const titleEl = document.createElement("h3");
  titleEl.id = "company-detail-title";
  const companyName = document.createElement("span");
  companyName.textContent = ` — ${item.empresa}`;
  titleEl.append(investidor10Link(item.ticker), companyName);
  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "secondary-button analysis-modal-close";
  closeBtn.textContent = "Fechar";
  closeBtn.addEventListener("click", closeDetailModal);
  header.append(titleEl, closeBtn);
  panel.appendChild(header);

  const scoreLabel = SCORE_LABELS[item.classificacao] || item.classificacao;
  const cagrLucrosWindow = item.cagr_ano_inicial && item.cagr_ano_final && item.cagr_janela_anos
    ? `${item.cagr_ano_inicial}–${item.cagr_ano_final} (${item.cagr_janela_anos}a)`
    : "—";
  const cagrReceitaWindow = item.cagr_receita_ano_inicial && item.cagr_receita_ano_final && item.cagr_receita_janela_anos
    ? `${item.cagr_receita_ano_inicial}–${item.cagr_receita_ano_final} (${item.cagr_receita_janela_anos}a)`
    : "—";

  addModalSection(panel, "Resumo", [
    ["Ticker", item.ticker],
    ["Empresa", item.empresa],
    ["Setor", item.setor],
    ["Segmento", item.segmento],
    ["Score", item.score !== null && item.score !== undefined ? `${scoreFormat.format(item.score)} (${scoreLabel})` : "Indisponível"],
    ["Situação", item.aprovado ? "Aprovada (Empresa de Qualidade)" : item.elegivel ? "Elegível" : "Não elegível"],
  ]);

  addModalSection(panel, "Fundamentais", [
    ["ROE", `${formatPercent(item.roe)} (${formatRoeOrigin(item.roe_origem, item.roe_data_base)})`],
    ["ROIC", `${formatPercent(item.roic)} (${item.roic_origem})`],
    ["Margem Líquida", `${formatPercent(item.margem_liquida)} (${item.margem_liquida_origem})`],
    ["Margem EBITDA", formatPercent(item.margem_ebitda)],
    ["Dividend Yield", `${formatPercent(item.dy)} (${item.dy_origem})`],
    ["P/L", `${formatDecimal(item.p_l)} (${item.p_l_origem})`],
    ["P/VP", `${formatDecimal(item.p_vp)} (${item.p_vp_origem})`],
    ["EV/EBITDA", formatDecimal(item.ev_ebitda)],
  ]);

  addModalSection(panel, "Crescimento", [
    ["CAGR Lucros", `${formatPercent(item.cagr_lucros)} · ${cagrLucrosWindow}`],
    ["CAGR Receita", `${formatPercent(item.cagr_receita)} · ${cagrReceitaWindow}`],
  ]);

  addModalSection(panel, "Endividamento", [
    ["Dívida Líquida", formatCompactMarketCap(item.divida_liquida)],
    ["EBITDA", formatCompactMarketCap(item.ebitda)],
    ["Dívida Líquida/EBITDA", `${formatDecimal(item.divida_liquida_ebitda)} (${item.divida_liquida_ebitda_origem})`],
  ]);

  addModalSection(panel, "Valuation", [
    ["Preço Atual", formatCurrency(item.preco_atual)],
    ["Preço Teto Bazin", formatCurrency(item.preco_teto_bazin)],
    ["Margem de Segurança", formatPercent(item.margem_seguranca)],
    ["Cash Yield", formatPercent(item.cash_yield)],
    ["Status", VALUATION_STATUS_LABELS[item.status_valuation] || "Indisponível"],
    ["Valor de Mercado", `${formatCompactMarketCap(item.valor_mercado)} (${item.valor_mercado_origem})`],
  ]);

  addModalListSection(panel, "Critérios e motivos", item.motivos);
  addModalListSection(panel, "Motivos de exclusão", item.motivos_exclusao);
  addModalListSection(panel, "Avisos", item.avisos);

  detailModal.replaceChildren(panel);
  detailModal.setAttribute("role", "dialog");
  if (typeof detailModal.showModal === "function") {
    detailModal.showModal();
  } else {
    detailModal.open = true;
    detailModal.setAttribute("open", "");
  }
  if (typeof closeBtn.focus === "function") {
    closeBtn.focus();
  }
}

function drawRows() {
  if (!body) return;
  const items = sortedItems();
  document.querySelectorAll("th[aria-sort]").forEach((header) => {
    const button = header.querySelector("[data-sort]");
    if (!button) return;
    const key = button.dataset.sort;
    header.setAttribute("aria-sort", key === sortKey ? (sortDirection === "asc" ? "ascending" : "descending") : "none");
  });

  body.replaceChildren();
  const showValuation = valuationColumnsVisible();
  if (!items.length) {
    const row = document.createElement("tr");
    const empty = cell(emptyText, "empty-state");
    empty.colSpan = showValuation ? 17 : 14;
    row.appendChild(empty);
    body.appendChild(row);
    return;
  }

  items.forEach((item) => {
    const row = document.createElement("tr");
    row.className = item.aprovado ? "row-aprovado company-row" : "company-row";
    if (!item.aprovado && item.motivos && item.motivos.length) {
      row.title = item.motivos.join("\n");
    }
    row.addEventListener("click", () => openDetailModal(item));

    const cells = [
      cell(String(item.posicao)),
      tickerCell(item.ticker),
      companyCell(item),
      cell(item.setor),
      scoreCell(item),
      indicatorCell(formatPercent(item.roe), item.status_roe, STATUS_LABELS[item.status_roe]),
      indicatorCell(formatPercent(item.roic), item.status_roic, STATUS_LABELS[item.status_roic]),
      cagrCell(item),
      indicatorCell(formatPercent(item.margem_liquida), item.status_margem, STATUS_LABELS[item.status_margem]),
      indicatorCell(formatDecimal(item.divida_liquida_ebitda), item.status_divida, STATUS_LABELS[item.status_divida]),
      indicatorCell(formatDecimal(item.p_l), item.status_p_l, STATUS_LABELS[item.status_p_l]),
      indicatorCell(formatDecimal(item.p_vp), item.status_p_vp, STATUS_LABELS[item.status_p_vp]),
      indicatorCell(
        formatPercent(item.dy),
        item.status_dy,
        `${STATUS_LABELS[item.status_dy]}${item.dy_origem ? ` · ${item.dy_origem}` : ""}`,
      ),
    ];
    if (showValuation) {
      cells.push(
        cell(formatCurrency(item.preco_teto_bazin), "valuation-cell"),
        cell(formatPercent(item.cash_yield), "valuation-cell"),
        cell(formatPercent(item.margem_seguranca), `valuation-cell valuation-${item.status_valuation || "indisponivel"}`),
      );
    }
    cells.push(detailActionCell(item));
    row.append(...cells);
    body.appendChild(row);
  });
}

function setButtonsDisabled(disabled) {
  if (refreshButton) refreshButton.disabled = disabled;
  if (filterApplyButton) filterApplyButton.disabled = disabled;
  if (filterClearButton) filterClearButton.disabled = disabled;
  if (exportCsvButton) exportCsvButton.disabled = disabled;
  if (exportXlsxButton) exportXlsxButton.disabled = disabled;
  if (exportPdfButton) exportPdfButton.disabled = disabled;
}

function render(data) {
  const running = data.status === "calculando";
  setButtonsDisabled(running);
  if (refreshButton) {
    refreshButton.textContent = data.status === "vazio" ? "Gerar ranking" : "Atualizar ranking";
  }

  messageText.textContent = "";
  const parts = [];
  if (running) {
    parts.push(`Analisando empresas: ${data.processados} de ${data.total}...`);
  }
  if (data.atualizado_em) {
    parts.push(
      `Atualizado em ${new Date(data.atualizado_em).toLocaleString("pt-BR")}. `
      + `${data.total_filtrados} exibida(s) de ${data.total_analisados} empresa(s) analisada(s) `
      + `(${data.total_aprovados} aprovada(s)).`,
    );
  }
  if (Array.isArray(data.avisos)) {
    parts.push(...data.avisos);
  }
  statusText.textContent = parts.join(" ");

  renderFacets(data.facetas);
  renderSummary(data);

  if (data.status === "vazio") {
    currentItems = [];
    emptyText = 'O ranking ainda não foi gerado. Clique em "Gerar ranking" para iniciar.';
    drawRows();
  } else if (data.atualizado_em || !running) {
    currentItems = Array.isArray(data.itens) ? data.itens : [];
    emptyText = "Nenhuma empresa atendeu aos filtros selecionados.";
    drawRows();
  }

  clearTimeout(pollTimer);
  if (running) {
    pollTimer = setTimeout(() => {
      try {
        load(buildFilterQuery());
      } catch {
        load("");
      }
    }, POLL_INTERVAL_MS);
  }
}

async function request(url, options) {
  try {
    const response = await fetch(url, options);
    if (!response.ok) throw new Error();
    render(await response.json());
  } catch {
    messageText.textContent = "Não foi possível consultar o screening de empresas agora. Tente novamente.";
    setButtonsDisabled(false);
  }
}

function load(query = "") {
  const suffix = query ? `?${query}` : "";
  return request(`/api/v1/empresas/screening${suffix}`);
}

async function exportFile(formato) {
  messageText.textContent = "";
  let query = "";
  try {
    query = buildFilterQuery();
  } catch (error) {
    messageText.textContent = error.message || "Parâmetro de filtro inválido.";
    return;
  }
  const url = `/api/v1/empresas/screening/export?formato=${encodeURIComponent(formato)}${query ? `&${query}` : ""}`;
  try {
    const response = await fetch(url);
    if (!response.ok) {
      let detail = "Não foi possível exportar o arquivo.";
      try {
        const err = await response.json();
        if (err && err.detail) detail = String(err.detail);
      } catch {
        // mantém mensagem padrão
      }
      messageText.textContent = detail;
      return;
    }
    const blob = await response.blob();
    if (typeof URL !== "undefined" && typeof URL.createObjectURL === "function") {
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = `empresas-qualidade.${formato}`;
      document.body.appendChild(link);
      link.click();
      if (typeof link.remove === "function") link.remove();
      if (typeof URL.revokeObjectURL === "function") URL.revokeObjectURL(objectUrl);
    }
  } catch {
    messageText.textContent = "Não foi possível exportar o arquivo agora. Tente novamente.";
  }
}

for (const cfg of FILTER_INPUTS) {
  if (cfg.element && (cfg.kind === "min" || cfg.kind === "max")) {
    syncRangeOutput(cfg.element);
    cfg.element.addEventListener("input", () => syncRangeOutput(cfg.element));
  }
}

if (showBazinInput) {
  showBazinInput.addEventListener("change", () => {
    applyValuationColumnVisibility();
    drawRows();
  });
}
applyValuationColumnVisibility();

document.querySelectorAll("[data-sort]").forEach((button) => {
  button.addEventListener("click", () => {
    const key = button.dataset.sort;
    if (key === sortKey) {
      sortDirection = sortDirection === "asc" ? "desc" : "asc";
    } else {
      sortKey = key;
      sortDirection = key === "p_l" || key === "p_vp" ? "asc" : "desc";
    }
    drawRows();
  });
});

if (filtersForm) {
  filtersForm.addEventListener("submit", (event) => {
    event.preventDefault();
    messageText.textContent = "";
    try {
      const query = buildFilterQuery();
      updateBrowserUrl(query);
      load(query);
    } catch (error) {
      messageText.textContent = error.message || "Parâmetro de filtro inválido.";
    }
  });
}

if (filterClearButton) {
  filterClearButton.addEventListener("click", () => {
    for (const cfg of FILTER_INPUTS) {
      if (!cfg.element) continue;
      if (cfg.kind === "checkbox") {
        cfg.element.checked = false;
        continue;
      }
      cfg.element.value = cfg.defaultValue;
      if (cfg.kind === "min" || cfg.kind === "max") syncRangeOutput(cfg.element);
    }
    messageText.textContent = "";
    updateBrowserUrl("");
    load("");
  });
}

if (refreshButton) {
  refreshButton.addEventListener("click", () => {
    setButtonsDisabled(true);
    request("/api/v1/empresas/screening/refresh?escopo=universo&forcar=true", { method: "POST" });
  });
}

if (exportCsvButton) exportCsvButton.addEventListener("click", () => exportFile("csv"));
if (exportXlsxButton) exportXlsxButton.addEventListener("click", () => exportFile("xlsx"));
if (exportPdfButton) exportPdfButton.addEventListener("click", () => exportFile("pdf"));

if (detailModal) {
  detailModal.addEventListener("click", (event) => {
    if (event.target === detailModal) closeDetailModal();
  });
  detailModal.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeDetailModal();
  });
}

load();
