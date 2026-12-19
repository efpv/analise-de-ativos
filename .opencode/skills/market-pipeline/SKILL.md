---
name: market-pipeline
description: 'Operar ou alterar a ingestão B3 de cotações e proventos no Firestore.'
---

## Objetivo

Alterar o pipeline `src/` sem misturar regras com a aplicação web.

## Estrutura

- `src/config.py`
- `src/cli.py`
- `src/models.py`
- `src/extractors/`
- `src/transformers/`
- `src/storage/`
- `src/repositories/`
- `src/pipelines/`
- `src/utils/`
- `docs/operacao-pipeline-mercado.md`
- `docs/especificacao-tecnica-pipeline-mercado.md`

## Regras obrigatórias

- Cloud Run Job, não thread contínua em FastAPI.
- Autenticação somente por ADC.
- `--full` usa `MARKET_YEARS`; `--incremental` usa `MARKET_INCREMENTAL_DAYS`.
- Universo por arquivo, catálogo ou `MARKET_TICKERS`.
- `dry-run` não cria cliente Firestore nem exige ADC.
- Escrita idempotente com `merge=True`.
- WriteBatch máximo de 500 operações.
- Evento determinístico: `ticker_tipo_data_com_valor` com valor arredondado em 6 casas.
- Incremental une pregões por data sem apagar histórico antigo.
- Manter `firestore.indexes.json` sincronizado.

## API

- `GET /api/v1/market/{ticker}` aceita `inicio`, `fim`, `incluir_cotacoes` e `incluir_proventos`.
- Validar ticker e intervalo em relação a `MARKET_MAX_RANGE_DAYS`.
- Responder 400 para entrada inválida e 503 sem Firestore ou ADC.

## Verificação

- Executar primeiro `python -m src.cli --full --dry-run`.
- Testar merge, datas, IDs determinísticos, batch, configurações e endpoint.
