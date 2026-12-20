from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api import routes
from app.main import app
from app.services.fii_data_provider import FiiDataProvider


def fake_service(snapshot=None, running=False, cache_warnings=()):
    return SimpleNamespace(
        status=lambda: (running, 12 if snapshot else 0, 12 if snapshot else 12, snapshot),
        cache_warnings=cache_warnings,
        start=lambda: True,
        save_preferences=lambda name, filters: {
            "name": name,
            "filters": filters,
            "limite": 5,
            "mensagem": "Combinação aceita.",
        },
    )


def seeded_snapshot():
    result = FiiDataProvider().load()
    return SimpleNamespace(
        atualizado_em=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc),
        total_processados=len(result.itens),
        total=len(result.itens),
        itens=result.itens,
        avisos=result.avisos,
        source_health=result.source_health,
    )


def test_rota_fiis_redireciona_para_triagem():
    response = TestClient(app).get("/fiis", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/fiis/triagem"

    triage = TestClient(app).get("/fiis/triagem")
    assert triage.status_code == 200
    assert "Triagem de Risco de FIIs" in triage.text
    assert 'href="/fiis/triagem" aria-current="page"' in triage.text

    home = TestClient(app).get("/empresas")
    assert '<a href="/fiis">FIIs</a>' in home.text


def test_api_vazio_e_estado_calculando(monkeypatch):
    monkeypatch.setattr(routes, "fii_analysis_service", fake_service())
    response = TestClient(app).get("/api/v1/fiis/analysis")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "vazio"
    assert data["itens"] == []
    assert data["disclaimer"]

    monkeypatch.setattr(routes, "fii_analysis_service", fake_service(running=True))
    assert TestClient(app).get("/api/v1/fiis/analysis").json()["status"] == "calculando"


def test_api_filtros_segmento_liquidez_e_flag(monkeypatch):
    monkeypatch.setattr(routes, "fii_analysis_service", fake_service(seeded_snapshot()))
    client = TestClient(app)

    full = client.get("/api/v1/fiis/analysis").json()
    assert full["status"] == "pronto"
    assert full["total_filtrados"] == 12
    assert full["itens"][0]["eligibility_flag"] == "N/A"
    assert full["itens"][0]["share_price_brl"] is None
    assert full["itens"][0]["dividend_yield_12m_pct"] is None
    assert full["itens"][0]["variation_12m_pct"] is None
    assert "N/D" in full["itens"][0]["metrics"]["share_price_brl"]["note"]

    by_segment = client.get("/api/v1/fiis/analysis?segment=galpoes").json()
    assert {item["segment"] for item in by_segment["itens"]} == {"galpoes"}

    by_size = client.get("/api/v1/fiis/analysis?min_equity_brl=1000000000").json()
    assert all(item["ticker"] not in {"ALZR11", "RURA11"} for item in by_size["itens"])
    assert any(item["ticker"] == "BRCO11" for item in by_size["itens"])

    by_pvp = client.get("/api/v1/fiis/analysis?under_nav_only=true").json()
    assert all(item["p_vp"] is None or item["p_vp"] < 1 for item in by_pvp["itens"])
    first = by_pvp["itens"][0]
    assert first["eligibility_flag"] == "1/1"
    assert first["eligible"] is True


def test_api_expone_cotacao_dy_e_variacao_12m(monkeypatch):
    snapshot = seeded_snapshot()
    snapshot.itens = (
        replace(
            snapshot.itens[0],
            share_price_brl=94.504,
            dividend_yield_12m_pct=10.236,
            variation_12m_pct=-2.374,
        ),
        *snapshot.itens[1:],
    )
    monkeypatch.setattr(routes, "fii_analysis_service", fake_service(snapshot))

    item = TestClient(app).get("/api/v1/fiis/analysis").json()["itens"][0]

    assert item["share_price_brl"] == 94.5
    assert item["dividend_yield_12m_pct"] == 10.24
    assert item["variation_12m_pct"] == -2.37


def test_api_aceita_snapshot_legado_sem_metadados_das_novas_metricas(monkeypatch):
    snapshot = seeded_snapshot()
    snapshot.itens = (
        replace(
            snapshot.itens[0],
            metrics={
                key: value
                for key, value in snapshot.itens[0].metrics.items()
                if key not in {"share_price_brl", "dividend_yield_12m_pct", "variation_12m_pct"}
            },
        ),
        *snapshot.itens[1:],
    )
    monkeypatch.setattr(routes, "fii_analysis_service", fake_service(snapshot))

    item = TestClient(app).get("/api/v1/fiis/analysis").json()["itens"][0]

    assert item["share_price_brl"] is None
    assert "N/D" in item["metrics"]["share_price_brl"]["note"]


def test_api_preset_mantem_quatro_referencias(monkeypatch):
    monkeypatch.setattr(routes, "fii_analysis_service", fake_service(seeded_snapshot()))
    data = TestClient(app).get(
        "/api/v1/fiis/analysis?preset=tijolo-com-desconto-ref-2026"
    ).json()
    assert [item["ticker"] for item in data["itens"]] == ["BTLG11", "HGLG11", "XPML11", "KNRI11"]
    assert all(item["preset_reference"] for item in data["itens"])
    assert "não constitui recomendação de compra" in data["avisos"][0]
    assert data["preset"]["id"] == "tijolo-com-desconto-ref-2026"


def test_api_presets_e_preferencias(monkeypatch):
    monkeypatch.setattr(routes, "fii_analysis_service", fake_service(seeded_snapshot()))
    client = TestClient(app)
    presets = client.get("/api/v1/fiis/presets").json()
    assert presets["presets"][0]["tickers"] == ["BTLG11", "HGLG11", "XPML11", "KNRI11"]

    response = client.put(
        "/api/v1/fiis/preferences",
        json={"name": "Padrão pessoal", "filters": {"segment": ["tijolo"], "under_nav_only": True}},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Padrão pessoal"
    assert data["filters"]["segment"] == ["tijolo"]
    assert data["limite"] == 5


def test_api_validacoes(monkeypatch):
    monkeypatch.setattr(routes, "fii_analysis_service", fake_service(seeded_snapshot()))
    client = TestClient(app)
    assert client.get("/api/v1/fiis/analysis?max_vacancy_pct=150").status_code == 422
    assert client.get("/api/v1/fiis/analysis?segment=invalido").status_code == 422
    assert client.get("/api/v1/fiis/analysis?min_equity_brl=-1").status_code == 422
    assert client.get("/api/v1/fiis/analysis?preset=inexistente").status_code == 400
    assert client.put(
        "/api/v1/fiis/preferences", json={"name": "x" * 81, "filters": {}}
    ).status_code == 422


def test_refresh_retorna_202_e_estado(monkeypatch):
    calls = []
    fake = fake_service(seeded_snapshot())
    fake.start = lambda: calls.append(True)
    monkeypatch.setattr(routes, "fii_analysis_service", fake)
    response = TestClient(app).post("/api/v1/fiis/analysis/refresh")
    assert response.status_code == 202
    assert calls == [True]
    assert response.json()["status"] == "pronto"
