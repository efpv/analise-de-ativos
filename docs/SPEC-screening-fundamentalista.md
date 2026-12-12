# SPEC de Implementação — Screening Fundamentalista Universal

**Versão:** 1.0  
**Data:** 2026-12-12  
**Status:** Proposta para implementação. As pendências de produto estão em §16; os defaults desta SPEC permitem implementar sem bloqueio.  
**Repositório:** `developer/analise-de-ativos`  
**Documento de origem:** [`tarefa.txt`](../../../tarefa.txt)  
**Regras locais:** [`AGENTS.md`](../AGENTS.md) e [`../../AGENTS.md`](../../../AGENTS.md)

> Esta SPEC descreve **como implementar** a tela de screening fundamentalista universal descrita em `tarefa.txt`. A entrega é aditiva: cria uma página nova (`/empresas`), endpoints próprios e um snapshot próprio, sem alterar os contratos de valuation, cash-yield, ranking, comparação, mercado ou da tela de bancos.

---

## 1. Resumo executivo

Criar a página `/empresas` ("Empresas de Qualidade") que:

- monta o universo de empresas da B3 a partir do catálogo local, sem ETFs, FIIs, BDRs, fundos e frações;
- coleta preço, dividendos e fundamentos usando as integrações já existentes (BRAPI/Yahoo Finance);
- calcula ROE, ROIC, CAGR de lucros, CAGR de receita, margem líquida, dívida líquida/EBITDA, P/L, P/VP, Dividend Yield e valor de mercado;
- aplica critérios objetivos de elegibilidade e exclusão;
- gera um score de 0 a 100 com pesos 25/25/20/10/10/5/5;
- apresenta cards de resumo, filtros dinâmicos, tabela ordenável e modal de detalhes;
- exporta o resultado filtrado em CSV, Excel (`.xlsx`) e PDF;
- atualiza em segundo plano, com progresso, lock e snapshot persistido em JSON ou Firestore.

A tela **lê somente o snapshot** em requisições `GET`. A coleta externa acontece apenas no `POST .../refresh`, seguindo o padrão já usado pelo cash-yield e pelo screening bancário.

---

## 2. Escopo

### 2.1 Entrega

1. Rota HTML `GET /empresas`.
2. Endpoint de leitura `GET /api/v1/empresas/screening`.
3. Endpoint de atualização `POST /api/v1/empresas/screening/refresh` (HTTP 202).
4. Endpoint de exportação `GET /api/v1/empresas/screening/export` (`csv`, `xlsx`, `pdf`).
5. Serviço de universo, coleta, cálculo, score, ranking e snapshot.
6. Cache de métricas por ativo e snapshot em JSON/Firestore.
7. Template `app/templates/company_screening.html`, script `app/static/company-screening.js` e estilos em `app/static/styles.css`.
8. Link "Empresas" na navegação de todas as páginas.
9. Testes unitários, de API, de exportação e de UI.
10. Atualização de `README.md`, `.env.example` e `docs/`.

### 2.2 Fora do escopo da v1

- Carteira Inteligente / botão "Montar Carteira" (funcionalidade futura da tarefa).
- Gráficos históricos de 1, 3, 5 e 10 anos.
- Inclusão de ETFs, FIIs, BDRs, fundos, FI-AGRO, FI-INFRA, FIP e FIDC.
- Nova fonte paga, scraping do Fundamentus ou assinatura de API.
- Alteração dos contratos existentes de `/api/v1/valuation`, `/api/v1/comparison`, `/api/v1/ranking`, `/api/v1/cash-yield`, `/api/v1/market` e `/api/v1/bancos/screening`.
- Autenticação, multiusuário, persistência de carteira ou alertas.
- Estimativa de indicador ausente. Indicador ausente é exibido como indisponível e impede o score; nunca é inventado.
- Ajuste fino de setores/segmentos em português para toda a B3. A v1 traduz apenas o setor GICS e mantém o segmento como retornado pelo Yahoo.

### 2.3 Invariantes

1. Nenhum endpoint, schema, teste ou regra existente muda de contrato.
2. Instâncias de serviços no nível do módulo em `app/api/routes.py` continuam no nível do módulo para permitir `monkeypatch.setattr(routes, ...)`.
3. Helpers `_calculate()` e `_response()` não são alterados.
4. `app/` não importa módulos de `src/` além do que já é permitido hoje.
5. Logs não expõem chaves, tokens, URLs autenticadas ou corpo de resposta.
6. Requisições `GET` não disparam varredura pesada; somente `POST .../refresh` inicia coleta.
7. Toda saída de dados externos é renderizada com `textContent` no frontend, nunca com `innerHTML` contendo dados de terceiros.
8. A tela universal não depende do serviço bancário. As regras compartilhadas são extraídas para helpers puros, não importadas de `bank_screening_service`.

---

## 3. Diagnóstico da base atual

### 3.1 Componentes reutilizáveis

| Necessidade | Componente existente | Uso na nova tela |
|---|---|---|
| Catálogo de ativos | `data/ativos_b3.json` | Universo de candidatos (`STOCK` e `UNIT`). |
| Preço e dividendos | `TickerService`, `ApiClient`, `AssetCacheRepository` / `FirestoreAssetCache` | Preço atual, histórico anual e pagamentos LTM. |
| Fundamentos estáticos | `ApiClient.get_fundamentals()` e `Fundamentals` | ROE, P/VP, LPA, dívida líquida, EBITDA, setor e indústria. |
| Demonstrativos anuais | `ApiClient.get_bank_statements()` | Referência de extração de `income_stmt` e `balance_sheet`; a tela universal cria uma versão mais completa. |
| Padrão de varredura | `CashYieldService` e `BankScreeningService` | Thread em background, progresso, lock, snapshot JSON/Firestore e polling. |
| Layout e tema | `styles.css`, `home.html`, `cash_yield.html`, `bank_screening.html` | Topbar, cards, painéis, tabela, badges, tema escuro/claro e responsividade. |
| Testes de UI | `app/tests/test_cash_yield_ui.js` e `app/tests/test_bank_screening_ui.js` | Testes Node com DOM stub via `node:vm`. |
| Exportação | — | Novo serviço de exportação com `csv`, `openpyxl` e `reportlab`. |

### 3.2 Lacunas em relação à tarefa

| Requisito | Estado atual | Lacuna | Solução proposta |
|---|---|---|---|
| Universo de empresas | Catálogo tem `ticker`, `symbol`, `company` e `type`, sem setor. | Não há indicação de empresa elegível nem deduplicação de classes. | Filtrar `STOCK`/`UNIT`, remover frações `F`, agrupar por prefixo e escolher uma classe por empresa. |
| Setor e segmento | Yahoo retorna `sector` e `industry` em inglês. | Não há tradução nem persistência. | Mapear setor GICS para português; expor `industry` como segmento. |
| ROE | `Fundamentals.roe` já existe. | Pode vir nulo. | Fallback: lucro líquido anual ÷ patrimônio líquido. |
| ROIC | Não é coletado. | Ausente. | Calcular NOPAT ÷ capital investido a partir dos demonstrativos anuais. |
| CAGR Lucros | A tela de bancos calcula até 5 anos fiscais. | A tela universal precisa do mesmo cálculo, com janela explícita. | Reutilizar a mesma regra em helper puro. |
| CAGR Receita | Não é coletado. | Ausente. | Calcular com a linha `Total Revenue` dos demonstrativos anuais. |
| Margem Líquida | Não é coletada. | Ausente. | Lucro líquido ÷ receita; fallback `profitMargins`. |
| Dívida Líquida/EBITDA | `Fundamentals` tem dívida líquida e EBITDA, mas não o múltiplo. | Ausente. | Calcular `(dívida total - caixa) ÷ EBITDA`; fallback com os campos do Yahoo. |
| P/L | Não é coletado. | Ausente. | `trailingPE`; fallback preço ÷ LPA ou valor de mercado ÷ lucro líquido. |
| P/VP | `Fundamentals.p_vp` já existe. | Pode vir nulo. | Fallback valor de mercado ÷ patrimônio líquido; para `UNIT`, usar apenas Yahoo. |
| Dividend Yield | `ValuationService` e a tela de bancos calculam DY. | A tarefa não define a janela. | Preferir LTM; sem datas de pagamento, usar último ano civil encerrado, com origem explícita. |
| Valor de Mercado | Não é coletado. | Ausente. | `marketCap`; fallback preço × ações emitidas. |
| Margem EBITDA / EV/EBITDA | Não são coletados. | Ausentes no modal. | Calcular a partir de EBITDA, receita, dívida líquida e valor de mercado; fallback Yahoo. |
| Score universal | Não existe. | A tarefa mistura valores percentuais e notas normalizadas. | Normalizar cada indicador para 0–100 por âncoras e aplicar os pesos da tarefa. |
| Exportação | Não existe. | CSV, Excel e PDF ausentes. | Endpoint dedicado com as mesmas regras de filtro e ordenação. |
| Tela e API | Não existem. | — | Criar página, endpoints, serviço, cache e testes. |

### 3.3 Evidência da fonte e limites

A integração atual já usa Yahoo Finance para fundamentos e demonstrativos. Os dados são gratuitos, mas instáveis:

- `returnOnEquity`, `priceToBook`, `trailingPE`, `marketCap`, `ebitda` e `profitMargins` podem vir nulos;
- `income_stmt` e `balance_sheet` podem ter menos de cinco anos fiscais;
- empresas financeiras não têm `Dívida Líquida/EBITDA` comparável;
- units podem ter LPA e valor patrimonial por ação incompatíveis com a cotação da unit;
- o Yahoo informa data ex-dividendo, não data de pagamento, o que limita o DY LTM.

Consequências obrigatórias:

- nenhum indicador ausente pode ser estimado ou preenchido com zero;
- a janela efetiva do CAGR deve ser exibida;
- a origem de cada indicador deve ser auditável;
- o snapshot deve registrar `atualizado_em` e avisos;
- a tela deve deixar claro que os dados são educacionais e não constituem recomendação.

### 3.4 Situação da branch

A branch atual contém a implementação em andamento do screening bancário (`/bancos`), ainda não commitada. Esta SPEC:

- reutiliza os **padrões** (serviço em background, snapshot, cache, template, testes), não o serviço bancário;
- não altera o comportamento de `/bancos`;
- pode compartilhar helpers puros de dividendos, CAGR e normalização, desde que os testes existentes continuem passando.

---

## 4. Decisões de implementação

| # | Decisão | Justificativa |
|---|---|---|
| D1 | A tela lê exclusivamente o snapshot local/Firestore; a coleta ocorre apenas no `POST .../refresh`. | Atende ao requisito de usar dados armazenados e evita varredura a cada `GET`. |
| D2 | A fonte de coleta é a integração já existente: catálogo local + BRAPI/Yahoo Finance. | Não introduz fonte paga nem scraping. |
| D3 | O universo é `STOCK` + `UNIT`, sem tickers terminados em `F`, ETFs, FIIs, BDRs ou fundos. | Evita comparar modelos de negócio, moedas e classes diferentes. |
| D4 | Uma classe por empresa, agrupada pelos quatro primeiros caracteres do ticker. | Evita duplicar `ITUB3`/`ITUB4`, `PETR3`/`PETR4`, `SANB3`/`SANB4`/`SANB11`. |
| D5 | O servidor calcula indicadores, status de cor, score, classificação e motivos; o frontend apenas renderiza. | Fonte única de verdade, testável e sem divergência entre tabela, modal e exportação. |
| D6 | A fórmula da tarefa é interpretada como soma ponderada de **notas normalizadas** de 0 a 100, não de percentuais brutos. | A fórmula original mistura percentuais e notas; sem normalização, ROIC e ROE dominariam de forma arbitrária. |
| D7 | Sem imputação: se qualquer componente do score faltar, `score=None`, `classificacao="indisponivel"` e `aprovado=False`. | Transparência e reprodutibilidade. |
| D8 | Indicadores do setor financeiro (`ROIC` e `Dívida Líquida/EBITDA`) são marcados como não aplicáveis. | Bancos, seguradoras e corretoras têm estrutura de capital diferente; continuam na tela `/bancos`. |
| D9 | O CAGR usa até cinco anos fiscais, a maior sequência consecutiva terminando no último ano, com no mínimo 4 observações anuais. | É o máximo confiável da fonte gratuita; a janela real é exibida. |
| D10 | O DY prefere LTM quando há pagamentos datados; caso contrário, usa o último ano civil encerrado. | Atende à tarefa sem esconder a limitação da fonte. |
| D11 | Percentuais na API de empresas são percentuais (`15` = 15%). A taxa Bazin continua decimal (`0.06`). | A tela trabalha com indicadores percentuais; não confundir com o contrato existente. |
| D12 | Filtros e ordenação padrão são calculados no servidor; o frontend pode reordenar os itens já carregados. | URL compartilhável, testes de contrato e resposta rápida. |
| D13 | O snapshot é JSON por padrão e Firestore quando `STORAGE_BACKEND=firestore`. | Mesmo comportamento do cash-yield e do screening bancário. |
| D14 | Exportação é server-side: CSV com `csv` da stdlib, XLSX com `openpyxl` e PDF com `reportlab`. | Garante arquivos reais, testáveis e consistentes com os filtros. |
| D15 | O score usa âncoras fixas em código, não variáveis de ambiente. | Reprodutibilidade e alinhamento com as faixas da tarefa. |
| D16 | A tabela padrão mostra apenas empresas elegíveis; `incluir_reprovadas=true` existe para auditoria. | Cumpre "apta para aparecer no ranking" sem esconder o total analisado. |

---

## 5. Universo de empresas

### 5.1 Formação do universo

1. Ler `data/ativos_b3.json`.
2. Considerar apenas `type` em `("STOCK", "UNIT")`.
3. Descartar tickers terminados em `F` (frações) e tickers sem 5 ou 6 caracteres válidos.
4. Descartar explicitamente `BDR`, `FII`, `ETF`, `FI-AGRO`, `FI-INFRA`, `FIP`, `FUND` e `FIDC`, mesmo que apareçam com outro `type` no futuro.
5. Aplicar exclusões e preferências opcionais de `data/empresas_universo.json`.
6. Agrupar por prefixo de quatro caracteres (`PETR`, `VALE`, `ITUB`, `BBDC`, `SANB` etc.).
7. Escolher uma única classe por empresa (§5.3).
8. Ordenar por ticker para reprodutibilidade.

O universo não deve ser mantido manualmente. O catálogo é a fonte de candidatos; o arquivo de overrides é apenas uma lista pequena e auditável de exceções.

### 5.2 Classificação setorial

- `setor`: `Fundamentals.setor` (Yahoo `sector`) traduzido para português por um mapa fixo.
- `segmento`: `Fundamentals.industria` (Yahoo `industry`) sem tradução na v1.
- Setor ausente: `"Não classificado"`.
- Segmento ausente: `"Não classificado"`.

Mapa de setores:

| Yahoo (`sector`) | Exibição |
|---|---|
| `Basic Materials` | Materiais Básicos |
| `Communication Services` | Comunicação |
| `Consumer Cyclical` | Consumo Cíclico |
| `Consumer Defensive` | Consumo Não Cíclico |
| `Energy` | Energia |
| `Financial Services` | Financeiro |
| `Healthcare` | Saúde |
| `Industrials` | Bens Industriais |
| `Real Estate` | Imobiliário |
| `Technology` | Tecnologia |
| `Utilities` | Utilidades |
| ausente/desconhecido | Não classificado |

O setor financeiro é analisado, mas `ROIC` e `Dívida Líquida/EBITDA` ficam `None` com motivo `"não aplicável ao setor financeiro"`. Essas empresas não entram no ranking universal por não atenderem aos critérios; a análise bancária continua em `/bancos`.

### 5.3 Uma classe por empresa

Chave de agrupamento: `ticker[:4]`.

Ordem de escolha:

1. Ticker em `preferidos` no arquivo de overrides.
2. Maior `Fundamentals.volume_financeiro` (valor médio diário).
3. Se não houver volume: `UNIT` (`11`) > `PN` (`4`, `5`, `6`) > `ON` (`3`) > outros.
4. Ticker ascendente em caso de empate.

Persistir no snapshot o ticker escolhido e uma lista `classes_ignoradas` para auditoria.

### 5.4 Arquivo opcional `data/empresas_universo.json`

Contrato mínimo:

```json
{
  "versao": 1,
  "atualizado_em": "2026-12-12",
  "incluir": [
    { "ticker": "ITSA4", "motivo": "Holding com classificação setorial imprecisa no Yahoo" }
  ],
  "excluir": [
    { "ticker": "XYZ3", "motivo": "Empresa em recuperação judicial; fora do escopo" }
  ],
  "preferidos": {
    "PETR": "PETR4",
    "VALE": "VALE3",
    "ITUB": "ITUB4",
    "BBDC": "BBDC4",
    "SANB": "SANB11"
  },
  "setor_override": {
    "ITSA4": "Financeiro"
  },
  "segmento_override": {
    "ITSA4": "Holding Financeira"
  }
}
```

Regras:

- Arquivo ausente ou inválido: usar somente a descoberta automática e registrar aviso; não derrubar a tela.
- `excluir` tem precedência sobre `incluir`.
- Tickers de override que não existem no catálogo são ignorados com aviso.
- O arquivo não deve conter preços, indicadores ou dados que mudam com frequência.
- `setor_override` e `segmento_override` são aplicados depois da coleta e antes do score.

### 5.5 Universo inicial de referência

O universo é recalculado a cada varredura. A lista abaixo serve apenas como referência de cobertura esperada:

| Grupo | Exemplos esperados |
|---|---|
| Bens industriais | `WEGE3`, `ROMI3`, `EMBR3`, `RAPT4` |
| Consumo | `ABEV3`, `MGLU3`, `LREN3`, `CRFB3` |
| Energia | `PETR4`, `PRIO3`, `UGPA3`, `CSAN3` |
| Utilities | `TAEE11`, `CMIG4`, `TRPL4`, `SAPR11` |
| Saúde | `HAPV3`, `RDOR3`, `FLRY3`, `QUAL3` |
| Tecnologia | `TOTS3`, `LWSA3`, `CASH3` |
| Imobiliário | `CYRE3`, `EVEN3`, `MRVE3` |
| Financeiro | `ITUB4`, `BBDC4`, `BBAS3`, `ITSA4` (não elegíveis na tela universal; cobertos em `/bancos`) |

Não usar essa lista como fonte de verdade. Empresas entram e saem da B3; o catálogo local também pode estar desatualizado.

---

## 6. Coleta e cálculo dos indicadores

### 6.1 Fluxo da varredura

```text
1. Montar candidatos (catálogo + overrides) e deduplicar classes.
2. Fase 1 — fundamentos estáticos e preço:
   a. carregar AssetData (preço e dividendos) do cache ou da fonte;
   b. carregar Fundamentals (Yahoo info) do cache de métricas ou da fonte;
   c. montar setor, segmento, valor de mercado, ROE, P/L, P/VP, margem líquida, DY;
   d. aplicar exclusões duras que já podem ser decididas (ROE <= 0, P/L <= 0).
3. Fase 2 — demonstrativos anuais (somente candidatos não excluídos):
   a. carregar CompanyStatements do cache de métricas ou da fonte;
   b. calcular ROIC, CAGR de lucros, CAGR de receita, margem líquida, dívida líquida/EBITDA;
   c. aplicar fallbacks de ROE, P/L e P/VP;
   d. aplicar exclusões duras restantes (ROIC <= 0, lucro líquido <= 0).
4. Normalizar, pontuar, classificar e montar motivos.
5. Ordenar, montar snapshot e persistir.
6. Atualizar progresso a cada ativo processado.
```

Falha em um ativo não interrompe a varredura: o item entra com indicadores ausentes e motivo, ou é contabilizado em `falhas`, conforme o estágio.

### 6.2 Fontes por campo

| Campo | Fonte primária | Fallback | Origem exposta |
|---|---|---|---|
| Ticker, nome e tipo | `data/ativos_b3.json` | `AssetData.empresa` | `catalogo` |
| Preço atual | `AssetData.preco_atual` | Yahoo `fast_info` | `brapi` / `yahoo` |
| Dividendos anuais | `AssetData.dividendos_historicos` | — | `brapi` / `yahoo` |
| Pagamentos LTM | `AssetData.pagamentos` | — | `brapi` |
| Setor / segmento | Yahoo `sector` / `industry` | overrides | `yahoo` / `override` |
| ROE | Yahoo `returnOnEquity` | lucro líquido ÷ patrimônio | `yahoo` / `demonstrativo` |
| ROIC | NOPAT ÷ capital investido | lucro líquido ÷ capital investido | `demonstrativo` / `proxy_lucro_liquido` |
| CAGR lucros | `Net Income` anual | — | `demonstrativo` |
| CAGR receita | `Total Revenue` anual | — | `demonstrativo` |
| Margem líquida | lucro líquido ÷ receita | Yahoo `profitMargins` | `demonstrativo` / `yahoo` |
| Dívida líquida / EBITDA | `(dívida total - caixa) ÷ EBITDA` | Yahoo `totalDebt`/`totalCash`/`ebitda` | `demonstrativo` / `yahoo` |
| P/L | Yahoo `trailingPE` | preço ÷ LPA; valor de mercado ÷ lucro | `yahoo` / `demonstrativo` |
| P/VP | Yahoo `priceToBook` | valor de mercado ÷ patrimônio | `yahoo` / `demonstrativo` |
| Dividend Yield | LTM ou último ano civil | — | `ltm` / `ultimo_ano_civil` |
| Valor de mercado | Yahoo `marketCap` | preço × ações | `yahoo` / `demonstrativo` |
| Margem EBITDA | EBITDA ÷ receita | Yahoo `ebitdaMargins` | `demonstrativo` / `yahoo` |
| EV/EBITDA | Yahoo `enterpriseToEbitda` | `(valor de mercado + dívida líquida) ÷ EBITDA` | `yahoo` / `demonstrativo` |

### 6.3 ROE

Prioridade:

1. `Fundamentals.roe` (Yahoo `returnOnEquity`, já em percentual).
2. Fallback: `lucro_liquido_ultimo_ano ÷ patrimonio_liquido_ultimo_ano × 100`, usando o último ano fiscal com ambos positivos.
3. `None` se não houver dados válidos.

Registrar `roe_origem` como `yahoo`, `demonstrativo` ou `indisponivel`. Não calcular ROE com patrimônio líquido menor ou igual a zero.

### 6.4 ROIC

Fonte: `CompanyStatements` (último ano fiscal com dados completos).

```text
EBIT = lucro operacional (linha "EBIT" ou "Operating Income")
imposto = "Tax Provision"
lucro_antes_imposto = "Pretax Income"
aliquota = imposto / lucro_antes_imposto, limitada a [0, 0.5], se lucro_antes_imposto > 0
NOPAT = EBIT * (1 - aliquota)
capital_investido = "Invested Capital" (se existir)
                    ou dívida_total + patrimonio_liquido - caixa
ROIC = NOPAT / capital_investido * 100
```

Regras:

- Se `EBIT` ausente, usar `lucro_liquido` como proxy de NOPAT e registrar `roic_origem="proxy_lucro_liquido"` com aviso.
- Se `capital_investido <= 0` ou ausente, `ROIC=None`.
- Se setor for `Financial Services`, `ROIC=None` e motivo `"não aplicável ao setor financeiro"`.
- Não usar `returnOnAssets` como substituto de ROIC.

### 6.5 CAGR de lucros e CAGR de receita

Fonte: `CompanyStatements.anos`, linhas `Net Income` e `Total Revenue`.

Algoritmo idêntico para os dois:

```text
1. Extrair pares (ano_fiscal, valor), descartando NaN, infinito e valores ausentes.
2. Ordenar por ano e manter no máximo os 5 anos mais recentes.
3. Formar a maior sequência de anos consecutivos que termina no ano mais recente.
4. Descartar a sequência se:
   - tiver menos de 4 observações anuais (menos de 3 intervalos);
   - o primeiro ou o último valor for menor ou igual a zero.
5. cagr = ((valor_final / valor_inicial) ** (1 / (ano_final - ano_inicial)) - 1) * 100.
6. Expor ano_inicial, ano_final e janela_anos = ano_final - ano_inicial.
```

Exemplos:

- 2022, 2023, 2024 e 2025 com valores positivos → `janela_anos=3`; a UI exibe "2022–2025 (3a)".
- 2021 a 2025 → `janela_anos=4`; a UI exibe "2021–2025 (4a)".
- Ano faltante no meio → usar apenas a sequência consecutiva que termina no último ano.
- Primeiro ou último valor negativo → CAGR indisponível; não usar valor absoluto nem sinal trocado.

A coluna da tabela deve exibir o valor e a janela efetiva em tooltip ou sufixo. Não rotular como "5 anos" uma janela menor. O requisito "CAGR 5 Anos" é atendido como "até 5 anos fiscais", com transparência.

### 6.6 Margem líquida

Prioridade:

1. `lucro_liquido_ultimo_ano ÷ receita_ultimo_ano × 100`.
2. Yahoo `profitMargins × 100`.
3. `None` se não houver receita positiva ou lucro válido.

Lucro negativo é exibido em vermelho e leva à exclusão dura. Receita menor ou igual a zero impede o cálculo.

### 6.7 Dívida líquida / EBITDA

Prioridade:

1. `CompanyStatements` do último ano:
   - `divida_liquida = dívida_total - caixa`;
   - `EBITDA` da linha `EBITDA` ou `Normalized EBITDA`;
   - se `EBITDA` ausente, `EBIT + depreciação_amortizacao` (cash flow);
   - `multiplo = divida_liquida / EBITDA`.
2. Yahoo `Fundamentals`:
   - `divida_liquida = totalDebt - totalCash`;
   - `EBITDA = ebitda`;
   - `multiplo = divida_liquida / EBITDA`.
3. `None` se EBITDA <= 0, dados ausentes ou setor financeiro.

Dívida líquida negativa (mais caixa que dívida) é permitida e recebe a melhor nota. O valor pode ser negativo na exibição; o múltiplo é calculado normalmente.

### 6.8 P/L

Prioridade:

1. Yahoo `trailingPE` (`Fundamentals.p_l`), se > 0.
2. `preco_atual ÷ LPA`, se LPA > 0.
3. `valor_mercado ÷ lucro_liquido`, se ambos > 0.
4. `preco_atual ÷ (lucro_liquido ÷ acoes_emitidas)` para `STOCK`, se aplicável.
5. `None` se não houver lucro positivo.

P/L menor ou igual a zero leva à exclusão dura. Não usar P/L negativo para "barato".

### 6.9 P/VP

Prioridade:

1. Yahoo `priceToBook` (`Fundamentals.p_vp`), se > 0.
2. `valor_mercado ÷ patrimonio_liquido`, se ambos > 0 (funciona para `UNIT`).
3. `preco_atual ÷ (patrimonio_liquido ÷ acoes_emitidas)` apenas para `STOCK`.
4. `None` se não houver patrimônio positivo.

Registrar `p_vp_origem` como `yahoo`, `demonstrativo` ou `indisponivel`.

### 6.10 Dividend Yield

Preço: `AssetData.preco_atual`.

Prioridade:

1. **LTM** (`dy_origem="ltm"`): se `AssetData.pagamentos` não for `None` e tiver ao menos um pagamento no intervalo `(hoje - 1 ano, hoje]`, somar esses pagamentos e dividir pelo preço atual.
2. **Último ano civil encerrado** (`dy_origem="ultimo_ano_civil"`): usar `dividendos_historicos.get(ano_atual - 1, 0.0) ÷ preço_atual × 100`.
3. **Sem dividendos registrados** (`dy_origem="sem_dividendos"`): `0.0` quando o histórico existe, mas o valor do último ano é zero.
4. **Indisponível** (`dy_origem="indisponivel"`): `None` quando não há histórico confiável.

Se a fonte sinalizar que o LTM está incompleto, manter o LTM e adicionar aviso ao item, sem trocar silenciosamente para o ano civil.

### 6.11 Valor de mercado

Prioridade:

1. Yahoo `marketCap` (`Fundamentals.valor_mercado`).
2. `preco_atual × acoes_emitidas` para `STOCK`.
3. `None` para `UNIT` sem `marketCap`.

O valor é armazenado em reais e exibido de forma compacta (`R$ 52,3 bi`, `R$ 890,0 mi`). A API retorna o valor absoluto.

### 6.12 Margem EBITDA e EV/EBITDA (modal)

- Margem EBITDA: `EBITDA ÷ receita × 100`; fallback `ebitdaMargins × 100`.
- EV/EBITDA: `enterpriseToEbitda` do Yahoo; fallback `(valor_mercado + divida_liquida) ÷ EBITDA` quando EBITDA > 0.
- Ambos são apenas informativos no modal e na exportação; não entram no score nem na elegibilidade.

### 6.13 Indicadores ausentes

- Não estimar, não preencher com zero e não usar média do setor.
- `score = None` se qualquer um dos sete componentes normalizados faltar.
- `classificacao = "indisponivel"`.
- `aprovado = False`.
- O item continua na resposta para transparência, ordenado após os itens com score.
- `motivos` deve listar o indicador ausente e a origem tentada.

### 6.14 Origens expostas

Cada item deve expor, para auditoria:

- `roe_origem`: `yahoo` | `demonstrativo` | `indisponivel`
- `roic_origem`: `demonstrativo` | `proxy_lucro_liquido` | `indisponivel`
- `cagr_lucros_origem`, `cagr_receita_origem`: `demonstrativo` | `indisponivel`
- `margem_liquida_origem`: `demonstrativo` | `yahoo` | `indisponivel`
- `divida_liquida_ebitda_origem`: `demonstrativo` | `yahoo` | `indisponivel`
- `p_l_origem`: `yahoo` | `demonstrativo` | `indisponivel`
- `p_vp_origem`: `yahoo` | `demonstrativo` | `indisponivel`
- `dy_origem`: `ltm` | `ultimo_ano_civil` | `sem_dividendos` | `indisponivel`
- `valor_mercado_origem`: `yahoo` | `demonstrativo` | `indisponivel`

---

## 7. Score, classificação e elegibilidade

### 7.1 Normalização

Cada indicador é convertido para 0–100 por interpolação linear entre âncoras. Valores fora das âncoras são limitados a 0 ou 100.

| Indicador | Direção | Âncoras (valor → pontos) |
|---|---|---|
| ROE | maior é melhor | `0→0`, `10→40`, `15→65`, `20→90`, `25→100` |
| ROIC | maior é melhor | `0→0`, `5→40`, `10→65`, `15→90`, `20→100` |
| CAGR de lucros | maior é melhor | `0→0`, `5→40`, `10→65`, `15→90`, `20→100` |
| Margem líquida | maior é melhor | `0→0`, `5→40`, `10→65`, `20→90`, `30→100` |
| Dívida líquida/EBITDA | menor é melhor | `<=0→100`, `1→90`, `3→65`, `5→30`, `7→0` |
| P/L | menor é melhor | `5→100`, `10→90`, `15→65`, `20→30`, `25→0` |
| P/VP | menor é melhor | `0,5→100`, `1→90`, `2→65`, `3→30`, `4→0` |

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
  0,25 × N_ROE +
  0,25 × N_ROIC +
  0,20 × N_CAGR_LUCROS +
  0,10 × N_MARGEM_LIQUIDA +
  0,10 × N_DIVIDA_LIQUIDA_EBITDA +
  0,05 × N_P_L +
  0,05 × N_P_VP
```

Onde `N_*` é o valor normalizado de 0 a 100. O score final é arredondado para uma casa decimal.

Soma dos pesos: `1,00`. Teste obrigatório: `sum(PESOS.values()) == 1.0`.

Observação: a tarefa lista `ROIC * 0.25` antes de `ROE * 0.25`; a ordem não altera o resultado. O que muda é a interpretação de que os valores são notas normalizadas, não percentuais brutos.

### 7.3 Classificação do score

| Score | Selo | Chave interna |
|---|---|---|
| 90,0–100,0 | Excelente | `excelente` |
| 80,0–89,9 | Muito Boa | `muito_boa` |
| 70,0–79,9 | Boa | `boa` |
| 60,0–69,9 | Regular | `regular` |
| 0,0–59,9 | Fraca | `fraca` |
| ausente | Indisponível | `indisponivel` |

A classificação usa o score já arredondado para uma casa decimal.

### 7.4 Elegibilidade e exclusão

Critérios de elegibilidade (todos obrigatórios e não nulos):

```text
ROE >= 15%
ROIC >= 10%
CAGR de lucros >= 10%
Margem líquida >= 10%
Dívida líquida/EBITDA <= 3
0 < P/L <= 15
```

`elegivel = True` quando os seis critérios acima são atendidos e os valores não são nulos.

Exclusões duras da tarefa:

```text
ROE <= 0
OR ROIC <= 0
OR LUCRO_LIQUIDO <= 0
OR P/L <= 0
```

`excluida = True` quando qualquer condição acima ocorrer. A lista `motivos_exclusao` deve explicar o motivo.

Um item é **aprovado** (`aprovado=True`) quando:

```text
elegivel == True
AND score is not None
AND score >= 70,0
```

`aprovado=False` em qualquer outro caso. A lista `motivos` deve explicar cada critério não atendido, por exemplo:

- `"ROE de 12,3% abaixo do mínimo de 15%."`
- `"ROIC de 8,1% abaixo do mínimo de 10%."`
- `"CAGR de lucros de 7,4% abaixo do mínimo de 10%."`
- `"Margem líquida de 6,2% abaixo do mínimo de 10%."`
- `"Dívida líquida/EBITDA de 3,42 acima do máximo de 3,00."`
- `"P/L de 18,7 acima do máximo de 15,0."`
- `"Score de 64,2 abaixo do mínimo de 70,0."`
- `"ROIC indisponível na fonte consultada."`

### 7.5 Ordenação e desempate

Ordenação padrão do servidor:

1. `score` decrescente;
2. `score=None` por último;
3. em empate, `roic` decrescente;
4. em novo empate, `roe` decrescente;
5. em novo empate, `ticker` crescente.

O campo `posicao` é atribuído após a aplicação dos filtros, começando em 1. A ordenação visual por outra coluna no frontend não altera `posicao`; ela continua sendo a posição pelo score.

Ordenações secundárias aceitas: `score`, `roe`, `roic`, `cagr_lucros`, `dy`, `p_l`, `p_vp`. Para `p_l` e `p_vp`, a direção natural é ascendente; para os demais, descendente.

### 7.6 Exemplo de cálculo

Valores ilustrativos:

| Indicador | Valor | Normalizado | Peso | Contribuição |
|---|---:|---:|---:|---:|
| ROE | 22,0% | 94,0 | 0,25 | 23,50 |
| ROIC | 17,0% | 94,0 | 0,25 | 23,50 |
| CAGR lucros | 16,0% | 92,0 | 0,20 | 18,40 |
| Margem líquida | 18,0% | 86,0 | 0,10 | 8,60 |
| Dívida/EBITDA | 0,8 | 92,0 | 0,10 | 9,20 |
| P/L | 11,0 | 86,0 | 0,05 | 4,30 |
| P/VP | 2,1 | 61,0 | 0,05 | 3,05 |
| **Score** | | | | **90,6** |

Classificação: `excelente`. Elegível: sim. Aprovado: sim (score ≥ 70).

---

## 8. Contratos de API

### 8.1 `GET /api/v1/empresas/screening`

Parâmetros de consulta, todos opcionais:

| Parâmetro | Tipo | Faixa | Efeito |
|---|---|---|---|
| `setor` | string | — | Mantém itens com setor exato (case-insensitive). |
| `segmento` | string | — | Mantém itens com segmento exato (case-insensitive). |
| `score_min` | float | 0 a 100 | Mantém itens com `score >= valor`. |
| `roe_min` | float | -100 a 100 | Mantém itens com `roe >= valor`. |
| `roic_min` | float | -100 a 100 | Mantém itens com `roic >= valor`. |
| `pl_max` | float | > 0 e <= 100 | Mantém itens com `p_l <= valor`. |
| `p_vp_max` | float | > 0 e <= 50 | Mantém itens com `p_vp <= valor`. |
| `margem_liquida_min` | float | -100 a 100 | Mantém itens com `margem_liquida >= valor`. |
| `divida_liquida_ebitda_max` | float | -100 a 100 | Mantém itens com `divida_liquida_ebitda <= valor`. |
| `dy_min` | float | 0 a 100 | Mantém itens com `dy >= valor`. |
| `somente_aprovadas` | bool | `false` (default) | Mantém apenas `aprovado == true`. |
| `incluir_reprovadas` | bool | `false` (default) | Inclui itens não elegíveis/excluídos para auditoria. |
| `ordenar_por` | enum | `score` (default) | `score`, `roe`, `roic`, `cagr_lucros`, `dy`, `p_l`, `p_vp`. |
| `direcao` | enum | `desc` (default) | `asc` ou `desc`. |

Regras:

- Valores nulos ou omitidos não filtram.
- Item com indicador nulo é excluído quando o filtro correspondente é informado.
- Filtros são aplicados antes de `posicao`, destaques, resumo e ordenação final.
- `pl_max=0`, `p_vp_max=0` ou valores fora da faixa retornam HTTP 422 pelo FastAPI.
- Percentuais são percentuais (`15` = 15%).
- A resposta padrão não inclui empresas reprovadas/excluídas; use `incluir_reprovadas=true` para vê-las.

### 8.2 Resposta

```json
{
  "status": "pronto",
  "processados": 391,
  "total": 391,
  "atualizado_em": "2026-12-12T14:30:00Z",
  "total_candidatos": 781,
  "total_empresas": 391,
  "total_analisados": 368,
  "total_elegiveis": 54,
  "total_aprovados": 42,
  "total_falhas": 7,
  "total_filtrados": 42,
  "resumo": {
    "total_analisados": 368,
    "total_aprovados": 42,
    "melhor_score": {
      "ticker": "WEGE3",
      "empresa": "WEG S.A.",
      "score": 96.0
    },
    "media_score": 61.0
  },
  "facetas": {
    "setores": ["Bens Industriais", "Consumo Cíclico", "Energia", "Financeiro", "Saúde", "Tecnologia", "Utilidades"],
    "segmentos": ["Auto Parts", "Beverages - Brewers", "Electrical Equipment & Parts", "Utilities - Regulated Electric"]
  },
  "filtros": {
    "setor": null,
    "segmento": null,
    "score_min": null,
    "roe_min": null,
    "roic_min": null,
    "pl_max": null,
    "p_vp_max": null,
    "margem_liquida_min": null,
    "divida_liquida_ebitda_max": null,
    "dy_min": null,
    "somente_aprovadas": false,
    "incluir_reprovadas": false,
    "ordenar_por": "score",
    "direcao": "desc"
  },
  "itens": [
    {
      "posicao": 1,
      "ticker": "WEGE3",
      "empresa": "WEG S.A.",
      "setor": "Bens Industriais",
      "segmento": "Electrical Equipment & Parts",
      "preco_atual": 52.14,
      "score": 96.0,
      "classificacao": "excelente",
      "elegivel": true,
      "aprovado": true,
      "excluida": false,
      "motivos": [],
      "motivos_exclusao": [],
      "roe": 22.0,
      "roe_origem": "yahoo",
      "roic": 17.0,
      "roic_origem": "demonstrativo",
      "cagr_lucros": 16.0,
      "cagr_ano_inicial": 2022,
      "cagr_ano_final": 2025,
      "cagr_janela_anos": 3,
      "cagr_receita": 12.4,
      "cagr_receita_ano_inicial": 2022,
      "cagr_receita_ano_final": 2025,
      "cagr_receita_janela_anos": 3,
      "margem_liquida": 18.0,
      "margem_liquida_origem": "demonstrativo",
      "divida_liquida_ebitda": 0.8,
      "divida_liquida_ebitda_origem": "demonstrativo",
      "p_l": 11.0,
      "p_l_origem": "yahoo",
      "p_vp": 2.1,
      "p_vp_origem": "yahoo",
      "dy": 4.2,
      "dy_origem": "ultimo_ano_civil",
      "valor_mercado": 52300000000.0,
      "valor_mercado_origem": "yahoo",
      "margem_ebitda": 23.1,
      "ev_ebitda": 13.8,
      "divida_liquida": -1200000000.0,
      "ebitda": 4300000000.0,
      "status_roe": "excelente",
      "status_roic": "excelente",
      "status_cagr": "excelente",
      "status_margem": "bom",
      "status_divida": "excelente",
      "status_p_l": "bom",
      "status_p_vp": "regular",
      "status_dy": "bom",
      "score_detalhe": {
        "normalizados": {
          "roe": 94.0,
          "roic": 94.0,
          "cagr_lucros": 92.0,
          "margem_liquida": 86.0,
          "divida_liquida_ebitda": 92.0,
          "p_l": 86.0,
          "p_vp": 61.0
        },
        "pesos": {
          "roe": 0.25,
          "roic": 0.25,
          "cagr_lucros": 0.2,
          "margem_liquida": 0.1,
          "divida_liquida_ebitda": 0.1,
          "p_l": 0.05,
          "p_vp": 0.05
        },
        "contribuicoes": {
          "roe": 23.5,
          "roic": 23.5,
          "cagr_lucros": 18.4,
          "margem_liquida": 8.6,
          "divida_liquida_ebitda": 9.2,
          "p_l": 4.3,
          "p_vp": 3.05
        }
      },
      "fonte": "BRAPI + Yahoo Finance",
      "avisos": []
    }
  ],
  "avisos": [
    "7 empresa(s) ficaram sem demonstrativos anuais consecutivos; indicadores derivados ficaram indisponíveis."
  ]
}
```

Observações:

- O exemplo é ilustrativo; os valores podem divergir da fonte real.
- `total_elegiveis` e `total_aprovados` refletem o snapshot completo; `total_filtrados` reflete o subconjunto exibido.
- `media_score` usa todos os itens com score não nulo no snapshot (não apenas os elegíveis), arredondada para uma casa decimal.
- `status_*` é sempre `excelente`, `bom`, `regular`, `ruim` ou `indisponivel`.
- `facetas` é calculado sobre o snapshot completo, antes dos filtros, para os selects não encolherem.

### 8.3 `POST /api/v1/empresas/screening/refresh`

Query:

| Parâmetro | Valores | Default | Efeito |
|---|---|---|---|
| `escopo` | `universo`, `piloto` | `universo` | `piloto` usa a lista `COMPANY_SCREENING_PILOT_TICKERS`. |
| `forcar` | bool | `true` | `false` reutiliza o cache de métricas dentro do TTL. |

Resposta: HTTP 202 com o mesmo schema da leitura, refletindo o estado atual (`calculando` ou snapshot anterior). Se já houver varredura em andamento, não iniciar outra; retornar o progresso atual.

### 8.4 `GET /api/v1/empresas/screening/export`

Query: os mesmos filtros de §8.1, mais:

| Parâmetro | Valores | Default | Efeito |
|---|---|---|---|
| `formato` | `csv`, `xlsx`, `pdf` | — | Formato do arquivo. Obrigatório. |

Respostas:

| Situação | HTTP | Corpo |
|---|---|---|
| Formato válido e snapshot pronto | 200 | Arquivo com `Content-Disposition: attachment`. |
| Formato inválido | 422 | Erro padrão do FastAPI. |
| Nenhum snapshot | 404 | `{"detail": "Nenhum ranking gerado. Atualize o ranking antes de exportar."}` |
| Falha ao gerar arquivo | 500 | `{"detail": "Não foi possível gerar o arquivo."}` |

Boas práticas de segurança:

- CSV com BOM UTF-8 (`utf-8-sig`) para abrir corretamente no Excel.
- Escapar células de texto que comecem com `=`, `+`, `-` ou `@` para evitar injeção de fórmula.
- Não exportar chaves, tokens, URLs internas ou caminhos de arquivo.
- O nome do arquivo não usa entrada do usuário: `empresas-qualidade-YYYYMMDD.csv|xlsx|pdf`.

### 8.5 Erros e estados

| Situação | HTTP | Corpo/efeito |
|---|---|---|
| Parâmetro inválido | 422 | Erro padrão do FastAPI. |
| Nenhum snapshot | 200 | `status="vazio"`, `itens=[]`, aviso para gerar o ranking. |
| Varredura em andamento | 200/202 | `status="calculando"` com `processados` e `total`. |
| Snapshot corrompido | 200 | `status="vazio"`, aviso de cache inválido; não retornar 500. |
| Falha de escrita do cache | 200 | Snapshot em memória é retornado; aviso registrado. |
| Falha externa em um ativo | 200 | Item com indicador ausente/motivo ou contagem em `falhas`; aviso geral. |

### 8.6 Rota da página

`GET /empresas` renderiza `app/templates/company_screening.html` com o contexto:

```python
{"ranking_enabled": settings.ranking_enabled}
```

A página não executa varredura no carregamento; o botão "Gerar ranking"/"Atualizar ranking" dispara o `POST`.

---

## 9. Modelo de dados e persistência

### 9.1 Domínio — `app/models/company_screening.py`

```python
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Setor = str
Segmento = str
IndicatorStatus = Literal["excelente", "bom", "regular", "ruim", "indisponivel"]
ScoreClass = Literal["excelente", "muito_boa", "boa", "regular", "fraca", "indisponivel"]
Origin = Literal["yahoo", "demonstrativo", "proxy_lucro_liquido", "indisponivel"]
DyOrigin = Literal["ltm", "ultimo_ano_civil", "sem_dividendos", "indisponivel"]


@dataclass(frozen=True)
class AnnualFinancials:
    ano: int
    receita: float | None = None
    lucro_liquido: float | None = None
    ebit: float | None = None
    ebitda: float | None = None
    lucro_antes_imposto: float | None = None
    imposto: float | None = None
    divida_total: float | None = None
    caixa: float | None = None
    patrimonio_liquido: float | None = None
    acoes_emitidas: float | None = None
    depreciacao_amortizacao: float | None = None


@dataclass(frozen=True)
class CompanyStatements:
    anos: tuple[AnnualFinancials, ...]
    fonte: str = "Yahoo Finance"
    avisos: tuple[str, ...] = ()


@dataclass(frozen=True)
class CompanyIndicators:
    roe: float | None
    roic: float | None
    cagr_lucros: float | None
    cagr_receita: float | None
    margem_liquida: float | None
    divida_liquida_ebitda: float | None
    p_l: float | None
    p_vp: float | None
    dy: float | None
    valor_mercado: float | None
    margem_ebitda: float | None
    ev_ebitda: float | None
    divida_liquida: float | None
    ebitda: float | None
    lpa: float | None
    roe_origem: Origin = "indisponivel"
    roic_origem: Origin = "indisponivel"
    cagr_lucros_origem: Origin = "indisponivel"
    cagr_receita_origem: Origin = "indisponivel"
    margem_liquida_origem: Origin = "indisponivel"
    divida_liquida_ebitda_origem: Origin = "indisponivel"
    p_l_origem: Origin = "indisponivel"
    p_vp_origem: Origin = "indisponivel"
    dy_origem: DyOrigin = "indisponivel"
    valor_mercado_origem: Origin = "indisponivel"
    cagr_lucros_ano_inicial: int | None = None
    cagr_lucros_ano_final: int | None = None
    cagr_lucros_janela_anos: int | None = None
    cagr_receita_ano_inicial: int | None = None
    cagr_receita_ano_final: int | None = None
    cagr_receita_janela_anos: int | None = None


@dataclass(frozen=True)
class CompanyScreeningItem:
    ticker: str
    empresa: str
    setor: Setor
    segmento: Segmento
    preco_atual: float
    indicadores: CompanyIndicators
    score: float | None
    classificacao: ScoreClass
    elegivel: bool
    aprovado: bool
    excluida: bool
    motivos: tuple[str, ...]
    motivos_exclusao: tuple[str, ...]
    status_roe: IndicatorStatus
    status_roic: IndicatorStatus
    status_cagr: IndicatorStatus
    status_margem: IndicatorStatus
    status_divida: IndicatorStatus
    status_p_l: IndicatorStatus
    status_p_vp: IndicatorStatus
    status_dy: IndicatorStatus
    normalizados: dict[str, float | None]
    contribuicoes: dict[str, float | None]
    fonte: str
    avisos: tuple[str, ...] = ()
    classes_ignoradas: tuple[str, ...] = ()


@dataclass(frozen=True)
class CompanyScreeningSnapshot:
    atualizado_em: datetime
    total_candidatos: int
    total_empresas: int
    total_analisados: int
    total_elegiveis: int
    total_aprovados: int
    total_falhas: int
    media_score: float | None
    itens: tuple[CompanyScreeningItem, ...]
    avisos: tuple[str, ...] = ()
```

`posicao` não faz parte do domínio; é atribuída na resposta após filtros e ordenação.

### 9.2 Extensão de `Fundamentals`

Adicionar campos opcionais ao final de `Fundamentals` em `app/models/valuation.py`:

```python
p_l: float | None = None
valor_mercado: float | None = None
margem_liquida: float | None = None
margem_ebitda: float | None = None
ev_ebitda: float | None = None
receita: float | None = None
lucro_liquido: float | None = None
acoes_emitidas: float | None = None
```

Motivo: `Fundamentals` já é persistido no `asset_cache` (SQLite/Firestore) e já é preenchido por `ApiClient._fundamentals_from_yahoo()`. Campos com default são retrocompatíveis com caches antigos. O `asdict()` do cache passa a gravar os novos campos automaticamente.

Preencher em `_fundamentals_from_yahoo()`:

| Campo | Chave Yahoo |
|---|---|
| `p_l` | `trailingPE` |
| `valor_mercado` | `marketCap` |
| `margem_liquida` | `profitMargins` (×100) |
| `margem_ebitda` | `ebitdaMargins` (×100), se existir |
| `ev_ebitda` | `enterpriseToEbitda` |
| `receita` | `totalRevenue` |
| `lucro_liquido` | `netIncomeToCommon` |
| `acoes_emitidas` | `sharesOutstanding` |

### 9.3 Schemas — `app/schemas/company_screening.py`

Seguir o padrão de `app/schemas/bank_screening.py` (Pydantic, sem lógica de negócio):

- `CompanyFilters`
- `CompanyScoreDetail`
- `CompanyScreeningItemResponse`
- `CompanySummary`
- `CompanyFacets`
- `CompanyScreeningResponse`
- `CompanyExportFormat` (`Literal["csv", "xlsx", "pdf"]`)

Tipos literais devem espelhar os do domínio. `datetime` é serializado em ISO 8601.

### 9.4 Configuração — `app/core/config.py`

Adicionar campos com defaults, mantendo `Settings` imutável:

```python
company_screening_cache_path: str = os.getenv(
    "COMPANY_SCREENING_CACHE_PATH", "data/company_screening_cache.json"
)
company_screening_universe_path: str = os.getenv(
    "COMPANY_SCREENING_UNIVERSE_PATH", "data/empresas_universo.json"
)
company_screening_metrics_path: str = os.getenv(
    "COMPANY_SCREENING_METRICS_PATH", "data/company_screening_metrics.json"
)
company_screening_workers: int = int(os.getenv("COMPANY_SCREENING_WORKERS", "4"))
company_screening_pilot_tickers: str = os.getenv(
    "COMPANY_SCREENING_PILOT_TICKERS", "WEGE3,ABEV3,PETR4,ITSA4"
)
company_statements_timeout: float = float(os.getenv("COMPANY_STATEMENTS_TIMEOUT", "20"))
company_screening_metrics_ttl_hours: int = int(
    os.getenv("COMPANY_SCREENING_METRICS_TTL_HOURS", "24")
)
```

Validações no serviço:

- `workers >= 1` (senão usar 1 e registrar aviso);
- `timeout > 0` (senão usar 20 e registrar aviso);
- `ttl_hours >= 1` (senão usar 24 e registrar aviso);
- pilot tickers: split por vírgula, trim, uppercase, dedupe.

### 9.5 Snapshot

Formato JSON (também usado no documento Firestore):

```json
{
  "versao": 1,
  "atualizado_em": "2026-12-12T14:30:00+00:00",
  "total_candidatos": 781,
  "total_empresas": 391,
  "total_analisados": 368,
  "total_elegiveis": 54,
  "total_aprovados": 42,
  "total_falhas": 7,
  "media_score": 61.0,
  "itens": [],
  "avisos": []
}
```

Regras:

- `_write_cache()` converte `datetime` para ISO antes de gravar.
- `_read_cache()` faz o caminho inverso e valida tipos; qualquer erro resulta em `None` + aviso.
- Snapshot não é apagado por falha de varredura; o último snapshot válido continua disponível.
- `versao` permite evolução futura; versão desconhecida é ignorada com aviso.
- Escrita atômica no JSON: gravar em arquivo temporário e substituir o original.

### 9.6 Cache de métricas por ativo

Para evitar 400+ consultas externas a cada atualização, criar `CompanyMetricsCache` com duas implementações:

- `JsonCompanyMetricsCache`: `data/company_screening_metrics.json`.
- `FirestoreCompanyMetricsCache`: coleção `empresas_screening_metricas`, documento por ticker.

Contrato:

```python
@dataclass(frozen=True)
class CompanyMetricsEntry:
    coletado_em: datetime
    fundamentos: Fundamentals
    statements: CompanyStatements | None


class CompanyMetricsCache:
    def get(self, ticker: str) -> CompanyMetricsEntry | None: ...
    def set(self, ticker: str, entry: CompanyMetricsEntry) -> None: ...
```

Regras:

- TTL padrão: 24 horas (`COMPANY_SCREENING_METRICS_TTL_HOURS`).
- `forcar=true` no refresh ignora o cache de métricas e coleta novamente.
- Preço e dividendos continuam no `AssetCacheRepository`/`FirestoreAssetCache`, com TTL de 1 dia para preço e 30 dias para dividendos.
- Se o cache estiver corrompido, ignorar com aviso e coletar novamente.
- A gravação do cache de métricas não pode derrubar a varredura.

### 9.7 Firestore

Reutilizar `FirestoreStateStore`, que já aceita `collection` na branch atual. A nova tela usa:

```python
FirestoreStateStore(collection="empresas_screening")
```

Se o parâmetro `collection` ainda não estiver disponível na branch de destino, adicioná-lo com default `"cash_yield"` para preservar o comportamento existente.

Para o cache de métricas, usar uma coleção separada (`empresas_screening_metricas`) ou JSON local, conforme `STORAGE_BACKEND`.

---

## 10. Backend

### 10.1 Arquivos

**Novos**

- `app/models/company_screening.py`
- `app/schemas/company_screening.py`
- `app/services/company_universe_service.py`
- `app/services/company_screening_service.py`
- `app/services/company_screening_metrics.py` (helpers puros: CAGR, ROIC, normalização, status)
- `app/services/company_screening_export.py`
- `app/services/company_metrics_cache.py`
- `app/templates/company_screening.html`
- `app/static/company-screening.js`
- `app/tests/test_company_screening.py`
- `app/tests/test_company_screening_api.py`
- `app/tests/test_company_screening_export.py`
- `app/tests/test_company_screening_ui.js`
- `data/empresas_universo.json` (opcional, com overrides)
- `docs/SPEC-screening-fundamentalista.md`

**Alterados**

- `app/models/valuation.py`: novos campos opcionais em `Fundamentals`.
- `app/services/api_client.py`: preencher os novos campos e adicionar `get_company_statements()`.
- `app/services/ticker_service.py`: delegar `get_company_statements()` ao `ApiClient`.
- `app/core/config.py`: novas configurações.
- `app/api/routes.py`: importar modelos/schemas, instanciar `company_screening_service` no nível do módulo e registrar as rotas.
- `app/repositories/firestore_store.py`: garantir `collection` opcional no state store (se ainda não estiver).
- `app/static/styles.css`: estilos da tela, cards, filtros, cores, modal e responsividade.
- `app/templates/home.html`, `index.html`, `cash_yield.html`, `cash_yield_update.html`, `fontes_dados.html`, `bank_screening.html`: link "Empresas" e bump do CSS.
- `requirements.txt`: `openpyxl>=3.1` e `reportlab>=4.2`.
- `README.md`, `.env.example`.

### 10.2 Extensão do `ApiClient`

Adicionar:

```python
def get_company_statements(self, ticker: str) -> CompanyStatements | None:
    """Demonstrativos anuais do Yahoo para o screening universal; None em falha."""
```

Implementação:

1. Executar `_company_statements_from_yahoo` em `ThreadPoolExecutor(max_workers=1)` com timeout `settings.company_statements_timeout`.
2. Usar `yf.Ticker(f"{ticker}.SA")` e acessar `income_stmt`, `balance_sheet` e, se disponível, `cashflow`.
3. Extrair, por coluna anual:
   - `Total Revenue` (fallback `Operating Revenue`);
   - `Net Income` (fallback `NetIncome`);
   - `EBIT` (fallback `Operating Income`);
   - `EBITDA` (fallback `Normalized EBITDA`);
   - `Pretax Income` (fallback `Pretax Income`/`Income Before Tax`);
   - `Tax Provision`;
   - `Total Debt`; `Cash And Cash Equivalents`; `Cash Cash Equivalents And Short Term Investments`;
   - `Stockholders Equity` (fallback `Common Stock Equity`);
   - `Ordinary Shares Number` (fallback `Share Issued`);
   - `Invested Capital`, se existir;
   - `Depreciation And Amortization` (fallback `Depreciation Amortization Depletion`).
4. Montar `AnnualFinancials` por ano, descartando anos sem nenhum dado útil.
5. Retornar `CompanyStatements(anos=tuple(...), fonte="Yahoo Finance")`.
6. Capturar `YFException`, `OSError`, `ValueError`, `TypeError`, `KeyError`, `AttributeError`, `RuntimeError`, `TimeoutError`; logar ticker e tipo, nunca corpo de resposta.
7. Retornar `None` em qualquer falha; o item fica com indicadores derivados indisponíveis.

Reutilizar os helpers existentes `_extract_statement_row`, `_extract_latest_metric`, `_extract_year` e `_finite_float` para não duplicar parsing.

### 10.3 Helpers puros — `company_screening_metrics.py`

Funções testáveis, sem rede e sem estado:

```python
def normalizar(valor: float, ancoras: tuple[tuple[float, float], ...]) -> float: ...
def classify_score(score: float | None) -> ScoreClass: ...
def status_roe(value: float | None) -> IndicatorStatus: ...
def status_roic(value: float | None) -> IndicatorStatus: ...
def status_cagr(value: float | None) -> IndicatorStatus: ...
def status_margem(value: float | None) -> IndicatorStatus: ...
def status_divida(value: float | None) -> IndicatorStatus: ...
def status_p_l(value: float | None) -> IndicatorStatus: ...
def status_p_vp(value: float | None) -> IndicatorStatus: ...
def status_dy(value: float | None) -> IndicatorStatus: ...
def calculate_cagr(values: tuple[tuple[int, float], ...]) -> tuple[float | None, int | None, int | None, int | None]: ...
def calculate_roic(statements: CompanyStatements | None) -> tuple[float | None, Origin]: ...
def calculate_debt_ebitda(...) -> tuple[float | None, float | None, Origin]: ...
def calculate_p_l(...) -> tuple[float | None, Origin]: ...
def calculate_p_vp(...) -> tuple[float | None, Origin]: ...
def calculate_dy(asset: AssetData, today: date | None = None) -> tuple[float | None, DyOrigin, tuple[str, ...]]: ...
def score_company(...) -> CompanyScreeningItem: ...
def rank_items(items: list[CompanyScreeningItem]) -> list[CompanyScreeningItem]: ...
```

`calculate_dy` deve ser extraído do `bank_screening_service` para um helper compartilhado (ou duplicado com teste de equivalência). Preferência: mover para `company_screening_metrics.py` e importar no serviço bancário, mantendo os testes existentes.

### 10.4 `CompanyUniverseService`

Responsabilidades:

- carregar o catálogo local;
- carregar e validar o arquivo de overrides;
- filtrar tipos e frações;
- agrupar por prefixo e escolher uma classe;
- aplicar `incluir`, `excluir`, `preferidos`, `setor_override` e `segmento_override`;
- retornar lista de `CompanyCandidate`.

Contrato sugerido:

```python
@dataclass(frozen=True)
class CompanyCandidate:
    ticker: str
    empresa: str
    tipo: str
    setor: str | None = None
    segmento: str | None = None
    volume_financeiro: float | None = None


class CompanyUniverseService:
    def candidates(self) -> tuple[tuple[str, str], ...]: ...
    def select(self, candidates: list[CompanyCandidate]) -> list[CompanyCandidate]: ...
    def company_name(self, ticker: str) -> str: ...
    def asset_type(self, ticker: str) -> str: ...
    def setor(self, ticker: str, setor_yahoo: str | None) -> str: ...
    def segmento(self, ticker: str, industria_yahoo: str | None) -> str: ...
```

O serviço não faz chamadas de rede; recebe `Fundamentals` já carregados.

### 10.5 `CompanyScreeningService`

Seguir o padrão de `BankScreeningService`:

```python
class CompanyScreeningService:
    def __init__(
        self,
        ticker_service=None,
        universe_service=None,
        cache_path=None,
        metrics_cache=None,
        asset_cache=None,
        state_store=None,
    ) -> None: ...

    def status(self) -> tuple[bool, int, int, CompanyScreeningSnapshot | None]: ...
    def start(
        self,
        tickers: list[str] | None = None,
        wait: bool = False,
        escopo: str = "universo",
        forcar: bool = True,
    ) -> bool: ...
```

Responsabilidades:

- lock e flag `_running` para impedir varredura concorrente;
- `_scan()` em thread daemon;
- progresso `_processed` / `_total`;
- leitura/escrita do snapshot (JSON ou Firestore);
- tratamento de falhas por ativo;
- snapshot com avisos agregados;
- cálculo de `media_score`.

Fluxo de `_scan()`:

```text
candidatos = universe.candidates()
selecionados = universe.select(candidatos)
para cada empresa (em paralelo, workers):
    asset = load_asset(ticker)
    metrics = metrics_cache.get(ticker) se não forcar e fresco
    se metrics ausente: fundamentos = ticker_service.get_fundamentals(ticker)
    se fundamentos nulos: item com falha/aviso
    setor/segmento = universe.setor/segmento
    calcular indicadores de fase 1 (ROE, P/L, P/VP, DY, valor de mercado, margem)
    se exclusão dura: item excluído; não buscar statements
    senão:
        statements = cache ou ticker_service.get_company_statements(ticker)
        calcular ROIC, CAGR lucros/receita, margem, dívida/EBITDA
        aplicar fallbacks
    pontuar, montar item, atualizar progresso
ordenar, montar snapshot, persistir
```

`load_asset()` segue o cache do cash-yield: dividendos por 30 dias, preço por 1 dia e ativos não encontrados por 1 dia. Pode reutilizar `AssetCacheRepository`/`FirestoreAssetCache` diretamente; não chamar `CashYieldService` para evitar acoplamento de estado.

Persistência do `AssetData` deve incluir os fundamentos obtidos, para que a próxima varredura reuse ROE/P/VP/LPA:

```python
asset = replace(asset, fundamentos=fundamentos)
asset_cache.save_asset(asset, now)
```

### 10.6 Rotas

Em `app/api/routes.py`, adicionar no nível do módulo:

```python
company_screening_service = CompanyScreeningService(ticker_service)
```

Rotas:

```python
@router.get("/empresas", response_class=HTMLResponse)
def company_screening_page(request: Request):
    return templates.TemplateResponse(
        request, "company_screening.html", {"ranking_enabled": settings.ranking_enabled}
    )


@router.get("/api/v1/empresas/screening", response_model=CompanyScreeningResponse)
def get_company_screening(
    setor: str | None = Query(default=None),
    segmento: str | None = Query(default=None),
    score_min: float | None = Query(default=None, ge=0, le=100),
    roe_min: float | None = Query(default=None, ge=-100, le=100),
    roic_min: float | None = Query(default=None, ge=-100, le=100),
    pl_max: float | None = Query(default=None, gt=0, le=100),
    p_vp_max: float | None = Query(default=None, gt=0, le=50),
    margem_liquida_min: float | None = Query(default=None, ge=-100, le=100),
    divida_liquida_ebitda_max: float | None = Query(default=None, ge=-100, le=100),
    dy_min: float | None = Query(default=None, ge=0, le=100),
    somente_aprovadas: bool = Query(default=False),
    incluir_reprovadas: bool = Query(default=False),
    ordenar_por: Literal["score", "roe", "roic", "cagr_lucros", "dy", "p_l", "p_vp"] = Query(default="score"),
    direcao: Literal["asc", "desc"] = Query(default="desc"),
):
    ...


@router.post(
    "/api/v1/empresas/screening/refresh",
    response_model=CompanyScreeningResponse,
    status_code=202,
)
def refresh_company_screening(
    escopo: Literal["universo", "piloto"] = Query(default="universo"),
    forcar: bool = Query(default=True),
):
    ...


@router.get("/api/v1/empresas/screening/export")
def export_company_screening(
    formato: Literal["csv", "xlsx", "pdf"] = Query(...),
    setor: str | None = Query(default=None),
    # ... mesmos filtros
):
    ...
```

Preservar o padrão de helpers:

- `_company_screening_response()` converte domínio → schema e aplica filtros;
- `_company_screening_filter()` é função pura, testável;
- `_company_screening_summary()` é função pura, testável;
- `_company_screening_facets()` é função pura, testável.

### 10.7 Exportação

`app/services/company_screening_export.py`:

```python
def export_csv(items: list[CompanyScreeningItem], filtros: CompanyFilters) -> bytes: ...
def export_xlsx(items: list[CompanyScreeningItem], filtros: CompanyFilters) -> bytes: ...
def export_pdf(items: list[CompanyScreeningItem], filtros: CompanyFilters) -> bytes: ...
```

Regras:

- **CSV**: colunas completas (ranking, ticker, empresa, setor, segmento, score, ROE, ROIC, CAGR lucros, CAGR receita, margem líquida, dívida/EBITDA, P/L, P/VP, DY, valor de mercado). Separador `;` para compatibilidade com Excel pt-BR; BOM UTF-8.
- **XLSX**: aba `Ranking`, cabeçalho congelado, autofiltro, larguras, formatos numéricos (`0,0%` para percentuais, `0,00` para múltiplos, `R$ #,##0` para valor de mercado), linha de resumo no topo ou em aba separada `Resumo`.
- **PDF**: paisagem A4, título, data/hora, resumo dos filtros, tabela com repetição de cabeçalho, fonte pequena e paginação. Incluir aviso "Dados educacionais; não é recomendação de investimento."
- **Filtros**: exportar exatamente o conjunto filtrado e na mesma ordem da tela.
- **Segurança**: escapar fórmulas em CSV/XLSX; não incluir dados internos.

### 10.8 Logs e segurança

- Logar ticker, provedor e tipo de exceção; nunca chave, URL autenticada ou corpo de resposta.
- Não logar `brapi_api_key`, headers ou payloads completos.
- Validar tickers com `TickerService.validate()` antes de qualquer consulta externa.
- Não aceitar caminho de arquivo, URL ou nome de coleção pela requisição.
- O cache é gravado apenas em caminho configurado no servidor.
- A varredura é somente leitura nas fontes externas; não há escrita em Firestore de mercado.
- O endpoint de refresh não exige autenticação, igual ao cash-yield; o lock impede varreduras simultâneas. Não adicionar rate limit sem decisão de infraestrutura.
- Exportação não aceita nomes de arquivo arbitrários.

---

## 11. Frontend

### 11.1 Template `app/templates/company_screening.html`

Estrutura mínima:

```html
<header class="topbar">
  <!-- brand igual às demais páginas -->
  <nav class="main-nav" aria-label="Navegação principal">
    <a href="/">Notícias</a>
    <a href="/calculadora">Calculadora</a>
    <a href="/cash-yield">Cash-yield</a>
    <a href="/bancos">Bancos</a>
    <a href="/empresas" aria-current="page">Empresas</a>
    <a href="/como-funciona">Como funciona</a>
    <a href="/ranking" {% if not ranking_enabled %}hidden{% endif %}>Ranking Bazin</a>
  </nav>
  <!-- theme-toggle igual às demais páginas -->
</header>

<section class="page-section">
  <div class="section-heading section-heading-row">
    <div>
      <p class="eyebrow">Screening fundamentalista</p>
      <h1>Empresas de Qualidade</h1>
      <p class="section-subtitle">Empresas da B3 avaliadas por rentabilidade, crescimento, endividamento, margens e valuation.</p>
    </div>
    <button id="company-screening-refresh" class="secondary-button" type="button">Atualizar ranking</button>
  </div>

  <p id="company-screening-status" class="rate-label" role="status" aria-live="polite"></p>
  <p id="company-screening-message" class="message" role="alert" aria-live="polite"></p>

  <section class="metrics-grid company-summary" aria-label="Resumo do screening">
    <article class="metric-card" id="company-summary-total">...</article>
    <article class="metric-card" id="company-summary-approved">...</article>
    <article class="metric-card" id="company-summary-best">...</article>
    <article class="metric-card" id="company-summary-average">...</article>
  </section>

  <form id="company-filters" class="panel company-filters" novalidate>
    <label for="company-sector">Setor<select id="company-sector" name="setor"></select></label>
    <label for="company-segment">Segmento<select id="company-segment" name="segmento"></select></label>
    <label for="company-score-min">Score mínimo<input id="company-score-min" name="score_min" type="range" min="0" max="100" step="1"><output for="company-score-min">0</output></label>
    <label for="company-roe-min">ROE mínimo (%)<input id="company-roe-min" name="roe_min" type="range" min="0" max="50" step="1"><output for="company-roe-min">0</output></label>
    <label for="company-roic-min">ROIC mínimo (%)<input id="company-roic-min" name="roic_min" type="range" min="0" max="50" step="1"><output for="company-roic-min">0</output></label>
    <label for="company-pl-max">P/L máximo<input id="company-pl-max" name="pl_max" type="range" min="1" max="30" step="1"><output for="company-pl-max">30</output></label>
    <label for="company-pvp-max">P/VP máximo<input id="company-pvp-max" name="p_vp_max" type="range" min="1" max="10" step="0.1"><output for="company-pvp-max">10</output></label>
    <label for="company-margin-min">Margem líquida mínima (%)<input id="company-margin-min" name="margem_liquida_min" type="range" min="0" max="50" step="1"><output for="company-margin-min">0</output></label>
    <label for="company-debt-max">Dívida/EBITDA máxima<input id="company-debt-max" name="divida_liquida_ebitda_max" type="range" min="0" max="10" step="0.5"><output for="company-debt-max">10</output></label>
    <label for="company-dy-min">Dividend Yield mínimo (%)<input id="company-dy-min" name="dy_min" type="range" min="0" max="20" step="0.5"><output for="company-dy-min">0</output></label>
    <div class="company-filter-actions">
      <button id="company-filter-apply" class="secondary-button" type="submit">Aplicar</button>
      <button id="company-filter-clear" class="secondary-button" type="button">Limpar</button>
    </div>
  </form>

  <div class="table-wrap">
    <table>
      <thead>
        <tr>
          <th scope="col">Ranking</th>
          <th scope="col"><button class="sort-button" data-sort="ticker">Ticker</button></th>
          <th scope="col"><button class="sort-button" data-sort="empresa">Empresa</button></th>
          <th scope="col"><button class="sort-button" data-sort="setor">Setor</button></th>
          <th scope="col"><button class="sort-button" data-sort="score">Score</button></th>
          <th scope="col"><button class="sort-button" data-sort="roe">ROE</button></th>
          <th scope="col"><button class="sort-button" data-sort="roic">ROIC</button></th>
          <th scope="col"><button class="sort-button" data-sort="cagr_lucros">CAGR Lucros</button></th>
          <th scope="col"><button class="sort-button" data-sort="margem_liquida">Margem Líquida</button></th>
          <th scope="col"><button class="sort-button" data-sort="divida_liquida_ebitda">Dívida/EBITDA</button></th>
          <th scope="col"><button class="sort-button" data-sort="p_l">P/L</button></th>
          <th scope="col"><button class="sort-button" data-sort="p_vp">P/VP</button></th>
          <th scope="col"><button class="sort-button" data-sort="dy">DY</button></th>
        </tr>
      </thead>
      <tbody id="company-screening-body">
        <tr><td colspan="13" class="empty-state">O ranking ainda não foi gerado.</td></tr>
      </tbody>
    </table>
  </div>

  <div class="company-export-actions">
    <button id="company-export-csv" class="secondary-button" type="button">CSV</button>
    <button id="company-export-xlsx" class="secondary-button" type="button">Excel</button>
    <button id="company-export-pdf" class="secondary-button" type="button">PDF</button>
  </div>

  <dialog id="company-detail-modal" class="company-modal" aria-labelledby="company-detail-title">
    <!-- conteúdo preenchido pelo JS -->
  </dialog>

  <article class="panel interpretation">
    <h3>Critérios e limitações</h3>
    <!-- texto fixo: pesos, elegibilidade, janela do CAGR, origem do DY, ausência de recomendação -->
  </article>
</section>
<script src="/static/company-screening.js?v=1" defer></script>
```

IDs obrigatórios para o JS e para os testes:

`company-screening-refresh`, `company-screening-status`, `company-screening-message`, `company-screening-body`, `company-filters`, `company-sector`, `company-segment`, `company-score-min`, `company-roe-min`, `company-roic-min`, `company-pl-max`, `company-pvp-max`, `company-margin-min`, `company-debt-max`, `company-dy-min`, `company-filter-apply`, `company-filter-clear`, `company-summary-total`, `company-summary-approved`, `company-summary-best`, `company-summary-average`, `company-export-csv`, `company-export-xlsx`, `company-export-pdf`, `company-detail-modal`, `theme-toggle`.

### 11.2 Comportamento do JS

1. **Carga inicial**
   - `GET /api/v1/empresas/screening` sem filtros.
   - Renderiza status, cards, facetas, tabela e mensagem.
   - Se `status="vazio"`, mostra estado vazio com instrução para gerar o ranking.
   - Preenche os selects de setor e segmento com `facetas.setores` e `facetas.segmentos`.

2. **Aplicar filtros**
   - Lê os dez inputs; valor no mínimo/default = sem filtro (não enviar).
   - Valida faixas no cliente; em erro, exibe mensagem e não chama a API.
   - Monta query string apenas com valores ativos.
   - `GET /api/v1/empresas/screening?setor=...&score_min=...`.
   - Atualiza a URL com `history.replaceState` para compartilhar o filtro.
   - Re-renderiza tabela, cards e status.

3. **Limpar**
   - Reseta o formulário, remove a query string e recarrega sem filtros.

4. **Atualizar ranking**
   - `POST /api/v1/empresas/screening/refresh?escopo=universo&forcar=true`.
   - Desabilita botões; mostra `Analisando empresas: X de Y...`.
   - Polling a cada 3 segundos com `setTimeout`, até `status != "calculando"`.
   - Mantém os filtros atuais durante a atualização.
   - Em erro, reabilita botões e exibe mensagem.

5. **Ordenação**
   - Ordenação inicial: `score` decrescente, com `null` por último.
   - Clique no cabeçalho alterna asc/desc; `aria-sort` é atualizado.
   - Direção natural: ascendente para `p_l` e `p_vp`; descendente para os demais.
   - `posicao` não é recalculada ao ordenar por outra coluna; é o ranking pelo score.
   - Reutiliza os itens carregados, sem nova chamada à API.

6. **Modal de detalhes**
   - Abre ao clicar na linha ou em um botão "Detalhes" acessível por teclado.
   - Seções: Resumo (ticker, nome, setor, segmento, score, classificação), Fundamentais (ROE, ROIC, margem líquida, margem EBITDA, DY, P/L, P/VP, EV/EBITDA), Crescimento (CAGR receita, CAGR lucro, janelas), Endividamento (dívida líquida, EBITDA, dívida/EBITDA), Valuation (valor de mercado, preço atual).
   - Exibe `motivos` e `avisos` quando houver.
   - Fecha com `Esc`, botão "Fechar" ou clique no backdrop.
   - Usar `<dialog>` nativo; se indisponível, fallback com `role="dialog"` e foco controlado.

7. **Formatação**
   - Percentuais: `Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })` + `%`.
   - P/L, P/VP e Dívida/EBITDA: duas casas decimais.
   - Valor de mercado: formato compacto (`R$ 52,3 bi`).
   - `null`/`undefined`: `—`.
   - Score: uma casa decimal.

8. **Cores**
   - Cada célula de indicador recebe `class="indicator indicator-{status}"`.
   - `title` com o status legível e, no CAGR, a janela (`"2022–2025 (3a)"`).
   - Linha aprovada recebe `class="row-aprovado"` e badge "Empresa de Qualidade".
   - Linha não aprovada pode ter `title` com `motivos`.
   - Não depender apenas de cor: incluir texto/ícone com `aria-hidden` e `title`.

9. **Exportação**
   - Botões chamam `GET /api/v1/empresas/screening/export?formato=...` com os filtros ativos.
   - Baixar via `fetch` + `Blob` + `URL.createObjectURL`, ou `window.location` para arquivos grandes.
   - Mostrar mensagem de erro se a resposta não for 200.
   - Não montar o arquivo no cliente; o servidor é a fonte de verdade.

10. **Segurança e acessibilidade**
    - Usar `textContent` e `replaceChildren`, nunca `innerHTML` com dados da API.
    - Inputs com `label`, `aria-live` para status/mensagem e `scope="col"` nos cabeçalhos.
    - Botões com `type="button"` quando não submetem o formulário.
    - Tema claro/escuro igual às outras páginas, persistido em `localStorage` (`bazin-theme`).
    - Foco visível e navegação por teclado no modal.

### 11.3 Cores e classes

| Status | Classe | Cor |
|---|---|---|
| `excelente` | `indicator-excelente` | `var(--green-dark)` |
| `bom` | `indicator-bom` | `var(--green)` |
| `regular` | `indicator-regular` | `var(--yellow)` com fundo suave |
| `ruim` | `indicator-ruim` | `var(--red)` |
| `indisponivel` | `indicator-indisponivel` | `var(--muted)` |

Faixas de status:

- **ROE**: `>=20` excelente; `>=15` bom; `>=10` regular; `<10` ruim.
- **ROIC**: `>=15` excelente; `>=10` bom; `>=5` regular; `<5` ruim.
- **CAGR**: `>=15` excelente; `>=10` bom; `>=5` regular; `<5` ruim.
- **Margem líquida**: `>=20` excelente; `>=10` bom; `>=5` regular; `<5` ruim.
- **Dívida líquida/EBITDA**: `<1` excelente; `>=1 e <3` bom; `>=3 e <=5` regular; `>5` ruim.
- **P/L**: `<10` excelente; `>=10 e <15` bom; `>=15 e <=20` regular; `>20` ruim.
- **P/VP**: `<1` excelente; `>=1 e <2` bom; `>=2 e <=3` regular; `>3` ruim.
- **DY**: `>=8` excelente; `>=6` bom; `>=3` regular; `<3` ruim (extensão consistente com a tela de bancos; a tarefa não define faixa visual para DY).

Score:

| Faixa | Classe | Cor |
|---|---|---|
| `>=90` | `score-excelente` | Verde Escuro |
| `>=80` | `score-muito-boa` | Verde |
| `>=70` | `score-boa` | Azul |
| `>=60` | `score-regular` | Amarelo |
| `<60` | `score-fraca` | Vermelho |

As classes de score podem reutilizar as cores dos indicadores, com rótulo textual para não depender só de cor.

### 11.4 Cards de resumo

Cada card contém:

```text
[Título]
[Valor principal]
[Contexto]
```

Títulos e conteúdo:

- **Total de Empresas Analisadas**: `total_analisados` com contexto `de total_empresas empresas no universo`.
- **Empresas Aprovadas**: `total_aprovados` com contexto `de total_elegiveis elegíveis`.
- **Melhor Score**: ticker + empresa + score; se não houver, `—`.
- **Média do Mercado**: `media_score` arredondado para inteiro; tooltip com uma casa decimal.

Se não houver item com o indicador, exibir `—` e "Sem dados no filtro atual". Não usar emojis como única informação; se usados, `aria-hidden="true"`.

### 11.5 CSS

Adicionar em `app/static/styles.css`:

- `.company-filters`: grid responsivo de 10 campos + ações; no desktop 4 colunas, no tablet 2, no mobile 1.
- `.company-filter-actions`: alinhamento dos botões.
- `.company-summary`: reaproveitar `.metrics-grid`, garantindo 4 colunas no desktop e 2/1 no mobile.
- `.indicator`, `.indicator-excelente`, `.indicator-bom`, `.indicator-regular`, `.indicator-ruim`, `.indicator-indisponivel`.
- `.row-aprovado`: borda esquerda verde e fundo suave via `color-mix`.
- `.score-excelente`, `.score-muito-boa`, `.score-boa`, `.score-regular`, `.score-fraca`.
- `.company-name`: empresa + badge com quebra de linha.
- `.company-modal`: largura máxima, scroll interno, seções e tabela de detalhes.
- `.company-export-actions`: alinhamento dos botões de exportação.
- Ajustes de contraste para tema claro/escuro usando as variáveis existentes.

Atualizar `?v=` do CSS em todos os templates para o próximo valor. Atualizar `company-screening.js?v=1` no novo template.

### 11.6 Navegação

Adicionar `<a href="/empresas">Empresas</a>` em:

- `app/templates/home.html`
- `app/templates/index.html`
- `app/templates/cash_yield.html`
- `app/templates/cash_yield_update.html`
- `app/templates/fontes_dados.html`
- `app/templates/bank_screening.html`
- `app/templates/company_screening.html` (com `aria-current="page"`)

Manter a ordem: Notícias, Calculadora, Cash-yield, Bancos, Empresas, Como funciona, Ranking Bazin.

---

## 12. Testes e critérios de aceite

### 12.1 Testes unitários — `app/tests/test_company_screening.py`

Cobrir, no mínimo:

**Normalização e score**

- pesos somam 1,0;
- ROE 0/10/15/20/25 e valores fora da faixa;
- ROIC 0/5/10/15/20 e valores fora da faixa;
- CAGR 0/5/10/15/20;
- margem líquida 0/5/10/20/30;
- dívida/EBITDA -1/0/1/3/5/7;
- P/L 5/10/15/20/25;
- P/VP 0,5/1/2/3/4;
- score máximo 100 e mínimo 0;
- arredondamento para uma casa;
- classificação em todas as fronteiras (89,9/90,0; 79,9/80,0; 69,9/70,0; 59,9/60,0);
- exemplo da §7.6.

**Indicadores**

- ROE usa Yahoo quando presente; fallback contábil; indisponível com patrimônio <= 0;
- ROIC com EBIT e imposto; sem imposto; EBIT ausente (proxy); capital investido <= 0; setor financeiro;
- CAGR de lucros e receita com 5, 4 e 3 observações; sequência com lacuna; primeiro/último valor <= 0; janela exposta;
- margem líquida com demonstrativo e fallback Yahoo; receita <= 0;
- dívida/EBITDA com dívida líquida negativa; EBITDA <= 0; fallback Yahoo; setor financeiro;
- P/L com trailingPE, preço/LPA, valor de mercado/lucro; lucro <= 0;
- P/VP com Yahoo, valor de mercado/patrimônio e fallback só para `STOCK`;
- DY prefere LTM; fallback para último ano civil; `0.0` para histórico zerado; `None` sem histórico;
- valor de mercado com marketCap e fallback preço × ações; `UNIT` sem marketCap;
- margem EBITDA e EV/EBITDA.

**Elegibilidade, exclusão e ranking**

- elegível exige os seis critérios e valores não nulos;
- exclusão dura por ROE<=0, ROIC<=0, lucro<=0, P/L<=0;
- aprovado exige elegível + score >= 70;
- `motivos` e `motivos_exclusao` corretos para cada critério;
- ordenação score desc, nulos por último, desempate por ROIC, ROE e ticker;
- filtros de cada campo;
- `somente_aprovadas` e `incluir_reprovadas`;
- cards: melhor score, média e contagens;
- facetas de setor/segmento.

**Universo**

- apenas `STOCK`/`UNIT`;
- frações `F` excluídas;
- BDR/FII/ETF/fundos excluídos;
- uma classe por empresa (`PETR4` em vez de `PETR3`, `ITUB4` em vez de `ITUB3`, `SANB11` em vez de `SANB3`/`SANB4`);
- overrides de incluir/excluir/preferidos/setor/segmento;
- arquivo de overrides inválido não derruba o serviço.

**Serviço e snapshot**

- snapshot roundtrip JSON (`datetime`, tuplas, dicts);
- snapshot corrompido retorna `None` + aviso;
- progresso e lock impedem varredura concorrente;
- falha de um ativo não interrompe os demais;
- cache de métricas reutilizado dentro do TTL;
- `forcar=True` ignora o cache;
- `wait=True` em teste para determinismo;
- Firestore state store com coleção `empresas_screening` (fake client);
- escopo piloto usa `COMPANY_SCREENING_PILOT_TICKERS`.

### 12.2 Testes de API — `app/tests/test_company_screening_api.py`

- `GET /empresas` retorna 200 e contém `company-screening-body`, filtros, cards e título;
- link "Empresas" presente na navegação;
- `GET /api/v1/empresas/screening` sem snapshot retorna `status="vazio"`;
- com snapshot fake, retorna itens e schema;
- filtros `setor`, `segmento`, `score_min`, `roe_min`, `roic_min`, `pl_max`, `p_vp_max`, `margem_liquida_min`, `divida_liquida_ebitda_max` e `dy_min` funcionam;
- filtro com indicador nulo exclui o item;
- `somente_aprovadas=true` funciona;
- `incluir_reprovadas=true` inclui itens excluídos;
- `ordenar_por` e `direcao` funcionam;
- parâmetros inválidos retornam 422;
- `POST /api/v1/empresas/screening/refresh` retorna 202 e chama `start()`;
- `escopo=piloto` usa a lista piloto;
- `escopo=outro` retorna 422;
- segunda chamada durante execução não inicia outra varredura;
- snapshot corrompido não retorna 500;
- resposta não expõe chaves ou URLs.

Usar `monkeypatch.setattr(routes, "company_screening_service", fake)` para isolar chamadas externas.

### 12.3 Testes de exportação — `app/tests/test_company_screening_export.py`

- CSV: `Content-Type`, `Content-Disposition`, BOM, separador, cabeçalhos e linhas;
- CSV: célula com `=`, `+`, `-`, `@` é escapada;
- XLSX: abre com `openpyxl`, contém aba `Ranking`, cabeçalho e linhas;
- PDF: começa com `%PDF` e contém título;
- exportação respeita filtros e ordenação;
- nenhum formato exporta snapshot vazio (404);
- formato inválido retorna 422;
- exportação não inclui tokens, caminhos ou URLs internas.

### 12.4 Testes de UI — `app/tests/test_company_screening_ui.js`

Seguir o padrão de `test_cash_yield_ui.js` (DOM stub com `node:vm`):

- IDs obrigatórios existem no script/template;
- linha renderiza 13 colunas na ordem da tabela;
- score, ROE, ROIC, CAGR, margem, dívida, P/L, P/VP e DY formatados em pt-BR;
- classes de cor por status;
- linha aprovada recebe `row-aprovado` e badge;
- cards preenchidos;
- estado vazio ocupa 13 colunas;
- filtro vazio não envia parâmetros;
- filtro preenchido envia query correta;
- selects de setor/segmento são preenchidos com facetas;
- modal abre, preenche seções e fecha;
- exportação chama o endpoint com formato e filtros;
- erro de fetch exibe mensagem e reabilita botões;
- ordenação por score desc e alternância asc/desc;
- `textContent` é usado para dados da API (sem `innerHTML`).

### 12.5 Regressão

Executar:

```bash
python -m pytest --cov=app --cov=src --cov-report=term-missing
node --test app/tests/test_ranking_ui.js app/tests/test_asset_search.js app/tests/test_cash_yield_ui.js app/tests/test_bank_screening_ui.js app/tests/test_company_screening_ui.js
```

Critérios:

- nenhum teste existente quebra;
- cobertura dos novos módulos compatível com o padrão do projeto;
- contratos de `/api/v1/valuation`, `/api/v1/cash-yield`, `/api/v1/ranking`, `/api/v1/comparison`, `/api/v1/market` e `/api/v1/bancos/screening` inalterados.

### 12.6 Checklist de aceite

- [ ] `/empresas` abre com layout consistente e link na navegação.
- [ ] Universo contém apenas empresas `STOCK`/`UNIT`, sem frações, ETFs, FIIs, BDRs ou fundos.
- [ ] Uma classe por empresa; classes ignoradas são registradas.
- [ ] Setor e segmento são exibidos; ausentes aparecem como "Não classificado".
- [ ] ROE, ROIC, CAGR lucros, CAGR receita, margem líquida, dívida/EBITDA, P/L, P/VP, DY e valor de mercado são exibidos; ausentes aparecem como `—`.
- [ ] Score de 0 a 100 segue a fórmula, os pesos e as âncoras documentados.
- [ ] Empresas com ROE<=0, ROIC<=0, lucro<=0 ou P/L<=0 são excluídas do ranking padrão.
- [ ] Elegibilidade e selo "Empresa de Qualidade" seguem os critérios da tarefa.
- [ ] Filtros funcionam e são refletidos nos cards, na tabela e na exportação.
- [ ] Cores de score e indicadores seguem as faixas documentadas.
- [ ] Cards mostram total analisado, aprovadas, melhor score e média.
- [ ] Ordenação padrão é score decrescente; colunas alternam asc/desc.
- [ ] Modal de detalhes contém resumo, fundamentais, crescimento e endividamento.
- [ ] Exportação CSV, Excel e PDF funciona com os filtros ativos.
- [ ] Atualização em background mostra progresso e não permite varredura concorrente.
- [ ] Snapshot persiste entre reinícios (JSON/Firestore).
- [ ] Cache de métricas evita recoleta desnecessária e pode ser forçado.
- [ ] Nenhum dado ausente é inventado; janelas de CAGR e origens são transparentes.
- [ ] Logs não expõem segredos.
- [ ] README e `.env.example` atualizados.

---

## 13. Ordem de implementação e documentação

### 13.1 Fases

| Fase | Entrega | Dependências |
|---|---|---|
| F0 | Modelos, schemas, config, arquivo de universo e helpers puros | Nenhuma |
| F1 | `Fundamentals` estendido, `get_company_statements`, `TickerService` | F0 |
| F2 | `CompanyUniverseService`, `CompanyMetricsCache`, `CompanyScreeningService`, score e snapshot | F1 |
| F3 | Rotas, API, filtros, resumo e facetas | F2 |
| F4 | Template, JS, CSS, navegação e modal | F3 |
| F5 | Exportação CSV/XLSX/PDF e testes | F4 |
| F6 | Testes completos, README, `.env.example` e revisão de segurança | F5 |

### 13.2 README

Adicionar:

- página `/empresas` na lista de páginas;
- explicação dos indicadores, pesos, critérios de elegibilidade e limitações;
- endpoint `GET /api/v1/empresas/screening`;
- endpoint `POST /api/v1/empresas/screening/refresh`;
- endpoint `GET /api/v1/empresas/screening/export`;
- variáveis `COMPANY_SCREENING_CACHE_PATH`, `COMPANY_SCREENING_UNIVERSE_PATH`, `COMPANY_SCREENING_METRICS_PATH`, `COMPANY_SCREENING_WORKERS`, `COMPANY_SCREENING_PILOT_TICKERS`, `COMPANY_STATEMENTS_TIMEOUT` e `COMPANY_SCREENING_METRICS_TTL_HOURS`;
- aviso de que o CAGR usa até 5 anos fiscais e pode ter janela menor;
- aviso de que o DY LTM depende de datas de pagamento da fonte;
- aviso de que o setor financeiro não é elegível na tela universal;
- aviso de que a tela é educacional e não é recomendação.

### 13.3 `.env.example`

Adicionar bloco:

```env
# Screening fundamentalista universal.
COMPANY_SCREENING_CACHE_PATH=data/company_screening_cache.json
COMPANY_SCREENING_UNIVERSE_PATH=data/empresas_universo.json
COMPANY_SCREENING_METRICS_PATH=data/company_screening_metrics.json
COMPANY_SCREENING_WORKERS=4
COMPANY_SCREENING_PILOT_TICKERS=WEGE3,ABEV3,PETR4,ITSA4
COMPANY_STATEMENTS_TIMEOUT=20
COMPANY_SCREENING_METRICS_TTL_HOURS=24
```

### 13.4 Compatibilidade e migração

- `Fundamentals` ganha campos com default `None`; caches SQLite/Firestore antigos continuam válidos.
- `CompanyStatements` é uma classe nova; não altera `BankStatements`.
- `FirestoreStateStore` usa coleção própria; não sobrescreve `cash_yield` nem `bank_screening`.
- Nenhuma tabela existente é alterada.
- O novo snapshot usa arquivo/coleção próprios.
- A tela pode ser lançada sem habilitar ranking; `ENABLE_RANKING` não afeta `/empresas`.
- Se o cache de métricas for corrompido, a varredura continua e recoleta os dados.

---

## 14. Riscos e mitigações

| Risco | Impacto | Mitigação |
|---|---|---|
| Yahoo retorna campos nulos ou instáveis | Indicadores ausentes e menos empresas elegíveis | Fallbacks documentados, origens expostas, avisos e cache. |
| Rate limit / lentidão em 400+ ativos | Varredura longa ou falhas | Workers configuráveis, cache de métricas, escopo piloto, progresso e retomada por snapshot. |
| Menos de 5 anos fiscais | CAGR indisponível ou com janela menor | Exigir mínimo de 4 observações e exibir a janela real. |
| Setor financeiro com métricas não comparáveis | Ranking distorcido | ROIC e dívida/EBITDA marcados como não aplicáveis; tela `/bancos` cobre o setor. |
| Units com LPA/patrimônio por ação incompatíveis | P/L e P/VP errados | Usar Yahoo para units; fallback contábil apenas para `STOCK`. |
| P/L distorcido por evento não recorrente | Empresa parece barata | Exibir origem e permitir filtro; não ajustar lucro na v1. |
| Dados do catálogo desatualizados | Empresa extinta ou ticker inválido | Validação de ticker, falha isolada por ativo e aviso no snapshot. |
| Exportação com fórmula maliciosa | Risco de injeção em planilha | Escapar células que começam com `=`, `+`, `-`, `@`. |
| Novas dependências (`openpyxl`, `reportlab`) | Tamanho da imagem e supply chain | Versões fixas, uso apenas server-side, revisão de licença. |
| Snapshot/cache corrompido | Tela vazia ou erro 500 | Leitura tolerante, validação de versão, retorno `status="vazio"` com aviso. |
| Logs com dados sensíveis | Exposição de credenciais | Logar apenas ticker, provedor e tipo de exceção. |

---

## 15. Matriz de rastreabilidade (tarefa → implementação)

| Requisito da tarefa | Onde é atendido |
|---|---|
| Tela de screening universal | §1, §2, §8.6, §11 |
| Fonte de dados existente | §3, §4 (D1/D2), §6.2, §9.6 |
| ROE, ROIC, CAGR lucros/receita, margem, dívida/EBITDA, P/L, P/VP, DY, valor de mercado | §6.3–§6.11 |
| Pesos 25/25/20/10/10/5/5 | §7.2 |
| Elegibilidade e reprovação | §7.4 |
| Score 0–100 e selos | §7.2, §7.3, §11.3 |
| Cards de resumo | §8.2, §11.4 |
| Filtros | §8.1, §11.2 |
| Tabela principal | §11.1 |
| Regras visuais | §11.3 |
| Modal de detalhes | §11.2 |
| Exportação CSV/Excel/PDF | §8.4, §10.7, §12.3 |
| Ordenação | §7.5, §11.2 |
| Carteira Inteligente (futuro) | §2.2 (fora do escopo v1) |
| Selo "Empresa de Qualidade" | §7.4, §11.3 |

---

## 16. Pendências para validação de produto

Estas decisões não bloqueiam a implementação porque os defaults estão definidos, mas devem ser confirmadas antes do lançamento:

1. **"Dados já armazenados" vs coleta Yahoo.** A base atual não armazena ROIC, CAGR de receita, margem líquida, dívida/EBITDA, P/L e valor de mercado. Default: coletar via Yahoo no `POST .../refresh` e persistir o snapshot; a tela lê apenas o snapshot. Se a intenção for nunca consultar fonte externa na atualização, será necessário um pipeline de fundamentos em `src/` (Cloud Run Job) antes da tela.
2. **Setor financeiro.** Default: financeiras são analisadas, mas ROIC e dívida/EBITDA ficam não aplicáveis e elas não entram no ranking universal; a tela `/bancos` continua sendo a análise específica. Confirmar se o produto quer excluir financeiras do total analisado ou apenas do ranking.
3. **P/L vs "PL".** A tarefa escreve `PL <= 15` na elegibilidade. Default: interpretar como `P/L <= 15`, pois `PL` (patrimônio líquido) não é um múltiplo de valuation. Confirmar.
4. **Janela do CAGR.** Default: até 5 anos fiscais, mínimo de 4 observações. Se o produto exigir estritamente 5 intervalos (6 observações), muitas empresas ficarão sem score; será necessário acumular histórico próprio.
5. **Tabela padrão.** Default: mostrar apenas empresas elegíveis; `incluir_reprovadas=true` para auditoria. Confirmar se a tela deve mostrar todas as analisadas por padrão.
6. **Média do mercado.** Default: média dos scores não nulos de todo o snapshot, não apenas dos elegíveis. Confirmar se o card deve refletir o universo ou o filtro atual.
7. **Origem do DY.** Default: LTM quando disponível; caso contrário, último ano civil. Confirmar se o produto aceita a mistura de origens com rótulo explícito.
8. **Setor e segmento em português.** Default: traduzir apenas o setor GICS; segmento permanece em inglês (Yahoo `industry`). Confirmar se é necessário um dicionário de segmentos.
9. **Dependências de exportação.** Default: adicionar `openpyxl` e `reportlab`. Confirmar se o projeto aceita as novas dependências ou se prefere CSV + impressão do navegador para PDF.
10. **Pesos e âncoras.** Default: pesos da tarefa e âncoras desta SPEC. Confirmar se margem líquida deve saturar em 30% e se P/L/P/VP devem usar as âncoras propostas.
11. **Liquidez mínima.** A tarefa cita "liquidez mínima configurável" apenas para a futura Carteira Inteligente. Default: não filtrar por liquidez na v1; expor `volume_financeiro` no item para uso futuro.
12. **Valor de mercado.** Default: usar `marketCap` do Yahoo; para units sem `marketCap`, exibir `—`. Confirmar se é necessário calcular por classe (unit vs ação).

---

## 17. Referências

- [`tarefa.txt`](../../../tarefa.txt) — requisitos originais.
- [`AGENTS.md`](../AGENTS.md) — regras locais do projeto.
- [`../../AGENTS.md`](../../../AGENTS.md) — governança do workspace.
- [`../../rules/backend-python.md`](../../../rules/backend-python.md) — padrões Python/FastAPI/pytest.
- [`../../rules/frontend-typescript.md`](../../../rules/frontend-typescript.md) — padrões de frontend (quando aplicável ao JS puro).
- [`SPEC-screening-bancario.md`](SPEC-screening-bancario.md) — padrão de SPEC e implementação de screening setorial.
- [`SPEC-implementacao-pipeline-mercado.md`](SPEC-implementacao-pipeline-mercado.md) — referência de formato de SPEC e decisões de arquitetura.
- [`app/services/cash_yield_service.py`](../app/services/cash_yield_service.py) — padrão de varredura, cache e snapshot.
- [`app/services/bank_screening_service.py`](../app/services/bank_screening_service.py) — padrão de score setorial e snapshot.
- [`app/services/api_client.py`](../app/services/api_client.py) — acesso a BRAPI/Yahoo.
- [`app/models/valuation.py`](../app/models/valuation.py) — `Fundamentals`, `AssetData` e contratos existentes.
- [`app/repositories/asset_cache_repository.py`](../app/repositories/asset_cache_repository.py) — cache SQLite de preço, dividendos e fundamentos.
- [`app/repositories/firestore_store.py`](../app/repositories/firestore_store.py) — cache Firestore e state store.
- [`app/static/cash-yield.js`](../app/static/cash-yield.js) — padrão de tabela, polling e tema.
- [`app/tests/test_cash_yield_ui.js`](../app/tests/test_cash_yield_ui.js) — padrão de teste Node com DOM stub.




