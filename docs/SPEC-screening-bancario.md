# SPEC de Implementação — Tela de Screening Bancário

**Versão:** 1.0  
**Data:** 2026-12-12  
**Status:** Proposta para implementação. As pendências de produto estão em §14; os defaults desta SPEC permitem implementar sem bloqueio.  
**Repositório:** `developer/analise-de-ativos`  
**Documento de origem:** [`tarefa.txt`](../../../tarefa.txt)  
**Regras locais:** [`AGENTS.md`](../AGENTS.md) e [`../../AGENTS.md`](../../../AGENTS.md)

> Esta SPEC descreve **como implementar** a tela de screening fundamentalista de bancos descrita em `tarefa.txt`. O objetivo é entregar uma tela nova e aditiva, reutilizando a base, os serviços e os padrões visuais já existentes, sem alterar contratos das telas atuais.

---

## 1. Resumo executivo

Criar a página `/bancos` ("Screening Bancário") com:

- universo automático de bancos, instituições financeiras bancárias e holdings bancárias da B3;
- coleta de ROE, P/VP, Dividend Yield, CAGR de lucros e LPA;
- score de 0 a 100 com pesos 30/30/20/10/10;
- filtros de ROE mínimo, P/VP máximo, DY mínimo, CAGR mínimo e score mínimo;
- tabela ordenada por score decrescente, com cores por indicador e destaque de "Bancos Aprovados";
- quatro cards de destaque: melhor ROE, banco mais barato, melhor DY e maior crescimento;
- atualização em segundo plano com snapshot persistido, progresso e cache, seguindo o padrão já usado pelo cash-yield.

A entrega é composta por backend (coleta, score, API e snapshot), frontend (template, JS e CSS), testes e documentação.

---

## 2. Escopo

### 2.1 Entrega

1. Rota HTML `GET /bancos`.
2. Endpoint de leitura `GET /api/v1/bancos/screening`.
3. Endpoint de atualização `POST /api/v1/bancos/screening/refresh` (HTTP 202).
4. Serviço de universo bancário, coleta de indicadores, normalização, score, ranking e snapshot.
5. Cache local em JSON e suporte opcional ao Firestore, reutilizando o padrão do cash-yield.
6. Template `app/templates/bank_screening.html`, script `app/static/bank-screening.js` e estilos em `app/static/styles.css`.
7. Link "Bancos" na navegação de todas as páginas.
8. Testes unitários, de API e de UI.
9. Atualização de `README.md` e `.env.example`.

### 2.2 Fora do escopo da v1

- Comparação de até quatro bancos (funcionalidade futura da tarefa).
- Gráficos históricos de 1, 3, 5 e 10 anos (funcionalidade futura).
- Inclusão de seguradoras, resseguradoras, corretoras, bolsas, gestoras e BDRs de fintechs.
- Uso de fonte paga, scraping do Fundamentus ou nova dependência Python.
- Alteração dos contratos existentes de valuation, ranking, comparação, cash-yield ou mercado.
- Estimativa de indicadores ausentes. Indicador ausente é exibido como indisponível e impede o score, nunca é inventado.
- Autenticação, multiusuário ou persistência de carteira.

### 2.3 Invariantes

1. Nenhum endpoint, schema, teste ou regra existente muda de contrato.
2. Instâncias de serviços no nível do módulo em `app/api/routes.py` continuam no nível do módulo para permitir `monkeypatch` nos testes.
3. Helpers `_calculate()` e `_response()` não são alterados.
4. `app/` não importa módulos de `src/` além do que já é permitido hoje; a tela não depende do pipeline de mercado.
5. Logs não expõem chaves, tokens, URLs autenticadas ou corpo de resposta.
6. Requisições `GET` não disparam varredura pesada; somente `POST .../refresh` inicia coleta.
7. Toda saída de dados externos é renderizada com `textContent` no frontend, nunca com `innerHTML` contendo dados de terceiros.

---

## 3. Diagnóstico da base atual

### 3.1 Componentes reutilizáveis

| Necessidade | Componente existente | Uso na nova tela |
|---|---|---|
| Catálogo de ativos | `data/ativos_b3.json` | Candidatos por nome e tipo (`STOCK`, `UNIT`). |
| Preço e dividendos | `TickerService`, `ApiClient`, `AssetCacheRepository` / `FirestoreAssetCache` | Preço atual, histórico anual, pagamentos LTM. |
| Fundamentos | `ApiClient.get_fundamentals()` e `Fundamentals` | ROE, P/VP, LPA e classificação setorial via Yahoo Finance. |
| Padrão de varredura | `CashYieldService` | Thread em background, progresso, snapshot JSON/Firestore e polling. |
| Layout e tema | `styles.css`, `home.html`, `cash_yield.html` | Topbar, painéis, tabela, badges, tema escuro/claro e responsividade. |
| Testes de UI | `app/tests/test_cash_yield_ui.js` | Testes Node com DOM stub via `node:vm`. |
| Histórico | `ValuationService` | Referência de cálculo de DY e validação de dividendos. |

### 3.2 Lacunas em relação à tarefa

| Requisito | Estado atual | Lacuna | Solução proposta |
|---|---|---|---|
| Identificar bancos automaticamente | O catálogo não possui setor/segmento; apenas `ticker`, `symbol`, `company` e `type`. | Não há campo confiável para filtrar bancos. | Candidatos por nome + classificação via Yahoo (`sector`/`industry`) + arquivo de overrides. |
| ROE | `Fundamentals.roe` já existe (Yahoo `returnOnEquity`). | Pode vir nulo; em teste de 2026-12-12, `BBAS3` retornou `None`. | Fallback: lucro líquido anual ÷ patrimônio líquido do último balanço. |
| P/VP | `Fundamentals.p_vp` já existe (Yahoo `priceToBook`). | Pode vir nulo. | Fallback: preço ÷ valor patrimonial por ação, apenas para `STOCK`; para `UNIT`, usar somente o valor do Yahoo. |
| Dividend Yield | `ValuationService` calcula DY com dividendos do último ano civil encerrado. | A tarefa pede últimos 12 meses. O LTM só existe quando a fonte informa datas de pagamento. | Preferir LTM; sem datas de pagamento, usar último ano civil e informar a origem. |
| LPA | Não é coletado hoje. | Ausente. | Adicionar `lpa` a `Fundamentals`, lendo `trailingEps`; fallback lucro líquido ÷ ações. |
| CAGR de lucros | Não é coletado hoje. | Ausente. | Ler até cinco anos fiscais de `Net Income` via `yfinance.income_stmt` e calcular a maior janela consecutiva disponível. |
| Score normalizado | Não existe. | A tarefa não define a normalização. | Ancorar a normalização nas faixas de qualidade da própria tarefa (§7.1). |
| Tela e API | Não existem. | — | Criar página, endpoints, serviço, cache e testes. |

### 3.3 Evidência da fonte (verificação em 2026-12-12)

Teste exploratório com `yfinance 1.8.0` e tickers `.SA`:

| Ticker | `returnOnEquity` | `priceToBook` | `trailingEps` | `sector` / `industry` | Observação |
|---|---:|---:|---:|---|---|
| `ITUB4` | 0,20955 | 1,8653 | 4,23 | Financial Services / Banks - Regional | 5 colunas anuais; 2021 `NaN`. |
| `BBAS3` | `None` | 0,4795 | 1,93 | Financial Services / Banks - Regional | ROE precisa de fallback. |
| `SANB11` | 0,1020 | 0,7770 | 2,046 | Financial Services / Banks - Regional | 4 colunas anuais. |
| `BPAC11` | 0,2436 | 3,2740 | 0,614 | Financial Services / Capital Markets | Não seria incluído só por `industry`; exige override. |
| `ITSA4` | 0,1893 | 1,4653 | 1,69 | Industrials / Conglomerates | Holding bancária; exige override. |
| `ABCB4` | 0,1474 | 0,7865 | 4,21 | Financial Services / Banks - Regional | 4 colunas anuais. |

Consequências obrigatórias:

- classificação não pode depender exclusivamente de `industry`;
- ROE precisa de fallback contábil;
- CAGR deve declarar a janela efetivamente usada;
- valores e disponibilidade mudam com o tempo; o snapshot deve registrar `atualizado_em` e avisos.

---

## 4. Decisões de implementação

| # | Decisão | Justificativa |
|---|---|---|
| D1 | Universo híbrido: candidatos automáticos do catálogo + arquivo de overrides versionado (`data/bancos_universo.json`). | O catálogo não tem setor e o Yahoo classifica holdings e bancos de investimento em indústrias inadequadas. |
| D2 | Uma única classe por empresa (ON/PN/UNIT), escolhendo o ticker preferido ou o de maior liquidez. | Evita duplicar o mesmo banco no ranking (ex.: `ITUB3`/`ITUB4`, `SANB3`/`SANB4`/`SANB11`). |
| D3 | Servidor calcula indicadores, status de cor, score, classificação e motivos; frontend apenas renderiza. | Fonte única de verdade, testável e sem divergência entre telas. |
| D4 | ROE: Yahoo primeiro; fallback contábil; sem estimativa se ambos falharem. | `BBAS3` demonstrou ROE nulo no Yahoo. |
| D5 | P/VP: Yahoo primeiro; fallback contábil apenas para ações (não units). | Evita erro de escala em units. |
| D6 | DY: LTM quando há pagamentos datados; senão último ano civil encerrado, com `dy_origem`. | Atende à tarefa sem esconder a limitação da fonte. |
| D7 | CAGR: até 5 anos fiscais, maior sequência consecutiva terminando no último ano; mínimo de 4 observações anuais (3 intervalos). | É o máximo confiável da fonte gratuita; a janela real é exibida. |
| D8 | LPA entra no score como **LPA yield** (`LPA ÷ preço × 100`), não como valor absoluto; o LPA absoluto continua exibido e é o primeiro desempate. | LPA absoluto não é comparável entre ações com preços diferentes. |
| D9 | Sem imputação: se qualquer um dos cinco componentes do score faltar, `score=null`, `classificacao="indisponivel"` e o banco não é aprovado. | Transparência e reprodutibilidade. |
| D10 | Varredura explícita em background, com snapshot persistido e polling; `GET` só lê o snapshot. | Coleta externa é lenta e não deve ocorrer a cada abertura de tela. |
| D11 | Filtros e destaques calculados no servidor; ordenação de colunas no cliente. | URL compartilhável, testes de contrato e resposta rápida. |
| D12 | Percentuais na API de bancos são percentuais (`15` = 15%). A taxa Bazin continua decimal (`0.06`). | A tela trabalha com indicadores percentuais; não confundir com o contrato existente. |
| D13 | Nenhuma dependência nova; usar `yfinance` já presente em `requirements.txt`. | Menor risco operacional. |
| D14 | Snapshot em JSON por padrão e em Firestore quando `STORAGE_BACKEND=firestore`. | Mesmo comportamento de produção do cash-yield. |

---

## 5. Universo de bancos

### 5.1 Formação do universo

1. Ler `data/ativos_b3.json`.
2. Considerar apenas `type` em `("STOCK", "UNIT")` e tickers que não terminam em `F`.
3. Selecionar candidatos quando:
   - o ticker estiver em `incluir` no arquivo de overrides; ou
   - o nome normalizado da empresa contiver `BANCO`, `BANCOS`, `BANCARI` ou `FINANCEIR`; ou
   - o nome contiver `HOLDING` **e** o ticker estiver em `incluir` (holdings genéricas são descartadas).
4. Remover tickers em `excluir`.
5. Buscar fundamentos (Yahoo) de cada candidato para classificar.
6. Descartar candidatos cuja classificação resulte em não banco.
7. Agrupar por empresa/prefixo e manter uma classe por empresa (§5.3).

O arquivo de overrides é a única lista manual. Ele deve ser pequeno, auditável e conter o motivo de cada exceção.

### 5.2 Classificação

| Condição observada | Categoria | Ação |
|---|---|---|
| `industry` começa com `Banks` | `banco_comercial` | Incluir. |
| `industry` é `Financial Conglomerates` e o nome/ticker indica banco ou holding bancária | `holding_bancaria` | Incluir. |
| `industry` é `Capital Markets` e o ticker está em `incluir` com categoria de banco | `banco_investimento` | Incluir somente com override explícito. |
| `industry` é `Credit Services` ou `Asset Management` | `instituicao_financeira` | Fora do escopo v1; incluir apenas com override explícito. |
| `industry` começa com `Insurance` | — | Excluir. |
| `sector` é `Financial Services`, mas `industry` ausente | `instituicao_financeira` | Incluir apenas se o nome contiver `BANCO`; registrar aviso de classificação heurística. |
| Setor/indústria indisponíveis | — | Incluir apenas se o nome contiver `BANCO`; registrar aviso. Caso contrário, excluir. |

Categorias expostas na API:

- `banco_comercial`
- `banco_investimento`
- `banco_digital`
- `holding_bancaria`
- `instituicao_financeira`

A categoria pode ser sobrescrita pelo arquivo de overrides quando a classificação automática for imprecisa.

### 5.3 Uma classe por empresa

Chave de agrupamento: os quatro primeiros caracteres do ticker (`BBDC`, `ITUB`, `SANB`, `BPAC` etc.). Regra de escolha:

1. Se o grupo tiver ticker em `preferidos`, usar esse ticker.
2. Senão, usar o ticker com maior `Fundamentals.volume_financeiro` (valor médio diário).
3. Se o volume não estiver disponível, preferir `UNIT` (`11`), depois `PN` (`4`, `5`, `6`), depois `ON` (`3`).
4. Persistir a decisão no snapshot para auditoria.

Exemplo: `BBDC3` e `BBDC4` são o mesmo banco; o preferido é `BBDC4`. `SANB3`, `SANB4` e `SANB11` viram apenas `SANB11`.

### 5.4 Arquivo `data/bancos_universo.json`

Contrato mínimo:

```json
{
  "versao": 1,
  "atualizado_em": "2026-12-12",
  "incluir": [
    { "ticker": "ITSA4", "categoria": "holding_bancaria", "motivo": "Holding controladora do Itaú Unibanco" },
    { "ticker": "BPAC11", "categoria": "banco_investimento", "motivo": "Banco de investimento; Yahoo classifica como Capital Markets" },
    { "ticker": "RPAD3", "categoria": "holding_bancaria", "motivo": "Holding do Banco Alfa" }
  ],
  "excluir": [
    { "ticker": "ANIM3", "motivo": "Holding de educação" },
    { "ticker": "PDTC3", "motivo": "Holding de telecomunicações" }
  ],
  "preferidos": {
    "BBDC": "BBDC4",
    "BEES": "BEES3",
    "BGIP": "BGIP4",
    "BMEB": "BMEB4",
    "BPAC": "BPAC11",
    "BRSR": "BRSR6",
    "BSLI": "BSLI4",
    "ITSA": "ITSA4",
    "ITUB": "ITUB4",
    "PINE": "PINE4",
    "RPAD": "RPAD3",
    "SANB": "SANB11"
  }
}
```

Regras:

- Arquivo ausente ou inválido: usar somente a descoberta automática e registrar aviso; não derrubar a tela.
- Tickers em `incluir` que não existem no catálogo: ignorar com aviso.
- Tickers em `excluir` têm precedência sobre `incluir`.
- O arquivo não deve conter preços, indicadores ou dados que mudam com frequência.

### 5.5 Universo inicial de referência

O universo deve ser recalculado a cada varredura. Esta lista serve como referência de cobertura esperada, não como fonte de verdade:

| Categoria | Tickers preferidos esperados |
|---|---|
| Bancos comerciais/múltiplos | `BBAS3`, `ITUB4`, `BBDC4`, `SANB11`, `ABCB4`, `BRSR6`, `BEES3`, `BGIP4`, `BNBR3`, `BAZA3`, `BSLI4`, `BMEB4`, `BMGB4`, `PINE4`, `BMIN4` |
| Banco de investimento | `BPAC11` |
| Holdings bancárias | `ITSA4`, `RPAD3` |

Exclusões explícitas na v1: seguradoras (`PSSA3`, `BBSE3`, `CXSE3`, `IRBR3`, `WIZC3`), bolsa (`B3SA3`) e BDRs de fintechs (`XPBR31`, `ROXO34`, `PAGS34`). Essas exclusões evitam comparar modelos de negócio e moedas diferentes; podem virar escopo futuro.

---

## 6. Coleta e cálculo dos indicadores

### 6.1 Fluxo da varredura

```text
1. Montar candidatos (catálogo + overrides).
2. Fase 1 — classificação:
   a. buscar Fundamentals (Yahoo) de cada candidato;
   b. classificar banco/não banco;
   c. remover não bancos e deduplicar classes.
3. Fase 2 — enriquecimento (somente bancos):
   a. carregar AssetData (preço e dividendos) do cache ou da fonte;
   b. buscar demonstrativos anuais (lucro líquido, patrimônio, ações);
   c. calcular ROE, P/VP, DY, CAGR e LPA;
   d. normalizar, pontuar e classificar.
4. Ordenar, montar snapshot e persistir.
5. Atualizar progresso a cada ativo processado.
```

Falha em um ativo não interrompe a varredura: o item entra com indicadores ausentes e motivo, ou é contabilizado em `falhas`, conforme o estágio.

### 6.2 ROE

Prioridade:

1. **TTM / PL consolidado recente:** `lucro líquido dos últimos 12 meses atribuível aos acionistas ÷ patrimônio líquido total consolidado do balanço mais recente × 100`. O lucro prioriza `netIncomeToCommon`; na ausência, soma os quatro trimestres mais recentes de `Net Income Common Stockholders` / `Net Income`. O patrimônio prioriza `Total Equity Gross Minority Interest` do balanço trimestral.
2. **Fallback anual:** `lucro_liquido_ultimo_ano ÷ patrimonio_liquido_ultimo_ano × 100`, usando o último ano fiscal com ambos positivos (base consistente do mesmo exercício).
3. **Último recurso:** `Fundamentals.roe` (Yahoo `returnOnEquity`) com a metodologia do provedor sinalizada.
4. `None` se não houver dados válidos.

Registrar `roe_origem` como `ttm_pl_recente`, `anual_pl_recente`, `yahoo` ou `indisponivel`, além de `roe_data_base` com a data do balanço usado na base TTM. Não calcular ROE com patrimônio líquido menor ou igual a zero.

### 6.3 P/VP

Prioridade:

1. `Fundamentals.p_vp` (Yahoo `priceToBook`).
2. Fallback para `STOCK`: `preco_atual ÷ (patrimonio_liquido ÷ acoes_emitidas)`.
3. `None` se não houver dados válidos.

Não usar o fallback contábil para `UNIT` (a quantidade de ações e a cotação da unit não têm a mesma base). Registrar `p_vp_origem`.

### 6.4 Dividend Yield

Preço: `AssetData.preco_atual`.
Dividendos:

1. **LTM por data ex** (`dy_origem="ltm"`): se `AssetData.eventos_dividendos` existir e tiver ao menos um evento no intervalo `(hoje - 1 ano, hoje]`, somar esses eventos e dividir pelo preço atual. Essa é a base comparável ao conceito de "últimos 12 meses" usado por Status Invest e Investidor10, pois usa a data ex (ou a data de pagamento quando a ex não existe). O Yahoo Finance só fornece datas ex; a BRAPI fornece `exDate` e `paymentDate`.
2. **LTM por data de pagamento** (`dy_origem="ltm"`): quando `eventos_dividendos` não existe, mas `AssetData.pagamentos` existe e tem ao menos um pagamento no intervalo `(hoje - 1 ano, hoje]`, somar esses pagamentos. Caminho mantido para compatibilidade com ativos cacheados/legados.
3. **Último ano civil encerrado** (`dy_origem="ultimo_ano_civil"`): usar `dividendos_historicos.get(ano_atual - 1, 0.0) ÷ preço atual × 100`. Só é usado quando não há série datada disponível.
4. **Sem dividendos registrados** (`dy_origem="sem_dividendos"`): `0.0` quando o histórico existe, mas o valor do último ano é zero.
5. **Indisponível** (`dy_origem="indisponivel"`): `None` quando não há histórico confiável.

A preferência pela data ex evita capturar um provento cuja data ex está fora da janela de 12 meses (caso típico de dividendos anuais pagos com atraso). Se a fonte sinalizar que o LTM está incompleto, manter o LTM e adicionar aviso ao item (`avisos`), sem trocar silenciosamente para o ano civil. O cache de ativos deve persistir `eventos_dividendos`, `pagamentos` e `avisos`; caso contrário o LTM degrada para o ano civil na segunda varredura.

### 6.5 CAGR de lucros

Fonte: `yfinance.Ticker(ticker).income_stmt`, linha `Net Income`, até cinco anos fiscais anuais.

Algoritmo:

```text
1. Extrair pares (ano_fiscal, lucro_liquido), descartando NaN e valores não finitos.
2. Ordenar por ano e manter no máximo os 5 anos mais recentes.
3. Formar a maior sequência de anos consecutivos que termina no ano mais recente.
4. Descartar a sequência se:
   - tiver menos de 4 observações anuais (menos de 3 intervalos);
   - o primeiro ou o último lucro for menor ou igual a zero.
5. cagr = ((lucro_final / lucro_inicial) ** (1 / (ano_final - ano_inicial)) - 1) * 100.
6. Expor cagr_ano_inicial, cagr_ano_final e cagr_janela_anos = ano_final - ano_inicial.
```

Exemplos:

- 2022, 2023, 2024 e 2025 com lucros positivos → `cagr_janela_anos = 3`; a UI exibe "2022–2025 (3a)".
- 2021 a 2025 com lucros positivos → `cagr_janela_anos = 4`; a UI exibe "2021–2025 (4a)".
- Ano faltante no meio → usar apenas a sequência consecutiva que termina no último ano.
- Primeiro ano com prejuízo → CAGR indisponível; não usar valor absoluto nem sinal trocado.

A coluna da tabela deve exibir o valor e a janela efetiva (tooltip ou sufixo). Não rotular como "5 anos" uma janela menor. O requisito "CAGR Lucros 5 Anos" é atendido como "até 5 anos fiscais", com transparência.

O Yahoo Finance normalmente devolve apenas quatro exercícios fiscais anuais. Quando a janela efetiva for menor que quatro intervalos (por exemplo, 2022–2025, 3a), o item deve receber um aviso explícito de que o CAGR não é diretamente comparável ao de 5 anos de outros provedores. Se o lucro do ano inicial for menor que 20% do lucro do ano final, adicionar também um aviso de possível inflação por base baixa. Esses avisos são informativos e não alteram o valor calculado.

### 6.6 LPA

Prioridade:

1. `Fundamentals.lpa` (novo campo, Yahoo `trailingEps`).
2. Fallback para `STOCK`: `lucro_liquido_ultimo_ano ÷ acoes_emitidas`.
3. `None` se não houver dados válidos.

Exibir LPA absoluto em reais com duas casas. Para o score, usar:

```text
lpa_yield = lpa / preco_atual * 100
```

Somente quando `lpa` e `preco_atual` forem positivos. LPA negativo é exibido em vermelho e contribui com zero no componente normalizado.

### 6.7 Indicadores ausentes

- Não estimar, não preencher com zero e não usar média do setor.
- `score = None` se qualquer um dos cinco componentes normalizados faltar.
- `classificacao = "indisponivel"`.
- `aprovado = False`.
- O item continua na resposta para transparência, ordenado após os itens com score.
- `motivos` deve listar o indicador ausente e a origem tentada.

### 6.8 Origens expostas

Cada item deve expor, para auditoria:

- `roe_origem`: `yahoo` | `demonstrativo` | `indisponivel`
- `p_vp_origem`: `yahoo` | `demonstrativo` | `indisponivel`
- `dy_origem`: `ltm` | `ultimo_ano_civil` | `sem_dividendos` | `indisponivel`
- `cagr_ano_inicial`, `cagr_ano_final`, `cagr_janela_anos`
- `lpa_origem`: `yahoo` | `demonstrativo` | `indisponivel`

---

## 7. Score e classificação

### 7.1 Normalização

Cada indicador é convertido para 0–100 por interpolação linear entre âncoras. Valores fora das âncoras são limitados a 0 ou 100.

| Indicador | Direção | Âncoras (valor → pontos) |
|---|---|---|
| ROE | maior é melhor | `0→0`, `10→40`, `15→65`, `20→90`, `25→100` |
| P/VP | menor é melhor | `0,7→100`, `1,0→90`, `1,5→65`, `2,0→30`, `2,5→0` |
| CAGR de lucros | maior é melhor | `0→0`, `5→40`, `10→65`, `15→90`, `20→100` |
| Dividend Yield | maior é melhor | `0→0`, `3→40`, `6→70`, `8→90`, `10→100` |
| LPA yield | maior é melhor | `0→0`, `5→40`, `10→65`, `15→90`, `20→100` |

Pseudocódigo:

```text
função normalizar(valor, âncoras):
    se valor <= âncoras[0].valor: retornar âncoras[0].pontos
    se valor >= âncoras[-1].valor: retornar âncoras[-1].pontos
    encontrar i tal que âncoras[i].valor <= valor <= âncoras[i+1].valor
    t = (valor - âncoras[i].valor) / (âncoras[i+1].valor - âncoras[i].valor)
    retornar âncoras[i].pontos + t * (âncoras[i+1].pontos - âncoras[i].pontos)
```

As âncoras são decisões de produto e ficam em constantes no serviço, não em variáveis de ambiente. Elas alinham a nota às faixas "Ruim/Regular/Bom/Excelente" da tarefa e evitam que um único indicador domine o ranking.

### 7.2 Pesos e fórmula

```text
Score =
  0,30 × N_ROE +
  0,30 × N_PVP +
  0,20 × N_CAGR +
  0,10 × N_DY +
  0,10 × N_LPA_YIELD
```

Onde `N_*` é o valor normalizado de 0 a 100. O score final é arredondado para uma casa decimal.

Soma dos pesos: `1,00`. Teste obrigatório: `sum(PESOS.values()) == 1.0`.

O LPA absoluto **não** entra diretamente na fórmula; entra o LPA yield. O LPA absoluto é exibido e usado como primeiro desempate. Essa escolha resolve a contradição da tarefa, que atribui 10% ao LPA e também diz que ele serve apenas para desempate.

### 7.3 Classificação do score

| Score | Classificação | Chave interna |
|---|---|---|
| 90,0–100,0 | Excelente | `excelente` |
| 80,0–89,9 | Muito Bom | `muito_bom` |
| 70,0–79,9 | Bom | `bom` |
| 60,0–69,9 | Regular | `regular` |
| 0,0–59,9 | Não Recomendado | `nao_recomendado` |
| ausente | Indisponível | `indisponivel` |

A classificação usa o score já arredondado para uma casa decimal.

### 7.4 Elegibilidade e aprovação

Critérios mínimos (todos obrigatórios):

```text
ROE >= 15%
P/VP <= 1,5
CAGR de lucros >= 5%
```

`elegivel = True` quando os três critérios acima são atendidos e os valores não são nulos.

Um banco é **Aprovado** quando:

```text
elegivel == True
AND DY >= 3%
AND Score >= 70,0
```

`aprovado = False` em qualquer outro caso. A lista `motivos` deve explicar cada critério não atendido, por exemplo:

- `"ROE de 12,3% abaixo do mínimo de 15%."`
- `"P/VP de 1,72 acima do máximo de 1,50."`
- `"CAGR de 3,1% abaixo do mínimo de 5%."`
- `"Dividend Yield de 2,4% abaixo do mínimo de 3% para aprovação."`
- `"Score de 64,2 abaixo do mínimo de 70,0."`
- `"CAGR de lucros indisponível na fonte consultada."`

### 7.5 Ordenação e desempate

Ordenação padrão do servidor:

1. `score` decrescente;
2. `score=None` por último;
3. em empate, `lpa_yield` decrescente;
4. em novo empate, `ticker` crescente.

O campo `posicao` é atribuído após a aplicação dos filtros, começando em 1. A ordenação visual por outra coluna no frontend não altera `posicao`; ela continua sendo a posição pelo score.

### 7.6 Exemplo de cálculo

Valores ilustrativos:

| Indicador | Valor | Normalizado | Peso | Contribuição |
|---|---:|---:|---:|---:|
| ROE | 18,5% | 82,5 | 0,30 | 24,75 |
| P/VP | 0,87 | 94,3 | 0,30 | 28,29 |
| CAGR | 15,2% (2022–2025, 3a) | 90,4 | 0,20 | 18,08 |
| DY | 8,4% | 92,0 | 0,10 | 9,20 |
| LPA yield | 18,5% | 97,0 | 0,10 | 9,70 |
| **Score** | | | | **90,0** |

Classificação: `excelente`. Elegível: sim. Aprovado: sim (DY ≥ 3% e score ≥ 70).

---

## 8. Contratos de API

### 8.1 `GET /api/v1/bancos/screening`

Parâmetros de consulta, todos opcionais:

| Parâmetro | Tipo | Faixa | Efeito |
|---|---|---|---|
| `roe_min` | float | -100 a 100 | Mantém itens com `roe >= valor`. |
| `p_vp_max` | float | > 0 e <= 20 | Mantém itens com `p_vp <= valor`. |
| `dy_min` | float | 0 a 100 | Mantém itens com `dy >= valor`. |
| `cagr_min` | float | -100 a 100 | Mantém itens com `cagr_lucros >= valor`. |
| `score_min` | float | 0 a 100 | Mantém itens com `score >= valor`. |
| `somente_aprovados` | bool | `false` (default) | Mantém apenas `aprovado == true`. |

Regras:

- Valores nulos ou omitidos não filtram.
- Item com indicador nulo é excluído quando o filtro correspondente é informado.
- Filtros são aplicados antes de `posicao`, destaques e ordenação final.
- `p_vp_max=0` ou valores fora da faixa retornam HTTP 422 pelo FastAPI.
- Percentuais são percentuais (`15` = 15%).

### 8.2 Resposta

```json
{
  "status": "pronto",
  "processados": 18,
  "total": 18,
  "atualizado_em": "2026-12-12T14:30:00Z",
  "total_candidatos": 32,
  "total_bancos": 18,
  "total_analisados": 17,
  "total_aprovados": 5,
  "total_falhas": 1,
  "total_filtrados": 2,
  "filtros": {
    "roe_min": 15.0,
    "p_vp_max": 1.5,
    "dy_min": null,
    "cagr_min": 5.0,
    "score_min": null,
    "somente_aprovados": false
  },
  "destaques": {
    "melhor_roe": {
      "ticker": "ITUB4",
      "empresa": "Itaú Unibanco Holding S.A.",
      "valor": 21.4,
      "unidade": "%",
      "score": 74.6
    },
    "banco_mais_barato": {
      "ticker": "BBAS3",
      "empresa": "Banco do Brasil S.A.",
      "valor": 0.87,
      "unidade": "x",
      "score": 90.0
    },
    "melhor_dy": {
      "ticker": "BBAS3",
      "empresa": "Banco do Brasil S.A.",
      "valor": 8.4,
      "unidade": "%",
      "score": 90.0
    },
    "maior_crescimento": {
      "ticker": "BBAS3",
      "empresa": "Banco do Brasil S.A.",
      "valor": 15.2,
      "unidade": "%",
      "score": 90.0
    }
  },
  "itens": [
    {
      "posicao": 1,
      "ticker": "BBAS3",
      "empresa": "Banco do Brasil S.A.",
      "categoria": "banco_comercial",
      "preco_atual": 51.24,
      "score": 90.0,
      "classificacao": "excelente",
      "aprovado": true,
      "elegivel": true,
      "motivos": [],
      "roe": 18.5,
      "roe_origem": "yahoo",
      "p_vp": 0.87,
      "p_vp_origem": "yahoo",
      "dy": 8.4,
      "dy_origem": "ltm",
      "cagr_lucros": 15.2,
      "cagr_ano_inicial": 2022,
      "cagr_ano_final": 2025,
      "cagr_janela_anos": 3,
      "lpa": 9.48,
      "lpa_origem": "yahoo",
      "lpa_yield": 18.5,
      "status_roe": "bom",
      "status_p_vp": "excelente",
      "status_dy": "excelente",
      "status_cagr": "excelente",
      "status_lpa": "positivo",
      "score_detalhe": {
        "normalizados": {
          "roe": 82.5,
          "p_vp": 94.3,
          "cagr": 90.4,
          "dy": 92.0,
          "lpa": 97.0
        },
        "pesos": {
          "roe": 0.3,
          "p_vp": 0.3,
          "cagr": 0.2,
          "dy": 0.1,
          "lpa": 0.1
        },
        "contribuicoes": {
          "roe": 24.75,
          "p_vp": 28.29,
          "cagr": 18.08,
          "dy": 9.2,
          "lpa": 9.7
        }
      },
      "fonte": "BRAPI + Yahoo Finance",
      "avisos": []
    },
    {
      "posicao": 2,
      "ticker": "ITUB4",
      "empresa": "Itaú Unibanco Holding S.A.",
      "categoria": "banco_comercial",
      "preco_atual": 36.0,
      "score": 74.6,
      "classificacao": "bom",
      "aprovado": false,
      "elegivel": false,
      "motivos": ["P/VP de 1,65 acima do máximo de 1,50."],
      "roe": 21.4,
      "roe_origem": "yahoo",
      "p_vp": 1.65,
      "p_vp_origem": "yahoo",
      "dy": 7.1,
      "dy_origem": "ltm",
      "cagr_lucros": 12.3,
      "cagr_ano_inicial": 2022,
      "cagr_ano_final": 2025,
      "cagr_janela_anos": 3,
      "lpa": 3.95,
      "lpa_origem": "yahoo",
      "lpa_yield": 10.97,
      "status_roe": "excelente",
      "status_p_vp": "regular",
      "status_dy": "bom",
      "status_cagr": "bom",
      "status_lpa": "positivo",
      "score_detalhe": {
        "normalizados": {
          "roe": 92.8,
          "p_vp": 54.5,
          "cagr": 76.5,
          "dy": 81.0,
          "lpa": 69.9
        },
        "pesos": {
          "roe": 0.3,
          "p_vp": 0.3,
          "cagr": 0.2,
          "dy": 0.1,
          "lpa": 0.1
        },
        "contribuicoes": {
          "roe": 27.84,
          "p_vp": 16.35,
          "cagr": 15.3,
          "dy": 8.1,
          "lpa": 6.99
        }
      },
      "fonte": "BRAPI + Yahoo Finance",
      "avisos": []
    }
  ],
  "avisos": [
    "1 banco ficou sem CAGR de lucros por falta de demonstrativos anuais consecutivos."
  ]
}
```

Observações:

- O exemplo é ilustrativo; os valores podem divergir da fonte real.
- `total_aprovados` reflete o snapshot completo; `total_filtrados` reflete o subconjunto exibido.
- `unidade` nos destaques é `%` para ROE, DY e CAGR, e `x` para P/VP.
- `status_*` é sempre `excelente`, `bom`, `regular`, `ruim` ou `indisponivel`.
- `status_lpa` é `positivo`, `negativo` ou `indisponivel`.

### 8.3 `POST /api/v1/bancos/screening/refresh`

Query:

| Parâmetro | Valores | Default | Efeito |
|---|---|---|---|
| `escopo` | `universo`, `piloto` | `universo` | `piloto` usa a lista `BANK_SCREENING_PILOT_TICKERS`. |

Resposta: HTTP 202 com o mesmo schema da leitura, refletindo o estado atual (`calculando` ou snapshot anterior). Se já houver varredura em andamento, não iniciar outra; retornar o progresso atual.

### 8.4 Erros e estados

| Situação | HTTP | Corpo/efeito |
|---|---|---|
| Parâmetro inválido | 422 | Erro padrão do FastAPI. |
| Nenhum snapshot | 200 | `status="vazio"`, `itens=[]`, aviso para gerar o ranking. |
| Varredura em andamento | 200/202 | `status="calculando"` com `processados` e `total`. |
| Snapshot corrompido | 200 | `status="vazio"`, aviso de cache inválido; não retornar 500. |
| Falha de escrita do cache | 200 | Snapshot em memória é retornado; aviso registrado. |
| Falha externa em um ativo | 200 | Item com indicador ausente/motivo ou contagem em `falhas`; aviso geral. |

### 8.5 Rota da página

`GET /bancos` renderiza `app/templates/bank_screening.html` com o contexto:

```python
{"ranking_enabled": settings.ranking_enabled}
```

A página não executa varredura no carregamento; o botão "Gerar ranking"/"Atualizar ranking" dispara o `POST`.

---

## 9. Modelo de dados e persistência

### 9.1 Domínio — `app/models/bank_screening.py`

```python
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

BankCategory = Literal[
    "banco_comercial", "banco_investimento", "banco_digital",
    "holding_bancaria", "instituicao_financeira",
]
IndicatorStatus = Literal["excelente", "bom", "regular", "ruim", "indisponivel"]
ScoreClass = Literal["excelente", "muito_bom", "bom", "regular", "nao_recomendado", "indisponivel"]
Origin = Literal["yahoo", "demonstrativo", "indisponivel"]


@dataclass(frozen=True)
class AnnualProfit:
    ano: int
    lucro_liquido: float


@dataclass(frozen=True)
class BankStatements:
    lucros: tuple[AnnualProfit, ...]
    patrimonio_liquido: float | None = None
    acoes_emitidas: float | None = None
    fonte: str = "Yahoo Finance"


@dataclass(frozen=True)
class BankIndicators:
    roe: float | None
    p_vp: float | None
    dy: float | None
    dy_origem: str
    cagr_lucros: float | None
    cagr_ano_inicial: int | None
    cagr_ano_final: int | None
    cagr_janela_anos: int | None
    lpa: float | None
    lpa_yield: float | None
    roe_origem: str = "indisponivel"
    p_vp_origem: str = "indisponivel"
    lpa_origem: str = "indisponivel"


@dataclass(frozen=True)
class BankScreeningItem:
    ticker: str
    empresa: str
    categoria: BankCategory
    preco_atual: float
    indicadores: BankIndicators
    score: float | None
    classificacao: ScoreClass
    aprovado: bool
    elegivel: bool
    motivos: tuple[str, ...]
    status_roe: IndicatorStatus
    status_p_vp: IndicatorStatus
    status_dy: IndicatorStatus
    status_cagr: IndicatorStatus
    status_lpa: Literal["positivo", "negativo", "indisponivel"]
    normalizados: dict[str, float | None]
    contribuicoes: dict[str, float | None]
    fonte: str
    avisos: tuple[str, ...] = ()


@dataclass(frozen=True)
class BankScreeningSnapshot:
    atualizado_em: datetime
    total_candidatos: int
    total_bancos: int
    total_analisados: int
    total_aprovados: int
    total_falhas: int
    itens: tuple[BankScreeningItem, ...]
    avisos: tuple[str, ...] = ()
```

`posicao` não faz parte do domínio; é atribuída na resposta após filtros e ordenação.

### 9.2 Schemas — `app/schemas/bank_screening.py`

Seguir o padrão de `app/schemas/cash_yield.py` (Pydantic, sem lógica de negócio):

- `BankFilters`
- `ScoreDetail`
- `BankScreeningItemResponse`
- `BankHighlight`
- `BankHighlights`
- `BankScreeningResponse`

Tipos literais devem espelhar os do domínio. `datetime` é serializado em ISO 8601.

### 9.3 Configuração — `app/core/config.py`

Adicionar campos com defaults, mantendo `Settings` imutável:

```python
bank_screening_cache_path: str = os.getenv("BANK_SCREENING_CACHE_PATH", "data/bank_screening_cache.json")
bank_screening_universe_path: str = os.getenv("BANK_SCREENING_UNIVERSE_PATH", "data/bancos_universo.json")
bank_screening_workers: int = int(os.getenv("BANK_SCREENING_WORKERS", "4"))
bank_screening_pilot_tickers: str = os.getenv("BANK_SCREENING_PILOT_TICKERS", "BBAS3,ITUB4,BBDC4,SANB11")
bank_statements_timeout: float = float(os.getenv("BANK_STATEMENTS_TIMEOUT", "15"))
```

Validações no serviço:

- `workers >= 1` (senão usar 1 e registrar aviso);
- `timeout > 0` (senão usar 15 e registrar aviso);
- pilot tickers: split por vírgula, trim, uppercase, dedupe.

### 9.4 Snapshot

Formato JSON (também usado no documento Firestore):

```json
{
  "versao": 1,
  "atualizado_em": "2026-12-12T14:30:00+00:00",
  "total_candidatos": 32,
  "total_bancos": 18,
  "total_analisados": 17,
  "total_aprovados": 5,
  "total_falhas": 1,
  "itens": [],
  "avisos": []
}
```

Regras:

- `_write_cache()` converte `datetime` para ISO antes de gravar.
- `_read_cache()` faz o caminho inverso e valida tipos; qualquer erro resulta em `None` + aviso.
- Snapshot não é apagado por falha de varredura; o último snapshot válido continua disponível.
- `versao` permite evolução futura; versão desconhecida é ignorada com aviso.

### 9.5 Firestore

Reutilizar `FirestoreStateStore`, adicionando um parâmetro opcional de coleção:

```python
class FirestoreStateStore:
    def __init__(self, client=None, collection: str = "cash_yield") -> None:
        ...
    def _document(self, name: str):
        return self._client.collection(f"{settings.firestore_prefix}{self.collection}").document(name)
```

A nova tela usa `FirestoreStateStore(collection="bank_screening")`. O default preserva o cash-yield e os testes existentes.

Se `STORAGE_BACKEND=firestore`, o serviço usa o state store para snapshot e progresso; caso contrário, usa o JSON local.

---

## 10. Backend

### 10.1 Arquivos

**Novos**

- `app/models/bank_screening.py`
- `app/schemas/bank_screening.py`
- `app/services/bank_universe_service.py`
- `app/services/bank_screening_service.py`
- `app/templates/bank_screening.html`
- `app/static/bank-screening.js`
- `app/tests/test_bank_screening.py`
- `app/tests/test_bank_screening_api.py`
- `app/tests/test_bank_screening_ui.js`
- `data/bancos_universo.json`
- `docs/SPEC-screening-bancario.md`

**Alterados**

- `app/models/valuation.py`: adicionar `lpa: float | None = None` ao final de `Fundamentals`.
- `app/services/api_client.py`: preencher `lpa` em `_fundamentals_from_yahoo()` e adicionar `get_bank_statements()`.
- `app/services/ticker_service.py`: delegar `get_bank_statements()` ao `ApiClient`.
- `app/core/config.py`: novas configurações.
- `app/api/routes.py`: importar modelos/schemas, instanciar `bank_screening_service` no nível do módulo e registrar as rotas.
- `app/repositories/firestore_store.py`: parâmetro opcional `collection` no `FirestoreStateStore`.
- `app/static/styles.css`: estilos da tela, cards, filtros, cores e responsividade.
- `app/templates/home.html`, `index.html`, `cash_yield.html`, `cash_yield_update.html`, `fontes_dados.html`: link "Bancos" e bump do CSS.
- `README.md`, `.env.example`.

### 10.2 Extensão do `ApiClient`

Adicionar:

```python
def get_bank_statements(self, ticker: str) -> BankStatements | None:
    """Demonstrativos anuais do Yahoo para o screening bancário; None em falha."""
```

Implementação:

1. Executar `_bank_statements_from_yahoo` em `ThreadPoolExecutor(max_workers=1)` com timeout `settings.bank_statements_timeout`.
2. Usar `yf.Ticker(f"{ticker}.SA").income_stmt` e `.balance_sheet`.
3. Extrair `Net Income` (fallback `NetIncome`) por coluna anual.
4. Extrair o último `Stockholders Equity` (fallback `Common Stock Equity`) não nulo.
5. Extrair `Ordinary Shares Number` (fallback `Share Issued`).
6. Retornar `BankStatements`.
7. Capturar `YFException`, `OSError`, `ValueError`, `TypeError`, `KeyError`, `AttributeError`, `RuntimeError`, `TimeoutError`; logar ticker e tipo, nunca corpo de resposta.
8. Retornar `None` em qualquer falha; o item fica sem CAGR.

`Fundamentals` recebe `lpa=number("trailingEps")` em `_fundamentals_from_yahoo()`. O campo é opcional e retrocompatível com caches antigos.

### 10.3 `BankUniverseService`

Responsabilidades:

- carregar o catálogo local;
- carregar e validar o arquivo de overrides;
- gerar candidatos;
- classificar com base em `Fundamentals.setor` / `Fundamentals.industria`;
- aplicar `incluir`, `excluir` e `preferidos`;
- retornar lista de `(ticker, categoria)` sem duplicar empresa.

Contrato sugerido:

```python
@dataclass(frozen=True)
class BankCandidate:
    ticker: str
    empresa: str
    categoria: BankCategory
    volume_financeiro: float | None


class BankUniverseService:
    def candidates(self) -> tuple[tuple[str, str], ...]: ...
    def classify(self, ticker: str, empresa: str, fundamentos: Fundamentals | None) -> BankCategory | None: ...
    def select(self, candidates: list[BankCandidate]) -> list[BankCandidate]: ...
```

O serviço não faz chamadas de rede; recebe `Fundamentals` já carregados.

### 10.4 `BankScreeningService`

Seguir o padrão de `CashYieldService`:

```python
class BankScreeningService:
    def __init__(self, ticker_service=None, universe_service=None, cache_path=None, state_store=None) -> None: ...
    def status(self) -> tuple[bool, int, int, BankScreeningSnapshot | None]: ...
    def start(self, tickers: list[str] | None = None, wait: bool = False) -> bool: ...
```

Responsabilidades:

- lock e flag `_running` para impedir varredura concorrente;
- `_scan()` em thread daemon;
- progresso `_processed` / `_total`;
- leitura/escrita do snapshot (JSON ou Firestore);
- tratamento de falhas por ativo;
- snapshot com avisos agregados.

Fluxo de `_scan()`:

```text
candidatos = universe.candidates()
para cada candidato (em paralelo, workers):
    fundamentos = ticker_service.get_fundamentals(ticker)
    categoria = universe.classify(...)
    se categoria is None: descartar; senão incluir
selecionados = universe.select(bancos)
para cada banco selecionado (em paralelo, workers):
    asset = load_asset(ticker)
    statements = ticker_service.get_bank_statements(ticker)
    indicadores = calcular_indicadores(asset, fundamentos, statements)
    item = pontuar(indicadores, asset.preco_atual)
ordenar, montar snapshot, persistir
```

`load_asset()` segue o cache do cash-yield: dividendos por 30 dias, preço por 1 dia e ativos não encontrados por 1 dia. Pode reutilizar `AssetCacheRepository` / `FirestoreAssetCache` diretamente; não chamar `CashYieldService` para evitar acoplamento de estado.

Persistência do `AssetData` deve incluir os fundamentos obtidos, para que a próxima varredura reuse ROE/P/VP/LPA:

```python
asset = replace(asset, fundamentos=fundamentos)
asset_cache.save_asset(asset, now)
```

### 10.5 Rotas

Em `app/api/routes.py`, adicionar no nível do módulo:

```python
bank_screening_service = BankScreeningService(ticker_service)
```

Rotas:

```python
@router.get("/bancos", response_class=HTMLResponse)
def bank_screening_page(request: Request):
    return templates.TemplateResponse(
        request, "bank_screening.html", {"ranking_enabled": settings.ranking_enabled}
    )


@router.get("/api/v1/bancos/screening", response_model=BankScreeningResponse)
def get_bank_screening(
    roe_min: float | None = Query(default=None, ge=-100, le=100),
    p_vp_max: float | None = Query(default=None, gt=0, le=20),
    dy_min: float | None = Query(default=None, ge=0, le=100),
    cagr_min: float | None = Query(default=None, ge=-100, le=100),
    score_min: float | None = Query(default=None, ge=0, le=100),
    somente_aprovados: bool = Query(default=False),
):
    return _bank_screening_response(...)


@router.post("/api/v1/bancos/screening/refresh", response_model=BankScreeningResponse, status_code=202)
def refresh_bank_screening(escopo: Literal["universo", "piloto"] = Query(default="universo")):
    ...
```

Preservar o padrão de helpers:

- `_bank_screening_response()` converte domínio → schema e aplica filtros;
- `_bank_screening_filter()` é função pura, testável;
- `_bank_screening_highlights()` é função pura, testável.

### 10.6 Filtros e destaques

Filtro:

```python
def matches(item: BankScreeningItem, filtros: BankFilters) -> bool:
    if filtros.roe_min is not None and (item.indicadores.roe is None or item.indicadores.roe < filtros.roe_min):
        return False
    if filtros.p_vp_max is not None and (item.indicadores.p_vp is None or item.indicadores.p_vp > filtros.p_vp_max):
        return False
    if filtros.dy_min is not None and (item.indicadores.dy is None or item.indicadores.dy < filtros.dy_min):
        return False
    if filtros.cagr_min is not None and (item.indicadores.cagr_lucros is None or item.indicadores.cagr_lucros < filtros.cagr_min):
        return False
    if filtros.score_min is not None and (item.score is None or item.score < filtros.score_min):
        return False
    if filtros.somente_aprovados and not item.aprovado:
        return False
    return True
```

Destaques, sobre o conjunto filtrado:

- `melhor_roe`: maior `roe` não nulo;
- `banco_mais_barato`: menor `p_vp` não nulo;
- `melhor_dy`: maior `dy` não nulo;
- `maior_crescimento`: maior `cagr_lucros` não nulo;
- empate: maior score, depois ticker ascendente;
- sem itens: todos os campos `None`.

### 10.7 Logs e segurança

- Logar ticker, provedor e tipo de exceção; nunca chave, URL autenticada ou corpo de resposta.
- Não logar `brapi_api_key`, headers ou payloads completos.
- Validar tickers com `TickerService.validate()` antes de qualquer consulta externa.
- Não aceitar caminho de arquivo, URL ou nome de coleção pela requisição.
- O cache é gravado apenas em caminho configurado no servidor.
- A varredura é somente leitura nas fontes externas; não há escrita em Firestore de mercado.
- O endpoint de refresh não exige autenticação, igual ao cash-yield; o lock impede varreduras simultâneas. Não adicionar rate limit sem decisão de infraestrutura.

---

## 11. Frontend

### 11.1 Template `app/templates/bank_screening.html`

Estrutura mínima:

```html
<header class="topbar">
  <!-- brand igual às demais páginas -->
  <nav class="main-nav" aria-label="Navegação principal">
    <a href="/">Notícias</a>
    <a href="/calculadora">Calculadora</a>
    <a href="/cash-yield">Cash-yield</a>
    <a href="/bancos" aria-current="page">Bancos</a>
    <a href="/como-funciona">Como funciona</a>
    <a href="/ranking" {% if not ranking_enabled %}hidden{% endif %}>Ranking Bazin</a>
  </nav>
  <!-- theme-toggle igual às demais páginas -->
</header>

<section class="page-section">
  <div class="section-heading section-heading-row">
    <div>
      <p class="eyebrow">Screening fundamentalista</p>
      <h1>Screening Bancário</h1>
      <p class="section-subtitle">Bancos da B3 avaliados por ROE, P/VP, CAGR de lucros, Dividend Yield e LPA.</p>
    </div>
    <button id="bank-screening-refresh" class="secondary-button" type="button">Atualizar ranking</button>
  </div>

  <p id="bank-screening-status" class="rate-label" role="status" aria-live="polite"></p>
  <p id="bank-screening-message" class="message" role="alert" aria-live="polite"></p>

  <section class="metrics-grid bank-highlights" aria-label="Destaques do screening">
    <article class="metric-card" id="bank-highlight-roe">...</article>
    <article class="metric-card" id="bank-highlight-pvp">...</article>
    <article class="metric-card" id="bank-highlight-dy">...</article>
    <article class="metric-card" id="bank-highlight-cagr">...</article>
  </section>

  <form id="bank-filters" class="panel bank-filters" novalidate>
    <label for="bank-roe-min">ROE mínimo (%)<input id="bank-roe-min" name="roe_min" type="number" step="0.1" min="-100" max="100" placeholder="15"></label>
    <label for="bank-pvp-max">P/VP máximo<input id="bank-pvp-max" name="p_vp_max" type="number" step="0.01" min="0.01" max="20" placeholder="1,5"></label>
    <label for="bank-dy-min">Dividend Yield mínimo (%)<input id="bank-dy-min" name="dy_min" type="number" step="0.1" min="0" max="100" placeholder="3"></label>
    <label for="bank-cagr-min">CAGR Lucros mínimo (%)<input id="bank-cagr-min" name="cagr_min" type="number" step="0.1" min="-100" max="100" placeholder="5"></label>
    <label for="bank-score-min">Score mínimo<input id="bank-score-min" name="score_min" type="number" step="0.1" min="0" max="100" placeholder="70"></label>
    <div class="bank-filter-actions">
      <button id="bank-filter-apply" class="secondary-button" type="submit">Aplicar Filtros</button>
      <button id="bank-filter-clear" class="secondary-button" type="button">Limpar</button>
    </div>
  </form>

  <div class="table-wrap">
    <table>
      <thead>
        <tr>
          <th scope="col">Ranking</th>
          <th scope="col"><button class="sort-button" data-sort="ticker">Ticker</button></th>
          <th scope="col"><button class="sort-button" data-sort="empresa">Empresa</button></th>
          <th scope="col"><button class="sort-button" data-sort="score">Score</button></th>
          <th scope="col"><button class="sort-button" data-sort="roe">ROE</button></th>
          <th scope="col"><button class="sort-button" data-sort="p_vp">P/VP</button></th>
          <th scope="col"><button class="sort-button" data-sort="dy">DY</button></th>
          <th scope="col"><button class="sort-button" data-sort="cagr_lucros">CAGR Lucros</button></th>
          <th scope="col"><button class="sort-button" data-sort="lpa">LPA</button></th>
        </tr>
      </thead>
      <tbody id="bank-screening-body">
        <tr><td colspan="9" class="empty-state">O ranking ainda não foi gerado.</td></tr>
      </tbody>
    </table>
  </div>

  <article class="panel interpretation">
    <h3>Critérios e limitações</h3>
    <!-- texto fixo: pesos, aprovação, origem dos dados, CAGR até 5 anos, LTM, ausência de recomendação -->
  </article>
</section>
<script src="/static/bank-screening.js?v=1" defer></script>
```

IDs obrigatórios para o JS e para os testes:

`bank-screening-refresh`, `bank-screening-status`, `bank-screening-message`, `bank-screening-body`, `bank-filters`, `bank-roe-min`, `bank-pvp-max`, `bank-dy-min`, `bank-cagr-min`, `bank-score-min`, `bank-filter-apply`, `bank-filter-clear`, `bank-highlight-roe`, `bank-highlight-pvp`, `bank-highlight-dy`, `bank-highlight-cagr`, `theme-toggle`.

### 11.2 Comportamento do JS

1. **Carga inicial**
   - `GET /api/v1/bancos/screening` sem filtros.
   - Renderiza status, destaques, tabela e mensagem.
   - Se `status="vazio"`, mostra estado vazio com instrução para gerar o ranking.

2. **Aplicar filtros**
   - Lê os cinco inputs; campo vazio = sem filtro.
   - Valida faixas no cliente; em erro, exibe mensagem e não chama a API.
   - Monta query string apenas com valores preenchidos.
   - `GET /api/v1/bancos/screening?roe_min=...&p_vp_max=...`.
   - Atualiza a URL com `history.replaceState` (opcional, mas recomendado para compartilhar o filtro).
   - Re-renderiza tabela, destaques e status.

3. **Limpar**
   - Reseta o formulário, remove a query string e recarrega sem filtros.

4. **Atualizar ranking**
   - `POST /api/v1/bancos/screening/refresh?escopo=universo`.
   - Desabilita botões; mostra `Analisando bancos: X de Y...`.
   - Polling a cada 3 segundos com `setTimeout`, até `status != "calculando"`.
   - Mantém os filtros atuais durante a atualização.
   - Em erro, reabilita botões e exibe mensagem.

5. **Ordenação**
   - Ordenação inicial: `score` decrescente, com `null` por último.
   - Clique no cabeçalho alterna asc/desc; `aria-sort` é atualizado.
   - `posicao` não é recalculada ao ordenar por outra coluna; é o ranking pelo score.
   - Reutiliza os itens carregados, sem nova chamada à API.

6. **Formatação**
   - Percentuais: `Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })` + `%`.
   - P/VP: duas casas decimais.
   - LPA: duas casas decimais, sem símbolo de moeda na tabela (o cabeçalho indica R$).
   - `null`/`undefined`: `—`.
   - Score: uma casa decimal.

7. **Cores**
   - Cada célula de indicador recebe `class="indicator indicator-{status}"`.
   - `title` com o status legível e, no CAGR, a janela (`"2022–2025 (3a)"`).
   - Linha aprovada recebe `class="row-aprovado"` e badge "Aprovado".
   - Linha não aprovada pode ter `title` com `motivos`.

8. **Segurança e acessibilidade**
   - Usar `textContent` e `replaceChildren`, nunca `innerHTML` com dados da API.
   - Inputs com `label`, `aria-live` para status/mensagem e `scope="col"` nos cabeçalhos.
   - Botões com `type="button"` quando não submetem o formulário.
   - Tema claro/escuro igual às outras páginas, persistido em `localStorage` (`bazin-theme`).

### 11.3 Cores e classes

| Status | Classe | Cor |
|---|---|---|
| `excelente` | `indicator-excelente` | `var(--green-dark)` |
| `bom` | `indicator-bom` | `var(--green)` |
| `regular` | `indicator-regular` | `var(--yellow)` com fundo suave |
| `ruim` | `indicator-ruim` | `var(--red)` |
| `indisponivel` | `indicator-indisponivel` | `var(--muted)` |

Faixas de status:

- ROE: `>=20` excelente; `>=15` bom; `>=10` regular; `<10` ruim.
- P/VP: `<1` excelente; `<=1,5` bom; `<=2` regular; `>2` ruim.
- DY: `>=8` excelente; `>=6` bom; `>=3` regular; `<3` ruim.
- CAGR: `>=15` excelente; `>=10` bom; `>=5` regular; `<5` ruim.
- LPA: `>=0` positivo; `<0` negativo; ausente indisponível. LPA não recebe cor de "excelente/bom/regular/ruim".

Score:

| Faixa | Classe |
|---|---|
| `>=90` | `score-excelente` |
| `>=80` | `score-muito-bom` |
| `>=70` | `score-bom` |
| `>=60` | `score-regular` |
| `<60` | `score-nao-recomendado` |

As classes de score podem reutilizar as cores dos indicadores, com rótulo textual para não depender só de cor.

### 11.4 Cards de destaque

Cada card contém:

```text
[Título]
[Empresa (ticker)]
[Indicador]: [valor]
```

Exemplo:

```text
Melhor ROE
Itaú Unibanco (ITUB4)
ROE: 21,4%
```

Títulos:

- "Melhor Banco por ROE"
- "Banco Mais Barato"
- "Melhor Pagador de Dividendos"
- "Maior Crescimento"

Se não houver item com o indicador, exibir `—` e "Sem dados no filtro atual". Não usar emojis como única informação; se usados, `aria-hidden="true"`.

### 11.5 CSS

Adicionar em `app/static/styles.css`:

- `.bank-filters`: grid responsivo de 5 campos + ações; em telas menores, 2 colunas e depois 1.
- `.bank-filter-actions`: alinhamento dos botões.
- `.bank-highlights`: reaproveitar `.metrics-grid`, garantindo 4 colunas no desktop e 2/1 no mobile.
- `.indicator`, `.indicator-excelente`, `.indicator-bom`, `.indicator-regular`, `.indicator-ruim`, `.indicator-indisponivel`.
- `.row-aprovado`: borda esquerda verde e fundo suave via `color-mix`.
- `.score-excelente`, `.score-muito-bom`, `.score-bom`, `.score-regular`, `.score-nao-recomendado`.
- `.bank-name`: empresa + badge com quebra de linha.
- Ajustes de contraste para tema claro/escuro usando as variáveis existentes.

Atualizar `?v=` do CSS em todos os templates para o próximo valor (hoje `15`; usar `16`). Atualizar `bank-screening.js?v=1` no novo template.

### 11.6 Navegação

Adicionar `<a href="/bancos">Bancos</a>` em:

- `app/templates/home.html`
- `app/templates/index.html`
- `app/templates/cash_yield.html`
- `app/templates/cash_yield_update.html`
- `app/templates/fontes_dados.html`
- `app/templates/bank_screening.html` (com `aria-current="page"`)

Manter a ordem: Notícias, Calculadora, Cash-yield, Bancos, Como funciona, Ranking Bazin. A página `/gerarlista` continua sem o link de ranking conforme o padrão atual.

---

## 12. Testes e critérios de aceite

### 12.1 Testes unitários — `app/tests/test_bank_screening.py`

Cobrir, no mínimo:

**Normalização e score**

- pesos somam 1,0;
- ROE 0/10/15/20/25 e valores fora da faixa;
- P/VP 0,7/1,0/1,5/2,0/2,5 e valores fora da faixa;
- interpolação de CAGR, DY e LPA yield;
- score máximo 100 e mínimo 0;
- arredondamento para uma casa;
- classificação em todas as fronteiras (89,9/90,0; 79,9/80,0; 69,9/70,0; 59,9/60,0);
- exemplo da §7.6.

**Indicadores**

- ROE usa Yahoo quando presente;
- ROE usa fallback contábil quando Yahoo é `None`;
- ROE indisponível com patrimônio <= 0;
- P/VP usa Yahoo; fallback só para `STOCK`;
- DY prefere LTM; fallback para último ano civil; `0.0` para histórico zerado; `None` sem histórico;
- CAGR com 5, 4 e 3 observações; sequência com lacuna; primeiro/último lucro <= 0; janela exposta corretamente;
- LPA usa Yahoo; fallback lucro ÷ ações; LPA yield correto; LPA negativo.

**Elegibilidade e ranking**

- aprovado exige ROE, P/VP, CAGR, DY e score;
- elegível sem DY/score;
- `motivos` corretos para cada critério;
- ordenação score desc, nulos por último, desempate por LPA yield e ticker;
- filtros de cada campo;
- `somente_aprovados`;
- destaques corretos e `None` quando não há dados.

**Universo**

- candidato por nome (`BANCO`) incluído;
- holding genérica excluída;
- `ITSA4` incluído via override;
- `BPAC11` classificado como banco de investimento via override;
- seguradora excluída;
- uma classe por empresa (`BBDC4` em vez de `BBDC3`, `SANB11` em vez de `SANB3`/`SANB4`);
- arquivo de overrides inválido não derruba o serviço.

**Serviço e snapshot**

- snapshot roundtrip JSON (`datetime`, tuplas, dicts);
- snapshot corrompido retorna `None` + aviso;
- progresso e lock impedem varredura concorrente;
- falha de um ativo não interrompe os demais;
- cache de ativo reutilizado;
- `wait=True` em teste para determinismo;
- Firestore state store com coleção `bank_screening` (fake client).

### 12.2 Testes de API — `app/tests/test_bank_screening_api.py`

- `GET /bancos` retorna 200 e contém `bank-screening-body`, filtros e título;
- link "Bancos" presente na navegação;
- `GET /api/v1/bancos/screening` sem snapshot retorna `status="vazio"`;
- com snapshot fake, retorna itens e schema;
- filtros `roe_min`, `p_vp_max`, `dy_min`, `cagr_min`, `score_min` funcionam;
- filtro com indicador nulo exclui o item;
- `somente_aprovados=true` funciona;
- parâmetros inválidos retornam 422;
- `POST /api/v1/bancos/screening/refresh` retorna 202 e chama `start()`;
- `escopo=piloto` usa a lista piloto;
- `escopo=outro` retorna 422;
- segunda chamada durante execução não inicia outra varredura;
- snapshot corrompido não retorna 500;
- resposta não expõe chaves ou URLs.

Usar `monkeypatch.setattr(routes, "bank_screening_service", fake)` para isolar chamadas externas.

### 12.3 Testes de UI — `app/tests/test_bank_screening_ui.js`

Seguir o padrão de `test_cash_yield_ui.js` (DOM stub com `node:vm`):

- IDs obrigatórios existem no script/template;
- linha renderiza 9 colunas na ordem da tabela;
- score, ROE, P/VP, DY, CAGR e LPA formatados em pt-BR;
- classes de cor por status;
- linha aprovada recebe `row-aprovado` e badge;
- destaques preenchidos;
- estado vazio ocupa 9 colunas;
- filtro vazio não envia parâmetros;
- filtro preenchido envia query correta;
- erro de fetch exibe mensagem e reabilita botões;
- ordenação por score desc e alternância asc/desc;
- `textContent` é usado para dados da API (sem `innerHTML`).

### 12.4 Regressão

Executar:

```bash
python -m pytest --cov=app --cov=src --cov-report=term-missing
node --test app/tests/test_ranking_ui.js app/tests/test_asset_search.js app/tests/test_cash_yield_ui.js app/tests/test_bank_screening_ui.js
```

Critérios:

- nenhum teste existente quebra;
- cobertura dos novos módulos compatível com o padrão do projeto;
- contratos de `/api/v1/valuation`, `/api/v1/cash-yield`, `/api/v1/ranking`, `/api/v1/comparison` e `/api/v1/market` inalterados.

### 12.5 Checklist de aceite

- [ ] `/bancos` abre com o layout consistente e link na navegação.
- [ ] Universo contém apenas bancos/holdings bancárias, sem seguradoras ou classes duplicadas.
- [ ] ROE, P/VP, DY, CAGR e LPA são exibidos; ausentes aparecem como `—`.
- [ ] Score de 0 a 100 segue a fórmula e os pesos documentados.
- [ ] Filtros funcionam e são refletidos nos cards e no ranking.
- [ ] Cores de ROE, P/VP e DY seguem as faixas da tarefa; CAGR tem faixa análoga.
- [ ] Bancos aprovados são destacados.
- [ ] Ordenação padrão é score decrescente.
- [ ] Cards mostram os quatro destaques corretos.
- [ ] Atualização em background mostra progresso e não permite varredura concorrente.
- [ ] Snapshot persiste entre reinícios (JSON/Firestore).
- [ ] Nenhum dado ausente é inventado; a janela do CAGR é transparente.
- [ ] Logs não expõem segredos.
- [ ] README e `.env.example` atualizados.

---

## 13. Ordem de implementação e documentação

### 13.1 Fases

| Fase | Entrega | Dependências |
|---|---|---|
| F0 | Modelos, schemas, config e arquivo de universo | Nenhuma |
| F1 | `ApiClient.get_bank_statements`, `lpa`, `TickerService` | F0 |
| F2 | `BankUniverseService`, `BankScreeningService`, score e cache | F1 |
| F3 | Rotas e API | F2 |
| F4 | Template, JS, CSS e navegação | F3 |
| F5 | Testes, README, `.env.example` e revisão de segurança | F4 |

### 13.2 README

Adicionar:

- página `/bancos` na lista de páginas;
- explicação dos cinco indicadores, pesos, critérios de aprovação e limitações;
- endpoint `GET /api/v1/bancos/screening`;
- endpoint `POST /api/v1/bancos/screening/refresh`;
- variáveis `BANK_SCREENING_CACHE_PATH`, `BANK_SCREENING_UNIVERSE_PATH`, `BANK_SCREENING_WORKERS`, `BANK_SCREENING_PILOT_TICKERS` e `BANK_STATEMENTS_TIMEOUT`;
- aviso de que o CAGR usa até 5 anos fiscais e pode ter janela menor;
- aviso de que LTM depende de datas de pagamento da fonte;
- aviso de que a tela é educacional e não é recomendação.

### 13.3 `.env.example`

Adicionar bloco:

```env
# Screening bancário.
BANK_SCREENING_CACHE_PATH=data/bank_screening_cache.json
BANK_SCREENING_UNIVERSE_PATH=data/bancos_universo.json
BANK_SCREENING_WORKERS=4
BANK_SCREENING_PILOT_TICKERS=BBAS3,ITUB4,BBDC4,SANB11
BANK_STATEMENTS_TIMEOUT=15
```

### 13.4 Compatibilidade e migração

- `Fundamentals.lpa` tem default `None`; caches SQLite/Firestore antigos continuam válidos.
- `FirestoreStateStore` ganha parâmetro opcional com default `"cash_yield"`; nenhum chamador existente precisa mudar.
- Nenhuma tabela existente é alterada.
- O novo snapshot usa arquivo/coleção próprios; não sobrescreve `data/cash_yield_cache.json`.
- A nova tela pode ser lançada sem habilitar ranking; `ENABLE_RANKING` não afeta `/bancos`.

---

## 14. Pendências para validação de produto

Estas decisões não bloqueiam a implementação porque os defaults estão definidos, mas devem ser confirmadas antes do lançamento:

1. **Peso do LPA.** A tarefa atribui 10% ao LPA e também diz que ele serve apenas para desempate/exibição. Default desta SPEC: 10% via LPA yield + LPA absoluto como desempate. Se a intenção for "apenas desempate", definir `PESO_LPA = 0` e renormalizar os demais pesos (30/30/20/10 → 33,33/33,33/22,22/11,11), ajustando testes e exemplos.
2. **Janela do CAGR.** A tarefa pede 5 anos, mas a fonte gratuita normalmente entrega 4 observações anuais. Default: usar até 5 observações e exibir a janela real. Se o produto exigir estritamente 5 intervalos (6 observações), muitos bancos ficarão sem score; será necessário acumular histórico próprio no pipeline.
3. **Escopo do universo.** Default: bancos comerciais, banco de investimento, holdings bancárias e instituições financeiras com nome "Banco". Seguradoras, corretoras, bolsas, gestoras e BDRs ficam fora. Confirmar se alguma delas deve entrar.
4. **Filtros padrão.** Default: todos os bancos, sem filtros preenchidos; aprovados apenas destacados. Confirmar se a tela deve abrir somente com aprovados.
5. **Origem do DY.** Default: LTM quando disponível; caso contrário, último ano civil. Confirmar se o produto aceita a mistura de origens com rótulo explícito ou se prefere sempre o último ano civil para comparabilidade.
6. **Moeda e units.** Default: usar os valores do Yahoo por ticker, sem converter units para ações. Confirmar se `SANB11`/`BPAC11` devem ser avaliados por unit ou por ação ordinária.

---

## 15. Referências

- [`tarefa.txt`](../../../tarefa.txt) — requisitos originais.
- [`AGENTS.md`](../AGENTS.md) — regras locais do projeto.
- [`../../AGENTS.md`](../../../AGENTS.md) — governança do workspace.
- [`../../rules/backend-python.md`](../../../rules/backend-python.md) — padrões Python/FastAPI/pytest.
- [`../../rules/frontend-typescript.md`](../../../rules/frontend-typescript.md) — padrões de frontend (quando aplicável ao JS puro).
- [`SPEC-implementacao-pipeline-mercado.md`](SPEC-implementacao-pipeline-mercado.md) — referência de formato de SPEC e decisões de arquitetura.
- [`app/services/cash_yield_service.py`](../app/services/cash_yield_service.py) — padrão de varredura, cache e snapshot.
- [`app/services/api_client.py`](../app/services/api_client.py) — acesso a BRAPI/Yahoo.
- [`app/services/bazin_analysis.py`](../app/services/bazin_analysis.py) — classificação setorial e indicadores de saúde.
- [`app/static/cash-yield.js`](../app/static/cash-yield.js) — padrão de tabela, polling e tema.
- [`app/tests/test_cash_yield_ui.js`](../app/tests/test_cash_yield_ui.js) — padrão de teste Node com DOM stub.
