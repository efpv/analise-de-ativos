const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const template = readFileSync(join(__dirname, "..", "templates", "cash_yield_update.html"), "utf8");
const script = readFileSync(join(__dirname, "..", "static", "fii-refresh.js"), "utf8");
const authScript = readFileSync(join(__dirname, "..", "static", "fii-auth.js"), "utf8");
const cashYieldScript = readFileSync(join(__dirname, "..", "static", "cash-yield.js"), "utf8");

const flush = () => new Promise((resolve) => setImmediate(resolve));

function element(tag = "div") {
  return {
    tagName: tag,
    textContent: "",
    value: "",
    checked: false,
    disabled: false,
    hidden: false,
    max: 1,
    valueProgress: 0,
    children: [],
    listeners: {},
    addEventListener(name, handler) {
      this.listeners[name] = handler;
    },
    appendChild(child) {
      this.children.push(child);
      return child;
    },
    replaceChildren(...children) {
      this.children = children;
    },
    click() {
      if (typeof this.listeners.click === "function") return this.listeners.click();
      return undefined;
    },
  };
}

function harness(fetchHandler) {
  const elements = new Map();
  for (const id of [
    "fii-refresh-submit",
    "fii-refresh-scope",
    "fii-refresh-full",
    "fii-refresh-status",
    "fii-refresh-message",
    "fii-refresh-progress",
    "fii-refresh-summary",
    "fii-refresh-failures",
  ]) {
    elements.set(id, element());
  }
  elements.get("fii-refresh-scope").value = "piloto";
  elements.get("fii-refresh-progress").hidden = true;

  const fetchCalls = [];
  const timers = new Map();
  let nextTimerId = 1;
  const windowListeners = {};
  const documentListeners = {};

  async function fetchSpy(url, options = {}) {
    fetchCalls.push({ url, options });
    return fetchHandler(url, options);
  }

  const document = {
    visibilityState: "visible",
    getElementById: (id) => elements.get(id) || null,
    querySelector: (selector) => selector === 'meta[name="csrf-token"]' ? { content: "csrf-test-token" } : null,
    createElement: (tag) => element(tag),
    addEventListener(name, handler) {
      documentListeners[name] = handler;
    },
  };
  const window = {
    addEventListener(name, handler) {
      windowListeners[name] = handler;
    },
  };

  function fakeSetTimeout(fn, delay) {
    const id = nextTimerId;
    nextTimerId += 1;
    timers.set(id, { id, fn, delay, cleared: false });
    return id;
  }
  function fakeClearTimeout(id) {
    const timer = timers.get(id);
    if (timer) timer.cleared = true;
  }

  vm.runInNewContext(script, {
    document,
    window,
    Intl,
    fetch: fetchSpy,
    setTimeout: fakeSetTimeout,
    clearTimeout: fakeClearTimeout,
    Promise,
    Object,
    Number,
    String,
    Array,
    JSON,
    Date,
    console,
  });

  return {
    elements,
    fetchCalls,
    timers,
    windowListeners,
    documentListeners,
    activeTimers() {
      return [...timers.values()].filter((timer) => !timer.cleared);
    },
    async fireTimer(delay = 3000) {
      const timer = [...timers.values()].reverse().find((t) => !t.cleared && t.delay === delay);
      assert.ok(timer, `timer de ${delay}ms não encontrado`);
      timer.cleared = true;
      timer.fn();
      await flush();
      await flush();
    },
  };
}

function response(status, payload) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async json() {
      return payload;
    },
  };
}

function executionPayload(overrides = {}) {
  return {
    run_id: "run-abc",
    status: "executando",
    modo: "incremental",
    escopo: "piloto",
    origem: "ui_gerarlista",
    etapa_atual: "extracao",
    ticker_atual: "BTLG11",
    total_tickers: 6,
    processados: 2,
    iniciado_em: "2026-12-19T12:00:00+00:00",
    atualizado_em: "2026-12-19T12:01:00+00:00",
    finalizado_em: null,
    duracao_ms: null,
    contadores: {
      encontrados: 6,
      novos: 3,
      processados_docs: 4,
      ignorados_duplicados: 1,
      falhos: 1,
      revisao_necessaria: 1,
      conflitos: 1,
      downloads: 5,
    },
    fontes_status: {
      cvm_inf_mensal: { ok: 1, falhas: 0, indisponivel: false, motivo_sanitizado: null },
      fundosnet: {
        ok: 0,
        falhas: 1,
        indisponivel: true,
        motivo_sanitizado: "fonte_bloqueada_sem_contorno",
      },
    },
    resultados_por_ticker: [
      {
        ticker: "BTLG11",
        status: "parcial",
        erros: ["http_404"],
        avisos: [],
        duracao_ms: 10,
      },
    ],
    erro_resumo: null,
    ...overrides,
  };
}

test("template contém seção aditiva, controles, segurança e cache busting", () => {
  assert.match(template, /data-section="fii-refresh"/);
  assert.match(template, /Atualizar base de FIIs/);
  assert.match(template, /id="fii-refresh-scope"/);
  assert.match(template, /<option value="piloto">Piloto \(6 FIIs\)<\/option>/);
  assert.match(template, /<option value="universo">Universo configurado<\/option>/);
  assert.match(template, /id="fii-refresh-full"[^>]*type="checkbox"/);
  assert.match(template, /Carga completa/);
  assert.doesNotMatch(template, /fii-refresh-token|Token de operador/);
  assert.match(template, /meta name="csrf-token"/);
  assert.match(template, /id="fii-refresh-status"[^>]*role="status"[^>]*aria-live="polite"/);
  assert.match(template, /id="fii-refresh-message"[^>]*role="alert"/);
  assert.match(template, /<script src="\/static\/fii-refresh\.js\?v=4" defer><\/script>/);
  assert.match(template, /<script src="\/static\/fii-auth\.js\?v=2" defer><\/script>/);
  assert.match(template, /<script src="\/static\/cash-yield\.js\?v=14" defer><\/script>/);
  assert.match(template, /styles\.css\?v=24/);

  // Controles existentes de cash-yield preservados.
  assert.match(template, /id="cash-yield-refresh"/);
  assert.match(template, /id="cash-yield-refresh-pilot"/);
  assert.match(template, /id="cash-yield-status"/);
  assert.match(template, /id="cash-yield-message"/);
  assert.match(template, /Gerar lista/);
  assert.match(template, /Gerar piloto/);

  assert.match(template, /id="fii-auth-logout"/);
  assert.doesNotMatch(script, /localStorage|sessionStorage|document\.cookie|X-Operator-Token/);
  assert.doesNotMatch(script, /\/api\/v1\/fiis\/refresh\?/);
  assert.match(script, /POLL_INTERVAL_MS\s*=\s*3000/);
  assert.match(script, /X-CSRF-Token/);
  assert.match(script, /\/api\/v1\/fiis\/execucoes\/atual/);
});

test("scripts da página podem coexistir como scripts clássicos", () => {
  assert.doesNotThrow(() => new vm.Script([cashYieldScript, authScript, script].join("\n")));
});

test("ao abrir recupera execução ativa, mostra progresso e faz polling até estado terminal", async () => {
  let current = executionPayload();
  const h = harness((url) => {
    assert.equal(url, "/api/v1/fiis/execucoes/atual");
    return Promise.resolve(response(200, current));
  });
  await flush();
  await flush();

  assert.equal(h.fetchCalls.length, 1);
  assert.equal(h.fetchCalls[0].options.method, "GET");
  assert.equal(h.elements.get("fii-refresh-submit").disabled, true);

  const status = h.elements.get("fii-refresh-status").textContent;
  assert.match(status, /Status: executando/);
  assert.match(status, /Etapa: extracao/);
  assert.match(status, /2 de 6/);
  assert.match(status, /Última execução:/);

  const summary = h.elements.get("fii-refresh-summary").children.map((li) => li.textContent);
  assert.ok(summary.includes("Encontrados: 6"));
  assert.ok(summary.includes("Documentos processados: 4"));
  assert.ok(summary.includes("Ignorados duplicados: 1"));
  assert.ok(summary.includes("Revisão necessária: 1"));

  const failures = h.elements.get("fii-refresh-failures").children.map((li) => li.textContent);
  assert.ok(failures.some((text) => text.includes("BTLG11") && text.includes("http_404")));
  assert.ok(
    failures.some(
      (text) => text.includes("fundosnet") && text.includes("fonte_bloqueada_sem_contorno"),
    ),
  );

  const progress = h.elements.get("fii-refresh-progress");
  assert.equal(progress.hidden, false);
  assert.equal(progress.max, 6);
  assert.equal(progress.value, 2);

  assert.equal(h.activeTimers().length, 1);
  assert.equal(h.activeTimers()[0].delay, 3000);

  current = executionPayload({
    status: "concluido_parcial",
    processados: 6,
    etapa_atual: "finalizado",
    finalizado_em: "2026-12-19T12:02:00+00:00",
  });
  await h.fireTimer(3000);
  await flush();

  assert.equal(h.fetchCalls.length, 2);
  assert.equal(h.elements.get("fii-refresh-submit").disabled, false);
  assert.match(h.elements.get("fii-refresh-status").textContent, /Status: concluido_parcial/);
  assert.match(h.elements.get("fii-refresh-status").textContent, /6 de 6/);
  assert.equal(h.activeTimers().length, 0);
});

test("execução nula mostra estado vazio e mantém botão habilitado", async () => {
  const h = harness(() => Promise.resolve(response(200, null)));
  await flush();
  await flush();

  assert.equal(h.elements.get("fii-refresh-submit").disabled, false);
  assert.equal(
    h.elements.get("fii-refresh-status").textContent,
    "Nenhuma execução de FIIs registrada.",
  );
  assert.equal(h.elements.get("fii-refresh-progress").hidden, true);
  assert.equal(h.activeTimers().length, 0);
});

test("recuperação após reload exibe resultado terminal e falhas sanitizadas", async () => {
  const h = harness(() =>
    Promise.resolve(
      response(
        200,
        executionPayload({
          status: "falha",
          processados: 0,
          total_tickers: 1,
          erro_resumo: "erro_configuracao",
          finalizado_em: "2026-12-19T12:03:00+00:00",
          resultados_por_ticker: [
            { ticker: "BTLG11", status: "falha", erros: ["http_404"], duracao_ms: 5 },
          ],
          fontes_status: {
            cvm_inf_mensal: {
              ok: 0,
              falhas: 1,
              indisponivel: true,
              motivo_sanitizado: "cvm_schema_inesperado",
            },
          },
        }),
      ),
    ),
  );
  await flush();
  await flush();

  const status = h.elements.get("fii-refresh-status").textContent;
  assert.match(status, /Status: falha/);
  assert.match(status, /0 de 1/);
  assert.match(status, /Finalizada em/);
  assert.equal(h.elements.get("fii-refresh-submit").disabled, false);
  const failures = h.elements.get("fii-refresh-failures").children.map((li) => li.textContent);
  assert.ok(failures.includes("Execução: erro_configuracao"));
  assert.ok(failures.includes("BTLG11: http_404"));
  assert.ok(failures.includes("cvm_inf_mensal: cvm_schema_inesperado"));
  assert.equal(h.activeTimers().length, 0);
});

test("submit usa sessão e proteção CSRF, respeita escopo/carga completa e inicia polling", async () => {
  let postStatus = 202;
  const h = harness((url, options) => {
    if (url === "/api/v1/fiis/execucoes/atual") {
      return Promise.resolve(response(200, null));
    }
    if (url === "/api/v1/fiis/refresh") {
      assert.equal(options.method, "POST");
      return Promise.resolve(response(postStatus, postStatus === 202 ? {
        run_id: "run-xyz",
        status: "enfileirado",
        modo: "completa",
        escopo: "universo",
      } : { detail: "erro" }));
    }
    throw new Error(`URL inesperada: ${url}`);
  });
  await flush();
  await flush();

  h.elements.get("fii-refresh-scope").value = "universo";
  h.elements.get("fii-refresh-full").checked = true;
  h.elements.get("fii-refresh-submit").click();
  await flush();
  await flush();

  const post = h.fetchCalls.find((call) => call.options.method === "POST");
  assert.ok(post);
  assert.equal(post.url, "/api/v1/fiis/refresh");
  assert.equal(post.options.headers["X-CSRF-Token"], "csrf-test-token");
  assert.deepEqual(JSON.parse(post.options.body), { modo: "completa", escopo: "universo" });
  assert.equal(h.elements.get("fii-refresh-submit").disabled, true);
  assert.match(h.elements.get("fii-refresh-status").textContent, /Atualização enfileirada/);
  assert.match(h.elements.get("fii-refresh-status").textContent, /run-xyz/);
  assert.equal(h.elements.get("fii-refresh-progress").hidden, false);
  assert.equal(h.activeTimers().length, 1);
  assert.equal(h.activeTimers()[0].delay, 3000);

  postStatus = 202;
});

test("submit informa imediatamente que a solicitação está em andamento", async () => {
  let resolvePost;
  const h = harness((url) => {
    if (url === "/api/v1/fiis/execucoes/atual") {
      return Promise.resolve(response(200, null));
    }
    return new Promise((resolve) => {
      resolvePost = resolve;
    });
  });
  await flush();
  await flush();

  h.elements.get("fii-refresh-submit").click();
  assert.equal(h.elements.get("fii-refresh-submit").disabled, true);
  assert.equal(
    h.elements.get("fii-refresh-status").textContent,
    "Solicitando atualização da base de FIIs...",
  );

  resolvePost(response(202, { run_id: "run-xyz" }));
  await flush();
  await flush();
  assert.match(h.elements.get("fii-refresh-status").textContent, /Atualização enfileirada/);
});

test("mensagens de erro 401/409/503 são exatas e reabilitam o botão", async () => {
  const cases = [
    [401, "Sessão expirada. Entre novamente para atualizar a base."],
    [409, "Já existe uma atualização de FIIs em andamento."],
    [503, "Atualização de FIIs indisponível no ambiente atual."],
  ];
  for (const [statusCode, expected] of cases) {
    const h = harness((url) => {
      if (url === "/api/v1/fiis/execucoes/atual") {
        return Promise.resolve(response(200, null));
      }
      return Promise.resolve(response(statusCode, { detail: "detalhe interno" }));
    });
    await flush();
    await flush();
    h.elements.get("fii-refresh-submit").click();
    await flush();
    await flush();

    assert.equal(h.elements.get("fii-refresh-message").textContent, expected);
    assert.equal(h.elements.get("fii-refresh-submit").disabled, false);
    assert.equal(h.activeTimers().length, 0);
  }
});

test("erro 503 na consulta inicial exibe mensagem e não agenda polling", async () => {
  const h = harness(() => Promise.resolve(response(503, { detail: "x" })));
  await flush();
  await flush();
  assert.equal(
    h.elements.get("fii-refresh-message").textContent,
    "Atualização de FIIs indisponível no ambiente atual.",
  );
  assert.equal(h.elements.get("fii-refresh-submit").disabled, false);
  assert.equal(h.activeTimers().length, 0);
});

test("pagehide interrompe polling de execução ativa", async () => {
  const h = harness(() => Promise.resolve(response(200, executionPayload())));
  await flush();
  await flush();
  assert.equal(h.activeTimers().length, 1);
  assert.equal(typeof h.windowListeners.pagehide, "function");
  h.windowListeners.pagehide();
  assert.equal(h.activeTimers().length, 0);
});
