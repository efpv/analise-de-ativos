"""Testes dos adaptadores gratuitos de mercado para FIIs."""

from __future__ import annotations

from src.fii.config import load_fii_settings
from src.fii.sources.market_bolsai import BolsaiFiiMarketProvider
from src.fii.sources.market_brapi import BrapiFiiMarketProvider
from src.fii.sources.market_factory import build_market_providers, unavailable_provider_reason


class _JsonClient:
    def __init__(self, payload: object) -> None:
        self.payload = payload
        self.calls: list[tuple[str, dict | None, dict | None]] = []

    def get_json(self, url: str, *, params=None, headers=None) -> object:
        self.calls.append((url, params, headers))
        return self.payload


def test_brapi_extrai_preco_e_pvp_com_competencia_da_resposta():
    client = _JsonClient(
        {
            "fiis": [
                {
                    "symbol": "HGLG11",
                    "asOfDate": "2026-11-01 00:00:00+00",
                    "price": 143.75,
                    "priceToNav": 0.8613,
                }
            ]
        }
    )

    observations = BrapiFiiMarketProvider().fetch_quotes_and_multiples("HGLG11", client)

    assert observations["preco"]["valor"] == 143.75
    assert "p_vp" not in observations
    assert client.calls[0][1] == {"symbols": "HGLG11"}


def test_brapi_gratuita_nao_consulta_tickers_fora_da_cobertura():
    client = _JsonClient({})

    assert BrapiFiiMarketProvider().fetch_quotes_and_multiples("BTLG11", client) == {}
    assert client.calls == []


def test_bolsai_envia_chave_em_header_e_mapeia_indicadores():
    client = _JsonClient(
        {
            "ticker": "BTLG11",
            "reference_date": "2026-11-30",
            "close_price": 94.5,
            "pvp": 0.89,
        }
    )
    provider = BolsaiFiiMarketProvider("SEGREDO_TESTE")

    observations = provider.fetch_quotes_and_multiples("BTLG11", client)

    assert observations["preco"]["valor"] == 94.5
    assert "p_vp" not in observations
    assert client.calls[0][2] == {"X-API-Key": "SEGREDO_TESTE"}
    assert "SEGREDO_TESTE" not in repr(observations)


def test_bolsai_rejeita_data_referencia_invalida():
    client = _JsonClient({"ticker": "BTLG11", "reference_date": "indisponivel"})

    try:
        BolsaiFiiMarketProvider("KEY").fetch_quotes_and_multiples("BTLG11", client)
    except ValueError as exc:
        assert str(exc) == "data_referencia_bolsai_invalida"
    else:
        raise AssertionError("deveria rejeitar a referência inválida")


def test_factory_nao_cria_bolsai_sem_chave_e_sinaliza_motivo():
    settings = load_fii_settings(
        env={"FII_MARKET_PROVIDERS": "bolsai"},
        resolve_adc_project=False,
    )

    assert build_market_providers(settings) == ()
    assert unavailable_provider_reason("bolsai", settings) == "chave_nao_configurada"
