"""Testes de resiliência F2: falhas isoladas de PDF/HTTP/download sem interromper o lote."""

from __future__ import annotations

import io
import json

import httpx
from reportlab.pdfgen import canvas

from app.tests.fii_fakes import FakeFiiFirestoreClient
from src.fii import pipeline
from src.fii.config import load_fii_settings
from src.fii.http_client import SafeHttpClient


def _valid_pdf(text: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 780
    for line in text.splitlines():
        c.drawString(40, y, line)
        y -= 18
    c.showPage()
    c.save()
    return buf.getvalue()


def test_falha_download_pdf_invalido_e_sem_texto_nao_interrompem_lote(tmp_path):
    urls_file = tmp_path / "official.json"
    urls_file.write_text(
        json.dumps(
            {
                "BTLG11": {
                    "categoria": "tijolo",
                    "urls_relatorios": ["https://ri.example.com/404.pdf"],
                },
                "HGLG11": {
                    "categoria": "tijolo",
                    "urls_relatorios": ["https://ri.example.com/corrupt.pdf"],
                },
                "XPML11": {
                    "categoria": "tijolo",
                    "urls_relatorios": ["https://ri.example.com/scanned.pdf"],
                },
                "KNRI11": {
                    "categoria": "tijolo",
                    "urls_relatorios": ["https://ri.example.com/ok.pdf"],
                },
            }
        ),
        encoding="utf-8",
    )
    ok_pdf = _valid_pdf(
        "KNRI11 Relatorio Gerencial\n"
        "Referencia: 11/2026\n"
        "Vacancia fisica: 4,1%\n"
        "Quantidade de imoveis: 20\n"
        "Area bruta locavel e inquilinos diversificados."
    )
    scanned_pdf = _valid_pdf("")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("404.pdf"):
            return httpx.Response(404)
        if url.endswith("corrupt.pdf"):
            return httpx.Response(200, content=b"not-a-pdf")
        if url.endswith("scanned.pdf"):
            return httpx.Response(200, content=scanned_pdf)
        return httpx.Response(200, content=ok_pdf)

    settings = load_fii_settings(
        env={
            "FII_OFFICIAL_URLS_FILE": str(urls_file),
            "FII_MARKET_PROVIDERS": "off",
        },
        resolve_adc_project=False,
    )
    fake = FakeFiiFirestoreClient()
    summary = pipeline.run(
        tickers=("BTLG11", "HGLG11", "XPML11", "KNRI11"),
        settings=settings,
        client=fake,
        http_client=SafeHttpClient(client=httpx.Client(transport=httpx.MockTransport(handler))),
        run_id="resilience-1",
    )
    assert summary.status == "concluido_parcial"
    assert summary.processados == 4
    assert summary.contadores["processados_docs"] == 1
    assert summary.contadores["falhos"] == 2
    assert summary.contadores["revisao_necessaria"] >= 1
    # KNRI11 gerou snapshot com vacância extraída do PDF.
    assert fake.data["fii_snapshots/KNRI11_2026_11"]["vacancia_fisica_pct"] == 4.1
    assert fake.data["fii_snapshots/KNRI11_2026_11"]["fontes_por_campo"]["vacancia_fisica_pct"] == "ri_pdf"
