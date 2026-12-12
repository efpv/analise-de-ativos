from datetime import datetime, timezone
import io
from types import SimpleNamespace

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.api import routes
from app.main import app
from app.models.company_screening import CompanyIndicators, CompanyScreeningSnapshot
from app.services.company_screening_metrics import score_company


def _export_snapshot() -> CompanyScreeningSnapshot:
    item1 = score_company(
        "WEGE3",
        "=CMD|'/C calc'!A0",
        "Bens Industriais",
        "Electrical Equipment",
        52.14,
        CompanyIndicators(
            roe=22.0, roic=17.0, cagr_lucros=16.0, cagr_receita=12.4,
            margem_liquida=18.0, divida_liquida_ebitda=0.8, p_l=11.0, p_vp=2.1,
            dy=4.2, valor_mercado=52_300_000_000.0, margem_ebitda=23.1, ev_ebitda=13.8,
            divida_liquida=-1_200_000_000.0, ebitda=4_300_000_000.0, lpa=4.74,
            cagr_lucros_ano_inicial=2022, cagr_lucros_ano_final=2025, cagr_lucros_janela_anos=3,
        ),
        "BRAPI + Yahoo Finance",
    )
    item2 = score_company(
        "ABEV3",
        "+Ambev S.A.",
        "Consumo Não Cíclico",
        "Beverages",
        12.5,
        CompanyIndicators(
            roe=18.0, roic=14.0, cagr_lucros=11.0, cagr_receita=8.0,
            margem_liquida=15.0, divida_liquida_ebitda=0.2, p_l=13.5, p_vp=2.4,
            dy=6.2, valor_mercado=190_000_000_000.0, margem_ebitda=28.0, ev_ebitda=9.5,
            divida_liquida=-5_000_000_000.0, ebitda=20_000_000_000.0, lpa=0.92,
        ),
        "BRAPI + Yahoo Finance",
    )
    return CompanyScreeningSnapshot(
        atualizado_em=datetime(2026, 12, 12, 14, 30, tzinfo=timezone.utc),
        total_candidatos=2, total_empresas=2, total_analisados=2,
        total_elegiveis=2, total_aprovados=2, total_falhas=0, media_score=84.3,
        itens=(item1, item2),
    )


def test_export_sem_snapshot_e_formato_invalido(monkeypatch):
    fake = SimpleNamespace(status=lambda: (False, 0, 0, None), cache_warnings=())
    monkeypatch.setattr(routes, "company_screening_service", fake)
    client = TestClient(app)

    for fmt in ("csv", "xlsx", "pdf"):
        res = client.get(f"/api/v1/empresas/screening/export?formato={fmt}")
        assert res.status_code == 404

    assert client.get("/api/v1/empresas/screening/export?formato=xml").status_code == 422


def test_export_csv_xlsx_pdf_e_filtros(monkeypatch):
    monkeypatch.setattr(routes, "settings", SimpleNamespace(brapi_api_key="TOKEN_SECRETO_123", ranking_enabled=False))
    snapshot = _export_snapshot()
    fake = SimpleNamespace(status=lambda: (False, 2, 2, snapshot), cache_warnings=())
    monkeypatch.setattr(routes, "company_screening_service", fake)
    client = TestClient(app)

    # CSV completo + escape de fórmula
    csv_res = client.get("/api/v1/empresas/screening/export?formato=csv")
    assert csv_res.status_code == 200
    assert csv_res.headers["content-type"].startswith("text/csv")
    assert "empresas-qualidade-" in csv_res.headers["content-disposition"]
    assert csv_res.content.startswith(b"\xef\xbb\xbf")
    csv_text = csv_res.content.decode("utf-8-sig")
    assert ";WEGE3;'=CMD" in csv_text
    assert ";ABEV3;'+Ambev S.A." in csv_text
    assert "TOKEN_SECRETO_123" not in csv_text
    assert "data/" not in csv_text

    # CSV com filtro e ordenação
    filtered_csv = client.get("/api/v1/empresas/screening/export?formato=csv&dy_min=5").content.decode("utf-8-sig")
    assert "ABEV3" in filtered_csv
    assert "WEGE3" not in filtered_csv

    # XLSX
    xlsx_res = client.get("/api/v1/empresas/screening/export?formato=xlsx")
    assert xlsx_res.status_code == 200
    assert "spreadsheetml" in xlsx_res.headers["content-type"]
    wb = load_workbook(io.BytesIO(xlsx_res.content))
    assert "Ranking" in wb.sheetnames
    assert "Resumo" in wb.sheetnames
    ws = wb["Ranking"]
    assert ws.cell(row=1, column=2).value == "Ticker"
    assert ws.cell(row=2, column=2).value == "WEGE3"
    assert ws.cell(row=2, column=3).value == "'=CMD|'/C calc'!A0"
    assert ws.cell(row=3, column=2).value == "ABEV3"

    # PDF
    pdf_res = client.get("/api/v1/empresas/screening/export?formato=pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert pdf_res.content.startswith(b"%PDF")
    assert len(pdf_res.content) > 500
    assert b"TOKEN_SECRETO_123" not in pdf_res.content
