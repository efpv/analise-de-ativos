# SPEC de Implementação — Pipeline de Dados de FIIs (CVM + Fundos.NET/RI + Mercado → Firestore)

**Versão:** 1.0  
**Data:** 2026-12-20
**Status:** F0 qualificada; adaptadores gratuitos BRAPI/Bolsai implementados com limites explícitos. Bolsai requer chave do operador; Yahoo permanece excluído sem autorização expressa.
**Documentos de origem:**
- PRD: [`docs/PRD-pipeline-fiis.md`](PRD-pipeline-fiis.md) (v1.0)
- Triagem e alertas de risco: [`docs/spec_triagem_e_alertas_de_fiis.md`](spec_triagem_e_alertas_de_fiis.md)
- Pedido original: [`docs/tarefa.md`](tarefa.md)
- Referência arquitetural existente: [`docs/SPEC-implementacao-pipeline-mercado.md`](SPEC-implementacao-pipeline-mercado.md) (v1.0)
- Persistência atual: [`docs/configuracao-firestore.md`](configuracao-firestore.md)

> Esta SPEC define **como implementar** o pipeline descrito no PRD de FIIs dentro do repositório `analise-de-ativos`. Onde houver divergência de produto, prevalece o PRD; onde houver contrato de módulo, schema, endpoint, segurança, testes ou operação, prevalece esta SPEC. Todos os identificadores `RF-xx` e `RNF-xx` referenciam o PRD.

**Como usar:** execute na ordem de §9 (`F0 → F4`). Cada fase define arquivos, contratos e gates de verificação. Não avance para produção em `F1`/`F2` sem concluir a matriz de qualificação de `F0`.

---

## 1. Escopo e invariantes

### 1.1 Entrega

1. Pacote de ingestão de FIIs em `src/fii/` (reutilizando utilitários de `src/utils/` e `src/storage/`), capaz de rodar localmente via CLI (`python -m src.fii.cli`) e sob demanda pela aplicação.
2. Persistência idempotente no Firestore para cadastro (`fiis`), séries mensais por fonte (`fii_indicadores_mensais`), documentos/evidências (`fii_relatorios_gerenciais`), controle de execuções (`fii_execucoes`) e projeção de leitura consolidada compatível com a triagem (`fii_snapshots`).
3. Serviço de coordenação assíncrona em `app/services/fii_refresh_service.py` com trava de execução simultânea (local + Firestore) e suporte a backend de execução em background thread (local) ou disparo sob demanda de Cloud Run Job (nuvem).
4. Endpoints aditivos em `/api/v1/fiis/*` (leitura sem chamadas externas + disparo manual autenticado `202 Accepted`).
5. Seção aditiva **Atualizar base de FIIs** na página `/gerarlista` (`app/templates/cash_yield_update.html` + `app/static/fii-refresh.js`), com progresso, histórico da última execução e recuperação após reload.

### 1.2 Fora do escopo (v1)

Conforme PRD §5.2:
- Cloud Scheduler, cron, GitHub Actions agendado ou qualquer execução automática.
- Recomendações automáticas de compra, venda ou alocação.
- OCR de PDFs escaneados, parsing de tabelas complexas sem revisão ou uso obrigatório de LLM/serviço pago.
- Scraping autenticado, contorno de CAPTCHA, paywall ou endpoints privados.
- Republicação ou armazenamento permanente do arquivo PDF bruto.
- Alteração ou reescrita do pipeline existente de ações (`src/pipelines/market_pipeline.py`) ou dos endpoints existentes.
- Interface completa de triagem de FIIs (coberta por evolução futura que consumirá `fii_snapshots` e `/api/v1/fiis/*`).

### 1.3 Invariantes obrigatórias

1. **Não regressão:** nenhum endpoint, schema, teste ou serviço existente muda de contrato. Serviços de nível de módulo e helpers `_calculate()`/`_response()` em `app/api/routes.py` permanecem intactos.
2. **Direção de dependências:** `src/` **nunca** importa `app/`. Em `app/`, apenas `app/api/routes.py` e `app/services/fii_refresh_service.py` importam `src.fii.config`, `src.fii.repository`, `src.fii.models` e (via runner explícito) `src.fii.pipeline.run`.
3. **Ausência ≠ zero:** nenhum campo ausente, ambíguo ou não publicado é convertido para `0`, `0.0` ou inferido por contexto (`RF-09`).
4. **Proveniência obrigatória:** todo valor persistido registra `fonte` e `coletado_em`; todo campo extraído de PDF registra `pagina`, `trecho_evidencia`, `metodo_extracao`, `confianca` e `estado_validacao` (`RF-08`, `RNF-08`).
5. **Conflito explícito:** valores divergentes para mesma `(ticker, competencia, campo, fonte)` ou entre fontes distintas **nunca** são fundidos nem sobrescritos silenciosamente (`RF-10`, `RNF-03`).
6. **Idempotência:** toda escrita no Firestore usa `merge=True` via `BatchedWriter` (≤ 500 operações) e chaves determinísticas.
7. **Sem I/O externo na leitura:** nenhum `GET /api/v1/fiis/*` chama CVM, Fundos.NET, RI ou APIs de mercado (`RNF-09`).
8. **Área de operações autenticada:** `/gerarlista` e suas ações de escrita exigem sessão de conta única, cadastrada uma vez e persistida como hash no Firestore; cadastro adicional é recusado. `FII_OPERATOR_TOKEN` é somente uma compatibilidade transitória para clientes antigos.
9. **Zero segredo exposto:** logs, erros, URLs e respostas HTTP nunca contêm senhas, sessões, tokens CSRF, `FII_OPERATOR_TOKEN`, `BRAPI_API_KEY`, cabeçalhos `Authorization`, URLs autenticadas ou corpos brutos de resposta (`RNF-04`, `RNF-06`).
10. **Dry-run hermético:** `--dry-run` / `dry_run=True` não cria cliente Firestore e não exige ADC.

---

## 2. Decisões de arquitetura

| # | Decisão | Justificativa |
|---|---|---|
| D1 | Novo subpacote `src/fii/` separado de `src/extractors/` e `src/pipelines/` de ações | Isola domínio, dependências (ex.: `pdfplumber`/`pypdf`) e evolução sem tocar o pipeline de ações estável. |
| D2 | Reutilizar `src/storage/firestore_client.py`, `src/storage/batch_writer.py`, `src/utils/logging.py`, `src/utils/dates.py`, `src/transformers/ticker.py` e `src/transformers/proventos.py` | Evita duplicação de infraestrutura já testada (ADC, `merge=True`, ≤ 500 ops, JSON logging, `UTC-03:00`, normalização de ticker e parsing BRL/data). |
| D3 | Criar `src/fii/http_client.py` (usando `httpx`) com suporte a `Retry-After`, rate limit por host e cap de payload | `src/utils/retry.py` existente não lê `Retry-After` nem aplica rate limit por domínio (`RNF-02`). Manter `src/utils/retry.py` inalterado preserva testes existentes. |
| D4 | Fontes gratuitas de mercado habilitadas por padrão: BRAPI para HGLG11/MXRF11 e Bolsai para dados atuais quando `FII_BOLSAI_API_KEY` estiver configurada. Yahoo e OkaneBox permanecem desabilitados. | BRAPI oferece indicadores sem chave para dois tickers; Bolsai documenta plano grátis com 200 chamadas/dia e requer chave. Histórico diário de preço/liquidez não é gratuito; `liquidez_diaria_media` fica ausente. |
| D5 | **Resolução da decisão pendente #6 do PRD:** `fii_indicadores_mensais` é a **fonte de verdade**. `fii_snapshots` (previsto em `spec_triagem_e_alertas_de_fiis.md`) é uma **projeção materializada** derivada de `fii_indicadores_mensais` + regras de precedência explícitas, com mapa de proveniência (`fontes_por_campo`). | Elimina duas fontes de verdade sem bloquear o contrato esperado pelo PRD de triagem. |
| D6 | Chaves de `fii_indicadores_mensais` incluem `fonte` (`{ticker}_{YYYY}_{MM}_{fonte_slug}`) | Permite coexistência de dados CVM, relatório gerencial e provedores de mercado para a mesma competência sem sobrescrita silenciosa (`RF-09`, `RF-10`). |
| D7 | PDFs são baixados em memória ou arquivo temporário (`tempfile.TemporaryFile`) com limite de tamanho (`FII_MAX_PDF_MB`), validados por magic bytes (`%PDF-`) + SHA-256, e **descartados** após extração | Atende PRD §6.3 e §7.3 (não republicar PDF, manter apenas URL oficial, hash, metadados e evidências mínimas). |
| D8 | Texto bruto completo do PDF **não** é persistido por padrão (`FII_STORE_FULL_TEXT=false`) — resolução padrão da decisão pendente #4 do PRD | Controla custo/armazenamento no Firestore (limite de 1 MiB/documento) e minimiza retenção de conteúdo de terceiros. Apenas metadados, `trecho_evidencia` por campo e resumo factual curto são persistidos. |
| D9 | Limiar de confiança e revisão (decisão pendente #5 do PRD): `confianca >= 0.85` → `extraido_auto`; `0.50 <= confianca < 0.85` ou divergência → `revisao_necessaria`; ausência/ambiguidade → `ausente` (`valor=None`, `revisao_necessaria`) | Separa claramente valor auditável de dado que precisa revisão humana; projeção `fii_snapshots` ignora valores com `estado_validacao == "rejeitado"` e marca flags quando usa campo `revisao_necessaria`. |
| D10 | Trava de execução distribuída via documento `fii_execucoes/lock` criado com transação Firestore (`create` / `STALE_RUN_TIMEOUT`) + `threading.Lock` local | Evita dois disparos simultâneos mesmo em múltiplas instâncias Cloud Run (`RF-17`). |
| D11 | Área de operações com conta única no Firestore; senha armazenada com scrypt e sessão assinada em cookie `HttpOnly`, expirada em 12 horas e protegida contra CSRF. O primeiro cadastro cria o documento `fii_autenticacao/owner`; cadastros seguintes são recusados. | Permite login de usuário/senha no MVP sem credenciais em HTML/URL; a criação é atômica no Firestore. `FII_OPERATOR_TOKEN` segue apenas como compatibilidade transitória. |
| D12 | Execução assíncrona selecionada por `FII_RUNNER_BACKEND` (`thread` local/dev ou `cloud_run_job` para nuvem). Sem agendamento automático. | Mantém o HTTP curto (`202 Accepted`, `RF-18`) e evita depender de CPU sempre ativa (`--no-cpu-throttling`) em produção. |
| D13 | Universo CVM (`FII_CVM_CADASTRO_URL`) complementado por seed local opcional (`data/ativos_b3.json`, onde já existem **325** entradas `type == "FII"`, incluindo os 6 tickers do piloto e `ALZR11`) | Permite execução offline/piloto determinístico mesmo antes de F0 fixar URLs definitivas da CVM. |
| D14 | Histórico inicial padrão = 1 competência recente de relatório por fundo (`FII_MAX_REPORTS_PER_TICKER=1`) + últimos 12 meses de informes estruturados quando disponíveis (`FII_HISTORY_MONTHS=12`) — proposta inicial para decisão pendente #3 do PRD | Contém custo, tempo e rate limit no piloto; configurável sem alterar código (`RF-14`). |
| D15 | Arquivo estático dedicado `app/static/fii-refresh.js` em vez de inflar `cash-yield.js` | Reduz acoplamento e risco de regressão na UI existente de cash-yield. Atualizar `?v=` no template Jinja ao alterar. |

---

## 3. Configuração

`app/core/config.py` recebe apenas configurações estritamente opcionais da camada web (`FII_OPERATOR_TOKEN` legado, `FII_RUNNER_BACKEND`, `FII_CLOUD_RUN_JOB_NAME`, `FII_CLOUD_RUN_REGION`); o login de usuário único persiste no Firestore por meio de `FiiRepository`.

### 3.1 Variáveis de ambiente

| Variável | Tipo | Default | Validação / uso |
|---|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | str | vazio | 1ª opção de projeto Firestore. |
| `FIRESTORE_PROJECT` | str | vazio | 2ª opção; fallback ADC quando `resolve_adc_project=True`. |
| `FIRESTORE_DATABASE` | str | `(default)` | Banco Firestore (modo Native). |
| `FII_FIRESTORE_PREFIX` | str | vazio | Prefixo das coleções FII; se vazio, usa `FIRESTORE_PREFIX`. |
| `FIRESTORE_PREFIX` | str | vazio | Fallback legado do prefixo. |
| `FII_PILOT_TICKERS` | csv | `BTLG11,HGLG11,XPML11,KNRI11,TRXF11,MXRF11` | Lista do piloto (PRD §3.2). |
| `FII_UNIVERSE_SOURCE` | enum | `piloto` | `piloto`, `cvm`, `catalogo`, `arquivo`. |
| `FII_TICKERS_FILE` | path | vazio | `.json` (strings ou objetos `{ticker}`) ou `.txt` (1/linha). |
| `FII_CATALOG_PATH` | path | `data/ativos_b3.json` | Usado quando `FII_UNIVERSE_SOURCE=catalogo` (filtra `type == "FII"`). |
| `FII_OFFICIAL_URLS_FILE` | path | vazio | JSON mapeando `ticker -> {categoria?, urls_relatorios: [...], cnpj?}` (PRD §6.3). |
| `FII_CVM_CADASTRO_URL` | url | vazio | URL opcional do cadastro público CVM. |
| `FII_CVM_INF_MENSAL_URL` | url | ZIP público do ano corrente | URL CVM de informe mensal; valor vazio usa o arquivo anual corrente. |
| `FII_FUNDOSNET_URL` | url | endpoint público | Busca de relatórios gerenciais; valor vazio usa Fundos.NET público. |
| `FII_MARKET_PROVIDERS` | csv | `brapi,bolsai` | Subconjunto de `brapi,bolsai`; `off` desativa todos. |
| `FII_BOLSAI_API_KEY` | secret | vazio | Chave do plano gratuito Bolsai; requerida para o endpoint atual de FIIs. Nunca logar ou expor em URL. |
| `FII_MAX_REPORTS_PER_TICKER` | int | `1` | `1..12`. Limite de PDFs novos baixados por ticker em uma execução. |
| `FII_MAX_DOWNLOADS_PER_RUN` | int | `20` | `1..200`. Teto global de downloads de PDF por execução. |
| `FII_HISTORY_MONTHS` | int | `12` | `1..60`. Janela de informes mensais buscados em carga completa. |
| `FII_MAX_PDF_MB` | int | `25` | `1..50`. Tamanho máximo aceito por PDF. |
| `FII_HTTP_TIMEOUT_SECONDS` | float | `15.0` | `> 0`. Timeout por requisição HTTP. |
| `FII_RATE_LIMIT_RPS` | float | `0.5` | `> 0`. Máximo de requisições/segundo por host. |
| `FII_MAX_RETRIES` | int | `3` | `>= 0`. Inclui a tentativa inicial? **Não**: `max_retries=3` → até 4 tentativas (documentado em `http_client.py`). |
| `FII_MAX_RETRY_AFTER_SECONDS` | float | `60.0` | `> 0`. Teto de espera ao honrar header `Retry-After`. |
| `FII_RETRY_BACKOFF` | float | `1.5` | `> 0`. Base do backoff exponencial em segundos. |
| `FII_WORKERS` | int | `2` | `1..4`. Concorrência entre tickers (conservadora para não gerar bloqueio). |
| `FII_BATCH_SIZE` | int | `500` | `1..500`. Acima de 500 reduz para 500 com aviso. |
| `FII_RUN_TIMEOUT_SECONDS` | int | `900` | `60..3600`. Limite de duração da execução (`RNF-10`). |
| `FII_STALE_RUN_SECONDS` | int | `1200` | `> FII_RUN_TIMEOUT_SECONDS`. Idade após a qual um lock travado pode ser assumido. |
| `FII_OPERATOR_TOKEN` | secret | vazio | Opcional e legado; UI usa sessão de usuário/senha. Nunca logar. |
| `FII_RUNNER_BACKEND` | enum | `thread` | `thread` (local/dev) ou `cloud_run_job` (nuvem). |
| `FII_CLOUD_RUN_JOB_NAME` | str | vazio | Obrigatório quando `FII_RUNNER_BACKEND=cloud_run_job`. |
| `FII_CLOUD_RUN_REGION` | str | vazio | Obrigatório quando `FII_RUNNER_BACKEND=cloud_run_job`. |
| `FII_STORE_FULL_TEXT` | bool | `false` | Se `true`, não recomendado no Firestore; mantém truncado ou desativado. |
| `FII_LOCAL_DRY_FIXTURES_DIR` | path | vazio | Opcional em dev/testes para simular fontes sem rede. |

### 3.2 Contrato de `src/fii/config.py`

```python
from dataclasses import dataclass
from typing import Literal, Mapping

UniverseSource = Literal["piloto", "cvm", "catalogo", "arquivo"]
RunnerBackend = Literal["thread", "cloud_run_job"]

class FiiConfigurationError(ValueError):
    """Configuração inválida; CLI converte em exit code 2."""

@dataclass(frozen=True)
class FiiSettings:
    pilot_tickers: tuple[str, ...]
    universe_source: UniverseSource
    tickers_file: str
    catalog_path: str
    official_urls_file: str
    cvm_cadastro_url: str
    cvm_inf_mensal_url: str
    fundosnet_url: str
    market_providers: tuple[str, ...]
    max_reports_per_ticker: int
    max_downloads_per_run: int
    history_months: int
    max_pdf_mb: int
    http_timeout_seconds: float
    rate_limit_rps: float
    max_retries: int
    max_retry_after_seconds: float
    retry_backoff: float
    workers: int
    batch_size: int
    run_timeout_seconds: int
    stale_run_seconds: int
    google_cloud_project: str
    firestore_database: str
    collection_prefix: str
    operator_token: str
    runner_backend: RunnerBackend
    cloud_run_job_name: str
    cloud_run_region: str
    store_full_text: bool

def load_fii_settings(
    *,
    env: Mapping[str, str] | None = None,
    resolve_adc_project: bool = True,
) -> FiiSettings: ...

def fii_collection_name(settings: FiiSettings, name: str) -> str: ...
```

Regras:
1. Reutiliza `normalize_ticker` de `src/transformers/ticker.py` (regex `[A-Z0-9]{4}[0-9]{1,2}[A-Z]?F?`).
2. `market_providers`: aceita somente valores em `{"brapi", "yahoo", "bolsai", "okanebox"}`; provedor desconhecido → `FiiConfigurationError`.
3. Se `runner_backend == "cloud_run_job"`, exigir `cloud_run_job_name` e `cloud_run_region`.
4. `fii_collection_name(settings, "fiis")` → `f"{settings.collection_prefix}fiis"`.
5. `FII_OPERATOR_TOKEN`, `cvm_*_url` e `fundosnet_url` nunca são emitidos em logs ou exceções públicas.

---

## 4. Modelo de dados (Firestore)

### 4.1 Tipos e enums (`src/fii/models.py`)

```python
CategoriaFii = Literal["tijolo", "papel", "hibrido", "outro", "desconhecido"]
ValidationState = Literal["extraido_auto", "validado_manual", "revisao_necessaria", "ausente", "rejeitado"]
DocumentStatus = Literal["descoberto", "baixado", "processado", "ignorado_duplicado", "falha_download", "falha_parse", "revisao_necessaria"]
RunStatus = Literal["enfileirado", "executando", "concluido", "concluido_parcial", "falha", "erro_configuracao"]
RunMode = Literal["incremental", "completa"]
RunScope = Literal["piloto", "universo"]
```

Estrutura de **valor rastreável** (`FieldObservation`, usada em `indicadores_mensais` e `relatorios_gerenciais`):

```python
class FieldObservation(TypedDict):
    valor: float | int | str | list | None          # valor normalizado; None se ausente/ambíguo
    valor_reportado: str | None                     # representação original da fonte/PDF
    unidade: str | None                             # "BRL", "BRL/cota", "%", "unidades", "anos", etc.
    competencia: str | None                         # "YYYY-MM" quando aplicável
    fonte: str                                      # ex.: "cvm_inf_mensal", "ri_pdf", "brapi"
    coletado_em: str                                # ISO 8601 UTC
    metodologia: str | None                         # ex.: "dy_12m_dividendo_sobre_cotacao_fechamento"
    pagina: int | None                              # 1-based (obrigatório quando extraído de PDF)
    trecho_evidencia: str | None                    # até 280 chars literais do trecho de origem
    metodo_extracao: str                            # "api_json", "cvm_csv", "pdf_regex_v1", "derivado", "manual"
    confianca: float | None                         # 0.0..1.0; None para ausente
    estado_validacao: ValidationState
    inputs_derivacao: list[str] | None              # obrigatório quando metodo_extracao == "derivado"
```

Regra de auditoria (`O3` / `RF-08`):
- Se `fonte` começa com `"pdf:"` ou `metodo_extracao.startswith("pdf_")` e `valor is not None`: **`pagina` (int >= 1) e `trecho_evidencia` (string não vazia) são obrigatórios**. O validador do pipeline rejeita o campo (convertendo para `valor=None`, `estado_validacao="revisao_necessaria"`) caso falte evidência.

### 4.2 Coleção `fiis/{ticker}` — cadastro mestre

| Campo | Tipo | Descrição |
|---|---|---|
| `ticker` | string | Uppercase, validado pela regex B3. |
| `nome` | string \| null | Razão social ou nome de pregão. |
| `cnpj` | string \| null | Apenas dígitos (14 chars) quando informado pela CVM. |
| `identificadores_regulatorios` | map | Ex.: `codigo_cvm`, `isin`, `classe_anbima` (valores nulos se ausentes). |
| `administrador` | string \| null | Nome oficial do administrador. |
| `gestor` | string \| null | Nome oficial do gestor. |
| `segmento` | string \| null | Ex.: `Logístico`, `Shopping`, `Lajes`, `Recebíveis`. |
| `situacao` | string \| null | Ex.: `EM FUNCIONAMENTO NORMAL`, `CANCELADA`. |
| `categoria` | `CategoriaFii` | `tijolo`, `papel`, `hibrido`, `outro`, `desconhecido`. **Nunca** inferida pelo ticker. |
| `categoria_origem` | string | `"cvm"`, `"config_oficial"`, `"manual"`, `"nao_classificado"`. |
| `categoria_override_manual` | bool | Se `true`, ingestões automáticas não sobrescrevem `categoria`. |
| `fontes_cadastro` | list[string] | Ex.: `["cvm_cadastro", "catalogo_b3"]`. |
| `urls_oficiais` | list[string] | URLs públicas oficiais cadastradas (RI / página do fundo). |
| `ultima_competencia` | string \| null | Maior `YYYY-MM` presente em `fii_indicadores_mensais`. |
| `ultimo_relatorio_id` | string \| null | ID do relatório mais recente processado. |
| `ultima_verificacao_em` | string | ISO 8601 UTC. |
| `atualizado_em` | string | ISO 8601 UTC. |

### 4.3 Coleção `fii_indicadores_mensais/{doc_id}` — série histórica (fonte de verdade)

Chave determinística: `{ticker}_{YYYY}_{MM}_{fonte_slug}` (ex.: `BTLG11_2026_11_cvm_inf_mensal`, `BTLG11_2026_11_ri_pdf`, `BTLG11_2026_11_brapi`).  
`fonte_slug` sanitizado para `[a-z0-9_]`.

| Campo | Tipo | Descrição |
|---|---|---|
| `doc_id` | string | Igual ao ID do documento. |
| `ticker` | string | Uppercase. |
| `competencia` | string | `YYYY-MM`. |
| `fonte` | string | Identificador único da fonte (`cvm_inf_mensal`, `fundosnet_pdf`, `ri_pdf`, `brapi`, `yahoo`, `bolsai`, `okanebox`). |
| `tipo_fonte` | string | `"regulatorio"`, `"relatorio_oficial"`, `"mercado"`. |
| `coletado_em` | string | ISO 8601 UTC. |
| `documento_id` | string \| null | Referência a `fii_relatorios_gerenciais/{doc_id}` quando vindo de PDF. |
| `campos` | map\<string, FieldObservation\> | Apenas campos daquela fonte; nunca zera ausentes. |
| `conflitos` | list[map] | Registros de divergência detectada (`campo`, `valor_existente`, `valor_novo`, `fonte_conflitante`, `detectado_em`, `diferenca_pct`). |
| `avisos` | list[string] | Avisos sanitizados da coleta/extração. |

Campos canônicos suportados dentro de `campos`:

| Grupo | Chaves canônicas | Unidade |
|---|---|---|
| Mercado | `preco`, `valor_patrimonial_cota`, `p_vp`, `liquidez_diaria_media`, `dy_12m`, `valor_mercado` | `BRL`, `BRL/cota`, `razao`, `BRL`, `%`, `BRL` |
| Contábil / CVM | `patrimonio_liquido`, `ativo_total`, `passivo_total`, `obrigacoes_cri`, `caixa_tvm`, `qtd_cotas` | `BRL`, `unidades` |
| Rendimentos / Resultado | `rendimento_distribuido_cota`, `resultado_contabil_cota`, `resultado_caixa_cota`, `reserva_acumulada_cota`, `cobertura_caixa_pct`, `guidance_min_cota`, `guidance_max_cota` | `BRL/cota`, `%` |
| Tijolo | `vacancia_fisica_pct`, `vacancia_financeira_pct`, `qtd_ativos`, `qtd_inquilinos`, `principais_inquilinos`, `peso_maior_inquilino_pct`, `receita_atipica_pct`, `receita_tipica_pct`, `wale_anos` | `%`, `unidades`, `lista`, `anos` |
| Papel | `carteira_cris`, `indexador_ipca_pct`, `indexador_cdi_pct`, `indexador_igpm_pct`, `indexador_outros_pct`, `cris_high_grade_pct`, `cris_high_yield_pct`, `classificacao_risco_metodologia` | `lista`, `%`, `texto` |

Regra para `cris_high_grade_pct` e `cris_high_yield_pct` (PRD §8.1):
- Somente preencher quando explicitamente declarado pelo administrador no documento ou metodologia documentada em `classificacao_risco_metodologia`. Nunca inferir por nome do devedor ou indexador.

Regra de **não sobrescrita silenciosa** (`RF-10`):
- Se o documento `{ticker}_{YYYY}_{MM}_{fonte_slug}` já existe e um campo numérico diverge além da tolerância (`abs(novo - antigo) > max(1e-6, abs(antigo) * 0.005)`):
  - **Não** sobrescrever silenciosamente `campos[k]`;
  - Registrar item em `conflitos[]`;
  - Marcar `campos[k].estado_validacao = "revisao_necessaria"`;
  - Incrementar contador `conflitos` no resumo da execução.
  - Exceção: se `campos[k].estado_validacao == "validado_manual"`, o valor manual permanece protegido e o novo valor vai apenas para `conflitos[]`.

### 4.4 Coleção `fii_relatorios_gerenciais/{relatorio_id}` — documentos e evidências

Chave determinística:
- Após cálculo de SHA-256: `f"{ticker}_{sha256[:24]}"` (deduplicação por conteúdo independente de mudança de URL espelho).
- Antes de baixar (falha de download): `f"{ticker}_url_{sha256(url_oficial)[:20]}"` (permite registrar tentativa/falha sem gerar duplicatas a cada clique).

| Campo | Tipo | Descrição |
|---|---|---|
| `relatorio_id` | string | Igual ao ID do documento. |
| `ticker` | string | Uppercase. |
| `competencia` | string \| null | `YYYY-MM` (ou `null` se não identificável). |
| `data_publicacao` | string \| null | `YYYY-MM-DD`. |
| `tipo_documento` | string | `"relatorio_gerencial"` (v1). |
| `fonte_descoberta` | string | `"fundosnet"`, `"ri_oficial"`, `"url_configurada"`. |
| `url_oficial` | string | Link público da fonte oficial (sem tokens). |
| `nome_arquivo` | string \| null | Nome sanitizado. |
| `formato` | string | `"pdf"`. |
| `tamanho_bytes` | int \| null | Tamanho verificado. |
| `sha256` | string \| null | Hash hexadecimal (64 chars) do conteúdo PDF. |
| `categoria_aplicada` | `CategoriaFii` | Perfil de extrator aplicado (`tijolo`, `papel`, `hibrido`, `desconhecido`). |
| `descoberto_em` | string | ISO 8601 UTC. |
| `baixado_em` | string \| null | ISO 8601 UTC. |
| `processado_em` | string \| null | ISO 8601 UTC. |
| `status` | `DocumentStatus` | Ver §4.1. |
| `paginas_total` | int \| null | Número de páginas do PDF digital. |
| `texto_extraivel` | bool \| null | `false` se PDF escaneado/sem texto (sem OCR na v1). |
| `resumo_informativo` | string \| null | Resumo factual gerado a partir dos campos extraídos (zero recomendação). |
| `extracao` | map\<string, FieldObservation\> | Campos extraídos com página, trecho, confiança e estado de validação. |
| `erro_codigo` | string \| null | Ex.: `http_404`, `timeout`, `pdf_invalido`, `pdf_sem_texto`, `tamanho_excedido`, `erro_parse`. |
| `erro_mensagem` | string \| null | Mensagem sanitizada (sem stack trace, token ou corpo bruto). |

### 4.5 Coleção `fii_snapshots/{ticker}_{YYYY}_{MM}` — projeção consolidada para triagem

Resolução da decisão pendente #6 do PRD:
- **Nunca** escrita diretamente por extratores; é materializada exclusivamente por `src/fii/projector.py` lendo `fii_indicadores_mensais` da mesma `(ticker, competencia)`.
- Precedência explícita por domínio (configurável em constante de módulo documentada):
  1. Identidade / contábil estruturado: `cvm_inf_mensal` > `ri_pdf`/`fundosnet_pdf` > provedores de mercado.
  2. Carteira / vacância / inquilinos / CRIs / resultado caixa / reserva / guidance: `ri_pdf`/`fundosnet_pdf` > `cvm_inf_mensal` > mercado.
  3. Mercado: adaptadores qualificados fornecem `preco`; `p_vp` é derivado apenas com `valor_patrimonial_cota` da CVM da mesma competência. Nenhum adaptador gratuito implementado fornece histórico diário para `liquidez_diaria_media`.
- Campos compatíveis com `spec_triagem_e_alertas_de_fiis.md`: `ticker`, `competencia`, `patrimonio_liquido`, `valor_mercado`, `p_vp`, `liquidez_diaria_media`, `qtd_ativos`, `qtd_inquilinos`, `peso_maior_inquilino_pct`, `receita_atipica_pct`, `wale_anos`, `passivo_total`, `obrigacoes_cri`, `caixa_tvm`, `resultado_caixa_cota`, `rendimento_distribuido_cota`, `reserva_acumulada_cota`, `guidance_min_cota`, `guidance_max_cota`, `ativo_total`.
- **Diferença crítica para a spec de triagem:** todos os campos numéricos nesta projeção são **nullable (`None` quando ausentes)** — o pipeline nunca inventa `0.0`. Campos extras de rastreabilidade adicionados à projeção: `fontes_por_campo` (`dict[str, str]`), `campos_revisao_necessaria` (`list[str]`), `gerado_em` (ISO UTC), `origem_projecao: "pipeline_fiis_v1"`.
- Métricas derivadas da triagem (`passivo_sobre_ativo_pct`, `alavancagem_liquida_pl_pct`, `cobertura_caixa_pct`, `flag_concentracao`, semáforos) só são calculadas quando **todos** os operandos obrigatórios não forem `None` (caso contrário, `None` + aviso).

### 4.6 Coleção `fii_execucoes/{run_id}` e `fii_execucoes/lock` — controle operacional

`fii_execucoes/{run_id}`:

| Campo | Tipo | Descrição |
|---|---|---|
| `run_id` | string | UUID v4 ou `f"{YYYYMMDDTHHMMSSZ}_{uuid8}"`. |
| `status` | `RunStatus` | `enfileirado`, `executando`, `concluido`, `concluido_parcial`, `falha`, `erro_configuracao`. |
| `modo` | `RunMode` | `incremental` ou `completa`. |
| `escopo` | `RunScope` | `piloto` ou `universo`. |
| `origem` | string | `"ui_gerarlista"` ou `"cli"`. |
| `iniciado_em` | string | ISO 8601 UTC. |
| `atualizado_em` | string | ISO 8601 UTC. |
| `finalizado_em` | string \| null | ISO 8601 UTC. |
| `duracao_ms` | int \| null | Duração total. |
| `etapa_atual` | string | `"universo"`, `"cadastro"`, `"mercado"`, `"documentos"`, `"extracao"`, `"persistencia"`, `"finalizado"`. |
| `ticker_atual` | string \| null | Último ticker processado. |
| `total_tickers` | int | Total planejado no lote. |
| `processados` | int | Tickers concluídos (sucesso ou falha isolada). |
| `contadores` | map | `{encontrados, novos, processados_docs, ignorados_duplicados, falhos, revisao_necessaria, conflitos, downloads}`. |
| `fontes_status` | map | Por fonte: `{ok, falhas, indisponivel, motivo_sanitizado}`. |
| `resultados_por_ticker` | list[map] | Resumo por ticker (`ticker`, `status`, `relatorios_novos`, `campos_extraidos`, `campos_revisao`, `erros[]`, `duracao_ms`). |
| `erro_resumo` | string \| null | Mensagem sanitizada em caso de erro global/configuração. |

`fii_execucoes/lock`: `{run_id, status: "executando", iniciado_em, heartbeat_em, expira_em}`. Atualizado atomicamente via transação Firestore. Também mantemos ponteiro `fii_execucoes/ultima` com resumo da última execução para consulta rápida na tela `/gerarlista`.

### 4.7 Índices compostos (`firestore.indexes.json`)

Adicionar ao arquivo existente **sem remover** o índice de `proventos`:

1. `fii_indicadores_mensais`: `ticker ASC, competencia DESC`
2. `fii_relatorios_gerenciais`: `ticker ASC, data_publicacao DESC`
3. `fii_snapshots`: `competencia DESC, ticker ASC`
4. `fii_execucoes`: `iniciado_em DESC`

Se `FII_FIRESTORE_PREFIX` estiver definido, o `collectionGroup` no deploy deve usar o prefixo correspondente. O repositório `src/fii/repository.py` implementa fallback em memória em `FailedPrecondition` (mesmo padrão D6 de `src/repositories/market_repository.py`).

---

## 5. Componentes e contratos (`src/fii/`)

```text
src/fii/
  __init__.py
  config.py                 FiiSettings, load_fii_settings, fii_collection_name
  models.py                 TypedDicts e dataclasses frozen
  http_client.py            Cliente httpx com rate limit por host, timeout, Retry-After e cap de tamanho
  universe.py               Universo (piloto, cvm, catalogo, arquivo) + carregamento de urls_oficiais
  sources/
    __init__.py
    base.py                 Protocolos MarketProvider, RegulatorySource, ReportDiscoverer
    cvm.py                  Cadastro e informe mensal FII da CVM (CSV/ZIP)
    fundosnet.py            Descoberta pública de relatórios gerenciais (ou adapter após F0)
    official_urls.py        Descoberta/listagem via URLs oficiais configuradas (fallback PRD §6.3)
    market_brapi.py         Indicadores mensais BRAPI (HGLG11/MXRF11 sem chave)
    market_bolsai.py        Indicadores atuais Bolsai (chave do plano gratuito)
    market_common.py        Normalização de data e observações de mercado
    market_factory.py       Criação de adaptadores habilitados
  pdf/
    __init__.py
    reader.py               Validação %PDF-, SHA-256, extração de texto por página (pdfplumber/pypdf)
    evidence.py             Builder de FieldObservation com validação obrigatória de página + trecho
    classifier.py           Identificação conservadora de ticker, competência e categoria
    extract_tijolo.py       Extrator dedicado para fundos de tijolo
    extract_papel.py        Extrator dedicado para fundos de papel
    extract_common.py       Campos comuns (PL, rendimentos, resultado caixa, reserva, guidance)
  projector.py              Deriva fii_snapshots a partir de fii_indicadores_mensais
  repository.py             Leitura somente Firestore + gestão de lock/execuções
  pipeline.py               Orquestração (FiiPipeline / run()) com isolamento de falhas e dry_run
  cli.py                    CLI manual local e Cloud Run Job
```

### 5.1 `src/fii/http_client.py`

```python
class HttpClientError(RuntimeError):
    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None: ...

class SafeHttpClient:
    def __init__(
        self,
        *,
        timeout: float,
        rate_limit_rps: float,
        max_retries: int,
        retry_backoff: float,
        max_retry_after_seconds: float,
        client: httpx.Client | None = None,
    ) -> None: ...

    def get_bytes(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        max_bytes: int | None = None,
        allowed_content_types: tuple[str, ...] | None = None,
    ) -> tuple[bytes, dict[str, str]]: ...

    def get_json(self, url: str, *, params: Mapping[str, str] | None = None) -> object: ...
```

Regras:
- Rate limiter por host (`threading.Lock` + monotonic clock): intervalo mínimo `1 / rate_limit_rps`.
- Retry somente para HTTP `429, 500, 502, 503, 504`, timeout e erros de transporte. Demais `4xx` propagam imediatamente (`http_4xx`).
- Honra header `Retry-After` (segundos inteiros ou HTTP-date), limitado a `max_retry_after_seconds`.
- Backoff exponencial com jitter ±20% quando `Retry-After` não existir.
- Streaming com verificação de `Content-Length` e soma de bytes lidos para abortar se exceder `max_bytes` (`tamanho_excedido`).
- Nunca aceitar esquemas fora de `https://` / `http://` (em produção, preferir `https://`).
- Bloquear redirect para host/esquema inesperado ou loop infinito (`max_redirects=5`).
- Erros/logs registram apenas `host`, `path` sanitizado (sem query string com possíveis chaves), `status_code` e `duracao_ms`.

### 5.2 Adaptadores de fonte (`src/fii/sources/`)

Protocolos em `base.py`:

```python
@dataclass(frozen=True)
class DiscoveredReport:
    ticker: str
    url_oficial: str
    fonte_descoberta: str                  # "fundosnet" | "ri_oficial" | "url_configurada"
    data_publicacao: str | None = None     # YYYY-MM-DD
    competencia_sugerida: str | None = None
    nome_arquivo: str | None = None

class MarketProvider(Protocol):
    name: str
    def fetch_quotes_and_multiples(self, ticker: str, client: SafeHttpClient) -> dict[str, FieldObservation]: ...

class ReportDiscoverer(Protocol):
    name: str
    def discover(self, ticker: str, *, official_urls: tuple[str, ...], max_items: int, client: SafeHttpClient) -> list[DiscoveredReport]: ...
```

Regras por adaptador:
- **`cvm.py`**:
  - Se `FII_CVM_CADASTRO_URL` / `FII_CVM_INF_MENSAL_URL` vazias → retorna aviso `fonte_nao_configurada` e não falha o lote.
  - Suporta CSV (`latin-1` ou `utf-8-sig`, separador `;`) direto ou dentro de `.zip` público.
  - Parse numérico usa `parse_brl_number` existente de `src/transformers/proventos.py`; valores vazios/`-`/`N/A` viram `None` (nunca `0`).
  - Valida colunas esperadas pelo cabeçalho; mudança de schema gera erro sanitizado `cvm_schema_inesperado` sem interromper demais fontes.
- **`fundosnet.py`**:
  - Se `FII_FUNDOSNET_URL` vazia → retorna `[]` com aviso `fundosnet_nao_configurado`.
  - **Não** presume endpoint privado, não contorna CAPTCHA nem cookies de sessão. Caso o portal exija desafio anti-bot ou autenticação, registra `fonte_bloqueada_sem_contorno` e aciona o fallback `official_urls.py`.
- **`official_urls.py`**:
  - Lê `urls_relatorios` de `FII_OFFICIAL_URLS_FILE` (e `fiis/{ticker}.urls_oficiais`).
  - Permite descoberta direta de links `.pdf` públicos oficiais configurados pelo operador (`PRD §6.3`), preservando a mesma trilha de auditoria, SHA-256 e limite de downloads.
- **`market_brapi.py` e `market_bolsai.py`**:
  - BRAPI e Bolsai preenchem somente `preco`; não são fonte de verdade de campos regulatórios.
  - BRAPI e Bolsai só publicam `preco` com a competência de referência da API. O projetor deriva `p_vp` com `valor_patrimonial_cota` da CVM somente quando as competências coincidem.
  - O plano gratuito Bolsai não fornece histórico diário de volume; `liquidez_diaria_media` não é preenchida por ele.
  - Campo ausente não é incluído no dict (ou vai com `valor=None`, `estado_validacao="ausente"`).
  - Não usar `BRAPI_API_KEY` em logs nem URLs expostas.
  - Falha/timeout/429/schema inválido de um provedor registra `fontes_status[provedor]` e não interrompe os demais provedores nem CVM/PDF.

### 5.3 Leitura e extração de PDF (`src/fii/pdf/`)

Dependência nova em `requirements.txt` (para F2): `pdfplumber>=0.11` (inclui `pdfminer.six` com extração de texto por página; fallback opcional `pypdf>=5.0` se necessário em testes leves).

1. **`reader.py`**:
   - Valida tamanho `<= FII_MAX_PDF_MB` e prefixo `%PDF-`.
   - Calcula `sha256 = hashlib.sha256(content).hexdigest()`.
   - Extrai lista `tuple[PageText, ...]` (`pagina: int` 1-based, `texto: str`).
   - Se texto total normalizado `< 50` chars → `texto_extraivel = False`, `status = "revisao_necessaria"`, `erro_codigo = "pdf_sem_texto"` (sem OCR na v1).
   - PDF corrompido/criptografado → `erro_codigo = "pdf_invalido"` / `"pdf_criptografado"`, `status = "falha_parse"`.

2. **`classifier.py`**:
   - Confirma se o `ticker` esperado aparece no texto (ou se há divergência). Divergência forte → `revisao_necessaria`.
   - Identifica `competencia` (`YYYY-MM`) a partir de padrões explícitos (ex.: `Novembro/2026`, `Ref.: 11/2026`, `Competência 2026-11`). Se ambígua ou ausente → `None` + aviso.
   - Determina `categoria_aplicada` com base em:
     1. `fiis/{ticker}.categoria` (se `categoria_override_manual` ou `categoria_origem in {"cvm", "config_oficial"}`);
     2. Sinais explícitos do próprio texto do relatório (somente se inequívoco: ex. presença estrutural de CRIs/IPCA/CDI sem imóveis → `papel`; portfólio de imóveis/vacância/locatários → `tijolo`; ambos → `hibrido`).
     3. Caso contrário → `desconhecido` (**nunca** adivinhar pelo ticker).

3. **`evidence.py`**:
   - `build_pdf_observation(valor, valor_reportado, unidade, competencia, fonte, pagina, trecho, metodo, confianca) -> FieldObservation`.
   - Trunca `trecho_evidencia` ao redor do match (até 280 chars, espaços colapsados).
   - Se `valor is not None` e (`pagina is None` ou `pagina < 1` ou not `trecho_evidencia`): converte automaticamente para `valor=None`, `confianca=None`, `estado_validacao="revisao_necessaria"`.
   - Aplica limiares D9 (`>= 0.85` → `extraido_auto`; `< 0.85` → `revisao_necessaria`).

4. **Extratores separados (`RF-07`)**:
   - `extract_common.py`: `patrimonio_liquido`, `valor_patrimonial_cota`, `rendimento_distribuido_cota`, `resultado_contabil_cota`, `resultado_caixa_cota`, `reserva_acumulada_cota`, `guidance_min_cota`, `guidance_max_cota`, `passivo_total`, `ativo_total`, `obrigacoes_cri`, `caixa_tvm`.
   - `extract_tijolo.py`: `vacancia_fisica_pct`, `vacancia_financeira_pct`, `qtd_ativos`, `qtd_inquilinos`, `principais_inquilinos`, `peso_maior_inquilino_pct`, `receita_atipica_pct`, `receita_tipica_pct`, `wale_anos`.
   - `extract_papel.py`: `carteira_cris`, `indexador_ipca_pct`, `indexador_cdi_pct`, `indexador_igpm_pct`, `indexador_outros_pct`, `cris_high_grade_pct`, `cris_high_yield_pct`, `classificacao_risco_metodologia`.
   - `hibrido`: executa `extract_common` + `extract_tijolo` + `extract_papel`, preservando nulos onde não aplicável.
   - `desconhecido`: executa apenas `extract_common` e marca revisão para classificação da categoria.

5. **Validações de sanidade (PRD §13)**:
   - Percentuais (`vacancia_*`, `peso_maior_inquilino_pct`, `receita_*_pct`, `indexador_*_pct`, `cris_*_pct`): fora de `[0, 100]` → `valor=None`, `estado_validacao="revisao_necessaria"`, aviso `faixa_invalida`.
   - Contagens (`qtd_ativos`, `qtd_inquilinos`): inteiro `>= 0`; negativo ou fracionário → revisão.
   - Soma de indexadores `> 105%` → não descarta os brutos, mas sinaliza `revisao_necessaria`.
   - Múltiplos candidatos divergentes no mesmo PDF para o mesmo campo → `valor=None`, `estado_validacao="revisao_necessaria"`, aviso `campo_ambiguo`.

### 5.4 `src/fii/pipeline.py`

```python
def run(
    *,
    modo: RunMode = "incremental",
    escopo: RunScope = "piloto",
    tickers: tuple[str, ...] | None = None,
    settings: FiiSettings | None = None,
    client=None,
    dry_run: bool = False,
    run_id: str | None = None,
    origem: str = "cli",
    progress_callback: Callable[[dict], None] | None = None,
) -> FiiRunSummary: ...
```

Fluxo por execução:
1. Carrega `settings` (`resolve_adc_project=not dry_run`).
2. Resolve universo (`tickers` explícito > `escopo == "piloto"` > `FII_UNIVERSE_SOURCE`).
3. Em `dry_run=False`, cria/atualiza `fii_execucoes/{run_id}` com `status="executando"` e atualiza `heartbeat_em` a cada ticker.
4. **Etapa cadastro/CVM** (se configurada): carrega lote CVM em memória uma vez por execução (evita baixar o mesmo CSV por ticker).
5. **Loop por ticker** (respeitando `FII_WORKERS`, `FII_MAX_DOWNLOADS_PER_RUN` e `FII_RUN_TIMEOUT_SECONDS`):
   a. Atualiza/monta cadastro `fiis/{ticker}` (preserva `categoria_override_manual`).
   b. Persiste indicadores CVM da janela em `fii_indicadores_mensais` (com detecção de conflito).
   c. Para cada provedor em `settings.market_providers`: coleta e persiste em `fii_indicadores_mensais` (chave própria por provedor). Falha isolada por provedor.
   d. Descobre relatórios (`fundosnet` se configurado; `official_urls` sempre como complemento/fallback).
   e. Para cada relatório até `max_reports_per_ticker` e saldo global `max_downloads_per_run`:
      - Se `url_oficial` já foi processada com sucesso em execução incremental → conta `ignorados_duplicados` e pula download.
      - Caso contrário, baixa bytes com `SafeHttpClient` (`max_bytes = max_pdf_mb * 1024 * 1024`), calcula SHA-256.
      - Se `f"{ticker}_{sha256[:24]}"` já existe com `status == "processado"` → `ignorados_duplicados`.
      - Extrai páginas, classifica, executa extratores da categoria, gera resumo factual (sem recomendação) e persiste `fii_relatorios_gerenciais`.
      - Publica campos extraídos em `fii_indicadores_mensais/{ticker}_{YYYY}_{MM}_{fonte_slug}` (se competência identificada).
      - Descarta bytes do PDF da memória imediatamente ao fim do processamento.
   f. Executa `projector.build_snapshot()` para as competências tocadas e persiste `fii_snapshots/{ticker}_{YYYY}_{MM}`.
   g. Isolamento: qualquer exceção não tratada em um ticker ou documento é sanitizada, contabilizada em `falhos` e registrada em `resultados_por_ticker`; o lote continua.
6. Calcula status final:
   - `concluido`: zero falhas e zero erros de configuração.
   - `concluido_parcial`: ao menos um item processado **e** ao menos uma falha/provedor indisponível.
   - `falha`: zero itens processados e falhas presentes.
   - `erro_configuracao`: `FiiConfigurationError`.
7. Em `dry_run=False`: grava resumo final em `fii_execucoes/{run_id}`, atualiza `fii_execucoes/ultima` e libera `fii_execucoes/lock`.

### 5.5 `src/fii/cli.py`

```text
python -m src.fii.cli [--incremental | --completa] [--escopo piloto | universo]
                      [--tickers BTLG11,HGLG11,...] [--tickers-file PATH]
                      [--official-urls-file PATH] [--max-reports N]
                      [--run-id ID] [--dry-run] [--log-level INFO]
```

Exit codes (paridade com pipeline de ações):
- `0`: `concluido`
- `1`: `concluido_parcial`, `falha` ou `KeyboardInterrupt`
- `2`: `FiiConfigurationError` (ex.: ticker inválido, arquivo inexistente, configuração inconsistente)

---

## 6. Coordenação assíncrona e API (`app/`)

### 6.1 `app/services/fii_refresh_service.py`

Responsabilidades:
1. Verificação de sessão autenticada para operações da UI; as rotas também mantêm `FII_OPERATOR_TOKEN` opcional para compatibilidade temporária com chamadas antigas.
2. Aquisição atômica de lock (`threading.Lock` local + transação em `fii_execucoes/lock` no Firestore quando disponível):
   - Se lock ativo e `now < expira_em` → lança `RefreshAlreadyRunningError(run_id_ativo)` → HTTP **`409 Conflict`**.
   - Se lock expirado (`now >= expira_em`) → assume lock registrando `lock_expirado_substituido`.
3. Execução assíncrona (`RF-18`):
   - `runner_backend == "thread"`: grava estado `enfileirado`, dispara thread daemon que executa `src.fii.pipeline.run(..., origem="ui_gerarlista")` e retorna imediatamente com `run_id`.
   - `runner_backend == "cloud_run_job"`: dispara execução via API oficial do Cloud Run Jobs (`run.executions`, passando `--run-id`, `--escopo`, `--incremental`/`--completa`) e retorna `202` com `run_id`. (Sem agendamento automático.)
4. Liberação de lock garantida em `finally` no runner `thread`; no `cloud_run_job`, o próprio CLI libera o lock ao terminar.

### 6.2 Endpoints aditivos (`app/api/routes.py` + `app/schemas/fiis.py`)

Todos os endpoints são aditivos e **não** fazem chamadas externas no caminho de leitura:

| Método | Rota | Auth | Status | Finalidade |
|---|---|---|---|---|
| `POST` | `/api/v1/fiis/refresh` | Sessão de `/gerarlista` ou token legado | `202`, `400`, `401`, `409`, `503` | Inicia atualização manual (`modo=incremental|completa`, `escopo=piloto|universo`). |
| `GET` | `/api/v1/fiis/execucoes/atual` | Pública (sem segredos) | `200`, `503` | Retorna estado da execução em andamento ou da última execução (recuperação após reload). |
| `GET` | `/api/v1/fiis/execucoes/{run_id}` | Pública (sem segredos) | `200`, `404`, `503` | Detalhe e contadores de uma execução específica. |
| `GET` | `/api/v1/fiis` | Pública | `200`, `503` | Lista cadastro mestre `fiis` (filtros: `categoria`, `situacao`, `limite`). |
| `GET` | `/api/v1/fiis/{ticker}` | Pública | `200`, `400`, `404`, `503` | Detalhe do FII + último snapshot consolidado + avisos. |
| `GET` | `/api/v1/fiis/{ticker}/indicadores` | Pública | `200`, `400`, `503` | Série `fii_indicadores_mensais` (filtros: `competencia_inicio`, `competencia_fim`, `fonte`). |
| `GET` | `/api/v1/fiis/{ticker}/relatorios` | Pública | `200`, `400`, `503` | Lista `fii_relatorios_gerenciais` com URL oficial, status, evidências e erros sanitizados. |

Contratos principais (`app/schemas/fiis.py`):
- `FiiRefreshRequest`: `modo: Literal["incremental", "completa"] = "incremental"`, `escopo: Literal["piloto", "universo"] = "piloto"`.
- `FiiExecutionResponse`: `run_id`, `status`, `modo`, `escopo`, `etapa_atual`, `ticker_atual`, `total_tickers`, `processados`, `iniciado_em`, `atualizado_em`, `finalizado_em`, `duracao_ms`, `contadores`, `fontes_status`, `resultados_por_ticker`, `erro_resumo`.
- `FiiFieldObservationResponse`: espelha `FieldObservation` com `valor: float | int | str | list | None` (nunca substitui `None` por `0`).
- `FiiReportResponse`: nunca inclui texto bruto completo por padrão nem detalhes internos de stack.
- Erros `GoogleAPICallError` / `DefaultCredentialsError` / `OSError` → HTTP `503` com mensagem sanitizada: `"Não foi possível consultar a base de FIIs no momento."`.

---

## 7. Interface `/gerarlista` (`app/templates/cash_yield_update.html` + `app/static/fii-refresh.js`)

Seção aditiva abaixo do card existente de Cash-yield (sem alterar IDs nem comportamento do botão existente):

1. Título: **Atualizar base de FIIs** (`data-section="fii-refresh"`).
2. Controles:
   - Seletor de escopo: `Piloto (6 FIIs)` | `Universo configurado`.
   - Checkbox explícito: `Carga completa (reavaliar janela histórica)`.
   - Campo senha (`type="password"`, `autocomplete="off"`): **Token de operador** — mantido apenas em memória da aba (ou `sessionStorage` opcional); **nunca** salvo em `localStorage`, query string ou HTML.
   - Botão primário: **Atualizar base de FIIs** (desabilitado enquanto `status in {"enfileirado", "executando"}`).
3. Área de estado (`role="status"`, `aria-live="polite"`):
   - Ao abrir/recarregar `/gerarlista`, consulta imediatamente `GET /api/v1/fiis/execucoes/atual` para exibir execução ativa ou última execução concluída (`RF-16`, `RF-18`).
   - Se ativa, realiza polling a cada `3000 ms` (para ao chegar em estado terminal ou ao fechar aba).
   - Exibe: status (`executando`, `concluido`, `concluido_parcial`, `falha`), horário da última execução, etapa atual, barra/contagem `N de M`, resumo `{encontrados, novos, processados_docs, ignorados_duplicados, falhos, revisao_necessaria}` e lista de falhas sanitizadas por ticker/fonte.
4. Mensagens de erro claras (`role="alert"`):
   - `401`: `"Token de operador inválido ou ausente."`
   - `409`: `"Já existe uma atualização de FIIs em andamento."`
   - `503`: `"Atualização de FIIs indisponível no ambiente atual."`
5. Cache busting: incluir `<script src="/static/fii-refresh.js?v=1" defer></script>` no template. Se `styles.css` for alterado, incrementar seu `?v=`.

---

## 8. Matriz de rastreabilidade (PRD → SPEC → Testes)

| RF/RNF | Contrato na SPEC | Teste automatizado obrigatório |
|---|---|---|
| RF-01 | `universe.py`, `cvm.py`, `fiis/{ticker}` | `test_fii_universe.py`, `test_fii_cvm.py` |
| RF-02 | `FII_PILOT_TICKERS`, `FII_UNIVERSE_SOURCE` | `test_fii_config.py`, `test_fii_pipeline.py` |
| RF-03 | `sources/market_*.py`, `fii_indicadores_mensais` | `test_fii_market_providers.py` |
| RF-04 | Gate F0 (§9), credencial opcional da Bolsai e limites documentados | `test_fii_config.py`, `test_fii_market_providers.py` |
| RF-05 | `fundosnet.py`, `official_urls.py`, SHA-256 | `test_fii_discovery_dedup.py` |
| RF-06 | `pdf/reader.py`, `pdf/classifier.py` | `test_fii_pdf_reader.py` |
| RF-07 | `extract_tijolo.py`, `extract_papel.py` | `test_fii_pdf_extractors.py` |
| RF-08 | `FieldObservation`, `evidence.py`, `fii_relatorios_gerenciais` | `test_fii_evidence.py` |
| RF-09 | Nulos explícitos, chaves com `fonte` | `test_fii_pdf_extractors.py`, `test_fii_projector.py` |
| RF-10 | Chaves determinísticas, `conflitos[]`, `validado_manual` | `test_fii_idempotency_conflicts.py` |
| RF-11 | `try/except` por fonte, ticker e PDF | `test_fii_resilience.py` |
| RF-12 | `--dry-run` / `dry_run=True` sem ADC/Firestore | `test_fii_cli.py`, `test_fii_pipeline.py` |
| RF-13 | `GET /api/v1/fiis/*` sem I/O externo | `test_fii_api.py` |
| RF-14 | `FiiSettings` / `load_fii_settings` | `test_fii_config.py` |
| RF-15 | `contadores` + `fontes_status` + `execucao_concluida` | `test_fii_pipeline.py`, `test_fii_api.py` |
| RF-16 | Seção em `/gerarlista` + `fii-refresh.js` | `test_fii_refresh_ui.js` (Node test) |
| RF-17 | Sessão de usuário único + lock transacional | `test_fii_auth.py`, `test_fii_api.py` (`401`, `409`, `503`) |
| RF-18 | `202 Accepted` + `execucoes/atual` pós-reload | `test_fii_api.py`, `test_fii_refresh_ui.js` |
| RNF-02 | `http_client.py` (`Retry-After`, rate limit, cap) | `test_fii_http_client.py` |
| RNF-04/06 | Sanitização de logs/erros | `test_fii_logging_sanitization.py` |
| RNF-09 | Zero rede em `GET /api/v1/fiis/*` | `test_fii_api.py` (monkeypatch bloqueia `httpx`) |

---

## 9. Plano de entrega por fases

### F0 — Qualificação de fontes (obrigatória antes de habilitar fontes externas)
- **Entrega:** `docs/f0-qualificacao-fontes-fiis.md` contendo, para CVM, Fundos.NET e cada provedor candidato (BRAPI, Yahoo Finance, Bolsaí, OkaneBox):
  - URL/endpoint público verificado e formato;
  - cobertura real nos 6 tickers do piloto (`BTLG11`, `HGLG11`, `XPML11`, `KNRI11`, `TRXF11`, `MXRF11`);
  - limites de requisição, autenticação, defasagem e termos de uso/atribuição;
  - taxa de nulos e divergências contra informe oficial;
  - decisão explícita: `habilitar`, `fallback` ou `descartar`.
- **Gate:** nenhuma variável `FII_MARKET_PROVIDERS`, `FII_CVM_*_URL` ou `FII_FUNDOSNET_URL` é fixada em produção antes de F0 aprovada.

### F1 — Base estruturada, cadastro e mercado
- **Arquivos:** `src/fii/config.py`, `models.py`, `http_client.py`, `universe.py`, `sources/base.py`, `cvm.py`, `market_*.py` (somente os aprovados em F0), `projector.py`, `repository.py`, `pipeline.py` (sem PDF), `cli.py`, `firestore.indexes.json`.
- **Gate:** `--dry-run` verde no piloto; carga real repetida no piloto com zero duplicatas; falha simulada de provedor não bloqueia os demais.

### F2 — Documentos e extração de PDF digital
- **Arquivos:** `requirements.txt` (`pdfplumber>=0.11`), `src/fii/sources/fundosnet.py`, `official_urls.py`, `src/fii/pdf/*`, integração em `pipeline.py`.
- **Gate:** fixtures de PDF digital de tijolo e papel testadas (sem rede); zero campos numéricos sem `pagina` + `trecho_evidencia`; PDF inválido/escaneado isolado sem interromper lote; reexecução não duplica (`ignorados_duplicados`).

### F3 — API, UI `/gerarlista`, segurança e operação
- **Arquivos:** `app/schemas/fiis.py`, `app/services/fii_refresh_service.py`, rotas aditivas em `app/api/routes.py`, seção em `app/templates/cash_yield_update.html`, `app/static/fii-refresh.js`, runbook `docs/operacao-pipeline-fiis.md`.
- **Gate:** `401`/`409`/`503`/`202` testados; reload da página recupera progresso/resultado; zero rede nos endpoints `GET`; nenhum segredo em logs; **zero agendador configurado**.

### F4 — Integração com triagem (fora da v1 deste pipeline)
- Consumir `fii_snapshots` e `/api/v1/fiis/*` para implementar a UI/endpoints de `spec_triagem_e_alertas_de_fiis.md`, incluindo o caso de referência `ALZR11` (Nov/2026) com campos ausentes explicitamente tratados.

---

## 10. Operação e custos (sem agendamento na v1)

- **Local:** `python -m src.fii.cli --incremental --escopo piloto --dry-run` (validação) e `python -m src.fii.cli --incremental --escopo piloto` (persistência com ADC).
- **Nuvem (manual pela UI):**
  - Fazer o primeiro cadastro em `/gerarlista` imediatamente após o deploy; a senha é persistida como hash no Firestore.
  - Preferir `FII_RUNNER_BACKEND=cloud_run_job` com Cloud Run Job dedicado (`bazin-fii-ingest`), imagem compartilhada ou com `pdfplumber`, `serviceAccount` com `roles/datastore.user` e permissão mínima `roles/run.invoker` / execução no Job (e **proibido** `roles/owner`).
  - **Não** criar Cloud Scheduler nem cron na v1.
- **Armazenamento e cotas:** revisar cotas gratuitas atuais do Firestore no deploy (PRD RNF-01). Como `FII_STORE_FULL_TEXT=false` e o PDF não é salvo no banco, o custo concentra-se em leituras/escritas de metadados e evidências curtas.
- **Índices:** aplicar `firestore.indexes.json` via `gcloud firestore indexes composite create` ou `firebase deploy --only firestore:indexes`.

---

## 11. Riscos e decisões pendentes

| Item | Impacto | Tratamento |
|---|---|---|
| Endpoints públicos da CVM/Fundos.NET mudam ou usam anti-bot | Alto | Gate F0 obrigatório; fallback `official_urls.py`; nunca contornar CAPTCHA/paywall. |
| Nenhum provedor gratuito cobre todos os múltiplos de FIIs | Médio | `FII_MARKET_PROVIDERS` opcional; pipeline continua útil só com CVM + relatórios oficiais. |
| Layouts heterogêneos de PDF reduzem cobertura automática | Médio | Extratores separados tijolo/papel, evidência obrigatória, nulos explícitos e `revisao_necessaria`. |
| Alinhamento `indicadores_mensais` ↔ `fii_snapshots` | Baixo (resolvido por D5) | Validar com fixture `ALZR11` em F4 garantindo que operandos nulos não virem zero. |
| Execução em `thread` morrer em reinício do Cloud Run Service | Médio | Em produção, usar `FII_RUNNER_BACKEND=cloud_run_job`; `FII_STALE_RUN_SECONDS` libera locks órfãos. |
| Dependência `pdfplumber` aumenta tamanho da imagem Docker | Baixo | Aceitável no Python 3.12-slim; isolar em extra opcional se o serviço web não precisar extrair PDF localmente. |

Decisões pendentes herdadas do PRD §14 que dependem de validação em **F0** (não bloqueiam codificação das interfaces/testes offline):
1. URLs/formato atuais dos arquivos públicos da CVM e descoberta do Fundos.NET.
2. Matriz final de provedores gratuitos aprovados por campo.
3. Confirmação final de `FII_HISTORY_MONTHS` e `FII_MAX_REPORTS_PER_TICKER` para carga além do piloto.
4. Validação das cotas vigentes do Firestore e Cloud Run Jobs no projeto GCP alvo.

---

## 12. Checklist de conclusão (v1)

- [ ] F0 documentada em `docs/f0-qualificacao-fontes-fiis.md` e revisada.
- [ ] `src/fii/` criado sem importar `app/`.
- [ ] Provedores gratuitos e campos habilitados limitados à qualificação F0; Yahoo permanece desabilitado sem autorização expressa.
- [ ] Extratores separados para `tijolo` e `papel`; nenhum dado inferido; ausência = `None`.
- [ ] Todo campo extraído de PDF com valor não nulo possui `pagina` e `trecho_evidencia`.
- [ ] Reexecução não gera duplicatas nem sobrescreve conflitos silenciosamente.
- [ ] `--dry-run` não cria cliente Firestore nem exige ADC.
- [ ] `fii_snapshots` materializado exclusivamente via `projector.py` (fonte única de verdade: `fii_indicadores_mensais`).
- [ ] `POST /api/v1/fiis/refresh` fail-closed (`503` sem token, `401` inválido, `409` lock ativo, `202` assíncrono).
- [ ] `/gerarlista` exibe ação manual, progresso, última execução e recupera estado após reload (`?v=` atualizado).
- [ ] Zero agendamento automático (Scheduler/cron) configurado.
- [ ] Nenhum segredo, token, header ou corpo bruto em logs ou respostas HTTP.
- [ ] `python -m pytest --cov=app --cov=src --cov-report=term-missing` verde.
- [ ] `node --test app/tests/test_ranking_ui.js app/tests/test_asset_search.js app/tests/test_fii_refresh_ui.js` verde.
- [ ] `tarefa.md`, `data/ativos_b3.json` e `data/valuation_history.sqlite` preservados.
