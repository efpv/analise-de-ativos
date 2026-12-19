---
name: bazin-valuation
description: 'Implementar ou corrigir valuation Bazin, dividendos, períodos, margens e comparações.'
---

## Objetivo

Alterar valuation sem quebrar os contratos existentes.

## Fontes

- `app/services/valuation_service.py`
- `app/services/bazin_analysis.py`
- `app/models/valuation.py`
- `app/schemas/valuation.py`
- `app/api/routes.py`
- `app/templates/index.html`
- `app/static/app.js`
- `README.md`

## Regras obrigatórias

- Taxa decimal na API: `0.06` = 6%. UI envia porcentagem em `6`.
- Períodos: `ltm`, `3anos`, `5anos`, `todos`. API padrão `5anos`; UI padrão `3anos`.
- `3anos` e `5anos`: anos civis fechados. Lacunas entram como zero e geram aviso.
- `todos`: anos retornados até o ano atual parcial.
- `ltm`: somente com datas de pagamento válidas.
- Dividend Yield: sempre último ano civil fechado dividido pelo preço atual.
- Valores atípicos acima de `2.5×` da mediana geram aviso e não são removidos.
- Classificar margem: `>30` muito barata, `>10` barata, `-10..10` justa, `-30..<-10` cara, `<-30` muito cara.
- Precisão interna preservada; respostas financeiras podem ser arredondadas para exibição.
- Yahoo fornece data ex-dividendo, não data de pagamento; não habilitar LTM como pago nesse fallback.

## Segurança dos provedores

- Nunca logar chave, URL autenticada, payload ou resposta completa.
- Preservar `ticker`, `provider`, `status_http` e `error_type` em metadados sanitizados.
- BRAPI autenticada retorna 401/403/429; Yahoo permanece como fallback quando aplicável.

## Verificação

- Testes de valuation, períodos, datas, avisos e arredondamento.
- Preservar `_calculate()` e `_response()` em `app/api/routes.py`.
