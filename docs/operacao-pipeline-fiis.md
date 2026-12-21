# Operação do pipeline de FIIs

Runbook operacional da ingestão de FIIs (CVM, relatórios gerenciais oficiais,
projeção consolidada e provedores de mercado opcionais), dos endpoints
`/api/v1/fiis/*` e da atualização manual em `/gerarlista`.

Documentos de referência:
[`SPEC-implementacao-pipeline-fiis.md`](SPEC-implementacao-pipeline-fiis.md),
[`PRD-pipeline-fiis.md`](PRD-pipeline-fiis.md) e
[`f0-qualificacao-fontes-fiis.md`](f0-qualificacao-fontes-fiis.md).

> **Sem agendamento na v1:** não crie Cloud Scheduler, cron, GitHub Actions
> agendado nem qualquer gatilho automático. Toda execução é manual (CLI ou
> botão **Atualizar base de FIIs** em `/gerarlista`).

## 1. Visão geral

- `src/fii/` concentra configuração, fontes, extração de PDF, projeção e CLI.
- `app/services/fii_refresh_service.py` autentica o operador, adquire a trava
  local + distribuída (`fii_execucoes/lock`) e dispara a execução assíncrona:
  - `FII_RUNNER_BACKEND=thread`: thread local (adequado a desenvolvimento/local).
  - `FII_RUNNER_BACKEND=cloud_run_job`: dispara o Cloud Run Job
    `bazin-fii-ingest` via API oficial, sem manter CPU no serviço web.
- A leitura (`GET /api/v1/fiis/*` e polling de `/gerarlista`) consulta somente
  o Firestore; nunca acessa CVM, Fundos.NET, RI ou provedores de mercado.
- `fii_indicadores_mensais` é a fonte de verdade; `fii_snapshots` é projeção
  materializada exclusivamente por `src/fii/projector.py`.
- O PDF bruto não é armazenado: apenas URL oficial, SHA-256, metadados,
  resumo factual e evidências curtas por campo (`FII_STORE_FULL_TEXT=false`).

## 2. Pré-requisitos e IAM

- Projeto Google Cloud com Firestore no modo Native e banco `(default)`
  preferencial (bancos nomeados podem não ter cota gratuita).
- APIs: Cloud Run, Artifact Registry/Cloud Build, Firestore e Secret Manager.
- Conta de serviço do **Job** (`bazin-fii-ingest`):
  - `roles/datastore.user` para persistência idempotente (`merge=True`, lotes
    de até 500 operações).
  - Nenhum papel `roles/owner` ou de edição de IAM.
- Conta de serviço do **serviço web**:
  - `roles/datastore.user` para os endpoints de leitura.
  - permissão mínima de execução do Job (`run.jobs.run` na Cloud Run Admin
    API v2; use papel customizado ou `roles/run.developer` somente se
    necessário — nunca `roles/owner`). `roles/run.invoker` cobre invocação
    HTTP e pode ser usado quando o desenho de acesso exigir.
- Autenticação do serviço por ADC (`google.auth.default()`), sem chave JSON no
  repositório. O login de operações é persistido como hash no Firestore.

## 3. Configuração

Todas as variáveis são lidas por `src/fii/config.py` via `load_fii_settings`.
Valores de exemplo (sem segredos) estão em `.env.example`.

### 3.1 Configuração do disparo manual pela UI

| Variável | Exemplo | Observação |
|---|---|---|
| `FII_RUNNER_BACKEND` | `cloud_run_job` (nuvem) / `thread` (local) | Define o modo de execução assíncrona. |
| `FII_CLOUD_RUN_JOB_NAME` | `bazin-fii-ingest` | Obrigatório quando `FII_RUNNER_BACKEND=cloud_run_job`. |
| `FII_CLOUD_RUN_REGION` | `us-central1` | Obrigatório quando `FII_RUNNER_BACKEND=cloud_run_job`. |

`FII_OPERATOR_TOKEN` não é necessário para a interface: `/gerarlista` usa
usuário e senha e envia uma sessão protegida por cookie. A API ainda aceita o
token como compatibilidade temporária para clientes antigos.

### 3.2 Pipeline

- Projeto/banco/prefixo: `GOOGLE_CLOUD_PROJECT`, `FIRESTORE_PROJECT`,
  `FIRESTORE_DATABASE`, `FII_FIRESTORE_PREFIX` (fallback `FIRESTORE_PREFIX`).
- Universo: `FII_PILOT_TICKERS` (padrão
  `BTLG11,HGLG11,XPML11,KNRI11,TRXF11,MXRF11`), `FII_UNIVERSE_SOURCE`
  (`piloto|cvm|catalogo|arquivo`), `FII_TICKERS_FILE`, `FII_CATALOG_PATH`,
  `FII_OFFICIAL_URLS_FILE`.
- Fontes: `FII_CVM_CADASTRO_URL` (opcional), `FII_CVM_INF_MENSAL_URL`
  (padrão: ZIP público da CVM do ano corrente) e `FII_FUNDOSNET_URL`
  (padrão: endpoint público de relatórios gerenciais). Os valores podem ser
  sobrescritos; use `off` para desativar a fonte. O piloto já possui
  mapeamentos CNPJ revisados. `FII_OFFICIAL_URLS_FILE` complementa o CNPJ,
  categoria e URLs de relatórios para tickers fora do piloto.
- `FII_MARKET_PROVIDERS` usa `brapi,bolsai` por padrão (`off` desativa).
  BRAPI sem chave cobre apenas HGLG11 e MXRF11; Bolsai exige chave do plano
  gratuito em `FII_BOLSAI_API_KEY` para cobertura dos demais tickers. Guarde-a
  no Secret Manager e injete-a somente no Cloud Run Job. A chave nunca deve
  ir em `--set-env-vars`, URL, log ou Git.
- Os adaptadores coletam preço com data de referência, não liquidez média
  diária. O P/VP é derivado do preço da competência dividido pelo valor
  patrimonial por cota CVM da competência; dados de mercado com referência de outro mês são
  descartados. Histórico diário de preços/liquidez está fora dos planos
  gratuitos avaliados; esse campo continua `N/D`. Yahoo Finance não é usado
  sem autorização expressa para coleta automatizada.
- Limites e resiliência: `FII_MAX_REPORTS_PER_TICKER`,
  `FII_MAX_DOWNLOADS_PER_RUN`, `FII_HISTORY_MONTHS`, `FII_MAX_PDF_MB`,
  `FII_HTTP_TIMEOUT_SECONDS`, `FII_RATE_LIMIT_RPS`, `FII_MAX_RETRIES`,
  `FII_MAX_RETRY_AFTER_SECONDS`, `FII_RETRY_BACKOFF`, `FII_WORKERS`,
  `FII_BATCH_SIZE`, `FII_RUN_TIMEOUT_SECONDS`, `FII_STALE_RUN_SECONDS`
  (deve ser maior que `FII_RUN_TIMEOUT_SECONDS`), `FII_STORE_FULL_TEXT=false`.

### 3.3 Primeiro acesso à área de operações

Abra `/gerarlista` e crie a única conta. O primeiro cadastro grava no Firestore
`fii_autenticacao/owner` (com o prefixo efetivo, se configurado); a senha é
armazenada com hash scrypt, nunca em texto puro. Depois do cadastro, a página
mostra apenas o login. A sessão expira em 12 horas e usa cookie `HttpOnly`,
`SameSite=Lax` e proteção CSRF.

O formulário inicial fica disponível até a conta existir. Em um Cloud Run
público, faça o primeiro cadastro imediatamente após o deploy e antes de
compartilhar a URL: o primeiro visitante que concluir o cadastro ocupa a conta
única. A conta de serviço web precisa de `roles/datastore.user` no Firestore.

## 4. Índices do Firestore

Aplique `firestore.indexes.json` sem remover o índice legado de `proventos`.
Índices aditivos de FIIs:

1. `fii_indicadores_mensais`: `ticker ASC, competencia DESC`
2. `fii_relatorios_gerenciais`: `ticker ASC, data_publicacao DESC`
3. `fii_snapshots`: `competencia DESC, ticker ASC`
4. `fii_execucoes`: `iniciado_em DESC`

Opção com `gcloud` (ajuste o prefixo se `FII_FIRESTORE_PREFIX`/`FIRESTORE_PREFIX`
estiver definido):

```bash
gcloud firestore indexes composite create \
  --project=<PROJETO> \
  --collection-group=fii_indicadores_mensais \
  --field-config=field-path=ticker,order=ascending \
  --field-config=field-path=competencia,order=descending

gcloud firestore indexes composite create \
  --project=<PROJETO> \
  --collection-group=fii_relatorios_gerenciais \
  --field-config=field-path=ticker,order=ascending \
  --field-config=field-path=data_publicacao,order=descending

gcloud firestore indexes composite create \
  --project=<PROJETO> \
  --collection-group=fii_snapshots \
  --field-config=field-path=competencia,order=descending \
  --field-config=field-path=ticker,order=ascending

gcloud firestore indexes composite create \
  --project=<PROJETO> \
  --collection-group=fii_execucoes \
  --field-config=field-path=iniciado_em,order=descending
```

Alternativa: `firebase deploy --only firestore:indexes` usando o arquivo do
repositório. Sem índice, o repositório aplica fallback em memória e registra
`fii_indice_ausente_fallback`; o resultado é o mesmo, com maior custo de
leitura.

## 5. Imagem e Cloud Run Job

A imagem é a mesma do serviço web (`Dockerfile` + `docker-entrypoint.sh`):

- `docker-entrypoint.sh` detecta `-m ...` e executa `python ...` (usado por
  `-m src.fii.cli ...`); argumentos `-*` continuam roteando para o CLI de
  mercado `src.cli`; sem argumentos, sobe o `uvicorn`.
- O Job de FIIs usa o CLI `python -m src.fii.cli`; o serviço web o dispara via
  `containerOverrides.args` com `-m src.fii.cli --run-id ... --escopo ...` e
  `--incremental` ou `--completa`.

```bash
# Build da imagem (mesma tag do serviço/Job):
gcloud builds submit \
  --project <PROJETO> \
  --tag <REGIAO>-docker.pkg.dev/<PROJETO>/<REPO>/bazin:<TAG>

# Job dedicado de FIIs:
gcloud run jobs create bazin-fii-ingest \
  --project <PROJETO> \
  --region <REGIAO> \
  --image <REGIAO>-docker.pkg.dev/<PROJETO>/<REPO>/bazin:<TAG> \
  --service-account <SA_JOB> \
  --command python \
  --args="-m,src.fii.cli,--incremental,--escopo,piloto" \
  --set-env-vars "GOOGLE_CLOUD_PROJECT=<PROJETO>,FII_MAX_REPORTS_PER_TICKER=1,FII_HISTORY_MONTHS=12,FII_STORE_FULL_TEXT=false" \
  --max-retries=2 \
  --task-timeout=20m

# Serviço web com backend de Job:
gcloud run deploy <SERVICO_WEB> \
  --project <PROJETO> \
  --region <REGIAO> \
  --image <REGIAO>-docker.pkg.dev/<PROJETO>/<REPO>/bazin:<TAG> \
  --set-env-vars "FII_RUNNER_BACKEND=cloud_run_job,FII_CLOUD_RUN_JOB_NAME=bazin-fii-ingest,FII_CLOUD_RUN_REGION=<REGIAO>"
```

Se `FII_CVM_CADASTRO_URL`, `FII_CVM_INF_MENSAL_URL`,
`FII_FUNDOSNET_URL` ou `FII_OFFICIAL_URLS_FILE` estiverem configurados,
defina-os no Job. As fontes `brapi,bolsai` estão qualificadas no gate F0.
Para ativar a Bolsai, crie o secret e associe-o ao Job:

```bash
gcloud secrets create fii-bolsai-api-key --replication-policy=automatic
read -s -p "Chave Bolsai: " BOLSAI_API_KEY; echo
printf '%s' "$BOLSAI_API_KEY" | gcloud secrets versions add fii-bolsai-api-key --data-file=-
unset BOLSAI_API_KEY
gcloud run jobs update bazin-fii-ingest \
  --project <PROJETO> \
  --region <REGIAO> \
  --update-secrets "FII_BOLSAI_API_KEY=fii-bolsai-api-key:latest"
```

Conceda também `roles/secretmanager.secretAccessor` sobre esse secret à conta de
serviço do Job.
O plano gratuito da Bolsai documenta limite de 200 requisições/dia. Uma carga
do piloto consulta no máximo seis tickers por execução; `--dry-run` também
consome chamadas externas, embora não grave no Firestore.

## 6. Operação local e CLI manual

```bash
# Validação hermética (sem ADC e sem Firestore):
python -m src.fii.cli --incremental --escopo piloto --dry-run

# Carga completa do piloto em dry-run:
python -m src.fii.cli --completa --escopo piloto --dry-run

# Persistência local/cloud via ADC:
python -m src.fii.cli --incremental --escopo piloto
python -m src.fii.cli --completa --escopo universo

# Interface local (backend thread):
FII_RUNNER_BACKEND=thread \
  python -m uvicorn app.main:app --reload
```

Exit codes do CLI: `0` para `concluido`; `1` para `concluido_parcial`,
`falha` ou `KeyboardInterrupt`; `2` para `FiiConfigurationError`.

### API manual (operação/verificação)

```bash
# Para operações autenticadas, use a interface /gerarlista. Ela gerencia
# login, cookie de sessão e token CSRF; não coloque credenciais em URLs.
# Acompanhamento (sem I/O externo):
curl "https://<SERVICO_WEB>/api/v1/fiis/execucoes/atual"
curl "https://<SERVICO_WEB>/api/v1/fiis/execucoes/<RUN_ID>"

# Leitura da base persistida:
curl "https://<SERVICO_WEB>/api/v1/fiis?categoria=tijolo&limite=50"
curl "https://<SERVICO_WEB>/api/v1/fiis/BTLG11"
curl "https://<SERVICO_WEB>/api/v1/fiis/BTLG11/indicadores?competencia_inicio=2026-01&competencia_fim=2026-12"
curl "https://<SERVICO_WEB>/api/v1/fiis/BTLG11/relatorios"
```

`modo=completa` reavalia a janela histórica; `escopo=universo` usa o universo
configurado (`FII_UNIVERSE_SOURCE`). O botão correspondente em `/gerarlista`
recupera o progresso ou o resultado da última execução após recarregar a
página; o token fica apenas na memória da aba.

## 7. Verificação pós-execução

1. `GET /api/v1/fiis/execucoes/atual` mostra `status`, `etapa_atual`,
   `processados`/`total_tickers`, `contadores` e `fontes_status`.
2. Reexecutar a mesma carga não deve aumentar duplicatas: `novos` cai para
   zero e `ignorados_duplicados` reflete o conteúdo já processado.
3. Conferir no Firestore:
   - `fiis/{ticker}` com cadastro, categoria e `categoria_override_manual`;
   - `fii_indicadores_mensais/{ticker}_YYYY_MM_{fonte}` com `campos`,
     `conflitos` e observações com evidência (página/trecho) quando vier de PDF;
   - `fii_snapshots/{ticker}_YYYY_MM` com `campos_revisao_necessaria` e
     `fontes_por_campo`, preservando `null` para ausentes;
   - `fii_relatorios_gerenciais/{relatorio_id}` sem texto bruto completo do PDF.
4. Confirmar que `fii_execucoes/lock` está livre (`status: "livre"`) após o
   término e que `fii_execucoes/ultima` aponta para a última execução.

## 8. Custos e limites

- Revisar periodicamente as cotas gratuitas vigentes do Firestore e do Cloud
  Run Jobs no projeto (PRD RNF-01).
- `FII_STORE_FULL_TEXT=false` e o descarte imediato do PDF em memória mantêm o
  custo concentrado em metadados, evidências curtas e leituras/escritas de
  índice.
- O Store de PDF não é feito no Firestore; baixar apenas relatórios oficiais
  públicos respeitando `FII_MAX_PDF_MB`, `FII_MAX_DOWNLOADS_PER_RUN`,
  `FII_WORKERS` e `FII_RATE_LIMIT_RPS`.
- `task-timeout` do Job deve ser compatível com `FII_RUN_TIMEOUT_SECONDS` e
  `FII_STALE_RUN_SECONDS` configurados.

## 9. Diagnóstico

| Sintoma | Causa provável | Ação |
|---|---|---|
| `/gerarlista` retorna `503` | Firestore/ADC indisponível ou erro de configuração da autenticação | Conferir ADC, projeto/banco Firestore e permissões da conta web. |
| Login retorna `401` | Usuário ou senha incorretos | Conferir as credenciais cadastradas. |
| `POST /api/v1/fiis/refresh` retorna `401` | Sessão ausente/expirada ou credencial antiga inválida | Entre novamente em `/gerarlista`; não envie credenciais em URL. |
| `POST /api/v1/fiis/refresh` retorna `503` | Backend inválido, ADC/Firestore indisponível ou falha ao disparar Job | Conferir `FII_RUNNER_BACKEND`, permissões do Job e logs sanitizados. |
| Cadastro inicial retorna `409` | A conta única já foi criada | Use a tela de login; cadastro adicional não é permitido. |
| `409` | `fii_execucoes/lock` ativo dentro da validade | Aguardar a execução atual; o lock expira após `FII_STALE_RUN_SECONDS` se órfão. |
| `GET /api/v1/fiis/*` retorna `503` | Firestore/ADC indisponível ou documento inválido | Verificar credenciais, banco, índices e logs; a mensagem pública é sanitizada. |
| `fonte_nao_configurada` em `fontes_status` | As duas URLs CVM estão vazias/desativadas (`off`); o aviso não significa ausência de dados publicados | Reativar `FII_CVM_INF_MENSAL_URL` ou `FII_CVM_CADASTRO_URL`. Fundos.NET é independente e requer CNPJ resolvido (piloto ou `FII_OFFICIAL_URLS_FILE`). |
| `fii_indice_ausente_fallback` | Índice composto ainda não criado | Aplicar os índices da seção 4. |
| PDF em `revisao_necessaria`/`falha_parse` | PDF escaneado, layout não suportado ou corrompido | Revisar relatório/evidência; não há OCR nem contorno de CAPTCHA na v1. |
| Job não inicia | Permissão `run.jobs.run` ausente ou nome/região divergentes | Conferir IAM da conta web e `FII_CLOUD_RUN_JOB_NAME`/`FII_CLOUD_RUN_REGION`. |
| Lock preso após execução morta | `FII_STALE_RUN_SECONDS` ainda não venceu | Aguardar expiração; confirmar que não há Job ativo antes de qualquer intervenção manual. |

Logs são estruturados em JSON e nunca incluem senhas, sessões, tokens CSRF,
`FII_OPERATOR_TOKEN`, `BRAPI_API_KEY`, cabeçalhos `Authorization`, URLs
autenticadas ou corpos brutos de resposta. Mensagens de erro para PDF/HTTP são
sanitizadas por código/tipo.

## 10. Rollback

1. Confirme que não há Job nem execução ativa (`GET /api/v1/fiis/execucoes/atual`).
2. Reverta o serviço web e o Job para a imagem/tag anterior e remova as
   variáveis de FIIs adicionadas, se necessário. Não há agendador para pausar
   ou apagar.
3. As coleções `fiis`, `fii_indicadores_mensais`, `fii_relatorios_gerenciais`,
   `fii_snapshots`, `fii_execucoes` e `fii_autenticacao` são aditivas e não são apagadas pela v1;
   não remova dados persistidos sem backup/confirmação expressa.
4. Se um lock ficou ativo após rollback, aguarde `FII_STALE_RUN_SECONDS` ou
   libere-o manualmente somente após confirmar que nenhuma execução está em
   andamento.

## 11. Triagem de risco de FIIs (F4)

A página `/fiis/triagem` consome exclusivamente `fii_snapshots` via
`GET /api/v1/fiis/triagem` (sem I/O externo). As regras estão em
`app/services/fii_triage_service.py` e seguem
[`spec_triagem_e_alertas_de_fiis.md`](spec_triagem_e_alertas_de_fiis.md):

- `passivo_sobre_ativo_pct = passivo_total / ativo_total × 100` (`verde ≤ 10%`, `amarelo ≤ 20%`, `vermelho > 20%`).
- `alavancagem_liquida_pl_pct = max(0, obrigacoes_cri − caixa_tvm) / patrimonio_liquido × 100`.
- `cobertura_caixa_pct = resultado_caixa_cota / rendimento_distribuido_cota × 100` (`0.0` quando rendimento ≤ 0; `verde ≥ 100%`, `amarelo ≥ 90%`, `vermelho < 90%`).
- `reserva_sobre_rendimento = reserva_acumulada_cota / rendimento_distribuido_cota` (`verde ≥ 1,0`, `amarelo ≥ 0,2`, `vermelho < 0,2`).
- `flag_concentracao = true` quando `peso_maior_inquilino_pct > 12` ou (`receita_atipica_pct > 50` e `qtd_inquilinos < 15`).

Ausência de qualquer operando mantém o derivado como `None` (`N/D` na UI),
lista o campo em `campos_ausentes` e registra aviso; nunca há conversão para
zero. O caso de referência `ALZR11` (Nov/2026) está coberto por
`app/tests/test_fii_triage.py`.

`POST /api/v1/fiis/snapshots` aceita payload manual (todos os indicadores são
opcionais, exceto `ticker` e `competencia`), exige uma sessão autenticada de
`/gerarlista` (ou o token antigo enquanto a compatibilidade estiver ativa) e
grava com `merge=True` via repositório.
`origem_projecao` fica `manual_snapshot_v1` e `fontes_por_campo` registra
`derivado:<fonte>` para métricas calculadas.

### Enriquecimento somente leitura e classe do FII

- A projeção persiste `categoria` (cadastro/configuração) e `segmento`
  (informativo) no snapshot; `categoria` nunca é inferida de
  `Segmento_Atuacao` da CVM.
- Snapshots legados sem `categoria` ou sem campos regulatórios são completados
  em memória na leitura, a partir de `fiis/{ticker}` e de
  `fii_indicadores_mensais` da mesma competência, usando o mesmo `projector`.
  Nenhuma escrita é feita no Firestore e lacunas sem fonte permanecem `None`
  (`N/D` na UI).
- `alavancagem_liquida_pl_pct` usa `max(0, obrigacoes_cri - caixa_tvm)` também
  na projeção, alinhada à triagem.
- Campos sem fonte oficial gratuita na mesma competência (por exemplo liquidez
  média diária e P/VP sem preço de mercado permitido no mês) continuam `N/D`;
  cobertura de caixa e concentração dependem de extração dos relatórios
  gerenciais ou de snapshot manual.
