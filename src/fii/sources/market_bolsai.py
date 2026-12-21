"""Indicadores atuais de FIIs via API pública da Bolsai."""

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

_URL_TEMPLATE = "https://api.usebolsai.com/api/v1/fiis/{ticker}"


class BolsaiFiiMarketProvider:
    name = "bolsai"

    def __init__(self, api_key: str) -> None:
        if not api_key.strip():
            raise ValueError("chave_bolsai_nao_configurada")
        self._api_key = api_key.strip()

    def fetch_quotes_and_multiples(
        self, ticker: str, client: SafeHttpClient
    ) -> dict[str, FieldObservation]:
        normalized = normalize_ticker(ticker)
        payload = client.get_json(
            _URL_TEMPLATE.format(ticker=normalized),
            headers={"X-API-Key": self._api_key},
        )
        if not isinstance(payload, Mapping):
            raise ValueError("resposta_bolsai_invalida")
        response_ticker = str(payload.get("ticker") or "").upper()
        if response_ticker != normalized:
            raise ValueError("ticker_bolsai_divergente")

        parsed_reference = parse_market_reference(payload.get("reference_date"))
        if parsed_reference is None:
            raise ValueError("data_referencia_bolsai_invalida")
        reference_date, competence = parsed_reference
        observations: dict[str, FieldObservation] = {}

        price = finite_number(payload.get("close_price"), positive=True)
        if price is not None:
            observations["preco"] = market_observation(
                value=price,
                unit="BRL/cota",
                source=self.name,
                competence=competence,
                reference_date=reference_date,
                method="bolsai_preco_fechamento_referencia",
            )

        return observations
