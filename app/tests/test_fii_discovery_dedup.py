"""Testes de descoberta (Fundos.NET + official_urls) e deduplicação por URL/SHA-256."""

from __future__ import annotations

import io
import json

import httpx
from reportlab.pdfgen import canvas

from app.tests.fii_fakes import FakeFiiFirestoreClient
from src.fii import pipeline
from src.fii.config import load_fii_settings
from src.fii.http_client import SafeHttpClient
from src.fii.sources.fundosnet import discover_fundosnet_reports
from src.fii.sources.official_urls import OfficialUrlsDiscoverer


def _make_pdf_bytes(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for line in lines:
        c.drawString(40, y, line)
        y -= 18
    c.showPage()
    c.save()
    return buf.getvalue()


def _http_with(handler) -> SafeHttpClient:
    return SafeHttpClient(client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_fundosnet_usa_cat7_tipo0_e_filtra_relatorio_gerencial():
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(
            200,
            json={
                "recordsTotal": 3,
                "data": [
                    {
                        "id": 1001,
                        "tipoDocumento": "Outros Relatórios",
                        "dataEntrega": "10/12/2026 18:00",
                        "dataReferencia": "30/11/2026",
                        "status": "AC",
                    },
                    {
                        "id": 1002,
                        "tipoDocumento": "Relatório Gerencial",
                        "dataEntrega": "05/12/2026 18:00",
                        "dataReferencia": "30/11/2026",
                        "status": "AC",
                    },
                    {
                        "id": 1003,
                        "tipoDocumento": "Informe Mensal Estruturado",
                        "dataEntrega": "01/12/2026 18:00",
                        "dataReferencia": "11/2026",
                        "status": "AC",
                    },
                ],
            },
        )

    client = _http_with(handler)
    reports, issue = discover_fundosnet_reports(
        "HGLG11",
        cnpj="11.728.688/0001-47",
        fundosnet_url="https://fnet.bmfbovespa.com.br/fnet/publico/pesquisarGerenciadorDocumentosDados",
        max_items=2,
        client=client,
    )
    assert issue is None
    assert len(reports) == 1
    assert reports[0].url_oficial.endswith("downloadDocumento?id=1002")
    assert reports[0].competencia_sugerida == "2026-11"
    assert reports[0].data_publicacao == "2026-12-05"
    assert seen_requests[0].method == "GET"
    assert seen_requests[0].url.params["idCategoriaDocumento"] == "7"
    assert seen_requests[0].url.params["idTipoDocumento"] == "0"


def test_fundosnet_bloqueio_sem_contorno():
    blocked = _http_with(lambda r: httpx.Response(403, text="captcha"))
    reports, issue = discover_fundosnet_reports(
        "HGLG11",
        cnpj="11728688000147",
        fundosnet_url="https://fnet.bmfbovespa.com.br/fnet/publico/pesquisarGerenciadorDocumentosDados",
        max_items=1,
        client=blocked,
    )
    assert reports == []
    assert issue == "fonte_bloqueada_sem_contorno"


def test_official_urls_discoverer():
    disc = OfficialUrlsDiscoverer()
    items = disc.discover(
        "HGLG11",
        official_urls=(
            "https://ri.example.com/hglg11-nov26.pdf",
            "https://ri.example.com/hglg11-nov26.pdf",  # dup
            "ftp://invalid/file.pdf",
        ),
        max_items=5,
    )
    assert len(items) == 1
    assert items[0].fonte_descoberta == "url_configurada"
    assert items[0].nome_arquivo == "hglg11-nov26.pdf"


def test_dedup_por_url_e_por_sha256_sem_head(tmp_path):
    pdf_bytes = _make_pdf_bytes(
        [
            "HGLG11 - Relatorio Gerencial",
            "Referencia: 11/2026",
            "Vacancia fisica: 3,2%",
            "Vacancia financeira: 2,8%",
            "Quantidade de imoveis: 25",
            "Area bruta locavel relevante e inquilinos diversificados.",
        ]
    )
    methods_used: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods_used.append(request.method)
        return httpx.Response(200, content=pdf_bytes, headers={"Content-Type": "application/pdf"})

    urls_file = tmp_path / "official.json"
    urls_file.write_text(
        json.dumps(
            {
                "HGLG11": {
                    "cnpj": "11728688000147",
                    "categoria": "tijolo",
                    "urls_relatorios": ["https://ri.example.com/v1.pdf"],
                }
            }
        ),
        encoding="utf-8",
    )
    settings = load_fii_settings(
        env={
            "FII_OFFICIAL_URLS_FILE": str(urls_file),
            "FII_MARKET_PROVIDERS": "off",
        },
        resolve_adc_project=False,
    )
    fake = FakeFiiFirestoreClient()

    s1 = pipeline.run(
        modo="incremental",
        tickers=("HGLG11",),
        settings=settings,
        client=fake,
        http_client=_http_with(handler),
        run_id="r1",
    )
    assert s1.contadores["processados_docs"] == 1
    assert s1.contadores["downloads"] == 1
    assert "HEAD" not in methods_used

    # 2a rodada incremental: mesma URL -> pula download.
    s2 = pipeline.run(
        modo="incremental",
        tickers=("HGLG11",),
        settings=settings,
        client=fake,
        http_client=_http_with(handler),
        run_id="r2",
    )
    assert s2.contadores["ignorados_duplicados"] == 1
    assert s2.contadores["downloads"] == 0

    # Carga completa com URL espelho diferente mas MESMO PDF -> deduplica por SHA-256.
    urls_file.write_text(
        json.dumps(
            {
                "HGLG11": {
                    "cnpj": "11728688000147",
                    "categoria": "tijolo",
                    "urls_relatorios": ["https://ri.example.com/espelho-v2.pdf"],
                }
            }
        ),
        encoding="utf-8",
    )
    settings2 = load_fii_settings(
        env={
            "FII_OFFICIAL_URLS_FILE": str(urls_file),
            "FII_MARKET_PROVIDERS": "off",
        },
        resolve_adc_project=False,
    )
    s3 = pipeline.run(
        modo="completa",
        tickers=("HGLG11",),
        settings=settings2,
        client=fake,
        http_client=_http_with(handler),
        run_id="r3",
    )
    assert s3.contadores["ignorados_duplicados"] == 1
    assert len([k for k in fake.data if k.startswith("fii_relatorios_gerenciais/")]) == 1
