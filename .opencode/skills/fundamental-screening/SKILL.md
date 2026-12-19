---
name: fundamental-screening
description: 'Implementar screening de empresas, bancos, cash-yield e cache de indicadores.'
---

## Objetivo

Manter os três screenings e seus filtros consistentes com a API, modelos e interface.

## Áreas

- Empresas: `app/services/company_screening_service.py`, `company_screening_metrics.py`
- Bancos: `app/services/bank_screening_service.py`
- Cash-yield: `app/services/cash_yield_service.py`, `bazin_analysis.py`
- Templates: `app/templates/company_screening.html`, `bank_screening.html`, `cash_yield.html`
- Exportação: `app/services/company_screening_export.py`

## Critérios

Empresas:
- ROE 25%, ROIC 25%, CAGR 20%, margem líquida 10%, dívida/EBITDA 10%, P/L 5%, P/VP 5%.
- Elegíveis: ROE >= 15%, ROIC >= 10%, CAGR >= 10%, margem >= 10%, dívida/EBITDA <= 3 e 0 < P/L <= 15.
- Qualidade exige elegibilidade e score >= 70.
- Setor financeiro não entra no ranking universal.

Bancos:
- ROE 30%, P/VP 30%, CAGR 20%, DY 10%, LPA yield 10%.
- Aprovados: ROE >= 15%, P/VP <= 1.5, CAGR >= 5%, DY >= 3%, score >= 70.
- Universo definido pelo catálogo, classificação setorial e overrides.

Cash-yield:
- Limite de 30 ativos.
- Y1 >= 6% nos três anos civis fechados.
- Verificar dívida/EBITDA, caixa operacional, ROE e volume antes da aprovação.

## Dados ausentes

- Nunca estimar indicador ausente.
- Reprovada deve ter motivo claro ou status de dado indisponível.
- Preservar origem, fallback anual e datas da consulta.
- Cache local ou Firestore deve respeitar TTL configurado.

## Interface

- Atualizar `?v=` dos arquivos estáticos alterados.
- Manter tema escuro, responsividade e disclaimers educacionais.
- Testar filtros, exportação, recarregamento e estados vazio/calculando/pronto.
