const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const staticDir = join(__dirname, "..", "static");
const templatesDir = join(__dirname, "..", "templates");
const script = readFileSync(join(staticDir, "fii-triage.js"), "utf8");
const template = readFileSync(join(templatesDir, "fii_triage.html"), "utf8");

const alzr11 = {
  ticker: "ALZR11",
  competencia: "2026-11",
  categoria: "hibrido",
  eligibility_flag: "2/6",
  p_vp: null,
  liquidez_diaria_media: null,
  passivo_sobre_ativo_pct: 18.0,
  alavancagem_liquida_pl_pct: 9.9023,
  cobertura_caixa_pct: 83.4118,
  reserva_sobre_rendimento: 0.1659,
  peso_maior_inquilino_pct: 14.0,
  receita_atipica_pct: 40.0,
  qtd_inquilinos: 10,
  resultado_caixa_cota: 0.0709,
  rendimento_distribuido_cota: 0.085,
  reserva_acumulada_cota: 0.0141,
  flag_concentracao: true,
  status_alavancagem: "amarelo",
  status_cobertura: "vermelho",
  status_reserva: "vermelho",
  status_geral: "vermelho",
  tem_alerta: true,
  campos_ausentes: ["p_vp", "liquidez_diaria_media"],
  avisos: ["Campos ausentes preservados como N/D: p_vp."],
  gerado_em: "2026-12-19T12:00:00+00:00",
};

const btlg11 = {
  ticker: "BTLG11",
  competencia: "2026-11",
  categoria: "tijolo",
  eligibility_flag: "5/6",
  p_vp: 0.88,
  liquidez_diaria_media: 4500000,
  passivo_sobre_ativo_pct: 5.0,
  alavancagem_liquida_pl_pct: 2.0,
  cobertura_caixa_pct: 112.5,
  reserva_sobre_rendimento: 1.4,
  peso_maior_inquilino_pct: 5.0,
  receita_atipica_pct: 30.0,
  qtd_inquilinos: 23,
  resultado_caixa_cota: 0.09,
  rendimento_distribuido_cota: 0.08,
  reserva_acumulada_cota: 0.112,
  flag_concentracao: false,
  status_alavancagem: "verde",
  status_cobertura: "verde",
  status_reserva: "verde",
  status_geral: "verde",
  tem_alerta: false,
  campos_ausentes: [],
  avisos: [],
  gerado_em: "2026-12-19T12:00:00+00:00",
};

function payload() {
  return { total: 2, itens: [alzr11, btlg11] };
}

function historyPayload() {
  return { ticker: "ALZR11", total: 1, itens: [alzr11] };
}

function makeElement() {
  return {
    textContent: "",
    className: "",
    colSpan: 0,
    children: [],
    listeners: {},
    attributes: {},
    dataset: {},
    open: false,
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
    showModal() {
      this.open = true;
    },
    close() {
      this.open = false;
    },
  };
}

function setup(fetchImpl) {
  const elements = new Map();
  for (const id of [
    "fii-triage-status",
    "fii-triage-message",
    "fii-triage-body",
    "fii-chip-desconto",
    "fii-chip-cobertura",
    "fii-chip-alerta",
    "fii-chip-limpar",
    "fii-triage-category",
    "fii-triage-modal",
  ]) {
    elements.set(id, makeElement());
  }

  const document = {
    getElementById: (id) => elements.get(id) || null,
    createElement: () => makeElement(),
  };

  const fetchCalls = [];
  const wrappedFetch = (url, init) => {
    fetchCalls.push({ url, init });
    return fetchImpl(url, init);
  };

  vm.runInNewContext(script, { document, Intl, fetch: wrappedFetch });

  return { elements, fetchCalls };
}

function defaultFetch(url) {
  if (String(url).includes("/historico")) {
    return Promise.resolve({ ok: true, json: async () => historyPayload() });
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

test("template e JS com ids, navegação, cache busting e sem innerHTML", () => {
  for (const id of [
    "fii-triage-status",
    "fii-triage-message",
    "fii-triage-body",
    "fii-chip-desconto",
    "fii-chip-cobertura",
    "fii-chip-alerta",
    "fii-chip-limpar",
    "fii-triage-modal",
  ]) {
    assert.ok(template.includes(`id="${id}"`), `ID ausente no template: ${id}`);
  }
  assert.match(template, /Triagem de Risco de FIIs/);
  assert.match(template, /href="\/fiis\/triagem"/);
  assert.match(template, /não constitui recomendação de compra/i);
  assert.match(template, /styles\.css\?v=24/);
  assert.match(template, /fii-triage\.js\?v=3/);
  assert.doesNotMatch(script, /innerHTML/);
});

test("renderiza colunas, N/D explícito e badges de risco", async () => {
  const { elements } = setup(defaultFetch);
  await flush();

  const body = elements.get("fii-triage-body");
  assert.equal(body.children.length, 2);

  const row = body.children[0];
  assert.equal(row.children.length, 12);
  const tickerLink = row.children[0].children[0];
  assert.equal(tickerLink.textContent, "ALZR11");
  assert.equal(tickerLink.href, "https://investidor10.com.br/fiis/alzr11/");
  assert.equal(tickerLink.target, "_blank");

  assert.equal(row.children[1].textContent, "hibrido");
  assert.equal(row.children[2].textContent, "2026-11");
  assert.equal(row.children[3].textContent, "N/D");
  assert.equal(row.children[4].textContent, "N/D");
  assert.equal(row.children[5].textContent, "18,0%");
  assert.equal(row.children[6].textContent, "9,9%");
  assert.match(row.children[7].textContent, /83,4%/);
  assert.equal(row.children[7].children[0].textContent, "Risco");
  assert.equal(row.children[7].children[0].className, "fii-risk fii-risk-vermelho");
  assert.match(row.children[7].attributes.title, /Resultado caixa vs\. distribuído/);
  assert.match(row.children[7].attributes.title, /Reserva restante/);
  assert.match(row.children[8].textContent, /14,0%/);
  assert.match(textOf(row.children[8]), /Concentração/);
  assert.equal(row.children[9].textContent, "2/6");
  assert.equal(row.children[10].children[0].textContent, "Risco");

  const verdeRow = body.children[1];
  assert.equal(verdeRow.children[7].children[0].textContent, "Verde");
  assert.equal(verdeRow.children[10].children[0].className, "fii-risk fii-risk-verde");
});

test("chips filtram por desconto, cobertura, alerta e limpar", async () => {
  const { elements } = setup(defaultFetch);
  await flush();

  const body = elements.get("fii-triage-body");
  const alerta = elements.get("fii-chip-alerta");
  const desconto = elements.get("fii-chip-desconto");
  const cobertura = elements.get("fii-chip-cobertura");
  const limpar = elements.get("fii-chip-limpar");

  alerta.listeners.click();
  assert.equal(body.children.length, 1);
  assert.equal(body.children[0].attributes["data-ticker"], "ALZR11");
  assert.equal(alerta.attributes["aria-pressed"], "true");

  alerta.listeners.click();
  assert.equal(body.children.length, 2);
  assert.equal(alerta.attributes["aria-pressed"], "false");

  desconto.listeners.click();
  assert.equal(body.children.length, 1);
  assert.equal(body.children[0].attributes["data-ticker"], "BTLG11");

  desconto.listeners.click();
  cobertura.listeners.click();
  assert.equal(body.children.length, 1);
  assert.equal(body.children[0].attributes["data-ticker"], "BTLG11");

  limpar.listeners.click();
  assert.equal(body.children.length, 2);
  assert.equal(cobertura.attributes["aria-pressed"], "false");
});

test("filtro de classe compõe com chips sem esconder N/D indevidamente", async () => {
  const { elements } = setup(defaultFetch);
  await flush();

  const body = elements.get("fii-triage-body");
  const category = elements.get("fii-triage-category");
  const alerta = elements.get("fii-chip-alerta");
  const cobertura = elements.get("fii-chip-cobertura");
  const limpar = elements.get("fii-chip-limpar");

  category.value = "tijolo";
  category.listeners.change();
  assert.equal(body.children.length, 1);
  assert.equal(body.children[0].attributes["data-ticker"], "BTLG11");

  alerta.listeners.click();
  assert.equal(body.children.length, 1);
  assert.match(textOf(body), /Nenhum FII atende aos filtros selecionados/);

  alerta.listeners.click();
  category.value = "hibrido";
  category.listeners.change();
  assert.equal(body.children.length, 1);
  assert.equal(body.children[0].attributes["data-ticker"], "ALZR11");

  cobertura.listeners.click();
  assert.equal(body.children.length, 1);
  assert.match(textOf(body), /Nenhum FII atende aos filtros selecionados/);

  limpar.listeners.click();
  assert.equal(category.value, "");
  assert.equal(body.children.length, 2);
});

test("histórico abre modal e exibe competência, avisos e campos ausentes", async () => {
  const { elements, fetchCalls } = setup(defaultFetch);
  await flush();

  const body = elements.get("fii-triage-body");
  const historyButton = body.children[0].children[11].children[0];
  historyButton.listeners.click();
  await flush();

  const modal = elements.get("fii-triage-modal");
  assert.equal(modal.open, true);
  const rendered = textOf(modal);
  assert.match(rendered, /Histórico de ALZR11/);
  assert.match(rendered, /2026-11/);
  assert.match(rendered, /Campos ausentes \(N\/D\): p_vp, liquidez_diaria_media/);
  assert.match(rendered, /Campos ausentes preservados como N\/D/);
  assert.ok(fetchCalls.some((call) => call.url === "/api/v1/fiis/ALZR11/historico"));
});

test("erro de carregamento exibe mensagem sanitizada", async () => {
  const { elements } = setup(() =>
    Promise.resolve({ ok: false, json: async () => ({ detail: "Não foi possível consultar a base de FIIs no momento." }) }),
  );
  await flush();

  assert.equal(elements.get("fii-triage-message").textContent, "Não foi possível consultar a base de FIIs no momento.");
  assert.equal(elements.get("fii-triage-body").children.length, 1);
  assert.match(textOf(elements.get("fii-triage-body")), /Nenhum snapshot de FII disponível/);
});
