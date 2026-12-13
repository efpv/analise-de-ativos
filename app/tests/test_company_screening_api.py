from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api import routes
from app.main import app
from app.models.company_screening import CompanyIndicators, CompanyScreeningSnapshot
from app.services.company_screening_metrics import score_company


def _sample_snapshot() -> CompanyScreeningSnapshot:
    wege = score_company(
        "WEGE3",
        "WEG S.A.",
        "Bens Industriais",
        "Electrical Equipment & Parts",
        52.14,
        CompanyIndicators(
            roe=22.0,
            roic=17.0,
            cagr_lucros=16.0,
            cagr_receita=12.4,
            margem_liquida=18.0,
            divida_liquida_ebitda=0.8,
            p_l=11.0,
            p_vp=2.1,
            dy=4.2,
            valor_mercado=52_300_000_000.0,
            margem_ebitda=23.1,
            ev_ebitda=13.8,
            divida_liquida=-1_200_000_000.0,
            ebitda=4_300_000_000.0,
            lpa=4.74,
            roe_origem="yahoo",
            roic_origem="demonstrativo",
            cagr_lucros_origem="demonstrativo",
            cagr_receita_origem="demonstrativo",
            margem_liquida_origem="demonstrativo",
            divida_liquida_ebitda_origem="demonstrativo",
            p_l_origem="yahoo",
            p_vp_origem="yahoo",
            dy_origem="ultimo_ano_civil",
            valor_mercado_origem="yahoo",
            cagr_lucros_ano_inicial=2022,
            cagr_lucros_ano_final=2025,
            cagr_lucros_janela_anos=3,
            cagr_receita_ano_inicial=2022,
            cagr_receita_ano_final=2025,
            cagr_receita_janela_anos=3,
        ),
        "BRAPI + Yahoo Finance",
    )
    abev = score_company(
        "ABEV3",
        "Ambev S.A.",
        "Consumo Não Cíclico",
        "Beverages - Brewers",
        12.5,
        CompanyIndicators(
            roe=18.0,
            roic=14.0,
            cagr_lucros=11.0,
            cagr_receita=8.0,
            margem_liquida=15.0,
            divida_liquida_ebitda=0.2,
            p_l=13.5,
            p_vp=2.4,
            dy=6.2,
            valor_mercado=190_000_000_000.0,
            margem_ebitda=28.0,
            ev_ebitda=9.5,
            divida_liquida=-5_000_000_000.0,
            ebitda=20_000_000_000.0,
            lpa=0.92,
            roe_origem="yahoo",
            roic_origem="demonstrativo",
            cagr_lucros_origem="demonstrativo",
            cagr_receita_origem="demonstrativo",
            margem_liquida_origem="demonstrativo",
            divida_liquida_ebitda_origem="demonstrativo",
            p_l_origem="yahoo",
            p_vp_origem="yahoo",
            dy_origem="ltm",
            valor_mercado_origem="yahoo",
        ),
        "BRAPI + Yahoo Finance",
    )
    reprovada = score_company(
        "MGLU3",
        "Magazine Luiza S.A.",
        "Consumo Cíclico",
        "Specialty Retail",
        8.0,
        CompanyIndicators(
            roe=-4.0,
            roic=-1.0,
            cagr_lucros=None,
            cagr_receita=None,
            margem_liquida=-2.0,
            divida_liquida_ebitda=4.5,
            p_l=None,
            p_vp=1.2,
            dy=0.0,
            valor_mercado=5_000_000_000.0,
            margem_ebitda=5.0,
            ev_ebitda=12.0,
            divida_liquida=2_000_000_000.0,
            ebitda=440_000_000.0,
            lpa=-0.4,
        ),
        "Yahoo Finance",
    )
    return CompanyScreeningSnapshot(
        atualizado_em=datetime(2026, 12, 12, 14, 30, tzinfo=timezone.utc),
        total_candidatos=10,
        total_empresas=3,
        total_analisados=3,
        total_elegiveis=2,
        total_aprovados=2,
        total_falhas=0,
        media_score=84.3,
        itens=(wege, abev, reprovada),
        avisos=("1 empresa ficou sem demonstrativos anuais consecutivos.",),
    )


def test_pagina_empresas_e_navegacao(monkeypatch):
    monkeypatch.setattr(routes, "settings", SimpleNamespace(ranking_enabled=False, bazin_rate=0.06))
    client = TestClient(app)

    response = client.get("/empresas")
    assert response.status_code == 200
    assert "Empresas de Qualidade" in response.text
    assert "company-screening-body" in response.text
    assert "company-filters" in response.text
    assert "company-summary-total" in response.text
    assert '<a href="/empresas" aria-current="page">Empresas</a>' in response.text
    for href in ("/bancos", "/noticias", "/metodologia"):
        assert f'href="{href}"' in response.text

    for path in ("/noticias", "/calculadora", "/cash-yield", "/bancos", "/como-funciona"):
        page = client.get(path)
        assert page.status_code == 200
        assert '<a href="/empresas">Empresas</a>' in page.text


def test_get_company_screening_vazio_e_cache_corrompido(monkeypatch):
    fake = SimpleNamespace(
        status=lambda: (False, 0, 0, None),
        cache_warnings=("Cache de screening de empresas inválido; gere o ranking novamente.",),
    )
    monkeypatch.setattr(routes, "company_screening_service", fake)

    response = TestClient(app).get("/api/v1/empresas/screening")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "vazio"
    assert payload["itens"] == []
    assert payload["total_filtrados"] == 0
    assert "inválido" in payload["avisos"][0]


def test_get_company_screening_filtros_ordenacao_e_reprovadas(monkeypatch):
    snapshot = _sample_snapshot()
    fake = SimpleNamespace(status=lambda: (False, 3, 3, snapshot), cache_warnings=())
    monkeypatch.setattr(routes, "company_screening_service", fake)
    client = TestClient(app)

    res = client.get("/api/v1/empresas/screening")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "pronto"
    assert [i["ticker"] for i in data["itens"]] == ["WEGE3", "ABEV3"]
    assert [i["posicao"] for i in data["itens"]] == [1, 2]
    assert data["resumo"]["melhor_score"]["ticker"] == "WEGE3"
    assert "Consumo Cíclico" in data["facetas"]["setores"]

    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?setor=Bens%20Industriais").json()["itens"]] == ["WEGE3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?segmento=Beverages%20-%20Brewers").json()["itens"]] == ["ABEV3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?score_min=88").json()["itens"]] == ["WEGE3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?roe_min=20").json()["itens"]] == ["WEGE3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?roic_min=16").json()["itens"]] == ["WEGE3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?pl_max=12").json()["itens"]] == ["WEGE3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?p_vp_max=2.2").json()["itens"]] == ["WEGE3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?margem_liquida_min=16").json()["itens"]] == ["WEGE3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?divida_liquida_ebitda_max=0.5").json()["itens"]] == ["ABEV3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?dy_min=5").json()["itens"]] == ["ABEV3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?cagr_min=15").json()["itens"]] == ["WEGE3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?cash_yield_min=5").json()["itens"]] == ["ABEV3"]
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?somente_aprovadas=true").json()["itens"]] == ["WEGE3", "ABEV3"]

    valuation = data["itens"][0]
    assert valuation["preco_teto_bazin"] == pytest.approx(36.5, abs=0.01)
    assert valuation["margem_seguranca"] == pytest.approx(-30.0, abs=0.1)
    assert valuation["cash_yield"] == pytest.approx(4.2)
    assert valuation["status_valuation"] == "cara"

    with_rej = client.get("/api/v1/empresas/screening?incluir_reprovadas=true").json()
    assert [i["ticker"] for i in with_rej["itens"]] == ["WEGE3", "ABEV3", "MGLU3"]
    # Filtro em indicador nulo exclui MGLU3
    assert [i["ticker"] for i in client.get("/api/v1/empresas/screening?incluir_reprovadas=true&pl_max=20").json()["itens"]] == ["WEGE3", "ABEV3"]

    ordered = client.get("/api/v1/empresas/screening?ordenar_por=dy&direcao=desc").json()
    assert [i["ticker"] for i in ordered["itens"]] == ["ABEV3", "WEGE3"]
    assert [i["posicao"] for i in ordered["itens"]] == [2, 1]


def test_get_company_screening_parametros_invalidos_e_sem_segredos(monkeypatch):
    monkeypatch.setattr(routes, "settings", SimpleNamespace(brapi_api_key="SUPER_SECRET_KEY", ranking_enabled=False))
    snapshot = _sample_snapshot()
    fake = SimpleNamespace(status=lambda: (False, 3, 3, snapshot), cache_warnings=())
    monkeypatch.setattr(routes, "company_screening_service", fake)
    client = TestClient(app)

    assert client.get("/api/v1/empresas/screening?pl_max=0").status_code == 422
    assert client.get("/api/v1/empresas/screening?p_vp_max=0").status_code == 422
    assert client.get("/api/v1/empresas/screening?score_min=150").status_code == 422
    assert client.get("/api/v1/empresas/screening?ordenar_por=invalido").status_code == 422

    body = client.get("/api/v1/empresas/screening").text
    assert "SUPER_SECRET_KEY" not in body
    assert "brapi.dev" not in body


def test_refresh_company_screening(monkeypatch):
    calls = []
    running = {"flag": False}

    def start(tickers=None, wait=False, escopo="universo", forcar=True):
        if running["flag"]:
            return False
        running["flag"] = True
        calls.append((tickers, escopo, forcar))
        return True

    fake = SimpleNamespace(
        start=start,
        status=lambda: (running["flag"], 0, 4, None),
        cache_warnings=(),
    )
    monkeypatch.setattr(routes, "company_screening_service", fake)
    client = TestClient(app)

    res1 = client.post("/api/v1/empresas/screening/refresh?escopo=piloto&forcar=false")
    assert res1.status_code == 202
    assert res1.json()["status"] == "calculando"
    assert calls[0][1] == "piloto"
    assert calls[0][2] is False
    assert "WEGE3" in calls[0][0]

    # Segunda chamada durante execução não inicia nova varredura
    res2 = client.post("/api/v1/empresas/screening/refresh?escopo=universo")
    assert res2.status_code == 202
    assert len(calls) == 1

    assert client.post("/api/v1/empresas/screening/refresh?escopo=outro").status_code == 422
