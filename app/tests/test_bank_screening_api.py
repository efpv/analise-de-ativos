from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api import routes
from app.main import app
from app.models.bank_screening import BankIndicators, BankScreeningSnapshot
from app.services.bank_screening_service import score_bank


def _sample_snapshot() -> BankScreeningSnapshot:
    bbas = score_bank(
        "BBAS3",
        "Banco do Brasil S.A.",
        "banco_comercial",
        51.24,
        BankIndicators(
            roe=18.5, p_vp=0.87, dy=8.4, dy_origem="ltm",
            cagr_lucros=15.2, cagr_ano_inicial=2022, cagr_ano_final=2025, cagr_janela_anos=3,
            lpa=9.48, lpa_yield=18.5, roe_origem="yahoo", p_vp_origem="yahoo", lpa_origem="yahoo",
        ),
        "BRAPI + Yahoo Finance",
    )
    itub = score_bank(
        "ITUB4",
        "Itaú Unibanco Holding S.A.",
        "banco_comercial",
        36.0,
        BankIndicators(
            roe=21.4, p_vp=1.65, dy=7.1, dy_origem="ltm",
            cagr_lucros=12.3, cagr_ano_inicial=2022, cagr_ano_final=2025, cagr_janela_anos=3,
            lpa=3.95, lpa_yield=10.97, roe_origem="yahoo", p_vp_origem="yahoo", lpa_origem="yahoo",
        ),
        "BRAPI + Yahoo Finance",
    )
    sem_cagr = score_bank(
        "PINE4",
        "Banco Pine S.A.",
        "banco_comercial",
        4.5,
        BankIndicators(
            roe=16.0, p_vp=1.1, dy=4.0, dy_origem="ultimo_ano_civil",
            cagr_lucros=None, cagr_ano_inicial=None, cagr_ano_final=None, cagr_janela_anos=None,
            lpa=0.6, lpa_yield=13.33, roe_origem="yahoo", p_vp_origem="yahoo", lpa_origem="yahoo",
        ),
        "Yahoo Finance",
    )
    return BankScreeningSnapshot(
        atualizado_em=datetime(2026, 12, 12, 14, 30, tzinfo=timezone.utc),
        total_candidatos=32,
        total_bancos=3,
        total_analisados=3,
        total_aprovados=1,
        total_falhas=0,
        itens=(bbas, itub, sem_cagr),
        avisos=("1 banco ficou sem CAGR de lucros por falta de demonstrativos anuais consecutivos.",),
    )


def test_pagina_bancos_e_navegacao(monkeypatch):
    monkeypatch.setattr(routes, "settings", SimpleNamespace(ranking_enabled=False, bazin_rate=0.06))
    client = TestClient(app)

    response = client.get("/bancos")
    assert response.status_code == 200
    assert "Screening Bancário" in response.text
    assert "bank-screening-body" in response.text
    assert "bank-filters" in response.text
    assert '<a href="/bancos" aria-current="page">Bancos</a>' in response.text

    home = client.get("/")
    assert response.status_code == 200
    assert '<a href="/bancos">Bancos</a>' in home.text


def test_get_bank_screening_vazio(monkeypatch):
    fake = SimpleNamespace(status=lambda: (False, 0, 0, None), cache_warnings=())
    monkeypatch.setattr(routes, "bank_screening_service", fake)

    response = TestClient(app).get("/api/v1/bancos/screening")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "vazio"
    assert payload["itens"] == []
    assert payload["total_filtrados"] == 0


def test_get_bank_screening_filtros_e_destaques(monkeypatch):
    snapshot = _sample_snapshot()
    fake = SimpleNamespace(status=lambda: (False, 3, 3, snapshot), cache_warnings=())
    monkeypatch.setattr(routes, "bank_screening_service", fake)
    client = TestClient(app)

    full = client.get("/api/v1/bancos/screening")
    assert full.status_code == 200
    data = full.json()
    assert data["status"] == "pronto"
    assert data["total_filtrados"] == 3
    assert data["destaques"]["melhor_roe"]["ticker"] == "ITUB4"
    assert data["destaques"]["banco_mais_barato"]["ticker"] == "BBAS3"
    assert [item["posicao"] for item in data["itens"]] == [1, 2, 3]
    assert data["itens"][0]["score_detalhe"]["pesos"]["roe"] == 0.3

    by_pvp = client.get("/api/v1/bancos/screening?p_vp_max=1.5&cagr_min=5")
    assert by_pvp.status_code == 200
    pvp_data = by_pvp.json()
    assert [item["ticker"] for item in pvp_data["itens"]] == ["BBAS3"]
    assert pvp_data["destaques"]["melhor_roe"]["ticker"] == "BBAS3"

    by_roe = client.get("/api/v1/bancos/screening?roe_min=20")
    assert [item["ticker"] for item in by_roe.json()["itens"]] == ["ITUB4"]

    by_dy = client.get("/api/v1/bancos/screening?dy_min=8")
    assert [item["ticker"] for item in by_dy.json()["itens"]] == ["BBAS3"]

    by_score = client.get("/api/v1/bancos/screening?score_min=80")
    assert [item["ticker"] for item in by_score.json()["itens"]] == ["BBAS3"]

    only_approved = client.get("/api/v1/bancos/screening?somente_aprovados=true")
    assert [item["ticker"] for item in only_approved.json()["itens"]] == ["BBAS3"]


def test_get_bank_screening_parametros_invalidos_422():
    client = TestClient(app)
    assert client.get("/api/v1/bancos/screening?p_vp_max=0").status_code == 422
    assert client.get("/api/v1/bancos/screening?roe_min=150").status_code == 422
    assert client.get("/api/v1/bancos/screening?score_min=-1").status_code == 422
    assert client.post("/api/v1/bancos/screening/refresh?escopo=outro").status_code == 422


def test_refresh_bank_screening_universo_piloto_e_concorrencia(monkeypatch):
    calls = []
    running_state = {"running": False}

    def start(tickers=None, wait=False, escopo="universo"):
        calls.append((tickers, escopo))
        if running_state["running"]:
            return False
        running_state["running"] = True
        return True

    fake = SimpleNamespace(
        start=start,
        status=lambda: (running_state["running"], 0, 4, None),
        cache_warnings=(),
    )
    monkeypatch.setattr(routes, "bank_screening_service", fake)
    monkeypatch.setattr(routes, "pilot_bank_tickers", lambda: ["BBAS3", "ITUB4"])

    client = TestClient(app)
    r1 = client.post("/api/v1/bancos/screening/refresh?escopo=piloto")
    assert r1.status_code == 202
    assert r1.json()["status"] == "calculando"
    assert calls[0] == (["BBAS3", "ITUB4"], "piloto")

    r2 = client.post("/api/v1/bancos/screening/refresh")
    assert r2.status_code == 202
    assert calls[1] == (None, "universo")


def test_snapshot_corrompido_nao_retorna_500_nem_expoe_segredos(monkeypatch):
    monkeypatch.setattr(routes, "settings", replace(routes.settings, brapi_api_key="SEGREDO_BRAPI_123"))
    fake = SimpleNamespace(
        status=lambda: (False, 0, 0, None),
        cache_warnings=("Cache de screening bancário inválido; gere o ranking novamente.",),
    )
    monkeypatch.setattr(routes, "bank_screening_service", fake)

    response = TestClient(app).get("/api/v1/bancos/screening")
    assert response.status_code == 200
    assert response.json()["status"] == "vazio"
    assert "Cache de screening bancário inválido" in response.json()["avisos"][0]
    assert "SEGREDO_BRAPI_123" not in response.text
    assert "brapi.dev" not in response.text
