# Auditoria dos Indicadores do Screening Bancário

**Data:** 2026-12-12  
**Branch:** `feat/screening-fundamentalista`  
**Escopo:** ROE, P/VP, Dividend Yield, LPA e CAGR de lucros do screening bancário.  
**Referências de mercado:** Investidor10 e Status Invest, confrontados com os dados brutos usados pela aplicação (Yahoo Finance, BRAPI e demonstrativos anuais).  
**Regra adotada:** nenhum provedor externo foi tratado como verdade absoluta. A validação final usa os dados brutos e as fórmulas documentadas.

---

## 1. Sumário executivo

A auditoria encontrou **um erro de implementação relevante no Dividend Yield** e **duas limitações estruturais de fonte de dados** (CAGR e bases contábeis do Yahoo). ROE, P/VP e LPA apresentaram divergências majoritariamente metodológicas, não erros de código.

| Item | Situação antes | Situação depois |
|---|---|---|
| DY — janela | Usava o último ano civil encerrado; ignorava dividendos do ano corrente | Usa os últimos 12 meses por **data ex** (mesma base de Status Invest/Investidor10) |
| DY — ITUB4 | 7,99% (base pagamento capturava provento com data ex fora da janela) | 2,39% (compatível com Investidor10) |
| DY — PINE4 | 3,70% (ano civil de 2025) | 7,69% (compatível com ambos os provedores) |
| DY — cache | Segunda varredura perdia a série datada e voltava ao ano civil | Cache persiste `pagamentos`, `eventos_dividendos` e `avisos` |
| CAGR | 3 anos vs 5 anos dos provedores; PINE4/BMGB4 acima de 100% | Valor mantido, mas com avisos explícitos de janela curta e base baixa |
| ROE/P/VP/LPA | Yahoo `returnOnEquity`, `priceToBook` e `trailingEps` | Mantidos, com documentação de fórmula e origem; divergências residuais classificadas |

Resultado dos testes após as correções: **382 testes Python aprovados** e **6 testes Node.js aprovados**.

---

## 2. Mapa dos indicadores (Etapa 1)

| Indicador | Arquivo / função | Fórmula | Fonte e periodicidade | Origem registrada |
|---|---|---|---|---|
| ROE | `app/services/bank_screening_service.py :: calculate_roe` | `lucro_líquido / patrimônio_líquido × 100` | Yahoo `returnOnEquity` (LTM); fallback: último lucro anual / PL final do balanço | `yahoo` / `demonstrativo` |
| P/VP | `calculate_p_vp` | `preço / valor patrimonial por ação` | Yahoo `priceToBook`; fallback: `preço / (PL / ações emitidas)` apenas para STOCK | `yahoo` / `demonstrativo` |
| LPA | `calculate_lpa` | `lucro por ação`; `LPA yield = LPA / preço × 100` | Yahoo `trailingEps`; fallback: último lucro anual / ações emitidas (STOCK) | `yahoo` / `demonstrativo` |
| DY | `app/services/company_screening_metrics.py :: calculate_dy` | `soma dos proventos de 12 meses / preço × 100` | Série datada por data ex; fallback para pagamentos datados; fallback para último ano civil | `ltm` / `ultimo_ano_civil` / `sem_dividendos` / `indisponivel` |
| CAGR | `app/services/bank_screening_service.py :: calculate_cagr` | `((lucro_final / lucro_inicial)^(1/anos) − 1) × 100` | Yahoo `income_stmt`, linha `Net Income`, até 5 exercícios | — |
| Score | `score_bank` | 30% ROE + 30% P/VP + 20% CAGR + 10% DY + 10% LPA yield | Indicadores normalizados por âncoras | — |

### Pontos verificados na Etapa 1

- **ROE:** o Yahoo entrega ROE já em base LTM; o fallback contábil usa PL final, não PL médio. A ausência de PL histórico na mesma chamada impede média sem uma fonte adicional.
- **P/VP:** o fallback contábil é corretamente bloqueado para `UNIT`. O Yahoo pode usar preço/VPA de períodos diferentes do balanço anual.
- **LPA:** o Yahoo usa `trailingEps`; o fallback usa lucro anual / ações emitidas. A base de ações (ON, PN, total, tesouraria) varia entre provedores.
- **DY:** a lógica anterior só usava LTM quando `pagamentos` existia. Como o Yahoo fornece data ex, não data de pagamento, todo ativo Yahoo caía no ano civil encerrado. Isso explicava PINE4 3,70% vs 7,70% e BBAS3 7,73% vs ~3,70%.
- **CAGR:** o Yahoo normalmente devolve 4 exercícios anuais. A janela efetiva é de 3 anos, não de 5. O cálculo está matematicamente correto, mas é incomparável ao CAGR de 5 anos dos provedores e pode explodir quando o lucro inicial é muito baixo.

---

## 3. Comparativo após as correções (Etapa 2)

Valores da aplicação após a correção do DY. Entre parênteses: Investidor10 / Status Invest.

| Ticker | ROE app % (I10 / SI) | P/VP app (I10 / SI) | DY app % (I10 / SI) | LPA app (I10 / SI) | CAGR app (I10 5a) |
|---|---:|---:|---:|---:|---:|
| BNBR3 | 16,04 (15,21 / 15,21) | 0,58 (0,58 / 0,58) | 6,73 (6,73 / 6,86) | 27,92 (26,67 / 26,67) | 15,23 (3a) — I10 24,78 |
| PINE4 | 41,98 (36,68 / 37,47) | 1,47 (1,42 / 1,42) | 7,69 (7,70 / 7,70) | 2,73 (2,69 / 2,75) | 121,35 (3a) — I10 n/d |
| ITUB4 | 20,96 (20,83 / 20,83) | 1,87 (1,87 / 1,87) | 2,39 (2,39 / 2,25) | 4,23 (4,33 / 4,33) | 15,38 (3a) — I10 24,93 |
| BBDC4 | 14,20 (13,41 / 13,56) | 0,75 (0,79 / 0,79) | 11,71 (11,72 / 11,66) | 2,36 (2,34 / 2,36) | 3,71 (3a) — I10 7,65 |
| BBAS3 | 7,24 (5,92 / 7,60) | 0,48 (0,47 / 0,47) | 3,51 (3,69 / 3,74) | 1,93 (1,92 / 2,47) | −23,92 (3a) — I10 4,77 |
| BMGB4 | 13,83 (12,25 / 12,25) | 0,67 (0,58 / 0,58) | 9,75 (9,72 / 9,78) | 1,00 (0,97 / 0,97) | 110,23 (3a) — I10 13,63 |

### Erro percentual da aplicação vs provedores

| Ticker | ROE vs I10 / SI | P/VP vs I10 / SI | DY vs I10 / SI | LPA vs I10 / SI |
|---|---:|---:|---:|---:|
| BNBR3 | +5,4% / +5,4% | −0,7% / −0,7% | 0,0% / −1,9% | +4,7% / +4,7% |
| PINE4 | +14,5% / +12,0% | +3,7% / +3,7% | −0,1% / −0,1% | +1,5% / −0,7% |
| ITUB4 | +0,6% / +0,6% | −0,3% / −0,3% | +0,2% / +6,4% | −2,3% / −2,3% |
| BBDC4 | +5,9% / +4,7% | −5,5% / −5,5% | −0,1% / +0,4% | +0,9% / 0,0% |
| BBAS3 | +22,3% / −4,7% | +2,0% / +2,0% | −4,8% / −6,1% | +0,5% / −21,9% |
| BMGB4 | +12,9% / +12,9% | +15,9% / +15,9% | +0,3% / −0,3% | +3,1% / +3,1% |

### Dividend Yield: antes e depois

| Ticker | Antes | Depois | I10 | SI | Causa da diferença anterior |
|---|---:|---:|---:|---:|---|
| BNBR3 | 5,98 | **6,73** | 6,73 | 6,86 | Ano civil 2025 vs LTM por data ex |
| PINE4 | 3,70 | **7,69** | 7,70 | 7,70 | Dividendos de 2026 ficavam fora do ano civil |
| ITUB4 | 7,99 | **2,39** | 2,39 | 2,25 | Base pagamento capturava dividendo com data ex em 2025-12-10 |
| BBDC4 | 12,54 | **11,71** | 11,72 | 11,66 | Janela de 12 meses por data ex |
| BBAS3 | 7,73 | **3,51** | 3,69 | 3,74 | Queda de proventos em 2026; ano civil superestimava |
| BMGB4 | 11,83 | **9,75** | 9,72 | 9,78 | Ano civil 2025 vs LTM por data ex |

### CAGR: aplicação vs provedores

| Ticker | App | Janela app | I10 (5a) | Diagnóstico |
|---|---:|---:|---:|---|
| BNBR3 | 15,23% | 2022–2025 (3a) | 24,78% | Janela menor |
| PINE4 | 121,35% | 2022–2025 (3a) | n/d | Janela menor + base baixa (lucro 2022 = 9,2% do de 2025) |
| ITUB4 | 15,38% | 2022–2025 (3a) | 24,93% | Janela menor |
| BBDC4 | 3,71% | 2022–2025 (3a) | 7,65% | Janela menor |
| BBAS3 | −23,92% | 2022–2025 (3a) | 4,77% | Janela menor; 2022 foi pico de lucro |
| BMGB4 | 110,23% | 2022–2025 (3a) | 13,63% | Janela menor + base baixa (lucro 2022 = 10,8% do de 2025) |

---

## 4. Diagnóstico das divergências (Etapa 3)

| Indicador | Tickers afetados | Causa | Classificação |
|---|---|---|---|
| DY | PINE4, BBAS3, BMGB4, BNBR3 | Uso do último ano civil em vez de LTM; Yahoo não tem data de pagamento | **Erro de implementação / janela** |
| DY | ITUB4 | Base de pagamento capturava provento com data ex imediatamente antes da janela | **Erro de implementação / definição** |
| DY | Todos | Yahoo pode omitir JCP; BRAPI e Yahoo têm cobertura distinta | **Limitação de coleta** |
| CAGR | Todos exceto PINE4 | Yahoo entrega 4 exercícios; provedores usam 5 | **Limitação de fonte / janela** |
| CAGR | PINE4, BMGB4 | Base de lucro muito baixa em 2022 infla o CAGR de 3 anos | **Transformação / baixa base** |
| ROE | PINE4, BMGB4, BBDC4, BNBR3 | LTM vs anual, PL final vs médio, participação de minoritários | **Metodologia / periodicidade** |
| P/VP | BMGB4, BBDC4 | VPA e quantidade de ações variam entre Yahoo e provedores | **Metodologia / base de ações** |
| LPA | BNBR3, BBAS3 | `trailingEps` vs lucro atribuível ao controlador / total de ações | **Metodologia / base de ações** |
| Arredondamento | Todos | Duas casas na UI e precisão total no backend | **Arredondamento** (sem impacto material) |

### Achados adicionais

1. **`info.dividendYield` do Yahoo é inconsistente** e não deve ser usado como verdade: retornou 0,56% para ITUB4, 1,65% para BBDC4 e 0,90% para BBAS3, contra 2,39%, 11,71% e 3,51% calculados pela série de eventos. A aplicação já calcula o DY a partir dos eventos; o campo não é usado no screening.
2. **Cache degradava o DY.** O `AssetCacheRepository` reconstruía o `AssetData` apenas com o histórico anual, descartando `pagamentos`, `avisos` e a série datada. Na segunda varredura, o DY voltava para o ano civil. O mesmo ocorria no `FirestoreAssetCache`.
3. **A coleta do CAGR variava entre execuções.** Em uma chamada o Yahoo devolveu 5 exercícios para PINE4; em outra, 4. O código usa o que a fonte entrega, mas a janela precisa ser sempre exposta e sinalizada.

---

## 5. Correções aplicadas (Etapa 4)

### 5.1 Dividend Yield por data ex

- **`app/models/valuation.py`**
  - Novo campo `eventos_dividendos: tuple[DividendPayment, ...] | None`, separado de `pagamentos`. `pagamentos` continua representando datas de pagamento confirmadas; `eventos_dividendos` representa a série datada por data ex (ou pagamento quando a ex não existe).
- **`app/services/api_client.py`**
  - `_from_yahoo`: popula `eventos_dividendos` com as datas ex retornadas por `stock.dividends`; mantém o histórico anual. Aviso atualizado para explicar que o LTM é uma aproximação por data ex e pode omitir JCP.
  - `_from_brapi`: novo helper `_dated_dividend_events`, que prioriza `exDate` e usa `paymentDate`/`date` como fallback; descarta eventos futuros e valores inválidos.
- **`app/services/company_screening_metrics.py`**
  - `calculate_dy` passa a priorizar `eventos_dividendos` (data ex), depois `pagamentos` (data de pagamento) e só então o último ano civil. A janela continua `(hoje − 1 ano, hoje]`.
  - Avisos de LTM/ex-dividendo passam a ser propagados.
  - Docstrings com a fórmula e a ordem de prioridade.

### 5.2 Persistência do cache

- **`app/repositories/asset_cache_repository.py`**
  - Novas colunas `pagamentos`, `eventos_dividendos` e `avisos`, com migração automática via `PRAGMA table_info`.
  - `save_asset` serializa os três campos; `get` reconstrói `DividendPayment` e avisos.
- **`app/repositories/firestore_store.py`**
  - `FirestoreAssetCache` grava e lê `pagamentos`, `eventos_dividendos` e `avisos` no documento.
- **`app/services/bank_screening_service.py`**
  - `load_asset` invalida cache antigo que tenha apenas histórico anual e force uma atualização única para popular a série datada.

### 5.3 Transparência do CAGR

- **`app/services/bank_screening_service.py`**
  - `calculate_indicators` adiciona avisos quando:
    - a janela efetiva é menor que 4 intervalos (por exemplo, 3 anos);
    - o lucro do ano inicial é menor que 20% do lucro final (risco de CAGR inflado).
  - `calculate_cagr` recebeu docstring com a fórmula e o critério de janela.
- **`app/templates/bank_screening.html`**
  - Texto “CAGR e DY” atualizado para explicar a janela real e a base de 12 meses por data ex.
- **`docs/SPEC-screening-bancario.md`**
  - §6.4 e §6.5 atualizados com a nova prioridade do DY, a persistência no cache e os avisos de CAGR.

### 5.4 Comentários de fórmula

Foram adicionados docstrings objetivos em `calculate_roe`, `calculate_p_vp`, `calculate_lpa`, `calculate_cagr` e `calculate_dy`, deixando explícitas a fórmula, a fonte, a periodicidade e a origem (`yahoo`, `demonstrativo`, `ltm`, `ultimo_ano_civil`).

### 5.5 Testes adicionados

- `test_dy_prioriza_eventos_datados_por_data_ex`
- `test_dy_eventos_datados_tem_prioridade_sobre_pagamentos`
- `test_cache_sqlite_preserva_eventos_datados_e_dy_ltm`
- `test_indicadores_avisam_cagr_curto_e_base_baixa`
- `test_eventos_datados_priorizam_data_ex_e_descartam_futuros`

---

## 6. Recomendações de profissionalização (Etapa 5)

1. **Fonte única para o DY.** Manter a série por data ex como padrão e registrar no item a origem (`brapi_ex`, `yahoo_ex`, `pagamento`, `ano_civil`). Isso elimina a comparação entre bases diferentes no mesmo ranking.
2. **Fonte de 5 exercícios para o CAGR.** O Yahoo limita a 4 exercícios anuais. Para entregar o “CAGR Lucros 5 anos” sem janela reduzida, contratar uma fonte com demonstrações de 5+ anos (BRAPI paga, CVM/DFP ou provedor especializado) ou calcular o CAGR com regressão log-linear apenas quando houver 5 pontos.
3. **ROE e P/VP com base contábil explícita.** Padronizar:
   - ROE = lucro líquido atribuível ao controlador / PL médio;
   - P/VP = valor de mercado / PL atribuível ao controlador;
   - LPA = lucro atribuível ao controlador / ações totais (ex-tesouraria).
   Exigir uma fonte com PL trimestral para calcular a média.
4. **Auditoria de proventos.** Guardar, por evento, `tipo` (dividendo/JCP), `data_ex`, `data_pagamento`, `valor` e `fonte`. O BRAPI já fornece `label` (`JCP`/`DIVIDENDO`); o Yahoo não. Isso permite excluir proventos extraordinários do DY ou sinalizá-los.
5. **Teste de contrato com dados reais.** Criar um teste de integração opcional (marcado como `slow`/`network`) que compare uma amostra de tickers com faixas esperadas de ROE, P/VP, DY e LPA, sem depender de valores exatos.
6. **Monitoramento de divergência.** Expor no snapshot um campo de `qualidade_dado` por indicador (`ok`, `janela_curta`, `base_baixa`, `fonte_divergente`) para que a UI e o usuário saibam o que é comparável.
7. **Documentar a limitação do Yahoo.** Manter no `README` e na página “Como funciona” que o Yahoo fornece data ex, pode omitir JCP e limita o histórico anual a 4 exercícios.

---

## 7. Validação

```bash
python -m pytest --cov=app --cov=src --cov-report=term-missing
# 382 passed

node --test app/tests/test_ranking_ui.js app/tests/test_asset_search.js
# 6 passed
```

Nenhum contrato de API foi alterado. As mudanças são aditivas no modelo (`eventos_dividendos`) e nas colunas do cache (migração automática).
