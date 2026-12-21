const statusText = document.getElementById("fii-triage-status");
const messageText = document.getElementById("fii-triage-message");
const body = document.getElementById("fii-triage-body");
const modal = document.getElementById("fii-triage-modal");
const chipDesconto = document.getElementById("fii-chip-desconto");
const chipCobertura = document.getElementById("fii-chip-cobertura");
const chipAlerta = document.getElementById("fii-chip-alerta");
const chipLimpar = document.getElementById("fii-chip-limpar");
const categoryFilter = document.getElementById("fii-triage-category");

const STATUS_LABELS = { verde: "Verde", amarelo: "Atenção", vermelho: "Risco" };
const CHIPS = { desconto: chipDesconto, cobertura: chipCobertura, alerta: chipAlerta };

const percentFormat = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 1, maximumFractionDigits: 1,
});
const decimalFormat = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 2, maximumFractionDigits: 2,
});
const cotaFormat = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 4, maximumFractionDigits: 4,
});
const moneyFormat = new Intl.NumberFormat("pt-BR", {
  style: "currency", currency: "BRL", minimumFractionDigits: 0, maximumFractionDigits: 0,
});

let allItems = [];
let activeFilter = "";
let activeCategory = "";

function finite(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function formatPercent(value) {
  const number = finite(value);
  return number === null ? "N/D" : `${percentFormat.format(number)}%`;
}

function formatDecimal(value) {
  const number = finite(value);
  return number === null ? "N/D" : decimalFormat.format(number);
}

function formatCota(value) {
  const number = finite(value);
  return number === null ? "N/D" : `R$ ${cotaFormat.format(number)}`;
}

function formatMoney(value) {
  const number = finite(value);
  return number === null ? "N/D" : moneyFormat.format(number);
}

function cell(text, className, title) {
  const element = document.createElement("td");
  element.textContent = text === null || text === undefined || text === "" ? "N/D" : String(text);
  if (className) element.className = className;
  if (title) element.setAttribute("title", title);
  return element;
}

function badge(status) {
  const element = document.createElement("span");
  const key = status || "indisponivel";
  element.className = `fii-risk fii-risk-${key}`;
  element.textContent = STATUS_LABELS[key] || "N/D";
  element.setAttribute("data-status", key);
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

function coverageTooltip(item) {
  return [
    `Resultado caixa vs. distribuído: ${formatCota(item.resultado_caixa_cota)} contra ${formatCota(item.rendimento_distribuido_cota)} por cota`,
    `Reserva restante: ${formatCota(item.reserva_acumulada_cota)} por cota`,
    `Reserva/rendimento: ${formatDecimal(item.reserva_sobre_rendimento)}x`,
  ].join(" · ");
}

function concentrationTooltip(item) {
  return [
    `Maior inquilino: ${formatPercent(item.peso_maior_inquilino_pct)} da receita`,
    `Contratos atípicos: ${formatPercent(item.receita_atipica_pct)}`,
    `Inquilinos: ${item.qtd_inquilinos === null || item.qtd_inquilinos === undefined ? "N/D" : item.qtd_inquilinos}`,
  ].join(" · ");
}

function historyButton(ticker) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary-button table-action";
  button.textContent = "Histórico";
  button.setAttribute("aria-label", `Ver histórico de ${ticker}`);
  button.addEventListener("click", () => openHistory(ticker));
  return button;
}

function rowFor(item) {
  const row = document.createElement("tr");
  row.setAttribute("data-ticker", item.ticker || "");

  const tickerCell = cell("", "ticker-badge");
  tickerCell.textContent = "";
  tickerCell.appendChild(investidor10Link(item.ticker || ""));
  row.appendChild(tickerCell);

  row.appendChild(cell(
    item.categoria === "desconhecido" ? "N/D" : (item.categoria || "N/D"),
    "valuation-cell",
  ));
  row.appendChild(cell(item.competencia || "N/D", "valuation-cell"));

  row.appendChild(cell(formatDecimal(item.p_vp), "fii-pvp", "Preço dividido pelo valor patrimonial."));
  row.appendChild(cell(formatMoney(item.liquidez_diaria_media), "valuation-cell", "Volume médio diário de negociação."));
  row.appendChild(cell(
    formatPercent(item.passivo_sobre_ativo_pct), "valuation-cell",
    "Passivo total dividido pelo ativo total.",
  ));
  row.appendChild(cell(
    formatPercent(item.alavancagem_liquida_pl_pct), "valuation-cell",
    "Dívida líquida (CRIs menos caixa/TVM) dividida pelo patrimônio líquido.",
  ));

  const coverageCell = cell(formatPercent(item.cobertura_caixa_pct), "valuation-cell", coverageTooltip(item));
  coverageCell.appendChild(badge(item.status_cobertura));
  row.appendChild(coverageCell);

  const tenantCell = cell(formatPercent(item.peso_maior_inquilino_pct), "valuation-cell", concentrationTooltip(item));
  if (item.flag_concentracao === true) {
    const flag = document.createElement("span");
    flag.className = "fii-risk fii-risk-amarelo fii-concentration-flag";
    flag.textContent = "Concentração";
    tenantCell.appendChild(flag);
  }
  row.appendChild(tenantCell);

  row.appendChild(cell(item.eligibility_flag || "N/D", "eligibility-cell"));

  const statusCell = document.createElement("td");
  statusCell.appendChild(badge(item.status_geral));
  if (item.tem_alerta === true) statusCell.setAttribute("title", "Existe pelo menos um alerta de risco neste snapshot.");
  row.appendChild(statusCell);

  const actionCell = document.createElement("td");
  actionCell.className = "table-actions";
  actionCell.appendChild(historyButton(item.ticker || ""));
  row.appendChild(actionCell);

  return row;
}

function matches(item, filter) {
  if (activeCategory && (item.categoria || "desconhecido") !== activeCategory) {
    return false;
  }
  if (filter === "desconto") {
    const pVp = finite(item.p_vp);
    return pVp !== null && pVp < 1;
  }
  if (filter === "cobertura") return item.status_cobertura === "verde";
  if (filter === "alerta") return item.tem_alerta === true;
  return true;
}

function emptyRow(message) {
  const row = document.createElement("tr");
  const element = document.createElement("td");
  element.colSpan = 12;
  element.className = "empty-state";
  element.textContent = message;
  row.appendChild(element);
  return row;
}

function render() {
  const items = allItems.filter((item) => matches(item, activeFilter));
  body.replaceChildren();
  if (!items.length) {
    body.appendChild(emptyRow(
      allItems.length
        ? "Nenhum FII atende aos filtros selecionados."
        : "Nenhum snapshot de FII disponível.",
    ));
    return;
  }
  for (const item of items) body.appendChild(rowFor(item));
}

function updateChips() {
  for (const [key, chip] of Object.entries(CHIPS)) {
    if (!chip) continue;
    const active = activeFilter === key;
    chip.setAttribute("aria-pressed", active ? "true" : "false");
    chip.className = active ? "fii-chip fii-chip-active" : "fii-chip";
  }
}

function setFilter(filter) {
  activeFilter = activeFilter === filter ? "" : filter;
  updateChips();
  render();
}

function clearFilter() {
  activeFilter = "";
  activeCategory = "";
  if (categoryFilter) categoryFilter.value = "";
  updateChips();
  render();
}

function modalTitle(text) {
  const title = document.createElement("h2");
  title.id = "fii-triage-modal-title";
  title.textContent = text;
  return title;
}

function paragraph(text, className) {
  const element = document.createElement("p");
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

function renderHistory(payload) {
  modal.replaceChildren();
  modal.appendChild(modalTitle(`Histórico de ${payload.ticker}`));
  const items = Array.isArray(payload.itens) ? payload.itens : [];
  if (!items.length) {
    modal.appendChild(paragraph("Nenhum snapshot histórico disponível para este FII.", "rate-label"));
    return;
  }
  modal.appendChild(paragraph(`${payload.total} competência(s) registradas.`, "rate-label"));
  for (const item of items) {
    const block = document.createElement("article");
    block.className = "fii-history-item";
    const heading = document.createElement("h3");
    heading.textContent = item.competencia || "Competência não informada";
    block.appendChild(heading);
    block.appendChild(badge(item.status_geral));

    const lines = document.createElement("ul");
    lines.className = "fii-history-metrics";
    for (const text of [
      `Passivo/Ativo: ${formatPercent(item.passivo_sobre_ativo_pct)}`,
      `Dívida líquida/PL: ${formatPercent(item.alavancagem_liquida_pl_pct)}`,
      `Cobertura de caixa: ${formatPercent(item.cobertura_caixa_pct)}`,
      `Reserva/rendimento: ${formatDecimal(item.reserva_sobre_rendimento)}x`,
      `Maior inquilino: ${formatPercent(item.peso_maior_inquilino_pct)}`,
      `Gerado em: ${item.gerado_em || "N/D"}`,
    ]) {
      const line = document.createElement("li");
      line.textContent = text;
      lines.appendChild(line);
    }
    block.appendChild(lines);

    if (Array.isArray(item.campos_ausentes) && item.campos_ausentes.length) {
      block.appendChild(paragraph(`Campos ausentes (N/D): ${item.campos_ausentes.join(", ")}.`, "fii-history-warning"));
    }
    if (Array.isArray(item.avisos)) {
      for (const aviso of item.avisos) {
        block.appendChild(paragraph(aviso, "fii-history-warning"));
      }
    }
    modal.appendChild(block);
  }
}

async function openHistory(ticker) {
  if (!ticker) return;
  modal.replaceChildren();
  modal.appendChild(modalTitle(`Histórico de ${ticker}`));
  modal.appendChild(paragraph("Carregando histórico...", "rate-label"));
  modal.showModal();
  try {
    const response = await fetch(`/api/v1/fiis/${encodeURIComponent(ticker)}/historico`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Falha ao carregar histórico.");
    renderHistory(payload);
  } catch (error) {
    modal.replaceChildren();
    modal.appendChild(modalTitle(`Histórico de ${ticker}`));
    modal.appendChild(paragraph(error.message || "Falha ao carregar histórico.", "message"));
  }
}

async function load() {
  statusText.textContent = "Carregando triagem...";
  messageText.textContent = "";
  try {
    const response = await fetch("/api/v1/fiis/triagem");
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Não foi possível carregar a triagem.");
    allItems = Array.isArray(payload.itens) ? payload.itens : [];
    statusText.textContent = `${payload.total || allItems.length} FII(s) com snapshot consolidado.`;
    render();
  } catch (error) {
    allItems = [];
    statusText.textContent = "";
    messageText.textContent = error.message || "Não foi possível carregar a triagem.";
    render();
  }
}

for (const [key, chip] of Object.entries(CHIPS)) {
  if (chip) chip.addEventListener("click", () => setFilter(key));
}
if (chipLimpar) chipLimpar.addEventListener("click", clearFilter);
if (categoryFilter) {
  categoryFilter.addEventListener("change", () => {
    activeCategory = categoryFilter.value || "";
    render();
  });
}

load();
