"""Configuração do pipeline de FIIs, sem estado global.

Segue o mesmo padrão de ``src/config.py``: cada chamada a
:func:`load_fii_settings` lê o ambiente (ou ``env`` injetado) e devolve um
:class:`FiiSettings` imutável. Resolução de projeto via ADC é opcional e
nunca acontece em ``dry_run`` nem no caminho de leitura da API.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal, Mapping

from src.transformers.ticker import normalize_ticker

logger = logging.getLogger(__name__)

UniverseSource = Literal["piloto", "cvm", "catalogo", "arquivo"]
RunnerBackend = Literal["thread", "cloud_run_job"]

DEFAULT_PILOT_TICKERS = "BTLG11,HGLG11,XPML11,KNRI11,TRXF11,MXRF11"
DEFAULT_CVM_INF_MENSAL_URL_TEMPLATE = (
    "https://dados.cvm.gov.br/dados/FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_{year}.zip"
)
DEFAULT_FUNDOSNET_URL = (
    "https://fnet.bmfbovespa.com.br/fnet/publico/pesquisarGerenciadorDocumentosDados"
)
DEFAULT_MARKET_PROVIDERS = "brapi,bolsai"
ALLOWED_UNIVERSE_SOURCES = frozenset({"piloto", "cvm", "catalogo", "arquivo"})
ALLOWED_RUNNER_BACKENDS = frozenset({"thread", "cloud_run_job"})
ALLOWED_MARKET_PROVIDERS = frozenset({"brapi", "bolsai"})
_TRUE_VALUES = frozenset({"true", "1", "yes"})


class FiiConfigurationError(ValueError):
    """Configuração inválida; a CLI converte em exit code 2."""


@dataclass(frozen=True)
class FiiSettings:
    pilot_tickers: tuple[str, ...]
    universe_source: UniverseSource
    tickers_file: str
    catalog_path: str
    official_urls_file: str
    cvm_cadastro_url: str
    cvm_inf_mensal_url: str
    fundosnet_url: str
    market_providers: tuple[str, ...]
    max_reports_per_ticker: int
    max_downloads_per_run: int
    history_months: int
    max_pdf_mb: int
    http_timeout_seconds: float
    rate_limit_rps: float
    max_retries: int
    max_retry_after_seconds: float
    retry_backoff: float
    workers: int
    batch_size: int
    run_timeout_seconds: int
    stale_run_seconds: int
    google_cloud_project: str
    firestore_database: str
    collection_prefix: str
    bolsai_api_key: str = field(repr=False)
    operator_token: str
    runner_backend: RunnerBackend
    cloud_run_job_name: str
    cloud_run_region: str
    store_full_text: bool


def _as_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in _TRUE_VALUES


def _as_int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = env.get(key)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(str(raw).strip())
    except ValueError as exc:
        raise FiiConfigurationError(f"{key} deve ser um número inteiro.") from exc


def _as_float(env: Mapping[str, str], key: str, default: float) -> float:
    raw = env.get(key)
    if raw is None or not str(raw).strip():
        return default
    try:
        return float(str(raw).strip())
    except ValueError as exc:
        raise FiiConfigurationError(f"{key} deve ser um número.") from exc


def _check_int_range(key: str, value: int, minimum: int, maximum: int | None = None) -> int:
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is not None:
            raise FiiConfigurationError(f"{key} deve estar entre {minimum} e {maximum}.")
        raise FiiConfigurationError(f"{key} deve ser maior ou igual a {minimum}.")
    return value


def _check_positive_float(key: str, value: float) -> float:
    if value <= 0:
        raise FiiConfigurationError(f"{key} deve ser maior que zero.")
    return value


def _parse_ticker_csv(value: str) -> tuple[str, ...]:
    tickers: list[str] = []
    seen: set[str] = set()
    for item in value.split(","):
        text = item.strip()
        if not text:
            continue
        try:
            normalized = normalize_ticker(text)
        except ValueError as exc:
            raise FiiConfigurationError(str(exc)) from exc
        if normalized not in seen:
            seen.add(normalized)
            tickers.append(normalized)
    return tuple(tickers)


def _parse_market_providers(raw: str) -> tuple[str, ...]:
    if raw.strip().lower() in {"off", "disabled"}:
        return ()
    if not raw.strip():
        return ()
    providers: list[str] = []
    seen: set[str] = set()
    for item in raw.split(","):
        name = item.strip().lower()
        if not name:
            continue
        if name not in ALLOWED_MARKET_PROVIDERS:
            raise FiiConfigurationError(f"Provedor de mercado inválido: {name}.")
        if name not in seen:
            seen.add(name)
            providers.append(name)
    return tuple(providers)


def _source_url(env: Mapping[str, str], key: str, default: str) -> str:
    value = (env.get(key) or "").strip()
    if value.lower() in {"off", "disabled"}:
        return ""
    return value or default


def _resolve_project(env: Mapping[str, str], resolve_adc_project: bool) -> str:
    project = (env.get("GOOGLE_CLOUD_PROJECT") or "").strip() or (
        env.get("FIRESTORE_PROJECT") or ""
    ).strip()
    if project:
        return project
    if not resolve_adc_project:
        return ""
    try:
        import google.auth

        _, default_project = google.auth.default()
    except Exception as exc:  # credenciais ausentes ou inválidas
        raise FiiConfigurationError(
            "Projeto Google Cloud não configurado e ADC indisponível."
        ) from exc
    return default_project or ""


def load_fii_settings(
    *,
    env: Mapping[str, str] | None = None,
    resolve_adc_project: bool = True,
) -> FiiSettings:
    """Carrega e valida as configurações do pipeline de FIIs."""
    source = dict(env if env is not None else os.environ)

    pilot_raw = (source.get("FII_PILOT_TICKERS") or "").strip() or DEFAULT_PILOT_TICKERS
    pilot_tickers = _parse_ticker_csv(pilot_raw)
    if not pilot_tickers:
        raise FiiConfigurationError("FII_PILOT_TICKERS não pode estar vazio.")

    universe_source = (source.get("FII_UNIVERSE_SOURCE") or "piloto").strip().lower()
    if universe_source not in ALLOWED_UNIVERSE_SOURCES:
        raise FiiConfigurationError(f"FII_UNIVERSE_SOURCE inválido: {universe_source}.")

    runner_backend = (source.get("FII_RUNNER_BACKEND") or "thread").strip().lower()
    if runner_backend not in ALLOWED_RUNNER_BACKENDS:
        raise FiiConfigurationError(f"FII_RUNNER_BACKEND inválido: {runner_backend}.")

    cloud_run_job_name = (source.get("FII_CLOUD_RUN_JOB_NAME") or "").strip()
    cloud_run_region = (source.get("FII_CLOUD_RUN_REGION") or "").strip()
    if runner_backend == "cloud_run_job" and (not cloud_run_job_name or not cloud_run_region):
        raise FiiConfigurationError(
            "FII_CLOUD_RUN_JOB_NAME e FII_CLOUD_RUN_REGION são obrigatórios quando "
            "FII_RUNNER_BACKEND=cloud_run_job."
        )

    market_providers = _parse_market_providers(
        source.get("FII_MARKET_PROVIDERS", DEFAULT_MARKET_PROVIDERS) or ""
    )

    max_reports_per_ticker = _check_int_range(
        "FII_MAX_REPORTS_PER_TICKER",
        _as_int(source, "FII_MAX_REPORTS_PER_TICKER", 1),
        1,
        12,
    )
    max_downloads_per_run = _check_int_range(
        "FII_MAX_DOWNLOADS_PER_RUN",
        _as_int(source, "FII_MAX_DOWNLOADS_PER_RUN", 20),
        1,
        200,
    )
    history_months = _check_int_range(
        "FII_HISTORY_MONTHS",
        _as_int(source, "FII_HISTORY_MONTHS", 12),
        1,
        60,
    )
    max_pdf_mb = _check_int_range(
        "FII_MAX_PDF_MB",
        _as_int(source, "FII_MAX_PDF_MB", 25),
        1,
        50,
    )
    http_timeout_seconds = _check_positive_float(
        "FII_HTTP_TIMEOUT_SECONDS", _as_float(source, "FII_HTTP_TIMEOUT_SECONDS", 15.0)
    )
    rate_limit_rps = _check_positive_float(
        "FII_RATE_LIMIT_RPS", _as_float(source, "FII_RATE_LIMIT_RPS", 0.5)
    )
    max_retries = _check_int_range(
        "FII_MAX_RETRIES", _as_int(source, "FII_MAX_RETRIES", 3), 0
    )
    max_retry_after_seconds = _check_positive_float(
        "FII_MAX_RETRY_AFTER_SECONDS",
        _as_float(source, "FII_MAX_RETRY_AFTER_SECONDS", 60.0),
    )
    retry_backoff = _check_positive_float(
        "FII_RETRY_BACKOFF", _as_float(source, "FII_RETRY_BACKOFF", 1.5)
    )
    workers = _check_int_range("FII_WORKERS", _as_int(source, "FII_WORKERS", 2), 1, 4)

    batch_size = _as_int(source, "FII_BATCH_SIZE", 500)
    if batch_size < 1:
        raise FiiConfigurationError("FII_BATCH_SIZE deve ser pelo menos 1.")
    if batch_size > 500:
        batch_size = 500
        logger.warning("fii_batch_size_ajustado", extra={"batch_size": 500})

    run_timeout_seconds = _check_int_range(
        "FII_RUN_TIMEOUT_SECONDS",
        _as_int(source, "FII_RUN_TIMEOUT_SECONDS", 900),
        60,
        3600,
    )
    stale_run_seconds = _as_int(source, "FII_STALE_RUN_SECONDS", 1200)
    if stale_run_seconds <= run_timeout_seconds:
        raise FiiConfigurationError(
            "FII_STALE_RUN_SECONDS deve ser maior que FII_RUN_TIMEOUT_SECONDS."
        )

    collection_prefix = (
        (source.get("FII_FIRESTORE_PREFIX") or "").strip()
        or (source.get("FIRESTORE_PREFIX") or "").strip()
    )
    current_year = datetime.now(timezone.utc).year

    return FiiSettings(
        pilot_tickers=pilot_tickers,
        universe_source=universe_source,  # type: ignore[arg-type]
        tickers_file=(source.get("FII_TICKERS_FILE") or "").strip(),
        catalog_path=(source.get("FII_CATALOG_PATH") or "data/ativos_b3.json").strip()
        or "data/ativos_b3.json",
        official_urls_file=(source.get("FII_OFFICIAL_URLS_FILE") or "").strip(),
        cvm_cadastro_url=(source.get("FII_CVM_CADASTRO_URL") or "").strip(),
        cvm_inf_mensal_url=_source_url(
            source,
            "FII_CVM_INF_MENSAL_URL",
            DEFAULT_CVM_INF_MENSAL_URL_TEMPLATE.format(year=current_year),
        ),
        fundosnet_url=_source_url(source, "FII_FUNDOSNET_URL", DEFAULT_FUNDOSNET_URL),
        market_providers=market_providers,
        max_reports_per_ticker=max_reports_per_ticker,
        max_downloads_per_run=max_downloads_per_run,
        history_months=history_months,
        max_pdf_mb=max_pdf_mb,
        http_timeout_seconds=http_timeout_seconds,
        rate_limit_rps=rate_limit_rps,
        max_retries=max_retries,
        max_retry_after_seconds=max_retry_after_seconds,
        retry_backoff=retry_backoff,
        workers=workers,
        batch_size=batch_size,
        run_timeout_seconds=run_timeout_seconds,
        stale_run_seconds=stale_run_seconds,
        google_cloud_project=_resolve_project(source, resolve_adc_project),
        firestore_database=(source.get("FIRESTORE_DATABASE") or "(default)").strip()
        or "(default)",
        collection_prefix=collection_prefix,
        bolsai_api_key=(source.get("FII_BOLSAI_API_KEY") or "").strip(),
        operator_token=(source.get("FII_OPERATOR_TOKEN") or "").strip(),
        runner_backend=runner_backend,  # type: ignore[arg-type]
        cloud_run_job_name=cloud_run_job_name,
        cloud_run_region=cloud_run_region,
        store_full_text=_as_bool(source.get("FII_STORE_FULL_TEXT")),
    )


def fii_collection_name(settings: FiiSettings, name: str) -> str:
    """Aplica o prefixo efetivo ao nome da coleção de FIIs."""
    return f"{settings.collection_prefix}{name}"
