const assert = require("node:assert/strict");
const { readFileSync, readdirSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const staticDir = join(__dirname, "..", "static");
const templatesDir = join(__dirname, "..", "templates");
const script = readFileSync(join(staticDir, "fii-analysis.js"), "utf8");
const template = readFileSync(join(templatesDir, "fii_analysis.html"), "utf8");

const sampleItems = [
  {
    ticker: "BTLG11",
    empresa: "BTG Pactual Logística",
    segment: "galpoes",
    share_price_brl: 94.5,
    dividend_yield_12m_pct: 10.24,
    variation_12m_pct: 2.37,
    p_vp: 0.88,
    equity_brl: 2120000000,
    avg_daily_volume_brl: 4500000,
    vacancy_pct: 4.2,
    tenants_count: 23,
    leverage_pct: 8.5,
    dividend_coverage_ratio: 1.35,
    paper_metrics: null,
    as_of_date: "2026-12-18",
    source_notes: [],
    metrics: {
      p_vp: { value: 0.88, as_of_date: "2026-12-18", source: "Snapshot", quality: "disponivel", note: null },
      equity_brl: { value: 2120000000, as_of_date: "2026-12-18", source: "Snapshot", quality: "disponivel", note: null },
    },
    missing_metrics: [],
    date_base_divergent: false,
    eligible: true,
    eligibility_flag: "5/5",
    eligibility_details: {
      segment: "passed",
      size_liquidity: "passed",
      vacancy_diversification: "passed",
      leverage: "passed",
      p_vp: "passed",
      paper_metrics: "not_applicable",
    },
    eligibility_reasons: {},
    preset_reference: false,
  },
  {
    ticker: "PAP11",
    empresa: "Fundo de Papel Exemplo",
    segment: "papel",
    share_price_brl: null,
    dividend_yield_12m_pct: null,
    variation_12m_pct: null,
    p_vp: 0.93,
    equity_brl: 1800000000,
    avg_daily_volume_brl: 6000000,
    vacancy_pct: null,
    tenants_count: null,
    leverage_pct: 4,
    dividend_coverage_ratio: null,
    paper_metrics: {
      high_grade_pct: 78,
      max_cri_exposure_pct: 12,
      legacy_cri_cutoff_flag: "ate_2026",
    },
    as_of_date: "2026-12-18",
    source_notes: ["N/D: Vacância, Inquilinos/ativos, Cobertura de renda."],
    metrics: {
      p_vp: { value: 0.93, as_of_date: "2026-12-18", source: "Snapshot", quality: "disponivel", note: null },
      "paper.high_grade_pct": { value: 78, as_of_date: "2026-12-18", source: "Snapshot", quality: "disponivel", note: null },
    },
    missing_metrics: ["Vacância", "Inquilinos/ativos", "Cobertura de renda"],
    date_base_divergent: false,
    eligible: true,
    eligibility_flag: "4/4",
    eligibility_details: {
      segment: "passed",
      size_liquidity: "not_applicable",
      vacancy_diversification: "not_applicable",
      leverage: "passed",
      p_vp: "passed",
      paper_metrics: "passed",
    },
    eligibility_reasons: {},
    preset_reference: false,
  },
  {
    ticker: "SEMDAD11",
    empresa: "Fundo Sem Dados",
    segment: "galpoes",
    share_price_brl: null,
    dividend_yield_12m_pct: null,
    variation_12m_pct: null,
    p_vp: null,
    equity_brl: null,
    avg_daily_volume_brl: null,
    vacancy_pct: null,
    tenants_count: null,
    leverage_pct: null,
    dividend_coverage_ratio: null,
    paper_metrics: null,
    as_of_date: "2026-12-18",
    source_notes: ["N/D — métrica não disponível no snapshot de 2026-12-18"],
    metrics: {
      p_vp: {
        value: null,
        as_of_date: "2026-12-18",
        source: "Snapshot",
        quality: "indisponivel",
        note: "N/D — métrica não disponível no snapshot de 2026-12-18",
      },
    },
    missing_metrics: ["P/VP", "Patrimônio líquido", "Liquidez diária"],
    date_base_divergent: true,
    eligible: false,
    eligibility_flag: "0/1",
    eligibility_details: {
      segment: "not_applicable",
      size_liquidity: "not_applicable",
      vacancy_diversification: "failed_missing",
      leverage: "not_applicable",
      p_vp: "failed_missing",
      paper_metrics: "not_applicable",
    },
    eligibility_reasons: { p_vp: "N/D — métrica não disponível no snapshot de 2026-12-18" },
    preset_reference: false,
  },
];

function payload(itens = sampleItems, status = "pronto", preset = null) {
  return {
    status,
    processados: itens.length,
    total: 12,
    atualizado_em: "2026-12-19T12:00:00Z",
    total_filtrados: itens.length,
    filtros: {},
    disclaimer: "Ferramenta de caráter exclusivamente educacional.",
    avisos: ["Regra tributária sujeita a revisão regulatória."],
    source_health: [],
    preset,
    itens,
  };
}

function makeElement() {
  return {
    textContent: "",
    value: "",
    checked: false,
    hidden: true,
    selectedIndex: 0,
    children: [],
    listeners: {},
    attributes: {},
    dataset: {},
    className: "",
    colSpan: 0,
    title: "",
    setAttribute(name, value) {
      this.attributes[name] = String(value);
    },
    removeAttribute(name) {
      delete this.attributes[name];
    },
    addEventListener(name, handler) {
      this.listeners[name] = handler;
    },
    appendChild(child) {
      this.children.push(child);
      return child;
    },
    append(...nodes) {
      this.children.push(...nodes);
    },
    replaceChildren(...nodes) {
      this.children = nodes;
    },
    open: false,
    showModal() { this.open = true; },
    close() { this.open = false; },
  };
}

function setup(fetchImpl, options = {}) {
  const elements = new Map();
  const ids = [
    "fii-refresh",
    "fii-status",
    "fii-message",
    "fii-preset-notice",
    "fii-analysis-body",
    "fii-filters",
    "fii-apply",
    "fii-clear",
    "fii-save",
    "fii-preset",
    "fii-pref-name",
    "fii-pref-select",
    "fii-leverage",
    "fii-legacy-cri",
    "fii-under-nav",
    "fii-min-equity",
    "fii-min-volume",
    "fii-max-vacancy",
    "fii-min-tenants",
    "fii-min-coverage",
    "fii-min-high-grade",
    "fii-max-cri",
    "fii-detail-modal",
    "theme-toggle",
  ];
  for (const id of ids) elements.set(id, makeElement());

  const segmentCheckboxes = [];
  for (const value of ["tijolo", "galpoes", "shoppings", "lajes", "hibrido", "papel"]) {
    const checkbox = makeElement();
    checkbox.value = value;
    segmentCheckboxes.push(checkbox);
  }

  const sortButtons = [];
  for (const key of [
    "ticker", "share_price_brl", "equity_brl", "p_vp",
    "dividend_yield_12m_pct", "variation_12m_pct", "segment",
  ]) {
    const button = makeElement();
    button.dataset.sort = key;
    sortButtons.push(button);
  }

  const document = {
    body: { dataset: { theme: "dark" } },
    getElementById: (id) => elements.get(id) || null,
    createElement: () => makeElement(),
    querySelectorAll: (selector) => {
      if (selector === 'input[name="segment"]:checked') return segmentCheckboxes.filter((item) => item.checked);
      if (selector === 'input[name="segment"]') return segmentCheckboxes;
      if (selector === "button[data-sort]") return sortButtons;
      return [];
    },
  };

  const fetchCalls = [];
  const wrappedFetch = (url, init) => {
    fetchCalls.push({ url, init });
    return fetchImpl(url, init);
  };

  const timers = [];
  const storage = options.storage || new Map();
  const localStorage = {
    getItem: (key) => (storage.has(key) ? storage.get(key) : null),
    setItem: (key, value) => storage.set(key, value),
  };

  vm.runInNewContext(script, {
    document,
    Intl,
    fetch: wrappedFetch,
    localStorage,
    setTimeout: (handler, delay) => {
      timers.push({ handler, delay });
      return timers.length;
    },
    clearTimeout: () => {},
  });

  return { elements, segmentCheckboxes, sortButtons, fetchCalls, timers, storage };
}

function defaultFetch(url, init) {
  if (url === "/api/v1/fiis/preferences") {
    return Promise.resolve({ ok: true, json: async () => ({}) });
  }
  if (url === "/api/v1/fiis/analysis/refresh") {
    return Promise.resolve({ ok: true, json: async () => payload(sampleItems, "calculando") });
  }
  return Promise.resolve({ ok: true, json: async () => payload() });
}

function textOf(node) {
  if (!node) return "";
  const own = node.textContent ? String(node.textContent) : "";
  const children = (node.children || []).map(textOf).join(" ");
  return `${own} ${children}`.trim();
}

const flush = async () => {
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
};

function findSort(sortButtons, key) {
  return sortButtons.find((button) => button.dataset.sort === key);
}

test("template e JS com ids, navegação, disclaimer e cache busting", () => {
  for (const id of [
    "fii-status", "fii-message", "fii-preset-notice", "fii-refresh", "fii-filters",
    "fii-analysis-body", "fii-preset", "fii-pref-name", "fii-pref-select", "fii-detail-modal", "theme-toggle",
  ]) {
    assert.ok(template.includes(`id="${id}"`), `ID ausente no template: ${id}`);
  }
  assert.match(template, /Análise e Triagem de FIIs/);
  assert.match(template, /não constitui recomendação de compra/i);
  assert.match(template, /styles\.css\?v=24/);
  assert.match(template, /fii-analysis\.js\?v=5/);
  assert.doesNotMatch(script, /innerHTML/);
  for (const header of [
    "Ativos", "Valor da cota", "Patrimônio Líquido", "P/VP",
    "Dividend Yield", "Variação 12m", "Segmento", "Detalhes",
  ]) {
    assert.match(template, new RegExp(header));
  }

  for (const file of readdirSync(templatesDir).filter((name) => name.endsWith(".html"))) {
    const content = readFileSync(join(templatesDir, file), "utf8");
    assert.match(content, /href="\/fiis"/, `Link FIIs ausente em ${file}`);
  }
});

test("renderiza tabela compacta, métricas financeiras, N/D e análise detalhada", async () => {
  const { elements } = setup(defaultFetch);
  await flush();

  const body = elements.get("fii-analysis-body");
  assert.equal(body.children.length, 3);
  const tickerLink = body.children[0].children[0].children[0];
  assert.equal(tickerLink.textContent, "BTLG11");
  assert.equal(tickerLink.href, "https://investidor10.com.br/fiis/btlg11/");
  assert.equal(tickerLink.target, "_blank");
  assert.equal(tickerLink.rel, "noopener noreferrer");
  assert.equal(textOf(body.children[0]).includes("BTLG11"), true);
  assert.equal(body.children[0].children[0].children[1].textContent, "BTG Pactual Logística");
  assert.equal(body.children[0].children.length, 8);
  assert.match(body.children[0].children[1].textContent, /94,50/);
  assert.equal(body.children[0].children[2].textContent, "2,12 B");
  assert.equal(textOf(body.children[0]).includes("0,88"), true);
  assert.equal(body.children[0].children[4].textContent, "10,24%");
  assert.equal(body.children[0].children[5].textContent, "2,37%");
  assert.equal(body.children[0].children[6].textContent, "Logístico / Indústria / Galpões");
  assert.equal(body.children[0].children[7].children[0].textContent, "Detalhes");
  body.children[0].children[7].children[0].listeners.click({ stopPropagation() {} });
  const modalTicker = elements.get("fii-detail-modal").children[0].children[0].children[0].children[0];
  assert.equal(modalTicker.href, "https://investidor10.com.br/fiis/btlg11/");
  const detailText = textOf(elements.get("fii-detail-modal"));
  assert.match(detailText, /Cobertura de renda/);
  assert.match(detailText, /1,35x/);
  assert.match(detailText, /Fontes, data-base e disponibilidade/);
  assert.match(detailText, /Snapshot/);
  assert.equal(body.children[1].children[1].textContent, "N/D");
  assert.equal(textOf(body.children[2]).includes("N/D"), true);
  assert.equal(textOf(body.children[2]).includes("Data-base divergente"), true);
  assert.equal(elements.get("fii-status").textContent.includes("Snapshot pronto"), true);
  assert.equal(elements.get("fii-preset-notice").hidden, true);
});

test("detalhes de fundo de papel mantêm métricas e indicam filtros não aplicáveis", async () => {
  const { elements } = setup(defaultFetch);
  await flush();
  const body = elements.get("fii-analysis-body");
  body.children[1].children[7].children[0].listeners.click({ stopPropagation() {} });
  const detailText = textOf(elements.get("fii-detail-modal"));

  assert.match(detailText, /High grade/);
  assert.match(detailText, /78,0%/);
  assert.match(detailText, /Maior CRI\/devedor/);
  assert.match(detailText, /12,0%/);
  assert.match(detailText, /Até 2026/);
  assert.match(detailText, /Não aplicável/);
});

test("ordenação por P/VP alterna maior desconto e maior preço", async () => {
  const { elements, sortButtons } = setup(defaultFetch);
  await flush();

  const body = elements.get("fii-analysis-body");
  assert.equal(body.children[0].children[0].children[0].textContent, "BTLG11");

  findSort(sortButtons, "p_vp").listeners.click();
  assert.equal(body.children[0].children[0].children[0].textContent, "PAP11");
  assert.equal(body.children[1].children[0].children[0].textContent, "BTLG11");
  assert.equal(body.children[2].children[0].children[0].textContent, "SEMDAD11");
});

test("filtros montam query sem perder preset e avisam ausência de resultado", async () => {
  const { elements, segmentCheckboxes, fetchCalls } = setup(defaultFetch);
  await flush();

  elements.get("fii-min-equity").value = "1000000000";
  elements.get("fii-max-vacancy").value = "10";
  elements.get("fii-leverage").value = "baixa";
  elements.get("fii-legacy-cri").value = "ate_2026";
  elements.get("fii-under-nav").checked = true;
  elements.get("fii-preset").value = "tijolo-com-desconto-ref-2026";
  segmentCheckboxes.find((item) => item.value === "tijolo").checked = true;

  elements.get("fii-filters").listeners.submit({ preventDefault() {} });
  await flush();

  const query = fetchCalls.at(-1).url;
  assert.match(query, /segment=tijolo/);
  assert.match(query, /min_equity_brl=1000000000/);
  assert.match(query, /max_vacancy_pct=10/);
  assert.match(query, /leverage=baixa/);
  assert.match(query, /legacy_cri=ate_2026/);
  assert.match(query, /under_nav_only=true/);
  assert.match(query, /preset=tijolo-com-desconto-ref-2026/);

  const emptyFetch = () => Promise.resolve({ ok: true, json: async () => payload([], "pronto") });
  const empty = setup(emptyFetch);
  await flush();
  empty.elements.get("fii-under-nav").checked = true;
  empty.elements.get("fii-filters").listeners.submit({ preventDefault() {} });
  await flush();
  assert.match(empty.elements.get("fii-message").textContent, /Nenhum FII atende aos filtros/);
});

test("preset exibe aviso ilustrativo e refresh usa POST com polling", async () => {
  const withPreset = () => Promise.resolve({
    ok: true,
    json: async () => payload(
      [sampleItems[0]],
      "pronto",
      {
        id: "tijolo-com-desconto-ref-2026",
        nome: "Tijolo com desconto — Ref. 2026",
        aviso: "Exemplo ilustrativo, não constitui recomendação de compra.",
      },
    ),
  });
  const presetSetup = setup(withPreset);
  await flush();
  assert.equal(presetSetup.elements.get("fii-preset-notice").hidden, false);
  assert.match(presetSetup.elements.get("fii-preset-notice").textContent, /não constitui recomendação de compra/);

  const { elements, fetchCalls, timers } = setup(defaultFetch);
  await flush();
  elements.get("fii-refresh").listeners.click();
  await flush();
  const refresh = fetchCalls.at(-1);
  assert.equal(refresh.url, "/api/v1/fiis/analysis/refresh");
  assert.equal(refresh.init.method, "POST");
  assert.match(elements.get("fii-status").textContent, /Atualizando: 3\/12 FIIs/);
  assert.equal(timers.length, 1);
  assert.equal(timers[0].delay, 3000);
});

test("salva, aplica, limpa e sobrescreve combinações sem usar innerHTML", async () => {
  const storage = new Map();
  const { elements, fetchCalls } = setup(defaultFetch, { storage });
  await flush();

  elements.get("fii-pref-name").value = "Padrão pessoal";
  elements.get("fii-under-nav").checked = true;
  elements.get("fii-save").listeners.click();
  await flush();

  assert.equal(fetchCalls.at(-1).url, "/api/v1/fiis/preferences");
  assert.equal(fetchCalls.at(-1).init.method, "PUT");
  const saved = JSON.parse(storage.get("fii-analysis-preferences"));
  assert.equal(saved.length, 1);
  assert.equal(saved[0].name, "Padrão pessoal");
  assert.equal(saved[0].filters.under_nav_only, true);
  assert.equal(elements.get("fii-pref-select").children.length, 2);

  elements.get("fii-pref-name").value = "Segunda";
  elements.get("fii-under-nav").checked = false;
  elements.get("fii-save").listeners.click();
  await flush();
  const overwritten = JSON.parse(storage.get("fii-analysis-preferences"));
  assert.equal(overwritten.length, 2);

  elements.get("fii-pref-select").value = "Padrão pessoal";
  elements.get("fii-pref-select").listeners.change();
  await flush();
  assert.match(fetchCalls.at(-1).url, /under_nav_only=true/);

  elements.get("fii-clear").listeners.click();
  await flush();
  assert.equal(fetchCalls.at(-1).url, "/api/v1/fiis/analysis");
  assert.equal(elements.get("fii-pref-select").children.length, 3);
});

test("aplicar combinação salva sincroniza os filtros visíveis e remove valores antigos", async () => {
  const preferences = [{
    name: "Tijolo com desconto",
    filters: {
      segment: ["tijolo", "galpoes"],
      min_equity_brl: 1000000000,
      max_vacancy_pct: 10,
      leverage: "baixa",
      under_nav_only: true,
    },
  }];
  const storage = new Map([["fii-analysis-preferences", JSON.stringify(preferences)]]);
  const { elements, segmentCheckboxes, fetchCalls } = setup(defaultFetch, { storage });
  await flush();

  elements.get("fii-min-volume").value = "500000";
  segmentCheckboxes.find((item) => item.value === "shoppings").checked = true;
  elements.get("fii-leverage").value = "sem";
  elements.get("fii-pref-select").value = "Tijolo com desconto";
  elements.get("fii-pref-select").listeners.change();
  await flush();

  assert.equal(segmentCheckboxes.find((item) => item.value === "tijolo").checked, true);
  assert.equal(segmentCheckboxes.find((item) => item.value === "galpoes").checked, true);
  assert.equal(segmentCheckboxes.find((item) => item.value === "shoppings").checked, false);
  assert.equal(elements.get("fii-min-equity").value, "1000000000");
  assert.equal(elements.get("fii-min-volume").value, "");
  assert.equal(elements.get("fii-max-vacancy").value, "10");
  assert.equal(elements.get("fii-leverage").value, "baixa");
  assert.equal(elements.get("fii-under-nav").checked, true);
  assert.match(fetchCalls.at(-1).url, /segment=tijolo/);
  assert.match(fetchCalls.at(-1).url, /segment=galpoes/);
  assert.match(fetchCalls.at(-1).url, /min_equity_brl=1000000000/);
  assert.doesNotMatch(fetchCalls.at(-1).url, /min_avg_daily_volume_brl/);
});
