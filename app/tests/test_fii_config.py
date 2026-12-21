"""Testes de configuração do pipeline de FIIs."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.fii.config import (
    DEFAULT_CVM_INF_MENSAL_URL_TEMPLATE,
    DEFAULT_FUNDOSNET_URL,
    FiiConfigurationError,
    fii_collection_name,
    load_fii_settings,
)


def test_defaults_seguros_sem_adc():
    settings = load_fii_settings(env={}, resolve_adc_project=False)
    assert settings.pilot_tickers == (
        "BTLG11",
        "HGLG11",
        "XPML11",
        "KNRI11",
        "TRXF11",
        "MXRF11",
    )
    assert settings.universe_source == "piloto"
    assert settings.market_providers == ("brapi", "bolsai")
    assert settings.bolsai_api_key == ""
    assert settings.cvm_cadastro_url == ""
    assert settings.cvm_inf_mensal_url == DEFAULT_CVM_INF_MENSAL_URL_TEMPLATE.format(
        year=datetime.now(timezone.utc).year
    )
    assert settings.fundosnet_url == DEFAULT_FUNDOSNET_URL
    assert settings.max_reports_per_ticker == 1
    assert settings.history_months == 12
    assert settings.runner_backend == "thread"
    assert settings.store_full_text is False
    assert settings.google_cloud_project == ""


def test_fontes_publicas_podem_ser_sobrepostas_ou_desativadas():
    settings = load_fii_settings(
        env={
            "FII_CVM_INF_MENSAL_URL": "https://example.test/inf_mensal.zip",
            "FII_FUNDOSNET_URL": "off",
        },
        resolve_adc_project=False,
    )
    assert settings.cvm_inf_mensal_url == "https://example.test/inf_mensal.zip"
    assert settings.fundosnet_url == ""


def test_provedores_de_mercado_podem_ser_desativados_e_chave_nao_aparece_no_repr():
    settings = load_fii_settings(
        env={
            "FII_MARKET_PROVIDERS": "off",
            "FII_BOLSAI_API_KEY": "SEGREDO_NAO_EXIBIR",
        },
        resolve_adc_project=False,
    )
    assert settings.market_providers == ()
    assert settings.bolsai_api_key == "SEGREDO_NAO_EXIBIR"
    assert "SEGREDO_NAO_EXIBIR" not in repr(settings)


def test_prefixo_colecao_fallback_legado():
    s1 = load_fii_settings(
        env={"FII_FIRESTORE_PREFIX": "fii_", "FIRESTORE_PREFIX": "old_"},
        resolve_adc_project=False,
    )
    assert fii_collection_name(s1, "fiis") == "fii_fiis"

    s2 = load_fii_settings(env={"FIRESTORE_PREFIX": "dev_"}, resolve_adc_project=False)
    assert fii_collection_name(s2, "fii_snapshots") == "dev_fii_snapshots"


def test_rejeita_provedor_desconhecido():
    with pytest.raises(FiiConfigurationError):
        load_fii_settings(env={"FII_MARKET_PROVIDERS": "brapi,inexistente"}, resolve_adc_project=False)
    with pytest.raises(FiiConfigurationError):
        load_fii_settings(env={"FII_MARKET_PROVIDERS": "yahoo"}, resolve_adc_project=False)


def test_rejeita_cloud_run_job_sem_nome_ou_regiao():
    with pytest.raises(FiiConfigurationError):
        load_fii_settings(
            env={"FII_RUNNER_BACKEND": "cloud_run_job"},
            resolve_adc_project=False,
        )
    ok = load_fii_settings(
        env={
            "FII_RUNNER_BACKEND": "cloud_run_job",
            "FII_CLOUD_RUN_JOB_NAME": "bazin-fii-ingest",
            "FII_CLOUD_RUN_REGION": "us-central1",
        },
        resolve_adc_project=False,
    )
    assert ok.cloud_run_job_name == "bazin-fii-ingest"


@pytest.mark.parametrize(
    "env",
    [
        {"FII_UNIVERSE_SOURCE": "invalido"},
        {"FII_RUNNER_BACKEND": "cron"},
        {"FII_MAX_REPORTS_PER_TICKER": "0"},
        {"FII_MAX_REPORTS_PER_TICKER": "13"},
        {"FII_HISTORY_MONTHS": "61"},
        {"FII_MAX_PDF_MB": "51"},
        {"FII_WORKERS": "5"},
        {"FII_BATCH_SIZE": "0"},
        {"FII_HTTP_TIMEOUT_SECONDS": "0"},
        {"FII_RATE_LIMIT_RPS": "-1"},
        {"FII_MAX_RETRIES": "-1"},
        {"FII_RUN_TIMEOUT_SECONDS": "30"},
        {"FII_RUN_TIMEOUT_SECONDS": "900", "FII_STALE_RUN_SECONDS": "900"},
        {"FII_PILOT_TICKERS": "INVALIDO!"},
        {"FII_MAX_PDF_MB": "abc"},
        {"FII_RATE_LIMIT_RPS": "abc"},
    ],
)
def test_validacoes_rejeitam_valores_invalidos(env):
    with pytest.raises(FiiConfigurationError):
        load_fii_settings(env=env, resolve_adc_project=False)


def test_batch_size_acima_500_reduzido(caplog):
    settings = load_fii_settings(env={"FII_BATCH_SIZE": "900"}, resolve_adc_project=False)
    assert settings.batch_size == 500
    assert any("fii_batch_size_ajustado" in rec.message for rec in caplog.records)
