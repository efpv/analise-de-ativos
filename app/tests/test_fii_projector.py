"""Testes da projeção materializada fii_snapshots (D5 / RF-09)."""

from __future__ import annotations

from src.fii.projector import build_snapshot


def _obs(valor, fonte: str, estado: str = "extraido_auto") -> dict:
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
        "metodo_extracao": "cvm_csv",
        "confianca": 1.0 if valor is not None else None,
        "estado_validacao": estado,
        "inputs_derivacao": None,
    }


def test_precedencia_nulos_e_derivados():
    monthly = [
        {
            "fonte": "cvm_inf_mensal",
            "campos": {
                "patrimonio_liquido": _obs(1000.0, "cvm_inf_mensal"),
                "ativo_total": _obs(1200.0, "cvm_inf_mensal"),
                "passivo_total": _obs(200.0, "cvm_inf_mensal"),
                "obrigacoes_cri": _obs(150.0, "cvm_inf_mensal"),
                "caixa_tvm": _obs(50.0, "cvm_inf_mensal"),
                "valor_patrimonial_cota": _obs(100.0, "cvm_inf_mensal"),
            },
        },
        {
            "fonte": "ri_pdf",
            "campos": {
                "valor_patrimonial_cota": _obs(99.0, "ri_pdf"),  # perde p/ CVM
                "vacancia_fisica_pct": _obs(4.5, "ri_pdf", estado="revisao_necessaria"),
                "resultado_caixa_cota": _obs(1.2, "ri_pdf"),
                "rendimento_distribuido_cota": _obs(1.0, "ri_pdf"),
                "qtd_ativos": _obs(10, "ri_pdf", estado="rejeitado"),  # ignorado
            },
        },
    ]

    snap = build_snapshot("BTLG11", "2026-11", monthly)
    assert snap["valor_patrimonial_cota"] == 100.0
    assert snap["fontes_por_campo"]["valor_patrimonial_cota"] == "cvm_inf_mensal"
    assert snap["vacancia_fisica_pct"] == 4.5
    assert snap["campos_revisao_necessaria"] == ["vacancia_fisica_pct"]
    assert snap["qtd_ativos"] is None
    assert snap["preco"] is None  # nunca vira 0.0
    assert snap["passivo_sobre_ativo_pct"] == round((200.0 / 1200.0) * 100.0, 4)
    assert snap["alavancagem_liquida_pl_pct"] == 10.0
    assert snap["cobertura_caixa_pct"] == 120.0
    assert snap["origem_projecao"] == "pipeline_fiis_v1"


def test_derivados_permanecem_none_sem_todos_operandos():
    monthly = [
        {
            "fonte": "cvm_inf_mensal",
            "campos": {
                "patrimonio_liquido": _obs(1000.0, "cvm_inf_mensal"),
                "passivo_total": _obs(200.0, "cvm_inf_mensal"),
            },
        }
    ]
    snap = build_snapshot("ALZR11", "2026-11", monthly)
    assert snap["ativo_total"] is None
    assert snap["passivo_sobre_ativo_pct"] is None
    assert snap["alavancagem_liquida_pl_pct"] is None
    assert snap["cobertura_caixa_pct"] is None


def test_pvp_derivado_com_preco_e_valor_patrimonial_da_mesma_competencia():
    monthly = [
        {
            "fonte": "cvm_inf_mensal",
            "campos": {
                "valor_patrimonial_cota": _obs(100.0, "cvm_inf_mensal"),
            },
        },
        {
            "fonte": "brapi",
            "campos": {
                "preco": _obs(90.0, "brapi"),
            },
        },
    ]

    snapshot = build_snapshot("BTLG11", "2026-11", monthly)

    assert snapshot["p_vp"] == 0.9
    assert snapshot["fontes_por_campo"]["p_vp"] == (
        "derivado:brapi+cvm_inf_mensal"
    )


def test_categoria_segmento_persistidos_e_alavancagem_liquida_limitada_a_zero():
    monthly = [
        {
            "fonte": "cvm_inf_mensal",
            "campos": {
                "patrimonio_liquido": _obs(1000.0, "cvm_inf_mensal"),
                "ativo_total": _obs(1200.0, "cvm_inf_mensal"),
                "passivo_total": _obs(200.0, "cvm_inf_mensal"),
                "obrigacoes_cri": _obs(50.0, "cvm_inf_mensal"),
                "caixa_tvm": _obs(150.0, "cvm_inf_mensal"),
            },
        }
    ]

    snap = build_snapshot(
        "MXRF11",
        "2026-11",
        monthly,
        categoria="Papel",
        segmento="Logística",
    )

    assert snap["categoria"] == "papel"
    assert snap["segmento"] == "Logística"
    assert snap["alavancagem_liquida_pl_pct"] == 0.0
    assert snap["passivo_sobre_ativo_pct"] == round((200.0 / 1200.0) * 100.0, 4)

    sem_categoria = build_snapshot("MXRF11", "2026-11", monthly)
    assert sem_categoria["categoria"] is None
    assert sem_categoria["segmento"] is None


def test_pvp_nao_sobrescreve_fonte_nao_qualificada_ou_nav_nao_cvm():
    monthly = [
        {
            "fonte": "cvm_inf_mensal",
            "campos": {
                "valor_patrimonial_cota": _obs(100.0, "cvm_inf_mensal"),
            },
        },
        {
            "fonte": "yahoo",
            "campos": {"preco": _obs(90.0, "yahoo")},
        },
    ]

    snapshot = build_snapshot(
        "BTLG11", "2026-11", monthly, market_providers=("brapi", "bolsai")
    )
    assert snapshot["p_vp"] is None

    monthly[1] = {
        "fonte": "brapi",
        "campos": {"preco": _obs(90.0, "brapi")},
    }
    monthly[0] = {
        "fonte": "ri_pdf",
        "campos": {"valor_patrimonial_cota": _obs(100.0, "ri_pdf")},
    }
    snapshot = build_snapshot(
        "BTLG11", "2026-11", monthly, market_providers=("brapi", "bolsai")
    )
    assert snapshot["p_vp"] is None
