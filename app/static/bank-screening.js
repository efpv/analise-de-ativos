const refreshButton = document.getElementById("bank-screening-refresh");
const statusText = document.getElementById("bank-screening-status");
const messageText = document.getElementById("bank-screening-message");
const body = document.getElementById("bank-screening-body");
const filtersForm = document.getElementById("bank-filters");
const filterApplyButton = document.getElementById("bank-filter-apply");
const filterClearButton = document.getElementById("bank-filter-clear");
const roeInput = document.getElementById("bank-roe-min");
const pvpInput = document.getElementById("bank-pvp-max");
const dyInput = document.getElementById("bank-dy-min");
const cagrInput = document.getElementById("bank-cagr-min");
const scoreInput = document.getElementById("bank-score-min");
const detailModal = document.getElementById("bank-detail-modal");

const highlightCards = {
  melhor_roe: {
    element: document.getElementById("bank-highlight-roe"),
    title: "Melhor Banco por ROE",
    label: "ROE",
  },
  banco_mais_barato: {
    element: document.getElementById("bank-highlight-pvp"),
    title: "Banco Mais Barato",
    label: "P/VP",
  },
  melhor_dy: {
    element: document.getElementById("bank-highlight-dy"),
    title: "Melhor Pagador de Dividendos",
    label: "DY",
  },
  maior_crescimento: {
    element: document.getElementById("bank-highlight-cagr"),
    title: "Maior Crescimento",
    label: "CAGR",
  },
};

const percentFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const scoreFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const decimalFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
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
  muito_bom: "Muito Bom",
  bom: "Bom",
  regular: "Regular",
  nao_recomendado: "Não Recomendado",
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

let pollTimer = null;
let currentItems = [];
let emptyText = "O ranking ainda não foi gerado.";
let sortKey = "score";
let sortDirection = "desc";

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
  td.appendChild(investidor10Link(ticker));
  return td;
}

function formatPercent(value) {
  return value === null || value === undefined ? "—" : `${percentFormat.format(value)}%`;
}

function formatDecimal(value) {
  return value === null || value === undefined ? "—" : decimalFormat.format(value);
}

function formatHighlightValue(value, unit) {
  if (unit === "x") return `${decimalFormat.format(value)}x`;
  return `${percentFormat.format(value)}${unit}`;
}

function buildFilterQuery() {
  const entries = [
    ["roe_min", roeInput ? roeInput.value.trim() : "", -100, 100, false, "ROE mínimo"],
    ["p_vp_max", pvpInput ? pvpInput.value.trim() : "", 0, 20, true, "P/VP máximo"],
    ["dy_min", dyInput ? dyInput.value.trim() : "", 0, 100, false, "Dividend Yield mínimo"],
    ["cagr_min", cagrInput ? cagrInput.value.trim() : "", -100, 100, false, "CAGR mínimo"],
    ["score_min", scoreInput ? scoreInput.value.trim() : "", 0, 100, false, "Score mínimo"],
  ];

  const params = [];
  for (const [name, raw, min, max, strictMin, label] of entries) {
    if (!raw) continue;
    const normalized = raw.replace(",", ".");
    const num = Number(normalized);
    if (!Number.isFinite(num) || (strictMin ? num <= min : num < min) || num > max) {
      const boundText = strictMin ? `maior que ${min} e até ${max}` : `entre ${min} e ${max}`;
      throw new Error(`${label} deve estar ${boundText}.`);
    }
    params.push(`${encodeURIComponent(name)}=${encodeURIComponent(String(num))}`);
  }
  return params.join("&");
}

function updateBrowserUrl(query) {
  if (typeof window === "undefined" || !window.history || typeof window.history.replaceState !== "function") {
    return;
  }
  const basePath = window.location ? window.location.pathname : "/bancos";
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

function renderHighlights(destaques) {
  const data = destaques || {};
  for (const [key, config] of Object.entries(highlightCards)) {
    const card = config.element;
    if (!card) continue;
    const item = data[key];
    const titleEl = document.createElement("p");
    titleEl.textContent = config.title;
    const valueEl = document.createElement("strong");
    const subEl = document.createElement("span");
    subEl.className = "rate-label";

    if (item) {
      valueEl.textContent = `${config.label}: ${formatHighlightValue(item.valor, item.unidade)}`;
      const companyName = document.createElement("span");
      companyName.textContent = `${item.empresa} (`;
      const closingParen = document.createElement("span");
      closingParen.textContent = ")";
      subEl.append(companyName, investidor10Link(item.ticker), closingParen);
    } else {
      valueEl.textContent = "—";
      subEl.textContent = "Sem dados no filtro atual";
    }
    card.replaceChildren(titleEl, valueEl, subEl);
  }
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
  const td = cell("", "bank-name");
  const nameSpan = document.createElement("span");
  nameSpan.textContent = item.empresa;
  td.appendChild(nameSpan);
  if (item.aprovado) {
    const badge = document.createElement("span");
    badge.className = "badge badge-aprovado";
    badge.textContent = "Aprovado";
    td.appendChild(badge);
  }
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

function lpaCell(item) {
  const statusClass = item.status_lpa === "negativo"
    ? "indicator-ruim"
    : item.status_lpa === "indisponivel"
      ? "indicator-indisponivel"
      : "indicator-lpa-positivo";
  const td = cell(formatDecimal(item.lpa), `indicator ${statusClass}`);
  if (item.lpa_origem && item.lpa_origem !== "indisponivel") {
    td.title = `Origem: ${item.lpa_origem}`;
  }
  return td;
}

function closeDetailModal() {
  if (!detailModal) return;
  if (typeof detailModal.close === "function") {
    detailModal.close();
  } else {
    detailModal.open = false;
  }
}

function openDetailModal(item) {
  if (!detailModal) return;
  const panel = document.createElement("article");
  panel.className = "panel analysis-modal-panel";

  const header = document.createElement("div");
  header.className = "analysis-modal-header";
  const title = document.createElement("h3");
  title.id = "bank-detail-title";
  const bankName = document.createElement("span");
  bankName.textContent = ` — ${item.empresa}`;
  title.append(investidor10Link(item.ticker), bankName);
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
  const pairs = [
    ["Score", item.score === null || item.score === undefined ? "—" : `${scoreFormat.format(item.score)} · ${SCORE_LABELS[item.classificacao] || item.classificacao}`],
    ["ROE", formatPercent(item.roe)],
    ["P/VP", formatDecimal(item.p_vp)],
    ["Dividend Yield", formatPercent(item.dy)],
    ["CAGR de lucros", formatPercent(item.cagr_lucros)],
    ["LPA", formatDecimal(item.lpa)],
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
  if (typeof detailModal.showModal === "function") {
    detailModal.showModal();
  } else {
    detailModal.open = true;
  }
}

function detailActionCell(item) {
  const td = cell("", "table-actions-cell");
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary-button table-action bank-detail-trigger";
  button.textContent = "Detalhes";
  button.setAttribute("aria-label", `Ver detalhes de ${item.ticker}`);
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    openDetailModal(item);
  });
  td.appendChild(button);
  return td;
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
  if (!items.length) {
    const row = document.createElement("tr");
    const empty = cell(emptyText, "empty-state");
    empty.colSpan = 10;
    row.appendChild(empty);
    body.appendChild(row);
    return;
  }

  items.forEach((item) => {
    const row = document.createElement("tr");
    if (item.aprovado) {
      row.className = "row-aprovado";
    } else if (item.motivos && item.motivos.length) {
      row.title = item.motivos.join("\n");
    }

    row.append(
      cell(String(item.posicao)),
      tickerCell(item.ticker),
      companyCell(item),
      scoreCell(item),
      indicatorCell(
        formatPercent(item.roe),
        item.status_roe,
        `${STATUS_LABELS[item.status_roe]} · ${formatRoeOrigin(item.roe_origem, item.roe_data_base)}`,
      ),
      indicatorCell(formatDecimal(item.p_vp), item.status_p_vp, STATUS_LABELS[item.status_p_vp]),
      indicatorCell(
        formatPercent(item.dy),
        item.status_dy,
        `${STATUS_LABELS[item.status_dy]}${item.dy_origem ? ` · ${item.dy_origem}` : ""}`,
      ),
      cagrCell(item),
      lpaCell(item),
      detailActionCell(item),
    );
    body.appendChild(row);
  });
}

function setButtonsDisabled(disabled) {
  if (refreshButton) refreshButton.disabled = disabled;
  if (filterApplyButton) filterApplyButton.disabled = disabled;
  if (filterClearButton) filterClearButton.disabled = disabled;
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
    parts.push(`Analisando bancos: ${data.processados} de ${data.total}...`);
  }
  if (data.atualizado_em) {
    parts.push(
      `Atualizado em ${new Date(data.atualizado_em).toLocaleString("pt-BR")}. `
      + `${data.total_filtrados} exibido(s) de ${data.total_analisados} banco(s) analisado(s) `
      + `(${data.total_aprovados} aprovado(s)).`,
    );
  }
  if (Array.isArray(data.avisos)) {
    parts.push(...data.avisos);
  }
  statusText.textContent = parts.join(" ");

  renderHighlights(data.destaques);

  if (data.status === "vazio") {
    currentItems = [];
    emptyText = 'O ranking ainda não foi gerado. Clique em "Gerar ranking" para iniciar.';
    drawRows();
  } else if (data.atualizado_em || !running) {
    currentItems = Array.isArray(data.itens) ? data.itens : [];
    emptyText = "Nenhum banco atendeu aos filtros selecionados.";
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
    messageText.textContent = "Não foi possível consultar o screening bancário agora. Tente novamente.";
    setButtonsDisabled(false);
  }
}

function load(query = "") {
  const suffix = query ? `?${query}` : "";
  return request(`/api/v1/bancos/screening${suffix}`);
}

document.querySelectorAll("[data-sort]").forEach((button) => {
  button.addEventListener("click", () => {
    const key = button.dataset.sort;
    sortDirection = key === sortKey && sortDirection === "asc" ? "desc" : "asc";
    sortKey = key;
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
    if (roeInput) roeInput.value = "";
    if (pvpInput) pvpInput.value = "";
    if (dyInput) dyInput.value = "";
    if (cagrInput) cagrInput.value = "";
    if (scoreInput) scoreInput.value = "";
    messageText.textContent = "";
    updateBrowserUrl("");
    load("");
  });
}

if (refreshButton) {
  refreshButton.addEventListener("click", () => {
    setButtonsDisabled(true);
    request("/api/v1/bancos/screening/refresh?escopo=universo", { method: "POST" });
  });
}

load();
