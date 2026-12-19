## User Story — Tela de Análise e Triagem de FIIs

**Título:** Filtrar e comparar FIIs de tijolo e papel por qualidade, desconto e risco

**Como** investidor focado em renda e longo prazo,

**Quero** filtrar e visualizar FIIs na tela de análise aplicando critérios de tijolo, tamanho, ocupação, alavancagem, desconto patrimonial, sustentabilidade de dividendos e qualidade de crédito (para fundos de papel),

**Para que** eu possa pré-selecionar candidatos alinhados à carteira e comparar exemplos de referência antes de emitir ordens.

---

## Critérios de Aceite

### 1. Filtros Gerais e Fundos de Tijolo

* **Classe de ativo:** permitir filtrar por tipo de fundo (ex.: `Tijolo`, `Papel`, `Híbrido`) com destaque/preset para base de tijolo (galpões, shoppings, lajes corporativas).


* **Tamanho e liquidez:** permitir filtrar por patrimônio líquido mínimo (ex.: faixa na casa dos bilhões de R$) e liquidez média diária mínima.


* **Ocupação e diversificação:** permitir filtrar por taxa de vacância máxima (física/financeira) e número mínimo de inquilinos/ativos.


* **Alavancagem (Dívida):** permitir filtrar por nível de alavancagem / dívida sobre PL (ex.: `Sem alavancagem`, `Baixa`, `Todos`).


* **Preço vs. Patrimônio (P/VP):** permitir filtrar por `P/VP < 1,00` (cota abaixo do valor patrimonial) e ordenar por maior desconto.


* **Sustentabilidade da renda:** exibir indicador de cobertura do dividendo frente ao resultado recorrente de aluguéis (ex.: sinalizando quando o provento cabe no aluguel recebido vs. uso de reservas/ganho não recorrente).



### 2. Filtros Específicos para Fundos de Papel

* **Carteira *high grade*:** permitir filtrar/exibir percentual de CRIs com garantia real e emissores de maior porte/rating.


* **Concentração por devedor:** permitir filtrar por exposição máxima do maior CRI/devedor na carteira (evitando peso excessivo).


* **Safra / enquadramento tributário:** exibir/filtrar informação de estoque de CRIs antigos vs. emissões recentes (ex.: marcação de referência para títulos adquiridos até 2026 fora de eventual tributação de 5%, com aviso de revisão regulatória).



### 3. Tabela Comparativa e Presets

* Exibir tabela com colunas principais: `Ticker`, `Segmento`, `P/VP`, `Patrimônio Líquido`, `Liquidez Diária`, `Vacância`, `Alavancagem`, `Cobertura de Renda` e `Flag de Elegibilidade` (quantos filtros passou, ex.: `5/6`).


* Suportar **preset de exemplo/benchmark** (ex.: `Tijolo com desconto — Ref. 2026` contemplando `BTLG11`, `HGLG11`, `XPML11`, `KNRI11`) com **aviso explícito de que se trata de exemplo ilustrativo e não recomendação de compra**.


* Permitir limpar filtros, salvar combinação padrão e exibir a data/competência da última atualização dos dados.



---

## Regras de Borda e Dados (Edge Cases)

* **Dados ausentes ou defasados:** quando um FII não tiver métrica de alavancagem, vacância ou concentração de CRI no *snapshot*, exibir `N/D` e não descartá-lo silenciosamente sem indicar o motivo no tooltip.
* **Divergência de fonte:** destacar quando `P/VP` ou patrimônio vierem de data-base diferente da competência do relatório gerencial.


* **Disclaimer obrigatório:** manter aviso visível de caráter informativo/educacional e não recomendação.



---

## Sugestão de Campos no Modelo de Dados (`FiiAnalysisItem`)

* `ticker`, `segment` (`galpoes` | `shoppings` | `lajes` | `hibrido` | `papel`)


* `p_vp`, `equity_brl`, `avg_daily_volume_brl`


* `vacancy_pct`, `tenants_count`, `leverage_pct`


* `dividend_coverage_ratio` (provento / resultado recorrente de aluguel)


* `paper_metrics`: `high_grade_pct`, `max_cri_exposure_pct`, `legacy_cri_cutoff_flag`


* `as_of_date`, `source_notes`
