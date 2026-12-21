"""Indicadores mensais de FIIs disponíveis no plano gratuito da BRAPI."""

from __future__ import annotations

from collections.abc import Mapping

from src.fii.http_client import SafeHttpClient
from src.fii.models import FieldObservation
from src.fii.sources.market_common import (
    finite_number,
    market_observation,
    parse_market_reference,
)
from src.transformers.ticker import normalize_ticker

_URL = "https://brapi.dev/api/v2/fii/indicators"
_FREE_TICKERS = frozenset({"HGLG11", "MXRF11"})


class BrapiFiiMarketProvider:
    name = "brapi"

    def supports_ticker(self, ticker: str) -> bool:
        return normalize_ticker(ticker) in _FREE_TICKERS

    def fetch_quotes_and_multiples(
        self, ticker: str, client: SafeHttpClient
    ) -> dict[str, FieldObservation]:
        normalized = normalize_ticker(ticker)
        if normalized not in _FREE_TICKERS:
            return {}

        payload = client.get_json(_URL, params={"symbols": normalized})
        if not isinstance(payload, Mapping):
            raise ValueError("resposta_brapi_invalida")
        records = payload.get("fiis")
        if not isinstance(records, list):
            raise ValueError("resposta_brapi_invalida")

        record = next(
            (
                item
                for item in records
                if isinstance(item, Mapping)
                and str(item.get("symbol") or "").upper() == normalized
            ),
            None,
        )
        if record is None:
            return {}

        parsed_reference = parse_market_reference(record.get("asOfDate"))
        if parsed_reference is None:
            raise ValueError("data_referencia_brapi_invalida")
        reference_date, competence = parsed_reference
        observations: dict[str, FieldObservation] = {}

        price = finite_number(record.get("price"), positive=True)
        if price is not None:
            observations["preco"] = market_observation(
                value=price,
                unit="BRL/cota",
                source=self.name,
                competence=competence,
                reference_date=reference_date,
                method="brapi_preco_referencia_mensal",
            )

        return observations
