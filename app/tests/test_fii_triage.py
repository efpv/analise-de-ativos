"""Testes da triagem de risco de FIIs (F4) — regras puras e API sem rede."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient
from google.api_core.exceptions import GoogleAPICallError
from google.auth.exceptions import DefaultCredentialsError

from app.api import routes
from app.main import app
from app.services.fii_refresh_service import FiiRefreshService
from app.services.fii_triage_service import (
    build_manual_snapshot,
    build_triage,
    filter_triage,
    latest_by_ticker,
)
from app.tests.fii_fakes import FakeFiiFirestoreClient
from src.fii.config import load_fii_settings
from src.fii.repository import FiiRepository

TOKEN = "TOKEN_TRIAGEM_SECRETO_123"
READ_ERROR = "Não foi possível consultar a base de FIIs no momento."
WRITE_ERROR = "Não foi possível salvar o snapshot de FIIs no momento."
REFRESH_ERROR = "Atualização de FIIs indisponível no ambiente atual."


def _settings(token: str | None = TOKEN):
    values = {"GOOGLE_CLOUD_PROJECT": "projeto-teste"}
    if token is not None:
        values["FII_OPERATOR_TOKEN"] = token
    return load_fii_settings(env=values, resolve_adc_project=False)


def _service(
    fake: FakeFiiFirestoreClient | None = None,
    *,
    token: str | None = TOKEN,
    fail_writes: bool = False,
) -> FiiRefreshService:
    settings = _settings(token)

    def loader(**kwargs):
        return settings

    def repo_factory(settings_arg):
        if fail_writes:
            raise GoogleAPICallError("falha simulada do Firestore")
        return FiiRepository(settings_arg, client=fake)

    return FiiRefreshService(settings_loader=loader, repository_factory=repo_factory)


def _install(monkeypatch, service: FiiRefreshService) -> None:
    monkeypatch.setattr(routes, "fii_refresh_service", service)


def _alzr11_payload() -> dict:
    """Caso de referência da spec: ALZR11 — Relatório Gerencial Nov/2026."""
    return {
        "ticker": "ALZR11",
        "competencia": "2026-11",
        "patrimonio_liquido": 1730814141.00,
        "obrigacoes_cri": 544678000.00,
        "caixa_tvm": 373288000.00,
        "passivo_total": 180000000.00,
        "ativo_total": 1000000000.00,
        "resultado_caixa_cota": 0.0709,
        "rendimento_distribuido_cota": 0.0850,
        "reserva_acumulada_cota": 0.0141,
        "peso_maior_inquilino_pct": 14.0,
        "qtd_inquilinos": 10,
    }


def _no_network(*args, **kwargs):
    raise AssertionError("nenhuma chamada externa é permitida na leitura")


def _seed() -> FakeFiiFirestoreClient:
    return FakeFiiFirestoreClient(
        {
            "fii_snapshots/ALZR11_2026_11": {
                **_alzr11_payload(),
                "gerado_em": "2026-12-19T12:00:00+00:00",
                "origem_projecao": "pipeline_fiis_v1",
            },
            "fii_snapshots/ALZR11_2026_10": {
                "ticker": "ALZR11",
                "competencia": "2026-10",
                "patrimonio_liquido": 1700000000.0,
                "passivo_total": None,
                "ativo_total": None,
                "p_vp": 0.95,
            },
            "fii_snapshots/BTLG11_2026_11": {
                "ticker": "BTLG11",
                "competencia": "2026-11",
                "p_vp": 1.2,
                "passivo_total": 50.0,
                "ativo_total": 1000.0,
                "obrigacoes_cri": 100.0,
                "caixa_tvm": 20.0,
                "patrimonio_liquido": 900.0,
                "resultado_caixa_cota": 0.10,
                "rendimento_distribuido_cota": 0.09,
                "reserva_acumulada_cota": 0.10,
                "peso_maior_inquilino_pct": 5.0,
                "qtd_inquilinos": 20,
            },
        }
    )


# ---------------------------------------------------------------------------
# Regras puras
# ---------------------------------------------------------------------------
def test_alzr11_referencia_novembro_2026():
    item = build_triage(_alzr11_payload())

    assert round(float(item["alavancagem_liquida_pl_pct"]), 1) == 9.9
    assert item["status_alavancagem"] == "amarelo"
    assert round(float(item["cobertura_caixa_pct"]), 1) == 83.4
    assert item["status_cobertura"] == "vermelho"
    assert item["flag_concentracao"] is True
    assert item["status_reserva"] == "vermelho"
    assert item["status_geral"] == "vermelho"
    assert item["tem_alerta"] is True
    assert round(float(item["passivo_sobre_ativo_pct"]), 4) == 18.0


def test_alzr11_campos_ausentes_nao_viram_zero():
    item = build_triage(_alzr11_payload())

    for field in (
        "p_vp",
        "liquidez_diaria_media",
        "valor_mercado",
        "qtd_ativos",
        "wale_anos",
        "guidance_min_cota",
        "guidance_max_cota",
    ):
        assert item[field] is None, f"{field} não pode ser inventado"
    assert "p_vp" in item["campos_ausentes"]
    assert any("Campos ausentes" in aviso for aviso in item["avisos"])


def test_operandos_ausentes_produzem_none_e_avisos():
    item = build_triage({"ticker": "ALZR11", "competencia": "2026-11"})

    assert item["passivo_sobre_ativo_pct"] is None
    assert item["alavancagem_liquida_pl_pct"] is None
    assert item["cobertura_caixa_pct"] is None
    assert item["reserva_sobre_rendimento"] is None
    assert item["flag_concentracao"] is None
    assert item["status_alavancagem"] is None
    assert item["status_cobertura"] is None
    assert item["status_reserva"] is None
    assert item["status_geral"] is None
    assert item["tem_alerta"] is False
    assert len(item["avisos"]) >= 4


def test_cobertura_zero_apenas_quando_rendimento_nao_positivo():
    item = build_triage(
        {
            "ticker": "XPML11",
            "competencia": "2026-11",
            "resultado_caixa_cota": 0.10,
            "rendimento_distribuido_cota": 0.0,
        }
    )
    assert item["cobertura_caixa_pct"] == 0.0
    assert item["status_cobertura"] == "vermelho"


def test_latest_by_ticker_escolhe_maior_competencia():
    rows = [
        {"ticker": "ALZR11", "competencia": "2026-10", "p_vp": 0.9},
        {"ticker": "ALZR11", "competencia": "2026-11", "p_vp": 0.8},
        {"ticker": "BTLG11", "competencia": "2026-09", "p_vp": 1.0},
    ]
    items = {item["ticker"]: item for item in latest_by_ticker(rows)}
    assert set(items) == {"ALZR11", "BTLG11"}
    assert items["ALZR11"]["competencia"] == "2026-11"
    assert items["ALZR11"]["p_vp"] == 0.8


def test_categoria_vem_do_cadastro_e_nunca_do_segmento_cvm():
    item = build_triage(
        {
            "ticker": "MXRF11",
            "competencia": "2026-11",
            "segmento": "Logística",
        }
    )
    assert item["categoria"] == "desconhecido"
    assert item["eligibility_details"]["classe"] == "failed_missing"

    classificado = build_triage(
        {
            "ticker": "MXRF11",
            "competencia": "2026-11",
            "categoria": "papel",
            "segmento": "Logística",
        }
    )
    assert classificado["categoria"] == "papel"
    assert classificado["eligibility_details"]["classe"] == "passed"


def _obs(valor, fonte: str) -> dict:
    return {
        "valor": valor,
        "valor_reportado": str(valor) if valor is not None else None,
        "unidade": None,
        "competencia": "2026-11",
        "fonte": fonte,
        "coletado_em": "2026-12-19T12:00:00+00:00",
        "metodologia": None,
        "pagina": None,
        "trecho_evidencia": None,
        "metodo_extracao": "teste",
        "confianca": 1.0 if valor is not None else None,
        "estado_validacao": "extraido_auto",
        "inputs_derivacao": None,
    }


def _seed_snapshot_legado() -> FakeFiiFirestoreClient:
    return FakeFiiFirestoreClient(
        {
            "fiis/MXRF11": {
                "ticker": "MXRF11",
                "categoria": "papel",
                "categoria_origem": "config_oficial",
                "segmento": "Logística",
            },
            "fiis/TRXF11": {
                "ticker": "TRXF11",
                "categoria": "tijolo",
                "categoria_origem": "mapeamento_piloto_validado",
            },
            "fii_snapshots/MXRF11_2026_11": {
                "ticker": "MXRF11",
                "competencia": "2026-11",
                "patrimonio_liquido": None,
                "p_vp": None,
                "origem_projecao": "pipeline_fiis_v1",
            },
            "fii_snapshots/TRXF11_2026_11": {
                "ticker": "TRXF11",
                "competencia": "2026-11",
                "origem_projecao": "pipeline_fiis_v1",
            },
            "fii_indicadores_mensais/MXRF11_2026_11_cvm_inf_mensal": {
                "doc_id": "MXRF11_2026_11_cvm_inf_mensal",
                "ticker": "MXRF11",
                "competencia": "2026-11",
                "fonte": "cvm_inf_mensal",
                "campos": {
                    "patrimonio_liquido": _obs(1000.0, "cvm_inf_mensal"),
                    "ativo_total": _obs(1000.0, "cvm_inf_mensal"),
                    "passivo_total": _obs(200.0, "cvm_inf_mensal"),
                    "obrigacoes_cri": _obs(120.0, "cvm_inf_mensal"),
                    "caixa_tvm": _obs(40.0, "cvm_inf_mensal"),
                    "valor_patrimonial_cota": _obs(10.0, "cvm_inf_mensal"),
                },
            },
            "fii_indicadores_mensais/MXRF11_2026_11_brapi": {
                "doc_id": "MXRF11_2026_11_brapi",
                "ticker": "MXRF11",
                "competencia": "2026-11",
                "fonte": "brapi",
                "campos": {
                    "preco": _obs(9.5, "brapi"),
                },
            },
        }
    )


def test_leitura_enriquece_snapshot_legado_sem_escrever_no_firestore(monkeypatch):
    fake = _seed_snapshot_legado()
    original_mxrf = dict(fake.data["fii_snapshots/MXRF11_2026_11"])
    _install(monkeypatch, _service(fake))
    client = TestClient(app)

    response = client.get("/api/v1/fiis/triagem")
    assert response.status_code == 200
    by_ticker = {item["ticker"]: item for item in response.json()["itens"]}

    mxrf = by_ticker["MXRF11"]
    assert mxrf["categoria"] == "papel"
    assert mxrf["segmento"] == "Logística"
    assert mxrf["p_vp"] == 0.95
    assert mxrf["passivo_sobre_ativo_pct"] == 20.0
    assert mxrf["alavancagem_liquida_pl_pct"] == 8.0
    assert mxrf["cobertura_caixa_pct"] is None
    assert mxrf["liquidez_diaria_media"] is None
    assert mxrf["status_geral"] == "amarelo"

    trxf = by_ticker["TRXF11"]
    assert trxf["categoria"] == "tijolo"
    assert trxf["p_vp"] is None
    assert trxf["passivo_sobre_ativo_pct"] is None
    assert trxf["alavancagem_liquida_pl_pct"] is None
    assert trxf["cobertura_caixa_pct"] is None
    assert trxf["status_geral"] is None
    assert trxf["tem_alerta"] is False

    detalhe = client.get("/api/v1/fiis/MXRF11").json()
    assert detalhe["snapshot"]["categoria"] == "papel"
    assert detalhe["snapshot"]["p_vp"] == 0.95

    historico = client.get("/api/v1/fiis/MXRF11/historico").json()
    assert historico["itens"][0]["categoria"] == "papel"
    assert historico["itens"][0]["alavancagem_liquida_pl_pct"] == 8.0

    assert fake.write_count == 0
    assert fake.commit_count == 0
    assert fake.data["fii_snapshots/MXRF11_2026_11"] == original_mxrf


def test_filtros_nao_descartam_none_como_zero():
    items = [
        {
            "ticker": "AAA11",
            "status_alavancagem": "verde",
            "status_cobertura": "verde",
            "p_vp": 0.9,
            "tem_alerta": False,
        },
        {
            "ticker": "BBB11",
            "status_alavancagem": "vermelho",
            "status_cobertura": "vermelho",
            "p_vp": None,
            "tem_alerta": True,
        },
    ]

    assert [i["ticker"] for i in filter_triage(items, status_alavancagem="verde")] == ["AAA11"]
    assert [i["ticker"] for i in filter_triage(items, status_cobertura="vermelho")] == ["BBB11"]
    assert [i["ticker"] for i in filter_triage(items, p_vp_max=1.0)] == ["AAA11"]
    assert [i["ticker"] for i in filter_triage(items, apenas_com_alerta=True)] == ["BBB11"]


def test_build_manual_snapshot_preserva_proveniencia_e_none():
    doc = build_manual_snapshot(
        _alzr11_payload(),
        fonte="relatorio_gerencial",
        gerado_em="2026-12-20T10:00:00+00:00",
    )

    assert doc["ticker"] == "ALZR11"
    assert doc["origem_projecao"] == "manual_snapshot_v1"
    assert doc["gerado_em"] == "2026-12-20T10:00:00+00:00"
    assert doc["fontes_por_campo"]["patrimonio_liquido"] == "relatorio_gerencial"
    assert doc["fontes_por_campo"]["alavancagem_liquida_pl_pct"] == "derivado:relatorio_gerencial"
    assert doc["p_vp"] is None
    assert "p_vp" not in doc["fontes_por_campo"]
    assert round(float(doc["cobertura_caixa_pct"]), 1) == 83.4


def test_score_elegibilidade_preserva_nd_e_regras_papel():
    tijolo = build_triage({
        "ticker": "BTLG11",
        "competencia": "2026-11",
        "categoria": "tijolo",
        "patrimonio_liquido": 1_200_000_000,
        "liquidez_diaria_media": 600_000,
        "vacancia_fisica_pct": 5,
        "vacancia_financeira_pct": 4,
        "qtd_ativos": 20,
        "qtd_inquilinos": 15,
        "passivo_total": 100,
        "ativo_total": 1000,
        "p_vp": 0.90,
        "resultado_caixa_cota": 0.10,
        "rendimento_distribuido_cota": 0.09,
    })
    assert tijolo["eligibility_flag"] == "6/6"
    assert tijolo["eligibility_details"]["ocupacao_diversificacao"] == "passed"

    papel = build_triage({
        "ticker": "MXRF11",
        "competencia": "2026-11",
        "categoria": "papel",
        "patrimonio_liquido": 1_000_000_000,
        "liquidez_diaria_media": 500_000,
        "passivo_total": 100,
        "ativo_total": 1000,
        "p_vp": 0.95,
        "cris_high_grade_pct": 80,
        "max_cri_exposure_pct": 10,
        "legacy_cri_cutoff_flag": "ate_2026",
    })
    assert papel["eligibility_details"]["ocupacao_diversificacao"] == "not_applicable"
    assert papel["eligibility_details"]["sustentabilidade"] == "passed"
    assert papel["eligibility_flag"] == "5/5"

    ausente = build_triage({"ticker": "AAA11", "competencia": "2026-11"})
    assert ausente["eligibility_flag"] == "0/6"
    assert ausente["p_vp"] is None


# ---------------------------------------------------------------------------
# API — GET /api/v1/fiis/triagem
# ---------------------------------------------------------------------------
def test_get_triagem_lista_mais_recente_por_ticker(monkeypatch):
    monkeypatch.setattr(httpx, "get", _no_network)
    monkeypatch.setattr(httpx, "post", _no_network)
    monkeypatch.setattr(httpx, "request", _no_network)
    _install(monkeypatch, _service(_seed()))

    response = TestClient(app).get("/api/v1/fiis/triagem")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    by_ticker = {item["ticker"]: item for item in payload["itens"]}
    assert set(by_ticker) == {"ALZR11", "BTLG11"}
    assert by_ticker["ALZR11"]["competencia"] == "2026-11"
    assert by_ticker["ALZR11"]["status_cobertura"] == "vermelho"
    assert by_ticker["BTLG11"]["status_cobertura"] == "verde"


def test_get_triagem_aplica_filtros(monkeypatch):
    _install(monkeypatch, _service(_seed()))
    client = TestClient(app)

    por_cobertura = client.get("/api/v1/fiis/triagem", params={"status_cobertura": "vermelho"})
    assert [i["ticker"] for i in por_cobertura.json()["itens"]] == ["ALZR11"]

    com_alerta = client.get("/api/v1/fiis/triagem", params={"apenas_com_alerta": "true"})
    assert [i["ticker"] for i in com_alerta.json()["itens"]] == ["ALZR11"]

    com_desconto = client.get("/api/v1/fiis/triagem", params={"p_vp_max": 1.0})
    assert com_desconto.json()["itens"] == []

    invalido = client.get("/api/v1/fiis/triagem", params={"status_alavancagem": "azul"})
    assert invalido.status_code == 400
    assert invalido.json()["detail"] == "status_alavancagem inválido; use verde, amarelo ou vermelho."


@pytest.mark.parametrize(
    "exc",
    [GoogleAPICallError("falha"), DefaultCredentialsError("sem adc"), OSError("io")],
)
def test_get_triagem_503_sanitizado(monkeypatch, exc):
    def repo_factory(settings_arg):
        raise exc

    _install(
        monkeypatch,
        FiiRefreshService(
            settings_loader=lambda **kwargs: _settings(),
            repository_factory=repo_factory,
        ),
    )
    response = TestClient(app).get("/api/v1/fiis/triagem")
    assert response.status_code == 503
    assert response.json()["detail"] == READ_ERROR
    assert "falha" not in response.text
    assert "adc" not in response.text.lower()


def test_get_historico_ordenado_desc_e_ticker_invalido(monkeypatch):
    _install(monkeypatch, _service(_seed()))
    client = TestClient(app)

    response = client.get("/api/v1/fiis/ALZR11/historico")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ticker"] == "ALZR11"
    assert payload["total"] == 2
    assert [item["competencia"] for item in payload["itens"]] == ["2026-11", "2026-10"]
    assert payload["itens"][1]["passivo_sobre_ativo_pct"] is None

    invalido = client.get("/api/v1/fiis/ALZ/historico")
    assert invalido.status_code == 400


# ---------------------------------------------------------------------------
# API — POST /api/v1/fiis/snapshots
# ---------------------------------------------------------------------------
def test_post_snapshot_503_fail_closed_sem_token_configurado(monkeypatch):
    _install(monkeypatch, _service(_seed(), token=None))
    response = TestClient(app).post(
        "/api/v1/fiis/snapshots",
        json=_alzr11_payload(),
        headers={"X-Operator-Token": "qualquer"},
    )
    assert response.status_code == 503
    assert response.json()["detail"] == REFRESH_ERROR


@pytest.mark.parametrize("headers", [{}, {"X-Operator-Token": "errado"}])
def test_post_snapshot_401_token_invalido_ou_ausente(monkeypatch, headers):
    _install(monkeypatch, _service(_seed()))
    response = TestClient(app).post("/api/v1/fiis/snapshots", json=_alzr11_payload(), headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"] == "Token de operador inválido ou ausente."


def test_post_snapshot_400_ticker_invalido_e_422_competencia(monkeypatch):
    _install(monkeypatch, _service(_seed()))
    client = TestClient(app)
    headers = {"X-Operator-Token": TOKEN}

    invalido = client.post(
        "/api/v1/fiis/snapshots",
        json={"ticker": "XXXX", "competencia": "2026-11"},
        headers=headers,
    )
    assert invalido.status_code == 400

    competencia = client.post(
        "/api/v1/fiis/snapshots",
        json={"ticker": "ALZR11", "competencia": "2026-13"},
        headers=headers,
    )
    assert competencia.status_code == 422

    negativo = client.post(
        "/api/v1/fiis/snapshots",
        json={"ticker": "ALZR11", "competencia": "2026-11", "qtd_inquilinos": -1},
        headers=headers,
    )
    assert negativo.status_code == 422


def test_post_snapshot_persiste_merge_e_retorna_derivados(monkeypatch):
    fake = _seed()
    _install(monkeypatch, _service(fake))
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TOKEN}"}

    response = client.post(
        "/api/v1/fiis/snapshots",
        json={**_alzr11_payload(), "fonte": "relatorio_gerencial"},
        headers=headers,
    )

    assert response.status_code == 200
    item = response.json()
    assert item["status_alavancagem"] == "amarelo"
    assert item["status_cobertura"] == "vermelho"
    assert item["flag_concentracao"] is True
    assert item["p_vp"] is None

    stored = fake.data["fii_snapshots/ALZR11_2026_11"]
    assert stored["origem_projecao"] == "manual_snapshot_v1"
    assert stored["fontes_por_campo"]["patrimonio_liquido"] == "relatorio_gerencial"
    assert stored["p_vp"] is None
    assert round(float(stored["alavancagem_liquida_pl_pct"]), 1) == 9.9


def test_post_snapshot_503_em_falha_de_escrita(monkeypatch):
    _install(monkeypatch, _service(_seed(), fail_writes=True))
    response = TestClient(app).post(
        "/api/v1/fiis/snapshots",
        json=_alzr11_payload(),
        headers={"X-Operator-Token": TOKEN},
    )
    assert response.status_code == 503
    assert response.json()["detail"] == WRITE_ERROR
    assert "falha simulada" not in response.text


# ---------------------------------------------------------------------------
# Página e preservação
# ---------------------------------------------------------------------------
def test_pagina_triagem_e_cache_busting():
    response = TestClient(app).get("/fiis/triagem")
    assert response.status_code == 200
    assert "Triagem de Risco de FIIs" in response.text
    assert "styles.css?v=24" in response.text
    assert "fii-triage.js?v=3" in response.text


def test_servico_de_modulo_preservado():
    assert isinstance(routes.fii_refresh_service, FiiRefreshService)
    assert callable(routes._calculate)
    assert callable(routes._response)
