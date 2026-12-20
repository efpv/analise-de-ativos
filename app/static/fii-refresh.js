(() => {
const submitButton = document.getElementById("fii-refresh-submit");
const scopeSelect = document.getElementById("fii-refresh-scope");
const fullCheckbox = document.getElementById("fii-refresh-full");
const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";
const statusText = document.getElementById("fii-refresh-status");
const messageText = document.getElementById("fii-refresh-message");
const progressBar = document.getElementById("fii-refresh-progress");
const summaryList = document.getElementById("fii-refresh-summary");
const failuresList = document.getElementById("fii-refresh-failures");

const POLL_INTERVAL_MS = 3000;
const ACTIVE_STATUSES = new Set(["enfileirado", "executando"]);
const SUMMARY_FIELDS = [
  ["encontrados", "Encontrados"],
  ["novos", "Novos"],
  ["processados_docs", "Documentos processados"],
  ["ignorados_duplicados", "Ignorados duplicados"],
  ["falhos", "Falhos"],
  ["revisao_necessaria", "Revisão necessária"],
  ["conflitos", "Conflitos"],
  ["downloads", "Downloads"],
];

let pollTimer = null;
let submitting = false;
let activeExecution = false;

function clearNode(node) {
  if (!node) return;
  if (typeof node.replaceChildren === "function") node.replaceChildren();
  else node.textContent = "";
}

function clip(text, limit) {
  const value = String(text === null || text === undefined ? "" : text).replace(/\s+/g, " ").trim();
  return value.length > limit ? `${value.slice(0, limit)}…` : value;
}

function formatDateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  try {
    return date.toLocaleString("pt-BR");
  } catch (error) {
    return String(value);
  }
}

function updateButtonState() {
  if (!submitButton) return;
  submitButton.disabled = submitting || activeExecution;
}

function setMessage(text) {
  if (messageText) messageText.textContent = text || "";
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
    loadCurrentExecution();
  }, POLL_INTERVAL_MS);
}

function renderSummary(contadores) {
  if (!summaryList) return;
  clearNode(summaryList);
  const counters = contadores && typeof contadores === "object" ? contadores : {};
  for (const [key, label] of SUMMARY_FIELDS) {
    const item = document.createElement("li");
    const value = Number(counters[key] || 0);
    item.textContent = `${label}: ${Number.isFinite(value) ? value : 0}`;
    summaryList.appendChild(item);
  }
}

function renderFailures(data) {
  if (!failuresList) return;
  clearNode(failuresList);
  const entries = [];
  if (data.erro_resumo) {
    entries.push(`Execução: ${clip(data.erro_resumo, 240)}`);
  }
  const resultados = Array.isArray(data.resultados_por_ticker) ? data.resultados_por_ticker : [];
  for (const resultado of resultados) {
    if (!resultado || typeof resultado !== "object") continue;
    const erros = Array.isArray(resultado.erros) ? resultado.erros : [];
    if (resultado.status !== "falha" && !erros.length) continue;
    const detail = erros.length ? erros.map((erro) => clip(erro, 160)).join(", ") : "falha";
    entries.push(`${resultado.ticker || "—"}: ${detail}`);
  }
  const fontes = data.fontes_status && typeof data.fontes_status === "object" ? data.fontes_status : {};
  for (const [nome, status] of Object.entries(fontes)) {
    if (!status || typeof status !== "object") continue;
    const falhas = Number(status.falhas || 0);
    if (falhas <= 0 && !status.indisponivel) continue;
    const motivo = status.motivo_sanitizado
      ? clip(status.motivo_sanitizado, 160)
      : falhas > 0 ? `${falhas} falha(s)` : "indisponível";
    entries.push(`${nome}: ${motivo}`);
  }
  for (const text of entries) {
    const item = document.createElement("li");
    item.textContent = text;
    failuresList.appendChild(item);
  }
}

function renderExecution(data) {
  activeExecution = ACTIVE_STATUSES.has(data.status);
  updateButtonState();

  if (statusText) {
    const parts = [];
    if (data.status) parts.push(`Status: ${data.status}`);
    if (data.modo) parts.push(`Modo: ${data.modo}`);
    if (data.escopo) parts.push(`Escopo: ${data.escopo}`);
    if (data.etapa_atual) parts.push(`Etapa: ${data.etapa_atual}`);
    if (data.ticker_atual) parts.push(`Ticker: ${data.ticker_atual}`);
    const total = Number(data.total_tickers || 0);
    const processados = Number(data.processados || 0);
    parts.push(`${processados} de ${total}`);
    if (data.iniciado_em) parts.push(`Última execução: ${formatDateTime(data.iniciado_em)}`);
    if (data.finalizado_em) parts.push(`Finalizada em ${formatDateTime(data.finalizado_em)}`);
    statusText.textContent = parts.join(" · ");
  }

  if (progressBar) {
    const total = Math.max(1, Number(data.total_tickers || 0));
    const processados = Math.max(0, Number(data.processados || 0));
    progressBar.max = total;
    progressBar.value = Math.min(processados, total);
    progressBar.hidden = false;
  }

  renderSummary(data.contadores);
  renderFailures(data);

  if (activeExecution) schedulePolling();
  else stopPolling();
}

function renderIdle() {
  activeExecution = false;
  stopPolling();
  updateButtonState();
  if (statusText) statusText.textContent = "Nenhuma execução de FIIs registrada.";
  if (progressBar) {
    progressBar.hidden = true;
    progressBar.max = 1;
    progressBar.value = 0;
  }
  renderSummary({});
  if (failuresList) clearNode(failuresList);
}

function loadErrorMessage(status) {
  if (status === 503) return "Atualização de FIIs indisponível no ambiente atual.";
  return "Não foi possível consultar a atualização de FIIs agora. Tente novamente.";
}

async function loadCurrentExecution() {
  try {
    const response = await fetch("/api/v1/fiis/execucoes/atual", {
      method: "GET",
      headers: { Accept: "application/json" },
    });
    if (!response || !response.ok) {
      stopPolling();
      setMessage(loadErrorMessage(response && response.status));
      return;
    }
    const data = await response.json();
    if (!data) {
      renderIdle();
      return;
    }
    setMessage("");
    renderExecution(data);
  } catch (error) {
    stopPolling();
    setMessage("Não foi possível consultar a atualização de FIIs agora. Tente novamente.");
  }
}

function submitErrorMessage(status) {
  if (status === 401) return "Sessão expirada. Entre novamente para atualizar a base.";
  if (status === 403) return "Proteção da sessão expirada. Atualize a página e tente novamente.";
  if (status === 409) return "Já existe uma atualização de FIIs em andamento.";
  if (status === 503) return "Atualização de FIIs indisponível no ambiente atual.";
  if (status === 400) return "Dados de atualização inválidos.";
  return "Não foi possível iniciar a atualização de FIIs agora. Tente novamente.";
}

async function submitRefresh() {
  if (submitting || activeExecution) return;
  const escopo = scopeSelect && scopeSelect.value ? String(scopeSelect.value) : "piloto";
  const modo = fullCheckbox && fullCheckbox.checked ? "completa" : "incremental";

  setMessage("");
  submitting = true;
  updateButtonState();
  if (statusText) statusText.textContent = "Solicitando atualização da base de FIIs...";

  const headers = {
    "Content-Type": "application/json",
    "X-CSRF-Token": csrfToken,
    Accept: "application/json",
  };

  try {
    const response = await fetch("/api/v1/fiis/refresh", {
      method: "POST",
      headers,
      body: JSON.stringify({ modo, escopo }),
    });
    if (!response || !response.ok) {
      submitting = false;
      updateButtonState();
      if (statusText) statusText.textContent = "";
      setMessage(submitErrorMessage(response && response.status));
      return;
    }
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    submitting = false;
    activeExecution = true;
    updateButtonState();
    if (statusText) {
      const runLabel = data && data.run_id ? ` (${data.run_id})` : "";
      statusText.textContent = `Atualização enfileirada${runLabel} · Modo: ${modo} · Escopo: ${escopo}`;
    }
    if (progressBar) {
      progressBar.hidden = false;
      progressBar.max = 1;
      progressBar.value = 0;
    }
    renderSummary({});
    if (failuresList) clearNode(failuresList);
    schedulePolling();
  } catch (error) {
    submitting = false;
    updateButtonState();
    if (statusText) statusText.textContent = "";
    setMessage("Não foi possível iniciar a atualização de FIIs agora. Tente novamente.");
  }
}

if (submitButton) submitButton.addEventListener("click", submitRefresh);
if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
  window.addEventListener("pagehide", stopPolling);
  window.addEventListener("beforeunload", stopPolling);
} else if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") stopPolling();
  });
}

loadCurrentExecution();
})();
