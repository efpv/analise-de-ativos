"""Criação dos adaptadores de mercado habilitados por configuração."""

from __future__ import annotations

from src.fii.config import FiiSettings
from src.fii.sources.base import MarketProvider
from src.fii.sources.market_bolsai import BolsaiFiiMarketProvider
from src.fii.sources.market_brapi import BrapiFiiMarketProvider


def build_market_providers(settings: FiiSettings) -> tuple[MarketProvider, ...]:
    providers: list[MarketProvider] = []
    for name in settings.market_providers:
        if name == "brapi":
            providers.append(BrapiFiiMarketProvider())
        elif name == "bolsai" and settings.bolsai_api_key:
            providers.append(BolsaiFiiMarketProvider(settings.bolsai_api_key))
    return tuple(providers)


def unavailable_provider_reason(name: str, settings: FiiSettings) -> str:
    if name == "bolsai" and not settings.bolsai_api_key:
        return "chave_nao_configurada"
    return "adaptador_nao_habilitado"
