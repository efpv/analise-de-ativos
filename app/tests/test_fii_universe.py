"""Testes de resolução de universo e arquivo de URLs oficiais de FIIs."""

from __future__ import annotations

import json

import pytest

from src.fii.config import FiiConfigurationError, load_fii_settings
from src.fii.universe import (
    load_catalog_fiis,
    load_official_configs,
    normalize_cnpj,
    resolve_universe,
)


def test_catalogo_local_contem_fiis_piloto():
    catalog = load_catalog_fiis("data/ativos_b3.json")
    assert len(catalog) >= 300
    for ticker in ("BTLG11", "HGLG11", "XPML11", "KNRI11", "TRXF11", "MXRF11", "ALZR11"):
        assert ticker in catalog
        assert catalog[ticker].categoria == "desconhecido"


def test_official_configs_e_resolucao_universo(tmp_path):
    urls_file = tmp_path / "official.json"
    urls_file.write_text(
        json.dumps(
            {
                "HGLG11": {
                    "cnpj": "11.728.688/0001-47",
                    "categoria": "tijolo",
                    "urls_relatorios": ["https://ri.example.com/hglg11.pdf"],
                },
                "MXRF11": {
                    "cnpj": "97521225000125",
                    "categoria": "papel",
                    "urls_relatorios": [],
                },
            }
        ),
        encoding="utf-8",
    )
    configs = load_official_configs(urls_file)
    assert configs["HGLG11"].cnpj == "11728688000147"
    assert configs["HGLG11"].categoria == "tijolo"

    tickers_file = tmp_path / "tickers.txt"
    tickers_file.write_text("# comentario\nHGLG11\nMXRF11\nHGLG11\n", encoding="utf-8")

    settings = load_fii_settings(
        env={
            "FII_UNIVERSE_SOURCE": "arquivo",
            "FII_TICKERS_FILE": str(tickers_file),
            "FII_OFFICIAL_URLS_FILE": str(urls_file),
        },
        resolve_adc_project=False,
    )
    universe = resolve_universe(settings, escopo="universo", official_configs=configs)
    assert [u.ticker for u in universe] == ["HGLG11", "MXRF11"]
    assert universe[0].cnpj == "11728688000147"
    assert universe[0].categoria == "tijolo"
    assert universe[0].categoria_origem == "config_oficial"
    assert universe[0].urls_oficiais == ("https://ri.example.com/hglg11.pdf",)


def test_rejeita_cnpj_url_e_categoria_invalidos(tmp_path):
    with pytest.raises(FiiConfigurationError):
        normalize_cnpj("12345")

    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps({"HGLG11": {"urls_relatorios": ["ftp://invalido/a.pdf"]}}),
        encoding="utf-8",
    )
    with pytest.raises(FiiConfigurationError):
        load_official_configs(bad)

    bad.write_text(json.dumps({"HGLG11": {"categoria": "acoes"}}), encoding="utf-8")
    with pytest.raises(FiiConfigurationError):
        load_official_configs(bad)
