"""Testes da construção de evidência obrigatória (O3 / D9) e parsing pt-BR."""

from __future__ import annotations

from src.fii.pdf.evidence import build_pdf_observation, parse_ptbr_number


def test_valor_sem_pagina_ou_trecho_vira_none_e_revisao():
    no_page = build_pdf_observation(
        valor=4.5,
        valor_reportado="4,5%",
        unidade="%",
        competencia="2026-11",
        fonte="fundosnet_pdf",
        pagina=None,
        trecho="Vacância física: 4,5%",
        confianca=0.95,
    )
    assert no_page["valor"] is None
    assert no_page["confianca"] is None
    assert no_page["estado_validacao"] == "revisao_necessaria"

    no_snippet = build_pdf_observation(
        valor=4.5,
        valor_reportado="4,5%",
        unidade="%",
        competencia="2026-11",
        fonte="fundosnet_pdf",
        pagina=2,
        trecho="   ",
        confianca=0.95,
    )
    assert no_snippet["valor"] is None
    assert no_snippet["estado_validacao"] == "revisao_necessaria"


def test_limiares_confianca_e_truncamento_280():
    long_text = "x" * 400
    auto = build_pdf_observation(
        valor=10.0,
        valor_reportado="10,0%",
        unidade="%",
        competencia="2026-11",
        fonte="ri_pdf",
        pagina=1,
        trecho=long_text,
        confianca=0.85,
    )
    assert auto["valor"] == 10.0
    assert auto["estado_validacao"] == "extraido_auto"
    assert len(auto["trecho_evidencia"]) <= 280

    low_conf = build_pdf_observation(
        valor=10.0,
        valor_reportado="10,0%",
        unidade="%",
        competencia="2026-11",
        fonte="ri_pdf",
        pagina=1,
        trecho="trecho literal",
        confianca=0.70,
    )
    assert low_conf["valor"] == 10.0
    assert low_conf["estado_validacao"] == "revisao_necessaria"


def test_parse_ptbr_number():
    assert parse_ptbr_number("R$ 1.234.567,89") == 1234567.89
    assert parse_ptbr_number("8,4%") == 8.4
    assert parse_ptbr_number("1.234") == 1234.0
    assert parse_ptbr_number("(5,25)") == -5.25
    assert parse_ptbr_number("invalido") is None
