"""Testes dos extratores de PDF para tijolo, papel, híbrido e desconhecido."""

from __future__ import annotations

from src.fii.pdf.extractor import extract_pdf_report
from src.fii.pdf.reader import PageText


def _assert_all_numeric_have_evidence(extracao: dict) -> None:
    for key, obs in extracao.items():
        if obs.get("valor") is not None:
            assert isinstance(obs.get("pagina"), int) and obs["pagina"] >= 1, key
            assert isinstance(obs.get("trecho_evidencia"), str) and obs["trecho_evidencia"].strip(), key


def test_extracao_tijolo_com_evidencia_e_resumo_factual():
    pages = (
        PageText(
            pagina=1,
            texto=(
                "BTLG11 Relatório Gerencial - Novembro/2026\n"
                "Patrimônio líquido: R$ 8,3 bilhões\n"
                "Rendimento distribuído por cota: R$ 0,78\n"
                "Resultado caixa por cota: R$ 0,82\n"
                "Reserva acumulada por cota: R$ 0,45\n"
                "Guidance de rendimentos: R$ 0,76 a R$ 0,80\n"
            ),
        ),
        PageText(
            pagina=2,
            texto=(
                "Indicadores operacionais (área bruta locável - ABL):\n"
                "Vacância física: 2,5%\n"
                "Vacância financeira: 1,8%\n"
                "Quantidade de imóveis: 34\n"
                "Quantidade de inquilinos: 65\n"
                "Maior inquilino representa 12,4%\n"
                "Contratos atípicos: 30,0%\n"
                "Contratos típicos: 70,0%\n"
                "WALE: 4,6 anos\n"
            ),
        ),
    )
    bundle = extract_pdf_report(
        pages,
        expected_ticker="BTLG11",
        fonte="fundosnet_pdf",
        coletado_em="2026-12-19T12:00:00+00:00",
    )
    assert bundle.classification.categoria_aplicada == "tijolo"
    assert bundle.classification.competencia == "2026-11"
    assert bundle.classification.ticker_confirmado is True
    _assert_all_numeric_have_evidence(bundle.extracao)

    assert bundle.extracao["patrimonio_liquido"]["valor"] == 8_300_000_000.0
    assert bundle.extracao["vacancia_fisica_pct"]["valor"] == 2.5
    assert bundle.extracao["vacancia_fisica_pct"]["pagina"] == 2
    assert bundle.extracao["qtd_ativos"]["valor"] == 34
    assert bundle.extracao["wale_anos"]["valor"] == 4.6
    assert bundle.extracao["guidance_min_cota"]["valor"] == 0.76
    assert bundle.extracao["guidance_max_cota"]["valor"] == 0.80
    assert "indexador_ipca_pct" not in bundle.extracao
    assert "comprar" not in bundle.resumo_informativo.lower()
    assert "vender" not in bundle.resumo_informativo.lower()


def test_extracao_papel_e_soma_indexadores_acima_105():
    pages = (
        PageText(
            pagina=1,
            texto=(
                "MXRF11 - Relatório Gerencial Ref.: 10/2026\n"
                "Carteira de CRIs e indexadores:\n"
                "IPCA+: 72,0%\n"
                "CDI+: 40,0%\n"
                "IGP-M: 5,0%\n"
                "High grade: 80,0%\n"
                "High yield: 20,0%\n"
            ),
        ),
    )
    bundle = extract_pdf_report(
        pages,
        expected_ticker="MXRF11",
        fonte="ri_pdf",
        coletado_em="2026-12-19T12:00:00+00:00",
    )
    assert bundle.classification.categoria_aplicada == "papel"
    assert bundle.classification.competencia == "2026-10"
    _assert_all_numeric_have_evidence(bundle.extracao)
    assert "indexadores_soma_acima_105" in bundle.avisos
    assert bundle.extracao["indexador_ipca_pct"]["estado_validacao"] == "revisao_necessaria"
    assert bundle.extracao["cris_high_grade_pct"]["valor"] == 80.0
    assert "vacancia_fisica_pct" not in bundle.extracao


def test_campo_ambiguo_e_faixa_invalida_viram_none():
    pages = (
        PageText(
            pagina=1,
            texto=(
                "HGLG11 - Relatório Gerencial 11/2026\n"
                "Vacância física: 3,0%\n"
                "Vacância financeira: 120,0%\n"
                "Inquilinos e área bruta locável.\n"
            ),
        ),
        PageText(
            pagina=2,
            texto="Vacância física: 9,0%\n",
        ),
    )
    bundle = extract_pdf_report(
        pages,
        expected_ticker="HGLG11",
        fonte="ri_pdf",
        coletado_em="2026-12-19T12:00:00+00:00",
        configured_categoria="tijolo",
    )
    assert bundle.extracao["vacancia_fisica_pct"]["valor"] is None
    assert bundle.extracao["vacancia_fisica_pct"]["estado_validacao"] == "revisao_necessaria"
    assert bundle.extracao["vacancia_financeira_pct"]["valor"] is None
    assert bundle.extracao["vacancia_financeira_pct"]["estado_validacao"] == "revisao_necessaria"
    assert "vacancia_fisica_pct:campo_ambiguo" in bundle.avisos
    assert "vacancia_financeira_pct:faixa_invalida" in bundle.avisos


def test_categoria_desconhecida_nao_presume_pelo_ticker():
    pages = (PageText(pagina=1, texto="Relatório mensal sem sinais claros."),)
    bundle = extract_pdf_report(
        pages,
        expected_ticker="BTLG11",
        fonte="ri_pdf",
        coletado_em="2026-12-19T12:00:00+00:00",
    )
    assert bundle.classification.categoria_aplicada == "desconhecido"
    assert "categoria_nao_identificada" in bundle.avisos
