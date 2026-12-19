---
name: project-testing
description: 'Adicionar ou executar testes Python e UI sem quebrar monkeypatches ou contratos.'
---

## Objetivo

Validar mudanças com a menor suíte relevante e depois a suíte completa quando necessário.

## Comandos

```bash
python -m pytest --cov=app --cov=src --cov-report=term-missing
node --test app/tests/test_ranking_ui.js app/tests/test_asset_search.js app/tests/test_cash_yield_ui.js app/tests/test_bank_screening_ui.js app/tests/test_company_screening_ui.js
python -m src.cli --full --dry-run
```

## Armadilhas

- Serviços em `app/api/routes.py` são instanciados no nível do módulo. Não movê-los para dentro das rotas.
- Preservar `_calculate()` e `_response()` e seus parâmetros.
- `settings` é substituído por `SimpleNamespace` em testes.
- Modelos de domínio são `dataclass(frozen=True)`.
- Mockar provedores externos e não depender de rede.
- Preservar contratos Pydantic e códigos HTTP.

## Cobertura mínima

- Fluxo feliz.
- Dados ausentes.
- Datas inválidas ou lacunas.
- Limites e validações.
- Estados de cache vazio/calculando/pronto.
- Falhas 400/404/503 esperadas.
- Cache busting quando houver JavaScript ou CSS alterado.

## Higiene

- Não logar ou testar com credenciais reais.
- Não apagar `data/valuation_history.sqlite`, caches, `tarefa.md` ou catálogos.
