const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "company-screening.js"), "utf8");
const template = readFileSync(join(__dirname, "..", "templates", "company_screening.html"), "utf8");

const sampleItems = [
  {
    posicao: 1,
    ticker: "WEGE3",
    empresa: "WEG S.A.",
    setor: "Bens Industriais",
    segmento: "Electrical Equipment & Parts",
    preco_atual: 52.14,
    score: 90.4,
    classificacao: "excelente",
    elegivel: true,
    aprovado: true,
    excluida: false,
    motivos: [],
    motivos_exclusao: [],
    roe: 22.0,
    roe_origem: "ttm_pl_recente",
    roe_data_base: "2026-09-30",
    roic: 17.0,
    roic_origem: "demonstrativo",
    cagr_lucros: 16.0,
    cagr_ano_inicial: 2022,
    cagr_ano_final: 2025,
    cagr_janela_anos: 3,
    cagr_receita: 12.4,
    cagr_receita_ano_inicial: 2022,
    cagr_receita_ano_final: 2025,
    cagr_receita_janela_anos: 3,
    margem_liquida: 18.0,
    margem_liquida_origem: "demonstrativo",
    divida_liquida_ebitda: 0.8,
    divida_liquida_ebitda_origem: "demonstrativo",
    p_l: 11.0,
    p_l_origem: "yahoo",
    p_vp: 2.1,
    p_vp_origem: "yahoo",
    dy: 4.2,
    dy_origem: "ultimo_ano_civil",
    valor_mercado: 52300000000.0,
    valor_mercado_origem: "yahoo",
    margem_ebitda: 23.1,
    ev_ebitda: 13.8,
    divida_liquida: -1200000000.0,
    ebitda: 4300000000.0,
    status_roe: "excelente",
    status_roic: "excelente",
    status_cagr: "excelente",
    status_margem: "bom",
    status_divida: "excelente",
    status_p_l: "bom",
    status_p_vp: "regular",
    status_dy: "regular",
    preco_teto_bazin: 36.5,
    margem_seguranca: -30.0,
    cash_yield: 4.2,
    status_valuation: "cara",
    score_detalhe: {
      normalizados: { roe: 94.0, roic: 94.0, cagr_lucros: 92.0, margem_liquida: 85.0, divida_liquida_ebitda: 92.0, p_l: 85.0, p_vp: 61.5 },
      pesos: { roe: 0.25, roic: 0.25, cagr_lucros: 0.2, margem_liquida: 0.1, divida_liquida_ebitda: 0.1, p_l: 0.05, p_vp: 0.05 },
      contribuicoes: { roe: 23.5, roic: 23.5, cagr_lucros: 18.4, margem_liquida: 8.5, divida_liquida_ebitda: 9.2, p_l: 4.25, p_vp: 3.08 },
    },
    fonte: "BRAPI + Yahoo Finance",
    avisos: [],
  },
  {
    posicao: 2,
    ticker: "ABEV3",
    empresa: "Ambev S.A.",
    setor: "Consumo Não Cíclico",
    segmento: "Beverages - Brewers",
    preco_atual: 12.5,
    score: 76.2,
    classificacao: "boa",
    elegivel: true,
    aprovado: false,
    excluida: false,
    motivos: ["P/L de 16,5 acima do máximo de 15,0."],
    motivos_exclusao: [],
    roe: 24.0,
    roe_origem: "yahoo",
    roic: null,
    roic_origem: "indisponivel",
    cagr_lucros: null,
    cagr_ano_inicial: null,
    cagr_ano_final: null,
    cagr_janela_anos: null,
    cagr_receita: null,
    cagr_receita_ano_inicial: null,
    cagr_receita_ano_final: null,
    cagr_receita_janela_anos: null,
    margem_liquida: 15.0,
    margem_liquida_origem: "yahoo",
    divida_liquida_ebitda: 0.2,
    divida_liquida_ebitda_origem: "yahoo",
    p_l: 16.5,
    p_l_origem: "yahoo",
    p_vp: 2.4,
    p_vp_origem: "yahoo",
    dy: 6.2,
    dy_origem: "ltm",
    valor_mercado: 190000000000.0,
    valor_mercado_origem: "yahoo",
    margem_ebitda: 28.0,
    ev_ebitda: 9.5,
    divida_liquida: -5000000000.0,
    ebitda: 20000000000.0,
    status_roe: "excelente",
    status_roic: "indisponivel",
    status_cagr: "indisponivel",
    status_margem: "bom",
    status_divida: "excelente",
    status_p_l: "regular",
    status_p_vp: "regular",
    status_dy: "bom",
    preco_teto_bazin: 64.58,
    margem_seguranca: 416.6,
    cash_yield: 6.2,
    status_valuation: "barata",
    score_detalhe: { normalizados: {}, pesos: {}, contribuicoes: {} },
    fonte: "BRAPI + Yahoo Finance",
    avisos: [],
  },
];

function payload(itens, status = "pronto") {
  return {
    status,
    processados: itens.length,
    total: itens.length,
    atualizado_em: status === "vazio" ? null : "2026-12-12T14:30:00Z",
    total_candidatos: 10,
    total_empresas: itens.length,
    total_analisados: itens.length,
    total_elegiveis: itens.length,
    total_aprovados: itens.filter((i) => i.aprovado).length,
    total_falhas: 0,
    total_filtrados: itens.length,
    resumo: {
      total_analisados: itens.length,
      total_aprovados: itens.filter((i) => i.aprovado).length,
      melhor_score: itens.length ? { ticker: itens[0].ticker, empresa: itens[0].empresa, score: itens[0].score } : null,
      media_score: itens.length ? 83.3 : null,
    },
    facetas: {
      setores: ["Bens Industriais", "Consumo Não Cíclico"],
      segmentos: ["Beverages - Brewers", "Electrical Equipment & Parts"],
    },
    filtros: {},
    itens,
    avisos: [],
  };
}

function setup(fetchImpl) {
  const elements = new Map();
  const sortHeaders = [];
  const outputs = new Map();

  function element() {
    return {
      textContent: "",
      value: "",
      href: "",
      download: "",
      children: [],
      listeners: {},
      attributes: {},
      dataset: {},
      className: "",
      colSpan: 0,
      disabled: false,
      checked: false,
      open: false,
      title: "",
      setAttribute(name, value) { this.attributes[name] = value; },
      removeAttribute(name) { delete this.attributes[name]; },
      addEventListener(name, handler) { this.listeners[name] = handler; },
      appendChild(child) { this.children.push(child); return child; },
      append(...nodes) { this.children.push(...nodes); },
      replaceChildren(...nodes) { this.children = nodes; },
      click() { this._clicked = true; },
      remove() { this._removed = true; },
      focus() { this._focused = true; },
      close() { this.open = false; },
      showModal() { this.open = true; },
      querySelector(sel) {
        if (sel.includes("data-sort") && this._button) return this._button;
        return null;
      },
    };
  }

  const defaults = {
    "company-sector": "",
    "company-segment": "",
    "company-score-min": "0",
    "company-roe-min": "0",
    "company-roic-min": "0",
    "company-pl-max": "30",
    "company-pvp-max": "10",
    "company-margin-min": "0",
    "company-debt-max": "10",
    "company-dy-min": "0",
    "company-cagr-min": "0",
    "company-cash-yield-min": "0",
    "company-only-approved": false,
    "company-show-bazin": false,
  };

  for (const id of [
    "company-screening-refresh", "company-screening-status", "company-screening-message",
    "company-screening-body", "company-filters", "company-sector", "company-segment",
    "company-score-min", "company-roe-min", "company-roic-min", "company-pl-max",
    "company-pvp-max", "company-margin-min", "company-debt-max", "company-dy-min",
    "company-cagr-min", "company-cash-yield-min", "company-only-approved",
    "company-show-bazin", "company-col-preco-teto", "company-col-cash-yield",
    "company-col-margem",
    "company-filter-apply", "company-filter-clear", "company-summary-total",
    "company-summary-approved", "company-summary-best", "company-summary-average",
    "company-export-csv", "company-export-xlsx", "company-export-pdf",
    "company-detail-modal", "theme-toggle",
  ]) {
    const el = element();
    el.id = id;
    if (id in defaults) el.value = defaults[id];
    if (typeof defaults[id] === "boolean") el.checked = defaults[id];
    elements.set(id, el);
    outputs.set(`output[for="${id}"]`, element());
  }

  const sortButtons = [];
  for (const key of [
    "ticker", "empresa", "setor", "score", "roe", "roic",
    "cagr_lucros", "margem_liquida", "divida_liquida_ebitda", "p_l", "p_vp", "dy",
  ]) {
    const btn = element();
    btn.dataset.sort = key;
    const th = element();
    th._button = btn;
    sortButtons.push(btn);
    sortHeaders.push(th);
  }

  const document = {
    body: { dataset: {}, appendChild() {} },
    activeElement: null,
    getElementById: (id) => elements.get(id),
    createElement: () => element(),
    querySelector: (sel) => outputs.get(sel) || null,
    querySelectorAll: (selector) => {
      if (selector === "th[aria-sort]") return sortHeaders;
      if (selector === "[data-sort]") return sortButtons;
      return [];
    },
  };

  const fetchCalls = [];
  const wrappedFetch = (url, options) => {
    fetchCalls.push({ url, options });
    return fetchImpl(url, options);
  };

  vm.runInNewContext(script, {
    document,
    Intl,
    fetch: wrappedFetch,
    URL: { createObjectURL: () => "blob:test", revokeObjectURL: () => {} },
    localStorage: { getItem: () => null, setItem: () => {} },
    setTimeout,
    clearTimeout,
  });

  return { elements, sortButtons, sortHeaders, fetchCalls };
}

const flush = () => new Promise((resolve) => setImmediate(resolve));

test("ids obrigatórios presentes no template e sem innerHTML no JS", () => {
  for (const id of [
    "company-screening-refresh", "company-screening-status", "company-screening-message",
    "company-screening-body", "company-filters", "company-sector", "company-segment",
    "company-score-min", "company-roe-min", "company-roic-min", "company-pl-max",
    "company-pvp-max", "company-margin-min", "company-debt-max", "company-dy-min",
    "company-cagr-min", "company-cash-yield-min", "company-only-approved", "company-show-bazin",
    "company-col-preco-teto", "company-col-cash-yield", "company-col-margem",
    "company-filter-apply", "company-filter-clear", "company-summary-total",
    "company-summary-approved", "company-summary-best", "company-summary-average",
    "company-export-csv", "company-export-xlsx", "company-export-pdf",
    "company-detail-modal", "theme-toggle",
  ]) {
    assert.ok(template.includes(`id="${id}"`), `ID ausente no template: ${id}`);
  }
  assert.doesNotMatch(script, /innerHTML/);
});

test("renderiza 14 colunas, formatação pt-BR, cores, selo aprovado e coluna de detalhes", async () => {
  const { elements } = setup(() => Promise.resolve({ ok: true, json: async () => payload(sampleItems) }));
  await flush();
  await flush();

  const body = elements.get("company-screening-body");
  assert.equal(body.children.length, 2);

  const row1 = body.children[0];
  assert.equal(row1.className, "row-aprovado company-row");
  assert.equal(row1.children.length, 14);
  assert.equal(row1.children[0].textContent, "1");
  const tickerLink = row1.children[1].children[0];
  assert.equal(tickerLink.textContent, "WEGE3");
  assert.equal(tickerLink.href, "https://investidor10.com.br/acoes/wege3/");
  assert.equal(tickerLink.target, "_blank");
  assert.equal(tickerLink.rel, "noopener noreferrer");
  assert.equal(row1.children[2].children[0].textContent, "WEG S.A.");
  assert.equal(row1.children[2].children[1].textContent, "Empresa de Qualidade");
  assert.equal(row1.children[3].textContent, "Bens Industriais");
  assert.match(row1.children[4].children[0].textContent, /90,4/);
  assert.equal(row1.children[5].textContent, "22,0%");
  assert.equal(row1.children[5].className, "indicator indicator-excelente");
  assert.equal(row1.children[6].textContent, "17,0%");
  assert.match(row1.children[7].textContent, /16,0%/);
  assert.equal(row1.children[8].textContent, "18,0%");
  assert.equal(row1.children[9].textContent, "0,80");
  assert.equal(row1.children[10].textContent, "11,00");
  assert.equal(row1.children[11].textContent, "2,10");
  assert.equal(row1.children[12].textContent, "4,2%");
  assert.equal(row1.children[13].children[0].textContent, "Detalhes");

  const row2 = body.children[1];
  assert.equal(row2.children[6].textContent, "—");
  assert.equal(row2.children[6].className, "indicator indicator-indisponivel");

  assert.equal(elements.get("company-summary-total").children[1].textContent, "2");
  assert.equal(elements.get("company-summary-approved").children[1].textContent, "1");
  assert.equal(elements.get("company-summary-best").children[1].children[0].textContent, "WEGE3");
  assert.equal(elements.get("company-summary-average").children[1].textContent, "83");

  assert.equal(elements.get("company-sector").children.length, 3);
  assert.equal(elements.get("company-segment").children.length, 3);
});

test("estado vazio ocupa 14 colunas e limpa cards", async () => {
  const { elements } = setup(() => Promise.resolve({ ok: true, json: async () => payload([], "vazio") }));
  await flush();
  await flush();

  const body = elements.get("company-screening-body");
  assert.equal(body.children[0].children[0].colSpan, 14);
  assert.equal(elements.get("company-summary-best").children[1].textContent, "—");
});

test("filtros default não enviam query e preenchidos enviam parâmetros corretos", async () => {
  const { elements, fetchCalls } = setup(() => Promise.resolve({ ok: true, json: async () => payload(sampleItems) }));
  await flush();
  await flush();

  const form = elements.get("company-filters");
  await form.listeners.submit({ preventDefault() {} });
  await flush();
  assert.equal(fetchCalls[1].url, "/api/v1/empresas/screening");

  elements.get("company-sector").value = "Bens Industriais";
  elements.get("company-score-min").value = "75";
  await form.listeners.submit({ preventDefault() {} });
  await flush();
  assert.equal(fetchCalls[2].url, "/api/v1/empresas/screening?setor=Bens%20Industriais&score_min=75");

  // Limpar reseta filtros
  elements.get("company-filter-clear").listeners.click();
  await flush();
  assert.equal(elements.get("company-sector").value, "");
  assert.equal(elements.get("company-score-min").value, "0");
  assert.equal(fetchCalls[3].url, "/api/v1/empresas/screening");
});

test("filtros de cash yield, CAGR e aprovadas montam query", async () => {
  const { elements, fetchCalls } = setup(() => Promise.resolve({ ok: true, json: async () => payload(sampleItems) }));
  await flush();
  await flush();

  elements.get("company-only-approved").checked = true;
  elements.get("company-cagr-min").value = "12";
  elements.get("company-cash-yield-min").value = "5";
  await elements.get("company-filters").listeners.submit({ preventDefault() {} });
  await flush();

  assert.equal(
    fetchCalls.at(-1).url,
    "/api/v1/empresas/screening?cagr_min=12&cash_yield_min=5&somente_aprovadas=true",
  );
});

test("checkbox de preço teto exibe colunas de valuation e ajusta colspan", async () => {
  const { elements } = setup(() => Promise.resolve({ ok: true, json: async () => payload(sampleItems) }));
  await flush();
  await flush();

  const body = elements.get("company-screening-body");
  assert.equal(body.children[0].children.length, 14);
  assert.equal(elements.get("company-col-preco-teto").hidden, true);

  elements.get("company-show-bazin").checked = true;
  elements.get("company-show-bazin").listeners.change();
  await flush();

  const row1 = body.children[0];
  assert.equal(row1.children.length, 17);
  assert.match(row1.children[13].textContent, /36,50/);
  assert.equal(row1.children[14].textContent, "4,2%");
  assert.equal(row1.children[15].textContent, "-30,0%");
  assert.equal(elements.get("company-col-preco-teto").hidden, false);
});

test("modal abre com detalhes, fecha e exportação envia formato e filtros", async () => {
  const { elements, fetchCalls } = setup((url) => {
    if (url.includes("/export")) {
      return Promise.resolve({ ok: true, blob: async () => new Blob(["csv"]) });
    }
    return Promise.resolve({ ok: true, json: async () => payload(sampleItems) });
  });
  await flush();
  await flush();

  const row1 = elements.get("company-screening-body").children[0];
  row1.listeners.click();
  const modal = elements.get("company-detail-modal");
  assert.equal(modal.open, true);
  assert.ok(modal.children.length > 0);
  const modalTicker = modal.children[0].children[0].children[0].children[0];
  assert.equal(modalTicker.href, "https://investidor10.com.br/acoes/wege3/");
  assert.equal(modalTicker.target, "_blank");
  const modalTexts = [];
  const collect = (node) => {
    if (node.textContent) modalTexts.push(node.textContent);
    (node.children || []).forEach(collect);
  };
  collect(modal);
  assert.ok(modalTexts.some((text) => text.includes("TTM / PL consolidado recente · 2026-09-30")));
  modal.listeners.click({ target: modal });
  assert.equal(modal.open, false);

  elements.get("company-score-min").value = "80";
  await elements.get("company-export-csv").listeners.click();
  await flush();
  assert.equal(fetchCalls.at(-1).url, "/api/v1/empresas/screening/export?formato=csv&score_min=80");
});

test("ordenação por P/L inicia ascendente e alterna mantendo posicao original", async () => {
  const { elements, sortButtons } = setup(() => Promise.resolve({ ok: true, json: async () => payload(sampleItems) }));
  await flush();
  await flush();

  const plBtn = sortButtons.find((b) => b.dataset.sort === "p_l");
  plBtn.listeners.click();
  let rows = elements.get("company-screening-body").children;
  assert.equal(rows[0].children[1].children[0].textContent, "WEGE3");

  plBtn.listeners.click();
  rows = elements.get("company-screening-body").children;
  assert.equal(rows[0].children[1].children[0].textContent, "ABEV3");
  assert.equal(rows[0].children[0].textContent, "2");
});

test("erro de fetch exibe mensagem e reabilita botões", async () => {
  const { elements } = setup(() => Promise.reject(new Error("network")));
  await flush();
  await flush();

  assert.match(elements.get("company-screening-message").textContent, /Não foi possível consultar/);
  assert.equal(elements.get("company-screening-refresh").disabled, false);
  assert.equal(elements.get("company-filter-apply").disabled, false);
  assert.equal(elements.get("company-export-csv").disabled, false);
});
