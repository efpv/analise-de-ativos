const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "bank-screening.js"), "utf8");
const template = readFileSync(join(__dirname, "..", "templates", "bank_screening.html"), "utf8");

const sampleItems = [
  {
    posicao: 1,
    ticker: "BBAS3",
    empresa: "Banco do Brasil S.A.",
    categoria: "banco_comercial",
    preco_atual: 51.24,
    score: 90.0,
    classificacao: "excelente",
    aprovado: true,
    elegivel: true,
    motivos: [],
    roe: 18.5,
    roe_origem: "ttm_pl_recente",
    roe_data_base: "2026-09-30",
    p_vp: 0.87,
    p_vp_origem: "yahoo",
    dy: 8.4,
    dy_origem: "ltm",
    cagr_lucros: 15.2,
    cagr_ano_inicial: 2022,
    cagr_ano_final: 2025,
    cagr_janela_anos: 3,
    lpa: 9.48,
    lpa_origem: "yahoo",
    lpa_yield: 18.5,
    status_roe: "bom",
    status_p_vp: "excelente",
    status_dy: "excelente",
    status_cagr: "excelente",
    status_lpa: "positivo",
    score_detalhe: {
      normalizados: { roe: 82.5, p_vp: 94.3, cagr: 90.4, dy: 92.0, lpa: 97.0 },
      pesos: { roe: 0.3, p_vp: 0.3, cagr: 0.2, dy: 0.1, lpa: 0.1 },
      contribuicoes: { roe: 24.75, p_vp: 28.29, cagr: 18.08, dy: 9.2, lpa: 9.7 },
    },
    fonte: "BRAPI + Yahoo Finance",
    avisos: [],
  },
  {
    posicao: 2,
    ticker: "ITUB4",
    empresa: "Itaú Unibanco Holding S.A.",
    categoria: "banco_comercial",
    preco_atual: 36.0,
    score: 74.6,
    classificacao: "bom",
    aprovado: false,
    elegivel: false,
    motivos: ["P/VP de 1,65 acima do máximo de 1,50."],
    roe: 21.4,
    roe_origem: "yahoo",
    p_vp: 1.65,
    p_vp_origem: "yahoo",
    dy: 7.1,
    dy_origem: "ltm",
    cagr_lucros: null,
    cagr_ano_inicial: null,
    cagr_ano_final: null,
    cagr_janela_anos: null,
    lpa: -0.5,
    lpa_origem: "yahoo",
    lpa_yield: null,
    status_roe: "excelente",
    status_p_vp: "regular",
    status_dy: "bom",
    status_cagr: "indisponivel",
    status_lpa: "negativo",
    score_detalhe: {
      normalizados: { roe: 92.8, p_vp: 54.5, cagr: null, dy: 81.0, lpa: 0.0 },
      pesos: { roe: 0.3, p_vp: 0.3, cagr: 0.2, dy: 0.1, lpa: 0.1 },
      contribuicoes: { roe: 27.84, p_vp: 16.35, cagr: null, dy: 8.1, lpa: 0.0 },
    },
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
    total_candidatos: 32,
    total_bancos: itens.length,
    total_analisados: itens.length,
    total_aprovados: itens.filter((i) => i.aprovado).length,
    total_falhas: 0,
    total_filtrados: itens.length,
    filtros: {
      roe_min: null,
      p_vp_max: null,
      dy_min: null,
      cagr_min: null,
      score_min: null,
      somente_aprovados: false,
    },
    destaques: itens.length
      ? {
          melhor_roe: { ticker: "ITUB4", empresa: "Itaú Unibanco Holding S.A.", valor: 21.4, unidade: "%", score: 74.6 },
          banco_mais_barato: { ticker: "BBAS3", empresa: "Banco do Brasil S.A.", valor: 0.87, unidade: "x", score: 90.0 },
          melhor_dy: { ticker: "BBAS3", empresa: "Banco do Brasil S.A.", valor: 8.4, unidade: "%", score: 90.0 },
          maior_crescimento: { ticker: "BBAS3", empresa: "Banco do Brasil S.A.", valor: 15.2, unidade: "%", score: 90.0 },
        }
      : {
          melhor_roe: null,
          banco_mais_barato: null,
          melhor_dy: null,
          maior_crescimento: null,
        },
    itens,
    avisos: [],
  };
}

function setup(fetchImpl) {
  const elements = new Map();
  const sortHeaders = [];

  function element() {
    return {
      textContent: "",
      value: "",
      children: [],
      listeners: {},
      attributes: {},
      dataset: {},
      className: "",
      colSpan: 0,
      disabled: false,
      title: "",
      setAttribute(name, value) { this.attributes[name] = value; },
      removeAttribute(name) { delete this.attributes[name]; },
      addEventListener(name, handler) { this.listeners[name] = handler; },
      appendChild(child) { this.children.push(child); return child; },
      append(...nodes) { this.children.push(...nodes); },
      replaceChildren(...nodes) { this.children = nodes; },
      querySelector(sel) {
        const match = sel.match(/data-sort/);
        if (match && this._button) return this._button;
        return null;
      },
    };
  }

  for (const id of [
    "bank-screening-refresh",
    "bank-screening-status",
    "bank-screening-message",
    "bank-screening-body",
    "bank-filters",
    "bank-roe-min",
    "bank-pvp-max",
    "bank-dy-min",
    "bank-cagr-min",
    "bank-score-min",
    "bank-filter-apply",
    "bank-filter-clear",
    "bank-highlight-roe",
    "bank-highlight-pvp",
    "bank-highlight-dy",
    "bank-highlight-cagr",
    "bank-detail-modal",
    "theme-toggle",
  ]) {
    elements.set(id, element());
  }

  const sortButtons = [];
  for (const key of ["ticker", "empresa", "score", "roe", "p_vp", "dy", "cagr_lucros", "lpa"]) {
    const btn = element();
    btn.dataset.sort = key;
    const th = element();
    th._button = btn;
    sortButtons.push(btn);
    sortHeaders.push(th);
  }

  const document = {
    body: { dataset: {} },
    getElementById: (id) => elements.get(id),
    createElement: () => element(),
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
    localStorage: { getItem: () => null, setItem: () => {} },
    setTimeout,
    clearTimeout,
  });

  return { elements, sortButtons, sortHeaders, fetchCalls };
}

const flush = () => new Promise((resolve) => setImmediate(resolve));

test("ids obrigatórios presentes no template e sem innerHTML no JS", () => {
  for (const id of [
    "bank-screening-refresh",
    "bank-screening-status",
    "bank-screening-message",
    "bank-screening-body",
    "bank-filters",
    "bank-roe-min",
    "bank-pvp-max",
    "bank-dy-min",
    "bank-cagr-min",
    "bank-score-min",
    "bank-filter-apply",
    "bank-filter-clear",
    "bank-highlight-roe",
    "bank-highlight-pvp",
    "bank-highlight-dy",
    "bank-highlight-cagr",
    "bank-detail-modal",
    "theme-toggle",
  ]) {
    assert.ok(template.includes(`id="${id}"`), `ID ausente no template: ${id}`);
  }
  assert.doesNotMatch(script, /innerHTML/);
});

test("renderiza 10 colunas em pt-BR, cores por status, linha aprovada e detalhes", async () => {
  const { elements } = setup(() => Promise.resolve({ ok: true, json: async () => payload(sampleItems) }));
  await flush();
  await flush();

  const body = elements.get("bank-screening-body");
  assert.equal(body.children.length, 2);

  const row1 = body.children[0];
  assert.equal(row1.className, "row-aprovado");
  assert.equal(row1.children.length, 10);
  assert.equal(row1.children[0].textContent, "1");
  const tickerLink = row1.children[1].children[0];
  assert.equal(tickerLink.textContent, "BBAS3");
  assert.equal(tickerLink.href, "https://investidor10.com.br/acoes/bbas3/");
  assert.equal(tickerLink.target, "_blank");
  assert.equal(tickerLink.rel, "noopener noreferrer");
  assert.equal(row1.children[2].children[0].textContent, "Banco do Brasil S.A.");
  assert.equal(row1.children[2].children[1].textContent, "Aprovado");
  assert.match(row1.children[3].children[0].textContent, /90,0/);
  assert.equal(row1.children[4].textContent, "18,5%");
  assert.equal(row1.children[4].className, "indicator indicator-bom");
  assert.match(row1.children[4].title, /TTM \/ PL consolidado recente · 2026-09-30/);
  assert.equal(row1.children[5].textContent, "0,87");
  assert.equal(row1.children[5].className, "indicator indicator-excelente");
  assert.equal(row1.children[6].textContent, "8,4%");
  assert.match(row1.children[7].textContent, /15,2%/);
  assert.equal(row1.children[8].textContent, "9,48");
  assert.equal(row1.children[9].children[0].textContent, "Detalhes");
  row1.children[9].children[0].listeners.click({ stopPropagation() {} });
  const detailTitle = elements.get("bank-detail-modal").children[0].children[0].children[0];
  assert.equal(detailTitle.children[0].href, "https://investidor10.com.br/acoes/bbas3/");

  const row2 = body.children[1];
  assert.equal(row2.children[7].textContent, "—");
  assert.equal(row2.children[7].className, "indicator indicator-indisponivel");
  assert.equal(row2.children[8].className, "indicator indicator-ruim");

  const highlightRoe = elements.get("bank-highlight-roe");
  assert.match(highlightRoe.children[1].textContent, /21,4%/);
  assert.equal(highlightRoe.children[2].children[1].textContent, "ITUB4");
});

test("estado vazio ocupa as dez colunas da tabela e limpa destaques", async () => {
  const { elements } = setup(() => Promise.resolve({ ok: true, json: async () => payload([], "vazio") }));
  await flush();
  await flush();

  const body = elements.get("bank-screening-body");
  assert.equal(body.children[0].children.length, 1);
  assert.equal(body.children[0].children[0].colSpan, 10);
  assert.equal(elements.get("bank-highlight-roe").children[1].textContent, "—");
});

test("filtros vazios não enviam query e preenchidos enviam parâmetros corretos", async () => {
  const { elements, fetchCalls } = setup(() => Promise.resolve({ ok: true, json: async () => payload(sampleItems) }));
  await flush();
  await flush();

  const form = elements.get("bank-filters");
  await form.listeners.submit({ preventDefault() {} });
  await flush();
  assert.equal(fetchCalls[1].url, "/api/v1/bancos/screening");

  elements.get("bank-roe-min").value = "15";
  elements.get("bank-pvp-max").value = "1.5";
  await form.listeners.submit({ preventDefault() {} });
  await flush();
  assert.equal(fetchCalls[2].url, "/api/v1/bancos/screening?roe_min=15&p_vp_max=1.5");
});

test("erro de fetch exibe mensagem e reabilita botões", async () => {
  const { elements } = setup(() => Promise.reject(new Error("network")));
  await flush();
  await flush();

  assert.match(elements.get("bank-screening-message").textContent, /Não foi possível consultar/);
  assert.equal(elements.get("bank-screening-refresh").disabled, false);
  assert.equal(elements.get("bank-filter-apply").disabled, false);
});

test("ordenação alterna asc/desc mantendo posicao original", async () => {
  const { elements, sortButtons } = setup(() => Promise.resolve({ ok: true, json: async () => payload(sampleItems) }));
  await flush();
  await flush();

  const roeBtn = sortButtons.find((b) => b.dataset.sort === "roe");
  roeBtn.listeners.click();
  let rows = elements.get("bank-screening-body").children;
  assert.equal(rows[0].children[1].children[0].textContent, "BBAS3");

  roeBtn.listeners.click();
  rows = elements.get("bank-screening-body").children;
  assert.equal(rows[0].children[1].children[0].textContent, "ITUB4");
  assert.equal(rows[0].children[0].textContent, "2");
});
