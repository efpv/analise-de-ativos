"""Testes de idempotência, conflitos, proteção manual, lock e fallback de índice."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.tests.fii_fakes import FakeFiiFirestoreClient
from src.fii.config import load_fii_settings
from src.fii.repository import (
    FiiRepository,
    LockAlreadyHeldError,
    make_indicator_doc_id,
    merge_monthly_fields,
)


def _obs(valor, estado="extraido_auto"):
    return {
        "valor": valor,
        "valor_reportado": str(valor),
        "unidade": "BRL",
        "competencia": "2026-11",
        "fonte": "cvm_inf_mensal",
        "coletado_em": "2026-12-19T12:00:00+00:00",
        "metodologia": None,
        "pagina": None,
        "trecho_evidencia": None,
        "metodo_extracao": "cvm_csv",
        "confianca": 1.0,
        "estado_validacao": estado,
        "inputs_derivacao": None,
    }


def test_merge_detecta_conflito_sem_sobrescrever_e_protege_manual():
    assert make_indicator_doc_id("BTLG11", "2026-11", "cvm-inf mensal") == "BTLG11_2026_11_cvm_inf_mensal"

    existing = {
        "campos": {
            "patrimonio_liquido": _obs(1000.0),
            "ativo_total": _obs(2000.0, estado="validado_manual"),
        },
        "conflitos": [],
    }
    incoming = {
        "patrimonio_liquido": _obs(1050.0),  # +5% -> conflito
        "ativo_total": _obs(2500.0),  # manual protegido
    }
    merged, conflicts, new_count = merge_monthly_fields(
        existing, incoming, fonte="cvm_inf_mensal", detectado_em="2026-12-19T13:00:00+00:00"
    )
    assert new_count == 2
    assert len(conflicts) == 2
    assert merged["patrimonio_liquido"]["valor"] == 1000.0
    assert merged["patrimonio_liquido"]["estado_validacao"] == "revisao_necessaria"
    assert merged["ativo_total"]["valor"] == 2000.0
    assert merged["ativo_total"]["estado_validacao"] == "validado_manual"


def test_lock_ativo_bloqueia_e_expirado_assume():
    settings = load_fii_settings(env={"FII_STALE_RUN_SECONDS": "1200"}, resolve_adc_project=False)
    fake = FakeFiiFirestoreClient()
    repo = FiiRepository(settings, client=fake)
    t0 = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)

    assert repo.acquire_lock("run-1", now=t0) is False
    with pytest.raises(LockAlreadyHeldError) as exc:
        repo.acquire_lock("run-2", now=t0 + timedelta(seconds=60))
    assert exc.value.active_run_id == "run-1"

    # Após expirar, novo run assume o lock.
    assert repo.acquire_lock("run-2", now=t0 + timedelta(seconds=1300)) is True
    repo.release_lock("run-2", now=t0 + timedelta(seconds=1310))
    assert repo.get_execution("lock")["status"] == "livre"


def test_fallback_indice_ausente_em_list_indicadores():
    settings = load_fii_settings(env={}, resolve_adc_project=False)
    fake = FakeFiiFirestoreClient(
        {
            "fii_indicadores_mensais/BTLG11_2026_10_cvm_inf_mensal": {
                "ticker": "BTLG11",
                "competencia": "2026-10",
                "fonte": "cvm_inf_mensal",
            },
            "fii_indicadores_mensais/BTLG11_2026_11_cvm_inf_mensal": {
                "ticker": "BTLG11",
                "competencia": "2026-11",
                "fonte": "cvm_inf_mensal",
            },
        }
    )
    fake.fail_order_paths.add("fii_indicadores_mensais")
    repo = FiiRepository(settings, client=fake)
    rows = repo.list_indicadores("BTLG11")
    assert [r["competencia"] for r in rows] == ["2026-11", "2026-10"]
