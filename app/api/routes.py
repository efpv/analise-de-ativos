from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import hmac
import logging
from pathlib import Path
import re
import secrets
from typing import Any, Literal

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from google.api_core.exceptions import GoogleAPICallError
from google.auth.exceptions import DefaultCredentialsError

from app.core.config import settings
from app.repositories.valuation_repository import ValuationRepository
from app.models.bank_screening import BankScreeningItem
from app.models.company_screening import CompanyScreeningItem, CompanyScreeningSnapshot
from app.models.valuation import DividendPeriod, Valuation
from app.schemas.bank_screening import (
    BankFilters,
    BankHighlight,
    BankHighlights,
    BankScreeningItemResponse,
    BankScreeningResponse,
    ScoreDetail,
)
from app.schemas.cash_yield import (
    AnaliseResponse, CashYieldItem, CashYieldResponse, CriterioResponse, NoticiasResponse, PrecoTetoResponse,
    YearYieldResponse,
)
from app.schemas.company_screening import (
    CompanyBestScore,
    CompanyExportFormat,
    CompanyFacets,
    CompanyFilters,
    CompanyScoreDetail,
    CompanyScreeningItemResponse,
    CompanyScreeningResponse,
    CompanySortField,
    CompanySummary,
    SortDirection,
)
from app.schemas.fii_analysis import (
    FiiAnalysisItemResponse,
    FiiAnalysisResponse,
    FiiFilters,
    FiiLegacyFilter,
    FiiLeverageFilter,
    FiiMetricResponse,
    FiiPreferencesRequest,
    FiiPreferencesResponse,
    FiiPreset,
    FiiPresetsResponse,
    FiiSegmentFilter,
    FiiSourceHealthResponse,
)
from app.schemas.fiis import (
    FiiCadastroResponse,
    FiiDetailResponse,
    FiiExecutionResponse,
    FiiIndicadorResponse,
    FiiIndicadoresResponse,
    FiiListResponse,
    FiiRefreshAcceptedResponse,
    FiiRefreshRequest,
    FiiRelatoriosResponse,
    FiiReportResponse,
    FiiSnapshotResponse,
)
from app.schemas.fii_triage import (
    FiiSnapshotUpsertRequest,
    FiiTriageHistoricoResponse,
    FiiTriageItem,
    FiiTriageResponse,
)
from app.schemas.fii_auth import FiiAuthLoginRequest, FiiAuthSetupRequest
from app.schemas.market import MarketDataResponse
from app.schemas.valuation import (
    ComparisonResponse,
    DividendHistory,
    DividendPaymentResponse,
    DividendSummary,
    ProfilePrices,
    RankingResponse,
    ValuationResponse,
)
from app.services.bank_screening_service import (
    PESOS as BANK_SCORE_WEIGHTS,
    BankScreeningService,
    pilot_bank_tickers,
    rank_items as rank_bank_items,
)
from app.services.bazin_analysis import analyze
from app.services.cash_yield_service import CashYieldService
from app.services.company_screening_export import export_csv, export_pdf, export_xlsx
from app.services.company_screening_metrics import (
    PESOS as COMPANY_SCORE_WEIGHTS,
    pilot_company_tickers,
    rank_items as rank_company_items,
)
from app.services.company_screening_service import CompanyScreeningService
from app.services.fii_analysis_service import (
    DISCLAIMER as FII_DISCLAIMER,
    FiiAnalysisService,
    build_avisos,
    evaluate_items,
    presets as fii_presets,
    preset_definition,
)
from app.services.fii_refresh_service import (
    FiiInvalidOperatorTokenError,
    FiiOperatorTokenNotConfiguredError,
    FiiRefreshService,
    RefreshAlreadyRunningError,
    RefreshTriggerError,
    extract_operator_token,
)
from app.services.fii_auth_service import (
    FiiAuthAlreadyInitializedError,
    FiiAuthService,
    FiiInvalidCredentialsError,
    SESSION_MAX_AGE_SECONDS,
)
from app.services.fii_triage_service import (
    build_manual_snapshot,
    build_triage,
    filter_triage,
    latest_by_ticker,
)
from app.services.news_service import HOME_CATEGORIES, NewsService
from app.services.ticker_service import TickerService
from app.services.sector_peer_service import SectorPeerService
from app.services.valuation_service import ValuationService
from src.config import ConfigurationError, load_settings, pilot_tickers
from src.fii.config import FiiConfigurationError, load_fii_settings
from src.fii.repository import FiiRepository, make_snapshot_doc_id
from src.repositories import market_repository
from src.transformers.ticker import normalize_ticker
from src.utils.dates import today_b3

router = APIRouter()
logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="app/templates")
repository = ValuationRepository()
ticker_service = TickerService()
valuation_service = ValuationService()
sector_peer_service = SectorPeerService()
cash_yield_service = CashYieldService(ticker_service)
bank_screening_service = BankScreeningService(ticker_service)
company_screening_service = CompanyScreeningService(ticker_service)
fii_analysis_service = FiiAnalysisService()
fii_refresh_service = FiiRefreshService()
fii_auth_service = FiiAuthService(
    repository_factory=lambda: FiiRepository(
        load_fii_settings(resolve_adc_project=False)
    )
)
news_service = NewsService()
CASH_YIELD_LIMIT = 30
RANKING_TICKERS = ("BBAS3", "BBSE3", "ITSA4", "PETR4", "TAEE11", "CMIG4", "TRPL4", "SAPR4")
_FII_SESSION_COOKIE = "fii_session"
_FII_CSRF_COOKIE = "fii_csrf"
_FII_AUTH_UNAVAILABLE = "Autenticação indisponível no momento."


def _secure_cookie(request: Request) -> bool:
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip()
    return request.url.scheme == "https" or forwarded_proto == "https"


def _set_csrf_cookie(response: Response, request: Request, csrf_token: str) -> None:
    response.set_cookie(
        _FII_CSRF_COOKIE,
        csrf_token,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        secure=_secure_cookie(request),
        samesite="strict",
        path="/",
    )


def _set_session_cookie(response: Response, request: Request, session: str) -> None:
    response.set_cookie(
        _FII_SESSION_COOKIE,
        session,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        secure=_secure_cookie(request),
        samesite="lax",
        path="/",
    )


def _verify_csrf(request: Request) -> None:
    cookie = request.cookies.get(_FII_CSRF_COOKIE, "")
    header = request.headers.get("X-CSRF-Token", "")
    if not cookie or not header or not hmac.compare_digest(cookie, header):
        raise HTTPException(status_code=403, detail="Sessão inválida. Atualize a página e tente novamente.")


def _authenticated_fii_user(request: Request) -> str | None:
    try:
        return fii_auth_service.verify_session(request.cookies.get(_FII_SESSION_COOKIE))
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        logger.warning(
            "fii_autenticacao_falhou",
            extra={"erro_tipo": type(exc).__name__},
        )
        raise HTTPException(status_code=503, detail=_FII_AUTH_UNAVAILABLE) from exc
    except Exception as exc:
        logger.warning(
            "fii_autenticacao_falhou",
            extra={"erro_tipo": type(exc).__name__},
        )
        raise HTTPException(status_code=503, detail=_FII_AUTH_UNAVAILABLE) from exc


def _require_fii_auth(request: Request, *, allow_legacy_token: bool = True) -> bool:
    """Exige sessão de usuário; mantém token antigo como transição para clientes legados."""
    if _authenticated_fii_user(request):
        _verify_csrf(request)
        return True

    legacy_token = extract_operator_token(request.headers) if allow_legacy_token else None
    if allow_legacy_token:
        try:
            fii_refresh_service.verify_operator_token(legacy_token)
        except FiiOperatorTokenNotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=_FII_REFRESH_UNAVAILABLE) from exc
        except FiiInvalidOperatorTokenError as exc:
            raise HTTPException(
                status_code=401,
                detail="Token de operador inválido ou ausente.",
            ) from exc
        except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
            logger.warning(
                "fii_autenticacao_falhou",
                extra={"erro_tipo": type(exc).__name__},
            )
            raise HTTPException(status_code=503, detail=_FII_AUTH_UNAVAILABLE) from exc
        except Exception as exc:
            logger.warning(
                "fii_autenticacao_falhou",
                extra={"erro_tipo": type(exc).__name__},
            )
            raise HTTPException(status_code=503, detail=_FII_REFRESH_UNAVAILABLE) from exc
        return False
    raise HTTPException(status_code=401, detail="Autenticação necessária.")


@router.get("/api/v1/assets", response_class=FileResponse, include_in_schema=False)
def get_assets_catalog():
    return FileResponse(
        Path(__file__).resolve().parents[2] / "data" / "ativos_b3.json",
        media_type="application/json",
    )


def _calculate(
    ticker: str, taxa: float | None = None, periodo: DividendPeriod = "5anos"
) -> Valuation:
    asset = ticker_service.get_asset(ticker)
    return valuation_service.calculate(asset, taxa, periodo)


def _response(valuation: Valuation) -> ValuationResponse:
    sector, peers = sector_peer_service.get_peers(valuation.ticker)
    history = sorted(valuation.dividendos_historicos.items())
    annual = valuation.periodo != "ltm"
    growth = None
    if annual and len(history) > 1 and all(year in valuation.anos_registrados for year, _ in history) and all(
        previous_value > 0 and year == previous_year + 1
        for (previous_year, previous_value), (year, _) in zip(history, history[1:])
    ):
        growth = sum(
            (value / previous_value - 1) * 100
            for (_, previous_value), (_, value) in zip(history, history[1:])
        ) / (len(history) - 1)
    return ValuationResponse(
        ticker=valuation.ticker,
        empresa=valuation.empresa,
        preco_atual=round(valuation.preco_atual, 8),
        dividend_yield=round(valuation.dividend_yield, 4),
        dividendos_historicos=[
            DividendHistory(
                ano=ano, valor=round(valor, 8),
                situacao=(
                    "parcial" if not annual or ano == valuation.data_consulta.astimezone().year
                    else "sem_registro" if ano not in valuation.anos_registrados else "encerrado"
                ),
            )
            for ano, valor in history
        ],
        dividendos_medios=round(valuation.dividendos_medios, 8),
        taxa_bazin=valuation.taxa_bazin,
        preco_justo=round(valuation.preco_justo, 8),
        margem_seguranca=round(valuation.margem_seguranca, 4),
        status=valuation.status,
        fonte=valuation.fonte,
        data_consulta=valuation.data_consulta,
        avisos=list(valuation.avisos),
        setor=sector,
        ativos_comparaveis=peers,
        periodo=valuation.periodo,
        dividendos_ltm=round(valuation.dividendos_ltm, 8) if valuation.dividendos_ltm is not None else None,
        pagamentos_ltm=(
            [DividendPaymentResponse(data=item.data, valor=round(item.valor, 8)) for item in valuation.pagamentos_ltm]
            if valuation.pagamentos_ltm is not None else None
        ),
        ano_dividend_yield=valuation.ano_dividend_yield,
        dividendos_dividend_yield=round(valuation.dividendos_dividend_yield, 8),
        eventos_encontrados=valuation.eventos_encontrados,
        resumo_dividendos=DividendSummary(
            anos_analisados=len(history) if annual else None,
            maior_anual=round(max(value for _, value in history), 8) if annual and history else None,
            menor_anual=round(min(value for _, value in history), 8) if annual and history else None,
            crescimento_medio=round(growth, 4) if growth is not None else None,
        ),
        precos_perfil=ProfilePrices(
            agressivo=round(valuation.dividendos_medios / 0.06, 8),
            moderado=round(valuation.dividendos_medios / 0.08, 8),
            conservador=round(valuation.dividendos_medios / 0.10, 8),
        ),
    )


@router.get("/api/v1/valuation/{ticker}", response_model=ValuationResponse)
def get_valuation(
    ticker: str, taxa: float | None = Query(default=None, ge=0.001, le=1),
    periodo: DividendPeriod = Query(default="5anos"),
):
    try:
        valuation = _calculate(ticker, taxa, periodo)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    repository.add(valuation.ticker, valuation.preco_atual, valuation.preco_justo)
    return _response(valuation)


@router.get("/api/v1/ranking", response_model=RankingResponse)
def get_ranking(
    ordem: Literal["potencial", "dy", "classificacao"] = Query(default="potencial"),
    taxa: float | None = Query(default=None, ge=0.001, le=1),
    periodo: DividendPeriod = Query(default="5anos"),
):
    if not settings.ranking_enabled:
        raise HTTPException(status_code=503, detail="O ranking está temporariamente desativado para reduzir consultas.")

    results: list[Valuation] = []
    warnings: list[str] = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {ticker: executor.submit(_calculate, ticker, taxa, periodo) for ticker in RANKING_TICKERS}
        for ticker, future in futures.items():
            try:
                results.append(future.result())
            except (LookupError, ValueError) as exc:
                warnings.append(f"{ticker}: {exc}")

    classifications = {
        "Muito Barata": 0,
        "Barata": 1,
        "Justa": 2,
        "Cara": 3,
        "Muito Cara": 4,
    }
    if ordem == "dy":
        results.sort(key=lambda item: item.dividend_yield, reverse=True)
    elif ordem == "classificacao":
        results.sort(key=lambda item: (classifications[item.status], -item.margem_seguranca))
    else:
        results.sort(key=lambda item: item.margem_seguranca, reverse=True)

    return RankingResponse(
        itens=[_response(item) for item in results],
        ordem=ordem,
        avisos=warnings,
    )


def _cash_yield_preco_teto(item) -> float:
    """Preço-teto Bazin: média do DPA dos três anos fechados dividida pela taxa configurada."""
    if not item.anos or settings.bazin_rate <= 0:
        return 0.0
    return round(sum(year.dividendos for year in item.anos) / len(item.anos) / settings.bazin_rate, 8)


def _cash_yield_response() -> CashYieldResponse:
    running, processed, total, snapshot = cash_yield_service.status()
    items = [
        CashYieldItem(
            posicao=position, ticker=item.ticker, empresa=item.empresa,
            preco_atual=round(item.preco_atual, 8), preco_teto=_cash_yield_preco_teto(item),
            y1=round(item.y1, 4),
            y1_minimo=round(item.y1_minimo, 4),
            anos=[
                YearYieldResponse(ano=year.ano, dividendos=round(year.dividendos, 8), y1=round(year.y1, 4))
                for year in item.anos
            ],
            fonte=item.fonte, veredito=item.veredito, alertas=list(item.alertas),
            criterios=[CriterioResponse(**vars(criterion)) for criterion in item.criterios],
        )
        for position, item in enumerate(snapshot.candidatos[:CASH_YIELD_LIMIT], start=1)
    ] if snapshot else []
    return CashYieldResponse(
        status="calculando" if running else "pronto" if snapshot else "vazio",
        processados=processed, total=total,
        atualizado_em=snapshot.atualizado_em if snapshot else None,
        total_analisados=snapshot.total_analisados if snapshot else None,
        total_qualificados=snapshot.total_qualificados if snapshot else None,
        total_reprovados_fundamentos=snapshot.total_reprovados_fundamentos if snapshot else None,
        itens=items,
        avisos=list(snapshot.avisos) if snapshot else [],
    )


@router.get("/api/v1/cash-yield", response_model=CashYieldResponse)
def get_cash_yield():
    return _cash_yield_response()


@router.get("/api/v1/cash-yield/{ticker}/analise", response_model=AnaliseResponse)
def get_cash_yield_analysis(ticker: str, taxa: float = Query(default=0.06, ge=0.001, le=1)):
    try:
        asset = cash_yield_service.with_fundamentals(ticker_service.get_asset(ticker))
        ltm = None
        try:
            ltm = valuation_service.calculate(asset, taxa, "ltm")
        except ValueError:
            pass
        average = valuation_service.calculate(asset, taxa, "3anos")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return analyze(asset, taxa, ltm, average)


@router.get("/api/v1/news", response_model=NoticiasResponse)
def get_news(categorias: list[str] = Query(default=list(HOME_CATEGORIES))):
    invalid = [category for category in categorias if category.casefold() not in {c.casefold() for c in HOME_CATEGORIES}]
    if invalid:
        raise HTTPException(status_code=400, detail=f"Categoria inválida: {invalid[0]}")
    return news_service.get_by_categories(categorias)


@router.post("/api/v1/cash-yield/refresh", response_model=CashYieldResponse, status_code=202)
def refresh_cash_yield(
    request: Request,
    escopo: Literal["catalogo", "piloto"] = Query(default="catalogo"),
):
    _require_fii_auth(request, allow_legacy_token=False)
    if escopo == "piloto":
        cash_yield_service.start(tickers=list(pilot_tickers()))
    else:
        cash_yield_service.start()
    return _cash_yield_response()


@router.get("/api/v1/comparison", response_model=ComparisonResponse)
def compare_assets(
    tickers: list[str] = Query(...),
    taxa: float | None = Query(default=None, ge=0.001, le=1),
    periodo: DividendPeriod = Query(default="5anos"),
):
    if not 1 <= len(tickers) <= 4:
        raise HTTPException(status_code=400, detail="Selecione entre 1 e 4 ativos para comparar.")

    try:
        normalized = [ticker_service.validate(ticker) for ticker in tickers]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if len(set(normalized)) != len(normalized):
        raise HTTPException(status_code=400, detail="Remova tickers duplicados da comparação.")

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(_calculate, ticker, taxa, periodo) for ticker in normalized]
        results: list[Valuation] = []
        warnings: list[str] = []
        for ticker, future in zip(normalized, futures):
            try:
                results.append(future.result())
            except LookupError as exc:
                warnings.append(f"{ticker}: {exc}")
            except ValueError as exc:
                warnings.append(f"{ticker}: {exc}")

    return ComparisonResponse(
        itens=[_response(item) for item in results],
        avisos=warnings,
    )


@router.get("/api/v1/market/{ticker}", response_model=MarketDataResponse)
def get_market_data(
    ticker: str,
    inicio: date | None = Query(default=None),
    fim: date | None = Query(default=None),
    incluir_cotacoes: bool = Query(default=True),
    incluir_proventos: bool = Query(default=True),
):
    try:
        ticker = ticker_service.validate(ticker)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        market_settings = load_settings(resolve_adc_project=False)
    except ConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail="Não foi possível consultar o histórico de mercado no momento.",
        ) from exc

    fim_efetivo = fim or today_b3()
    if inicio is None:
        try:
            inicio_efetivo = fim_efetivo.replace(year=fim_efetivo.year - market_settings.years)
        except ValueError:
            inicio_efetivo = fim_efetivo.replace(
                year=fim_efetivo.year - market_settings.years, day=28
            )
    else:
        inicio_efetivo = inicio

    if inicio_efetivo > fim_efetivo:
        raise HTTPException(
            status_code=400,
            detail="A data inicial não pode ser posterior à data final.",
        )
    if (fim_efetivo - inicio_efetivo).days > market_settings.max_range_days:
        raise HTTPException(
            status_code=400,
            detail=(
                "O intervalo máximo permitido é de "
                f"{market_settings.max_range_days} dias."
            ),
        )

    try:
        cotacoes = (
            market_repository.get_cotacoes(
                ticker,
                inicio_efetivo.isoformat(),
                fim_efetivo.isoformat(),
                settings=market_settings,
            )
            if incluir_cotacoes
            else []
        )
        proventos = (
            market_repository.get_proventos(
                ticker,
                inicio_efetivo.isoformat(),
                settings=market_settings,
            )
            if incluir_proventos
            else []
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (DefaultCredentialsError, GoogleAPICallError, OSError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Não foi possível consultar o histórico de mercado no momento.",
        ) from exc

    avisos: list[str] = []
    if incluir_cotacoes and not cotacoes:
        avisos.append("Nenhuma cotação encontrada para o período informado.")
    if incluir_proventos and not proventos:
        avisos.append("Nenhum provento encontrado para o período informado.")
    if (
        incluir_cotacoes
        and incluir_proventos
        and not cotacoes
        and not proventos
    ):
        avisos.append("Nenhum dado encontrado para o período informado.")
    if incluir_proventos and any(
        (item.get("fonte") or "").startswith("Yahoo") for item in proventos
    ):
        avisos.append(
            "Proventos obtidos do Yahoo Finance: data_com igual à data ex e "
            "data_pagamento indisponível."
        )

    return MarketDataResponse(
        ticker=ticker,
        inicio=inicio_efetivo.isoformat(),
        fim=fim_efetivo.isoformat(),
        cotacoes=cotacoes,
        proventos=proventos,
        avisos=list(dict.fromkeys(avisos)),
    )


@router.get("/metodologia", response_class=HTMLResponse)
def methodology_page(request: Request):
    return templates.TemplateResponse(
        request, "metodologia.html", {"ranking_enabled": settings.ranking_enabled}
    )


@router.get("/como-funciona", response_class=HTMLResponse)
def data_sources_page(request: Request):
    # Mantido como alias histórico da página de metodologia.
    return templates.TemplateResponse(
        request, "metodologia.html", {"ranking_enabled": settings.ranking_enabled}
    )


@router.get("/noticias", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(
        request,
        "home.html",
        {"ranking_enabled": settings.ranking_enabled, "news_categories": HOME_CATEGORIES},
    )


@router.get("/", response_class=HTMLResponse)
def home_page(request: Request):
    return templates.TemplateResponse(
        request, "company_screening.html", {"ranking_enabled": settings.ranking_enabled}
    )


@router.get("/calculadora", response_class=HTMLResponse)
def calculator_page(request: Request):
    return templates.TemplateResponse(
        request,
        "index.html",
        {"history": repository.recent(), "ranking_enabled": settings.ranking_enabled},
    )


@router.get("/ranking", response_class=HTMLResponse)
def ranking_page(request: Request):
    return templates.TemplateResponse(
        request,
        "index.html",
        {"history": repository.recent(), "ranking_enabled": settings.ranking_enabled},
    )


@router.get("/cash-yield", response_class=HTMLResponse)
def cash_yield_page(request: Request):
    return templates.TemplateResponse(
        request, "cash_yield.html", {"ranking_enabled": settings.ranking_enabled, "limit": CASH_YIELD_LIMIT}
    )


@router.post("/api/v1/auth/setup")
def setup_fii_owner(request: Request, payload: FiiAuthSetupRequest):
    _verify_csrf(request)
    password = payload.password.get_secret_value()
    if password != payload.password_confirmation.get_secret_value():
        raise HTTPException(status_code=422, detail="As senhas não coincidem.")
    try:
        session = fii_auth_service.create_account(payload.username, password)
    except FiiAuthAlreadyInitializedError as exc:
        raise HTTPException(status_code=409, detail="A conta já foi cadastrada.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        logger.warning(
            "fii_autenticacao_falhou",
            extra={"erro_tipo": type(exc).__name__},
        )
        raise HTTPException(status_code=503, detail=_FII_AUTH_UNAVAILABLE) from exc

    response = JSONResponse({"ok": True})
    _set_session_cookie(response, request, session)
    return response


@router.post("/api/v1/auth/login")
def login_fii_owner(request: Request, payload: FiiAuthLoginRequest):
    _verify_csrf(request)
    try:
        session = fii_auth_service.login(
            payload.username,
            payload.password.get_secret_value(),
        )
    except FiiInvalidCredentialsError as exc:
        raise HTTPException(status_code=401, detail="Usuário ou senha inválidos.") from exc
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        logger.warning(
            "fii_autenticacao_falhou",
            extra={"erro_tipo": type(exc).__name__},
        )
        raise HTTPException(status_code=503, detail=_FII_AUTH_UNAVAILABLE) from exc

    response = JSONResponse({"ok": True})
    _set_session_cookie(response, request, session)
    return response


@router.post("/api/v1/auth/logout")
def logout_fii_owner(request: Request):
    _require_fii_auth(request, allow_legacy_token=False)
    response = JSONResponse({"ok": True})
    response.delete_cookie(
        _FII_SESSION_COOKIE,
        path="/",
        secure=_secure_cookie(request),
        httponly=True,
        samesite="lax",
    )
    return response


@router.get("/gerarlista", response_class=HTMLResponse)
def cash_yield_update_page(request: Request):
    csrf_token = request.cookies.get(_FII_CSRF_COOKIE) or secrets.token_urlsafe(32)
    try:
        account_exists = fii_auth_service.has_account()
        username = (
            fii_auth_service.verify_session(request.cookies.get(_FII_SESSION_COOKIE))
            if account_exists
            else None
        )
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        logger.warning(
            "fii_autenticacao_falhou",
            extra={"erro_tipo": type(exc).__name__},
        )
        response = templates.TemplateResponse(
            request,
            "fii_auth.html",
            {
                "csrf_token": csrf_token,
                "setup_required": False,
                "auth_error": _FII_AUTH_UNAVAILABLE,
            },
            status_code=503,
        )
        _set_csrf_cookie(response, request, csrf_token)
        return response
    except Exception as exc:
        logger.warning(
            "fii_autenticacao_falhou",
            extra={"erro_tipo": type(exc).__name__},
        )
        response = templates.TemplateResponse(
            request,
            "fii_auth.html",
            {
                "csrf_token": csrf_token,
                "setup_required": False,
                "auth_error": _FII_AUTH_UNAVAILABLE,
            },
            status_code=503,
        )
        _set_csrf_cookie(response, request, csrf_token)
        return response

    if not username:
        response = templates.TemplateResponse(
            request,
            "fii_auth.html",
            {
                "csrf_token": csrf_token,
                "setup_required": not account_exists,
                "auth_error": None,
            },
        )
    else:
        response = templates.TemplateResponse(
            request,
            "cash_yield_update.html",
            {
                "ranking_enabled": settings.ranking_enabled,
                "csrf_token": csrf_token,
                "auth_username": username,
            },
        )
    _set_csrf_cookie(response, request, csrf_token)
    return response


def _bank_screening_filter(
    items: tuple[BankScreeningItem, ...] | list[BankScreeningItem],
    filtros: BankFilters,
) -> list[BankScreeningItem]:
    filtered: list[BankScreeningItem] = []
    for item in items:
        ind = item.indicadores
        if filtros.roe_min is not None and (ind.roe is None or ind.roe < filtros.roe_min):
            continue
        if filtros.p_vp_max is not None and (ind.p_vp is None or ind.p_vp > filtros.p_vp_max):
            continue
        if filtros.dy_min is not None and (ind.dy is None or ind.dy < filtros.dy_min):
            continue
        if filtros.cagr_min is not None and (ind.cagr_lucros is None or ind.cagr_lucros < filtros.cagr_min):
            continue
        if filtros.score_min is not None and (item.score is None or item.score < filtros.score_min):
            continue
        if filtros.somente_aprovados and not item.aprovado:
            continue
        filtered.append(item)
    return filtered


def _pick_bank_highlight(
    items: list[BankScreeningItem],
    extractor,
    unit: str,
    minimize: bool = False,
) -> BankHighlight | None:
    candidates = [(item, extractor(item)) for item in items]
    valid = [(item, value) for item, value in candidates if value is not None]
    if not valid:
        return None
    best_item, best_value = max(
        valid,
        key=lambda pair: (
            -pair[1] if minimize else pair[1],
            pair[0].score if pair[0].score is not None else float("-inf"),
            "".join(chr(255 - ord(c)) for c in pair[0].ticker),
        ),
    )
    return BankHighlight(
        ticker=best_item.ticker,
        empresa=best_item.empresa,
        valor=round(best_value, 2),
        unidade=unit,
        score=round(best_item.score, 1) if best_item.score is not None else None,
    )


def _bank_screening_highlights(items: list[BankScreeningItem]) -> BankHighlights:
    if not items:
        return BankHighlights()
    return BankHighlights(
        melhor_roe=_pick_bank_highlight(items, lambda item: item.indicadores.roe, "%"),
        banco_mais_barato=_pick_bank_highlight(
            items,
            lambda item: item.indicadores.p_vp if item.indicadores.p_vp is not None and item.indicadores.p_vp > 0 else None,
            "x",
            minimize=True,
        ),
        melhor_dy=_pick_bank_highlight(items, lambda item: item.indicadores.dy, "%"),
        maior_crescimento=_pick_bank_highlight(items, lambda item: item.indicadores.cagr_lucros, "%"),
    )


def _bank_screening_response(filtros: BankFilters | None = None) -> BankScreeningResponse:
    active_filters = filtros or BankFilters()
    running, processed, total, snapshot = bank_screening_service.status()
    filtered = rank_bank_items(_bank_screening_filter(snapshot.itens, active_filters)) if snapshot else []
    highlights = _bank_screening_highlights(filtered)

    response_items = [
        BankScreeningItemResponse(
            posicao=position,
            ticker=item.ticker,
            empresa=item.empresa,
            categoria=item.categoria,
            preco_atual=round(item.preco_atual, 2),
            score=round(item.score, 1) if item.score is not None else None,
            classificacao=item.classificacao,
            aprovado=item.aprovado,
            elegivel=item.elegivel,
            motivos=list(item.motivos),
            roe=round(item.indicadores.roe, 2) if item.indicadores.roe is not None else None,
            roe_origem=item.indicadores.roe_origem,
            roe_data_base=item.indicadores.roe_data_base,
            p_vp=round(item.indicadores.p_vp, 2) if item.indicadores.p_vp is not None else None,
            p_vp_origem=item.indicadores.p_vp_origem,
            dy=round(item.indicadores.dy, 2) if item.indicadores.dy is not None else None,
            dy_origem=item.indicadores.dy_origem,
            cagr_lucros=(
                round(item.indicadores.cagr_lucros, 2)
                if item.indicadores.cagr_lucros is not None
                else None
            ),
            cagr_ano_inicial=item.indicadores.cagr_ano_inicial,
            cagr_ano_final=item.indicadores.cagr_ano_final,
            cagr_janela_anos=item.indicadores.cagr_janela_anos,
            lpa=round(item.indicadores.lpa, 2) if item.indicadores.lpa is not None else None,
            lpa_origem=item.indicadores.lpa_origem,
            lpa_yield=(
                round(item.indicadores.lpa_yield, 2)
                if item.indicadores.lpa_yield is not None
                else None
            ),
            status_roe=item.status_roe,
            status_p_vp=item.status_p_vp,
            status_dy=item.status_dy,
            status_cagr=item.status_cagr,
            status_lpa=item.status_lpa,
            score_detalhe=ScoreDetail(
                normalizados=dict(item.normalizados),
                pesos=dict(BANK_SCORE_WEIGHTS),
                contribuicoes=dict(item.contribuicoes),
            ),
            fonte=item.fonte,
            avisos=list(item.avisos),
        )
        for position, item in enumerate(filtered, start=1)
    ]

    if snapshot:
        warnings = list(snapshot.avisos)
    else:
        cache_warnings = list(getattr(bank_screening_service, "cache_warnings", ()))
        if cache_warnings:
            warnings = cache_warnings
        elif not running:
            warnings = ['O ranking bancário ainda não foi gerado. Clique em "Gerar ranking" para iniciar a análise.']
        else:
            warnings = []

    return BankScreeningResponse(
        status="calculando" if running else "pronto" if snapshot else "vazio",
        processados=processed,
        total=total,
        atualizado_em=snapshot.atualizado_em if snapshot else None,
        total_candidatos=snapshot.total_candidatos if snapshot else None,
        total_bancos=snapshot.total_bancos if snapshot else None,
        total_analisados=snapshot.total_analisados if snapshot else None,
        total_aprovados=snapshot.total_aprovados if snapshot else None,
        total_falhas=snapshot.total_falhas if snapshot else None,
        total_filtrados=len(response_items),
        filtros=active_filters,
        destaques=highlights,
        itens=response_items,
        avisos=warnings,
    )


@router.get("/bancos", response_class=HTMLResponse)
def bank_screening_page(request: Request):
    return templates.TemplateResponse(
        request, "bank_screening.html", {"ranking_enabled": settings.ranking_enabled}
    )


@router.get("/api/v1/bancos/screening", response_model=BankScreeningResponse)
def get_bank_screening(
    roe_min: float | None = Query(default=None, ge=-100, le=100),
    p_vp_max: float | None = Query(default=None, gt=0, le=20),
    dy_min: float | None = Query(default=None, ge=0, le=100),
    cagr_min: float | None = Query(default=None, ge=-100, le=100),
    score_min: float | None = Query(default=None, ge=0, le=100),
    somente_aprovados: bool = Query(default=False),
):
    filtros = BankFilters(
        roe_min=roe_min,
        p_vp_max=p_vp_max,
        dy_min=dy_min,
        cagr_min=cagr_min,
        score_min=score_min,
        somente_aprovados=somente_aprovados,
    )
    return _bank_screening_response(filtros)


@router.post("/api/v1/bancos/screening/refresh", response_model=BankScreeningResponse, status_code=202)
def refresh_bank_screening(escopo: Literal["universo", "piloto"] = Query(default="universo")):
    if escopo == "piloto":
        bank_screening_service.start(tickers=pilot_bank_tickers(), escopo="piloto")
    else:
        bank_screening_service.start(escopo="universo")
    return _bank_screening_response()


def _company_bazin_valuation(
    preco_atual: float,
    dividend_yield: float | None,
    taxa: float | None = None,
) -> tuple[float | None, float | None, str]:
    """Deriva preço teto, margem de segurança e status de valuation a partir do DY."""
    rate = taxa if taxa and taxa > 0 else getattr(settings, "bazin_rate", 0.06)
    if preco_atual <= 0 or dividend_yield is None or dividend_yield < 0 or rate <= 0:
        return None, None, "indisponivel"
    dpa = preco_atual * dividend_yield / 100
    teto = dpa / rate
    margem = (teto / preco_atual - 1) * 100
    status = "barata" if margem > 10 else "cara" if margem < -10 else "justa"
    return round(teto, 2), round(margem, 2), status


def _company_screening_filter(
    items: tuple[CompanyScreeningItem, ...] | list[CompanyScreeningItem],
    filtros: CompanyFilters,
) -> list[CompanyScreeningItem]:
    filtered: list[CompanyScreeningItem] = []
    setor_target = filtros.setor.strip().casefold() if filtros.setor else None
    segmento_target = filtros.segmento.strip().casefold() if filtros.segmento else None
    for item in items:
        if not filtros.incluir_reprovadas and not item.elegivel:
            continue
        if filtros.somente_aprovadas and not item.aprovado:
            continue
        if setor_target and item.setor.strip().casefold() != setor_target:
            continue
        if segmento_target and item.segmento.strip().casefold() != segmento_target:
            continue
        ind = item.indicadores
        if filtros.score_min is not None and (item.score is None or item.score < filtros.score_min):
            continue
        if filtros.roe_min is not None and (ind.roe is None or ind.roe < filtros.roe_min):
            continue
        if filtros.roic_min is not None and (ind.roic is None or ind.roic < filtros.roic_min):
            continue
        if filtros.pl_max is not None and (ind.p_l is None or ind.p_l > filtros.pl_max):
            continue
        if filtros.p_vp_max is not None and (ind.p_vp is None or ind.p_vp > filtros.p_vp_max):
            continue
        if filtros.margem_liquida_min is not None and (
            ind.margem_liquida is None or ind.margem_liquida < filtros.margem_liquida_min
        ):
            continue
        if filtros.divida_liquida_ebitda_max is not None and (
            ind.divida_liquida_ebitda is None or ind.divida_liquida_ebitda > filtros.divida_liquida_ebitda_max
        ):
            continue
        if filtros.dy_min is not None and (ind.dy is None or ind.dy < filtros.dy_min):
            continue
        if filtros.cagr_min is not None and (
            ind.cagr_lucros is None or ind.cagr_lucros < filtros.cagr_min
        ):
            continue
        # O cash-yield do screener usa o dividend yield anual como retorno em caixa.
        if filtros.cash_yield_min is not None and (ind.dy is None or ind.dy < filtros.cash_yield_min):
            continue
        filtered.append(item)
    return filtered


def _company_screening_sort(
    items: list[CompanyScreeningItem],
    ordenar_por: CompanySortField,
    direcao: SortDirection,
) -> list[tuple[int, CompanyScreeningItem]]:
    ranked = list(enumerate(rank_company_items(items), start=1))
    if ordenar_por == "score" and direcao == "desc":
        return ranked

    def sort_key(entry: tuple[int, CompanyScreeningItem]) -> tuple[int, float, int]:
        position, item = entry
        value = item.score if ordenar_por == "score" else getattr(item.indicadores, ordenar_por)
        if value is None:
            return (1, 0.0, position)
        return (0, value if direcao == "asc" else -value, position)

    return sorted(ranked, key=sort_key)


def _company_screening_summary(
    snapshot: CompanyScreeningSnapshot | None,
    filtered: list[CompanyScreeningItem],
) -> CompanySummary:
    if snapshot is None:
        return CompanySummary(total_analisados=0, total_aprovados=0, melhor_score=None, media_score=None)
    scored_filtered = [item for item in filtered if item.score is not None]
    melhor: CompanyBestScore | None = None
    if scored_filtered:
        best_item = rank_company_items(scored_filtered)[0]
        if best_item.score is not None:
            melhor = CompanyBestScore(
                ticker=best_item.ticker,
                empresa=best_item.empresa,
                score=round(best_item.score, 1),
            )
    return CompanySummary(
        total_analisados=snapshot.total_analisados,
        total_aprovados=snapshot.total_aprovados,
        melhor_score=melhor,
        media_score=round(snapshot.media_score, 1) if snapshot.media_score is not None else None,
    )


def _company_screening_facets(snapshot: CompanyScreeningSnapshot | None) -> CompanyFacets:
    if snapshot is None:
        return CompanyFacets(setores=[], segmentos=[])
    setores = sorted({item.setor for item in snapshot.itens if item.setor})
    segmentos = sorted({item.segmento for item in snapshot.itens if item.segmento})
    return CompanyFacets(setores=setores, segmentos=segmentos)


def _company_screening_response(filtros: CompanyFilters | None = None) -> CompanyScreeningResponse:
    active_filters = filtros or CompanyFilters()
    running, processed, total, snapshot = company_screening_service.status()
    filtered = _company_screening_filter(snapshot.itens, active_filters) if snapshot else []
    ordered_rows = _company_screening_sort(filtered, active_filters.ordenar_por, active_filters.direcao)
    summary = _company_screening_summary(snapshot, filtered)
    facets = _company_screening_facets(snapshot)

    response_items = []
    for position, item in ordered_rows:
        preco_teto, margem_seguranca, status_valuation = _company_bazin_valuation(
            item.preco_atual, item.indicadores.dy
        )
        response_items.append(CompanyScreeningItemResponse(
            posicao=position,
            ticker=item.ticker,
            empresa=item.empresa,
            setor=item.setor,
            segmento=item.segmento,
            preco_atual=round(item.preco_atual, 2),
            score=round(item.score, 1) if item.score is not None else None,
            classificacao=item.classificacao,
            elegivel=item.elegivel,
            aprovado=item.aprovado,
            excluida=item.excluida,
            motivos=list(item.motivos),
            motivos_exclusao=list(item.motivos_exclusao),
            roe=round(item.indicadores.roe, 2) if item.indicadores.roe is not None else None,
            roe_origem=item.indicadores.roe_origem,
            roe_data_base=item.indicadores.roe_data_base,
            roic=round(item.indicadores.roic, 2) if item.indicadores.roic is not None else None,
            roic_origem=item.indicadores.roic_origem,
            cagr_lucros=(
                round(item.indicadores.cagr_lucros, 2)
                if item.indicadores.cagr_lucros is not None
                else None
            ),
            cagr_ano_inicial=item.indicadores.cagr_lucros_ano_inicial,
            cagr_ano_final=item.indicadores.cagr_lucros_ano_final,
            cagr_janela_anos=item.indicadores.cagr_lucros_janela_anos,
            cagr_receita=(
                round(item.indicadores.cagr_receita, 2)
                if item.indicadores.cagr_receita is not None
                else None
            ),
            cagr_receita_ano_inicial=item.indicadores.cagr_receita_ano_inicial,
            cagr_receita_ano_final=item.indicadores.cagr_receita_ano_final,
            cagr_receita_janela_anos=item.indicadores.cagr_receita_janela_anos,
            margem_liquida=(
                round(item.indicadores.margem_liquida, 2)
                if item.indicadores.margem_liquida is not None
                else None
            ),
            margem_liquida_origem=item.indicadores.margem_liquida_origem,
            divida_liquida_ebitda=(
                round(item.indicadores.divida_liquida_ebitda, 2)
                if item.indicadores.divida_liquida_ebitda is not None
                else None
            ),
            divida_liquida_ebitda_origem=item.indicadores.divida_liquida_ebitda_origem,
            p_l=round(item.indicadores.p_l, 2) if item.indicadores.p_l is not None else None,
            p_l_origem=item.indicadores.p_l_origem,
            p_vp=round(item.indicadores.p_vp, 2) if item.indicadores.p_vp is not None else None,
            p_vp_origem=item.indicadores.p_vp_origem,
            dy=round(item.indicadores.dy, 2) if item.indicadores.dy is not None else None,
            dy_origem=item.indicadores.dy_origem,
            valor_mercado=(
                round(item.indicadores.valor_mercado, 2)
                if item.indicadores.valor_mercado is not None
                else None
            ),
            valor_mercado_origem=item.indicadores.valor_mercado_origem,
            margem_ebitda=(
                round(item.indicadores.margem_ebitda, 2)
                if item.indicadores.margem_ebitda is not None
                else None
            ),
            ev_ebitda=(
                round(item.indicadores.ev_ebitda, 2)
                if item.indicadores.ev_ebitda is not None
                else None
            ),
            divida_liquida=(
                round(item.indicadores.divida_liquida, 2)
                if item.indicadores.divida_liquida is not None
                else None
            ),
            ebitda=round(item.indicadores.ebitda, 2) if item.indicadores.ebitda is not None else None,
            status_roe=item.status_roe,
            status_roic=item.status_roic,
            status_cagr=item.status_cagr,
            status_margem=item.status_margem,
            status_divida=item.status_divida,
            status_p_l=item.status_p_l,
            status_p_vp=item.status_p_vp,
            status_dy=item.status_dy,
            score_detalhe=CompanyScoreDetail(
                normalizados=dict(item.normalizados),
                pesos=dict(COMPANY_SCORE_WEIGHTS),
                contribuicoes=dict(item.contribuicoes),
            ),
            fonte=item.fonte,
            avisos=list(item.avisos),
            classes_ignoradas=list(item.classes_ignoradas),
            volume_financeiro=item.volume_financeiro,
            preco_teto_bazin=preco_teto,
            margem_seguranca=margem_seguranca,
            cash_yield=(
                round(item.indicadores.dy, 2)
                if item.indicadores.dy is not None
                else None
            ),
            status_valuation=status_valuation,
        ))

    if snapshot:
        warnings = list(snapshot.avisos)
    else:
        cache_warnings = list(getattr(company_screening_service, "cache_warnings", ()))
        if cache_warnings:
            warnings = cache_warnings
        elif not running:
            warnings = ['O ranking de empresas ainda não foi gerado. Clique em "Gerar ranking" para iniciar a análise.']
        else:
            warnings = []

    return CompanyScreeningResponse(
        status="calculando" if running else "pronto" if snapshot else "vazio",
        processados=processed,
        total=total,
        atualizado_em=snapshot.atualizado_em if snapshot else None,
        total_candidatos=snapshot.total_candidatos if snapshot else None,
        total_empresas=snapshot.total_empresas if snapshot else None,
        total_analisados=snapshot.total_analisados if snapshot else None,
        total_elegiveis=snapshot.total_elegiveis if snapshot else None,
        total_aprovados=snapshot.total_aprovados if snapshot else None,
        total_falhas=snapshot.total_falhas if snapshot else None,
        total_filtrados=len(response_items),
        resumo=summary,
        facetas=facets,
        filtros=active_filters,
        itens=response_items,
        avisos=warnings,
    )


def _build_company_filters(
    setor: str | None,
    segmento: str | None,
    score_min: float | None,
    roe_min: float | None,
    roic_min: float | None,
    pl_max: float | None,
    p_vp_max: float | None,
    margem_liquida_min: float | None,
    divida_liquida_ebitda_max: float | None,
    dy_min: float | None,
    cagr_min: float | None,
    cash_yield_min: float | None,
    somente_aprovadas: bool,
    incluir_reprovadas: bool,
    ordenar_por: CompanySortField,
    direcao: SortDirection,
) -> CompanyFilters:
    return CompanyFilters(
        setor=setor,
        segmento=segmento,
        score_min=score_min,
        roe_min=roe_min,
        roic_min=roic_min,
        pl_max=pl_max,
        p_vp_max=p_vp_max,
        margem_liquida_min=margem_liquida_min,
        divida_liquida_ebitda_max=divida_liquida_ebitda_max,
        dy_min=dy_min,
        cagr_min=cagr_min,
        cash_yield_min=cash_yield_min,
        somente_aprovadas=somente_aprovadas,
        incluir_reprovadas=incluir_reprovadas,
        ordenar_por=ordenar_por,
        direcao=direcao,
    )


@router.get("/empresas", response_class=HTMLResponse)
def company_screening_page(request: Request):
    return templates.TemplateResponse(
        request, "company_screening.html", {"ranking_enabled": settings.ranking_enabled}
    )


@router.get("/api/v1/empresas/screening", response_model=CompanyScreeningResponse)
def get_company_screening(
    setor: str | None = Query(default=None),
    segmento: str | None = Query(default=None),
    score_min: float | None = Query(default=None, ge=0, le=100),
    roe_min: float | None = Query(default=None, ge=-100, le=100),
    roic_min: float | None = Query(default=None, ge=-100, le=100),
    pl_max: float | None = Query(default=None, gt=0, le=100),
    p_vp_max: float | None = Query(default=None, gt=0, le=50),
    margem_liquida_min: float | None = Query(default=None, ge=-100, le=100),
    divida_liquida_ebitda_max: float | None = Query(default=None, ge=-100, le=100),
    dy_min: float | None = Query(default=None, ge=0, le=100),
    cagr_min: float | None = Query(default=None, ge=-100, le=100),
    cash_yield_min: float | None = Query(default=None, ge=0, le=100),
    somente_aprovadas: bool = Query(default=False),
    incluir_reprovadas: bool = Query(default=False),
    ordenar_por: CompanySortField = Query(default="score"),
    direcao: SortDirection = Query(default="desc"),
):
    filtros = _build_company_filters(
        setor=setor,
        segmento=segmento,
        score_min=score_min,
        roe_min=roe_min,
        roic_min=roic_min,
        pl_max=pl_max,
        p_vp_max=p_vp_max,
        margem_liquida_min=margem_liquida_min,
        divida_liquida_ebitda_max=divida_liquida_ebitda_max,
        dy_min=dy_min,
        cagr_min=cagr_min,
        cash_yield_min=cash_yield_min,
        somente_aprovadas=somente_aprovadas,
        incluir_reprovadas=incluir_reprovadas,
        ordenar_por=ordenar_por,
        direcao=direcao,
    )
    return _company_screening_response(filtros)


@router.post("/api/v1/empresas/screening/refresh", response_model=CompanyScreeningResponse, status_code=202)
def refresh_company_screening(
    escopo: Literal["universo", "piloto"] = Query(default="universo"),
    forcar: bool = Query(default=True),
):
    if escopo == "piloto":
        company_screening_service.start(
            tickers=pilot_company_tickers(),
            escopo="piloto",
            forcar=forcar,
        )
    else:
        company_screening_service.start(escopo="universo", forcar=forcar)
    return _company_screening_response()


@router.get("/api/v1/empresas/screening/export")
def export_company_screening(
    formato: CompanyExportFormat = Query(...),
    setor: str | None = Query(default=None),
    segmento: str | None = Query(default=None),
    score_min: float | None = Query(default=None, ge=0, le=100),
    roe_min: float | None = Query(default=None, ge=-100, le=100),
    roic_min: float | None = Query(default=None, ge=-100, le=100),
    pl_max: float | None = Query(default=None, gt=0, le=100),
    p_vp_max: float | None = Query(default=None, gt=0, le=50),
    margem_liquida_min: float | None = Query(default=None, ge=-100, le=100),
    divida_liquida_ebitda_max: float | None = Query(default=None, ge=-100, le=100),
    dy_min: float | None = Query(default=None, ge=0, le=100),
    cagr_min: float | None = Query(default=None, ge=-100, le=100),
    cash_yield_min: float | None = Query(default=None, ge=0, le=100),
    somente_aprovadas: bool = Query(default=False),
    incluir_reprovadas: bool = Query(default=False),
    ordenar_por: CompanySortField = Query(default="score"),
    direcao: SortDirection = Query(default="desc"),
):
    _, _, _, snapshot = company_screening_service.status()
    if snapshot is None:
        raise HTTPException(
            status_code=404,
            detail="Nenhum ranking gerado. Atualize o ranking antes de exportar.",
        )

    filtros = _build_company_filters(
        setor=setor,
        segmento=segmento,
        score_min=score_min,
        roe_min=roe_min,
        roic_min=roic_min,
        pl_max=pl_max,
        p_vp_max=p_vp_max,
        margem_liquida_min=margem_liquida_min,
        divida_liquida_ebitda_max=divida_liquida_ebitda_max,
        dy_min=dy_min,
        cagr_min=cagr_min,
        cash_yield_min=cash_yield_min,
        somente_aprovadas=somente_aprovadas,
        incluir_reprovadas=incluir_reprovadas,
        ordenar_por=ordenar_por,
        direcao=direcao,
    )
    filtered = _company_screening_filter(snapshot.itens, filtros)
    ordered_rows = _company_screening_sort(filtered, filtros.ordenar_por, filtros.direcao)

    date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
    exporters = {
        "csv": (export_csv, "text/csv; charset=utf-8"),
        "xlsx": (export_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "pdf": (export_pdf, "application/pdf"),
    }
    exporter, media_type = exporters[formato]
    try:
        content = exporter(ordered_rows, filtros)
    except Exception as exc:
        logger.warning("Falha na exportação de empresas: formato=%s tipo=%s", formato, type(exc).__name__)
        raise HTTPException(status_code=500, detail="Não foi possível gerar o arquivo.") from exc

    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="empresas-qualidade-{date_str}.{formato}"'
        },
    )


def _model_dump(model) -> dict:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()  # pragma: no cover - compatibilidade Pydantic v1


def _fii_preset_response(definition: dict | None) -> FiiPreset | None:
    if not definition:
        return None
    return FiiPreset(
        id=definition["id"],
        nome=definition["nome"],
        filtros=FiiFilters(**definition["filtros"]),
        tickers=list(definition["tickers"]),
        aviso=definition["aviso"],
    )


def _fii_response(filtros: FiiFilters) -> FiiAnalysisResponse:
    running, processed, total, snapshot = fii_analysis_service.status()
    preset = preset_definition(filtros.preset)
    evaluated = evaluate_items(
        snapshot.itens if snapshot else (),
        _model_dump(filtros),
        preset=preset,
    )
    itens: list[FiiAnalysisItemResponse] = []
    for entry in evaluated:
        item = entry["item"]
        paper = item.paper_metrics
        metric_values = {
            "share_price_brl": item.share_price_brl,
            "dividend_yield_12m_pct": item.dividend_yield_12m_pct,
            "variation_12m_pct": item.variation_12m_pct,
        }
        metrics = {
            key: {
                "value": metric.value,
                "as_of_date": metric.as_of_date,
                "source": metric.source,
                "quality": metric.quality,
                "note": metric.note,
            }
            for key, metric in item.metrics.items()
        }
        for key, value in metric_values.items():
            metrics.setdefault(
                key,
                {
                    "value": value,
                    "as_of_date": item.as_of_date if value is not None else None,
                    "source": "Snapshot local",
                    "quality": "disponivel" if value is not None else "indisponivel",
                    "note": (
                        None
                        if value is not None
                        else f"N/D — métrica não disponível no snapshot de {item.as_of_date.isoformat()}"
                    ),
                },
            )
        itens.append(
            FiiAnalysisItemResponse(
                ticker=item.ticker,
                empresa=item.empresa,
                segment=item.segment,
                share_price_brl=(
                    round(item.share_price_brl, 2)
                    if item.share_price_brl is not None else None
                ),
                dividend_yield_12m_pct=(
                    round(item.dividend_yield_12m_pct, 2)
                    if item.dividend_yield_12m_pct is not None else None
                ),
                variation_12m_pct=(
                    round(item.variation_12m_pct, 2)
                    if item.variation_12m_pct is not None else None
                ),
                p_vp=round(item.p_vp, 4) if item.p_vp is not None else None,
                equity_brl=round(item.equity_brl, 2) if item.equity_brl is not None else None,
                avg_daily_volume_brl=(
                    round(item.avg_daily_volume_brl, 2)
                    if item.avg_daily_volume_brl is not None else None
                ),
                vacancy_pct=round(item.vacancy_pct, 2) if item.vacancy_pct is not None else None,
                tenants_count=item.tenants_count,
                leverage_pct=round(item.leverage_pct, 2) if item.leverage_pct is not None else None,
                dividend_coverage_ratio=(
                    round(item.dividend_coverage_ratio, 4)
                    if item.dividend_coverage_ratio is not None else None
                ),
                paper_metrics=(
                    {
                        "high_grade_pct": round(paper.high_grade_pct, 2)
                        if paper.high_grade_pct is not None else None,
                        "max_cri_exposure_pct": round(paper.max_cri_exposure_pct, 2)
                        if paper.max_cri_exposure_pct is not None else None,
                        "legacy_cri_cutoff_flag": paper.legacy_cri_cutoff_flag,
                    }
                    if paper else None
                ),
                as_of_date=item.as_of_date,
                source_notes=list(item.source_notes),
                metrics=metrics,
                eligible=entry["eligible"],
                eligibility_flag=entry["eligibility_flag"],
                eligibility_details=entry["eligibility_details"],
                eligibility_reasons=entry["eligibility_reasons"],
                missing_metrics=entry["missing_metrics"],
                date_base_divergent=entry["date_base_divergent"],
                preset_reference=entry["preset_reference"],
            )
        )

    avisos = build_avisos(snapshot, evaluated, getattr(fii_analysis_service, "cache_warnings", ()))
    if preset:
        avisos.insert(0, preset["aviso"])
    source_health = (
        [
            FiiSourceHealthResponse(
                nome=source.nome,
                status=source.status,
                competencia=source.competencia,
                observacao=source.observacao,
            )
            for source in snapshot.source_health
        ]
        if snapshot else []
    )
    return FiiAnalysisResponse(
        status="calculando" if running else "pronto" if snapshot else "vazio",
        processados=processed,
        total=total,
        atualizado_em=snapshot.atualizado_em if snapshot else None,
        itens=itens,
        filtros=filtros,
        disclaimer=FII_DISCLAIMER,
        avisos=list(dict.fromkeys(avisos)),
        source_health=source_health,
        preset=_fii_preset_response(preset),
        total_filtrados=len(itens),
    )


@router.get("/api/v1/fiis/analysis", response_model=FiiAnalysisResponse)
def get_fii_analysis(
    segment: list[FiiSegmentFilter] = Query(default=[]),
    min_equity_brl: float | None = Query(default=None, ge=0),
    min_avg_daily_volume_brl: float | None = Query(default=None, ge=0),
    max_vacancy_pct: float | None = Query(default=None, ge=0, le=100),
    min_tenants_count: int | None = Query(default=None, ge=0),
    leverage: FiiLeverageFilter | None = Query(default=None),
    under_nav_only: bool | None = Query(default=None),
    min_dividend_coverage_ratio: float | None = Query(default=None, ge=0),
    min_high_grade_pct: float | None = Query(default=None, ge=0, le=100),
    max_cri_exposure_pct: float | None = Query(default=None, ge=0, le=100),
    legacy_cri: FiiLegacyFilter | None = Query(default=None),
    preset: str | None = Query(default=None),
):
    definition = preset_definition(preset)
    if preset and definition is None:
        raise HTTPException(status_code=400, detail="Preset de FIIs não encontrado.")
    merged: dict = dict(definition["filtros"]) if definition else {}
    explicit = {
        "segment": segment or None,
        "min_equity_brl": min_equity_brl,
        "min_avg_daily_volume_brl": min_avg_daily_volume_brl,
        "max_vacancy_pct": max_vacancy_pct,
        "min_tenants_count": min_tenants_count,
        "leverage": leverage,
        "under_nav_only": under_nav_only,
        "min_dividend_coverage_ratio": min_dividend_coverage_ratio,
        "min_high_grade_pct": min_high_grade_pct,
        "max_cri_exposure_pct": max_cri_exposure_pct,
        "legacy_cri": legacy_cri,
    }
    merged.update({key: value for key, value in explicit.items() if value is not None})
    merged["preset"] = preset
    return _fii_response(FiiFilters(**merged))


@router.post("/api/v1/fiis/analysis/refresh", response_model=FiiAnalysisResponse, status_code=202)
def refresh_fii_analysis():
    fii_analysis_service.start()
    return _fii_response(FiiFilters())


@router.get("/api/v1/fiis/presets", response_model=FiiPresetsResponse)
def get_fii_presets():
    return FiiPresetsResponse(
        presets=[_fii_preset_response(definition) for definition in fii_presets()],
        disclaimer=FII_DISCLAIMER,
    )


@router.put("/api/v1/fiis/preferences", response_model=FiiPreferencesResponse)
def put_fii_preferences(payload: FiiPreferencesRequest):
    try:
        saved = fii_analysis_service.save_preferences(payload.name, _model_dump(payload.filters))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FiiPreferencesResponse(**saved)


@router.get("/fiis", response_class=HTMLResponse)
def fii_analysis_page(request: Request):
    return templates.TemplateResponse(
        request, "fii_analysis.html", {"ranking_enabled": settings.ranking_enabled}
    )


@router.get("/fiis/triagem", response_class=HTMLResponse)
def fii_triage_page(request: Request):
    return templates.TemplateResponse(
        request, "fii_triage.html", {"ranking_enabled": settings.ranking_enabled}
    )


# ---------------------------------------------------------------------------
# FIIs — atualização manual e leitura da base persistida (aditivo, F3)
# ---------------------------------------------------------------------------
_FII_READ_UNAVAILABLE = "Não foi possível consultar a base de FIIs no momento."
_FII_WRITE_UNAVAILABLE = "Não foi possível salvar o snapshot de FIIs no momento."
_FII_REFRESH_UNAVAILABLE = "Atualização de FIIs indisponível no ambiente atual."
_FII_COMPETENCIA_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _fii_validate_ticker(ticker: str) -> str:
    try:
        return normalize_ticker(ticker)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _fii_validate_competencia(value: str | None, label: str) -> str | None:
    if value is None or not str(value).strip():
        return None
    cleaned = str(value).strip()
    if not _FII_COMPETENCIA_PATTERN.fullmatch(cleaned):
        raise HTTPException(
            status_code=400,
            detail=f"{label} inválida; use o formato AAAA-MM.",
        )
    return cleaned


def _fii_log_read_failure(operation: str, exc: BaseException) -> None:
    logger.warning(
        "fii_leitura_falhou",
        extra={"operacao": operation, "erro_tipo": type(exc).__name__},
    )


def _fii_cadastro_response(row: dict) -> FiiCadastroResponse:
    data = dict(row)
    if not isinstance(data.get("ticker"), str) or not data.get("ticker"):
        data["ticker"] = ""
    if not isinstance(data.get("identificadores_regulatorios"), dict):
        data["identificadores_regulatorios"] = {}
    if not isinstance(data.get("fontes_cadastro"), list):
        data["fontes_cadastro"] = []
    if not isinstance(data.get("urls_oficiais"), list):
        data["urls_oficiais"] = []
    if not isinstance(data.get("categoria"), str):
        data["categoria"] = "desconhecido"
    if not isinstance(data.get("categoria_origem"), str):
        data["categoria_origem"] = "nao_classificado"
    if not isinstance(data.get("categoria_override_manual"), bool):
        data["categoria_override_manual"] = False
    return FiiCadastroResponse.model_validate(data)


def _fii_indicator_response(row: dict) -> FiiIndicadorResponse:
    data = dict(row)
    if not isinstance(data.get("campos"), dict):
        data["campos"] = {}
    if not isinstance(data.get("conflitos"), list):
        data["conflitos"] = []
    if not isinstance(data.get("avisos"), list):
        data["avisos"] = []
    return FiiIndicadorResponse.model_validate(data)


def _fii_report_response(row: dict) -> FiiReportResponse:
    # O schema descarta explicitamente qualquer texto bruto eventualmente
    # presente no documento legado; apenas evidências curtas são expostas.
    data = dict(row)
    if not isinstance(data.get("extracao"), dict):
        data["extracao"] = {}
    if data.get("erro_mensagem") is not None:
        text = str(data["erro_mensagem"]).replace("\r", " ").replace("\n", " ").strip()
        data["erro_mensagem"] = text[:280] or None
    return FiiReportResponse.model_validate(data)


def _fii_execution_response(row: dict) -> FiiExecutionResponse:
    data = dict(row)
    if not isinstance(data.get("contadores"), dict):
        data["contadores"] = {}
    if not isinstance(data.get("fontes_status"), dict):
        data["fontes_status"] = {}
    if not isinstance(data.get("resultados_por_ticker"), list):
        data["resultados_por_ticker"] = []
    return FiiExecutionResponse.model_validate(data)


@router.post(
    "/api/v1/fiis/refresh",
    response_model=FiiRefreshAcceptedResponse,
    status_code=202,
)
def refresh_fiis(
    request: Request,
    payload: dict[str, Any] | None = Body(default=None),
    modo: str | None = Query(default=None),
    escopo: str | None = Query(default=None),
):
    authenticated = _require_fii_auth(request)
    raw: dict[str, Any] = {}
    if payload is not None:
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Dados de atualização inválidos.")
        raw.update(payload)
    if modo is not None:
        raw.setdefault("modo", modo)
    if escopo is not None:
        raw.setdefault("escopo", escopo)
    try:
        parsed = FiiRefreshRequest.model_validate(raw)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail="Dados de atualização inválidos.") from exc
    try:
        started = fii_refresh_service.start_refresh(
            header_token=extract_operator_token(request.headers),
            authenticated=authenticated,
            modo=parsed.modo,
            escopo=parsed.escopo,
        )
    except FiiOperatorTokenNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=_FII_REFRESH_UNAVAILABLE) from exc
    except FiiInvalidOperatorTokenError as exc:
        raise HTTPException(
            status_code=401, detail="Token de operador inválido ou ausente."
        ) from exc
    except RefreshAlreadyRunningError as exc:
        raise HTTPException(
            status_code=409,
            detail="Já existe uma atualização de FIIs em andamento.",
        ) from exc
    except (FiiConfigurationError, RefreshTriggerError) as exc:
        raise HTTPException(status_code=503, detail=_FII_REFRESH_UNAVAILABLE) from exc
    except (GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        raise HTTPException(status_code=503, detail=_FII_REFRESH_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("refresh", exc)
        raise HTTPException(status_code=503, detail=_FII_REFRESH_UNAVAILABLE) from exc
    if isinstance(started, FiiRefreshAcceptedResponse):
        return started
    if hasattr(started, "model_dump"):
        data = started.model_dump()
    elif isinstance(started, dict):
        data = started
    else:
        data = {"run_id": str(started)}
    try:
        return FiiRefreshAcceptedResponse.model_validate(data)
    except ValidationError as exc:
        _fii_log_read_failure("refresh", exc)
        raise HTTPException(status_code=503, detail=_FII_REFRESH_UNAVAILABLE) from exc


@router.get("/api/v1/fiis/execucoes/atual", response_model=FiiExecutionResponse | None)
def get_current_fii_execution():
    try:
        row = fii_refresh_service.get_current_execution()
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        _fii_log_read_failure("execucao_atual", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("execucao_atual", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    if not row:
        return None
    try:
        return _fii_execution_response(row)
    except Exception as exc:
        _fii_log_read_failure("execucao_atual", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc


@router.get("/api/v1/fiis/execucoes/{run_id}", response_model=FiiExecutionResponse)
def get_fii_execution(run_id: str):
    try:
        row = fii_refresh_service.get_execution(run_id)
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        _fii_log_read_failure("execucao", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("execucao", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    if not row:
        raise HTTPException(status_code=404, detail="Execução de FIIs não encontrada.")
    try:
        return _fii_execution_response(row)
    except Exception as exc:
        _fii_log_read_failure("execucao", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc


@router.get("/api/v1/fiis", response_model=FiiListResponse)
def list_fiis(
    categoria: str | None = Query(default=None, max_length=40),
    situacao: str | None = Query(default=None, max_length=120),
    limite: int = Query(default=200, ge=1, le=500),
):
    cleaned_categoria = (categoria or "").strip() or None
    cleaned_situacao = (situacao or "").strip() or None
    try:
        rows = fii_refresh_service.list_fiis(
            categoria=cleaned_categoria,
            situacao=cleaned_situacao,
            limite=limite,
        )
        itens = [_fii_cadastro_response(row) for row in rows]
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        _fii_log_read_failure("listar_fiis", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("listar_fiis", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    return FiiListResponse(total=len(itens), itens=itens)


# ---------------------------------------------------------------------------
# FIIs — triagem de risco sobre ``fii_snapshots`` (aditivo, F4)
# ---------------------------------------------------------------------------
_FII_RISK_STATUSES = frozenset({"verde", "amarelo", "vermelho"})


def _fii_triage_item(row: dict) -> FiiTriageItem:
    return FiiTriageItem.model_validate(build_triage(row))


def _fii_clean_status(value: str | None, label: str) -> str | None:
    cleaned = (value or "").strip().lower() or None
    if cleaned is not None and cleaned not in _FII_RISK_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"{label} inválido; use verde, amarelo ou vermelho.",
        )
    return cleaned


@router.get("/api/v1/fiis/triagem", response_model=FiiTriageResponse)
def get_fii_triage(
    status_alavancagem: str | None = Query(default=None),
    status_cobertura: str | None = Query(default=None),
    p_vp_max: float | None = Query(default=None, gt=0, le=100),
    apenas_com_alerta: bool = Query(default=False),
    categoria: str | None = Query(default=None, max_length=20),
    limite: int = Query(default=500, ge=1, le=500),
):
    filtro_alavancagem = _fii_clean_status(status_alavancagem, "status_alavancagem")
    filtro_cobertura = _fii_clean_status(status_cobertura, "status_cobertura")
    filtro_categoria = (categoria or "").strip().lower() or None
    if filtro_categoria and filtro_categoria not in {"tijolo", "papel", "hibrido", "desconhecido"}:
        raise HTTPException(
            status_code=400,
            detail="categoria inválida; use tijolo, papel, hibrido ou desconhecido.",
        )
    try:
        rows = fii_refresh_service.list_snapshots(limite=limite)
        items = filter_triage(
            latest_by_ticker(rows),
            status_alavancagem=filtro_alavancagem,
            status_cobertura=filtro_cobertura,
            p_vp_max=p_vp_max,
            apenas_com_alerta=apenas_com_alerta,
            categoria=filtro_categoria,
        )
        itens = [_fii_triage_item(item) for item in items]
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        _fii_log_read_failure("triagem", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("triagem", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    return FiiTriageResponse(total=len(itens), itens=itens)


@router.post("/api/v1/fiis/snapshots", response_model=FiiTriageItem)
def upsert_fii_snapshot(request: Request, payload: FiiSnapshotUpsertRequest):
    _require_fii_auth(request)

    norm = _fii_validate_ticker(payload.ticker)
    raw = payload.model_dump()
    raw.pop("fonte", None)
    raw["ticker"] = norm
    doc = build_manual_snapshot(
        raw,
        fonte=payload.fonte or "manual",
        gerado_em=datetime.now(timezone.utc).isoformat(),
    )
    doc_id = make_snapshot_doc_id(norm, payload.competencia)
    try:
        fii_refresh_service.save_snapshot(doc_id, doc)
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        _fii_log_read_failure("salvar_snapshot", exc)
        raise HTTPException(status_code=503, detail=_FII_WRITE_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("salvar_snapshot", exc)
        raise HTTPException(status_code=503, detail=_FII_WRITE_UNAVAILABLE) from exc
    try:
        return _fii_triage_item(doc)
    except Exception as exc:
        _fii_log_read_failure("salvar_snapshot", exc)
        raise HTTPException(status_code=503, detail=_FII_WRITE_UNAVAILABLE) from exc


@router.get(
    "/api/v1/fiis/{ticker}/historico",
    response_model=FiiTriageHistoricoResponse,
)
def get_fii_triage_history(
    ticker: str,
    limite: int = Query(default=24, ge=1, le=120),
):
    norm = _fii_validate_ticker(ticker)
    try:
        rows = fii_refresh_service.list_snapshot_history(norm, limite=limite)
        itens = [_fii_triage_item(row) for row in rows]
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        _fii_log_read_failure("historico_fii", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("historico_fii", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    return FiiTriageHistoricoResponse(ticker=norm, total=len(itens), itens=itens)


@router.get("/api/v1/fiis/{ticker}/indicadores", response_model=FiiIndicadoresResponse)
def get_fii_indicadores(
    ticker: str,
    competencia_inicio: str | None = Query(default=None),
    competencia_fim: str | None = Query(default=None),
    fonte: str | None = Query(default=None, max_length=80),
):
    norm = _fii_validate_ticker(ticker)
    inicio = _fii_validate_competencia(competencia_inicio, "Competência inicial")
    fim = _fii_validate_competencia(competencia_fim, "Competência final")
    if inicio and fim and inicio > fim:
        raise HTTPException(
            status_code=400,
            detail="A competência inicial não pode ser posterior à competência final.",
        )
    cleaned_fonte = (fonte or "").strip() or None
    try:
        rows = fii_refresh_service.list_indicadores(
            norm,
            competencia_inicio=inicio,
            competencia_fim=fim,
            fonte=cleaned_fonte,
        )
        itens = [_fii_indicator_response(row) for row in rows]
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        _fii_log_read_failure("indicadores", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("indicadores", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    return FiiIndicadoresResponse(ticker=norm, total=len(itens), itens=itens)


@router.get("/api/v1/fiis/{ticker}/relatorios", response_model=FiiRelatoriosResponse)
def get_fii_relatorios(
    ticker: str,
    limite: int = Query(default=50, ge=1, le=200),
):
    norm = _fii_validate_ticker(ticker)
    try:
        rows = fii_refresh_service.list_relatorios(norm, limite=limite)
        itens = [_fii_report_response(row) for row in rows]
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        _fii_log_read_failure("relatorios", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("relatorios", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    return FiiRelatoriosResponse(ticker=norm, total=len(itens), itens=itens)


@router.get("/api/v1/fiis/{ticker}", response_model=FiiDetailResponse)
def get_fii_detail(ticker: str):
    norm = _fii_validate_ticker(ticker)
    try:
        cadastro_row = fii_refresh_service.get_fii(norm)
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        _fii_log_read_failure("detalhe_fii", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("detalhe_fii", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    if not cadastro_row:
        raise HTTPException(status_code=404, detail="FII não encontrado.")
    try:
        cadastro = _fii_cadastro_response(cadastro_row)
        snapshot_row = fii_refresh_service.get_latest_snapshot(norm)
        snapshot = FiiSnapshotResponse.model_validate(snapshot_row) if snapshot_row else None
    except (FiiConfigurationError, GoogleAPICallError, DefaultCredentialsError, OSError) as exc:
        _fii_log_read_failure("detalhe_fii", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc
    except Exception as exc:
        _fii_log_read_failure("detalhe_fii", exc)
        raise HTTPException(status_code=503, detail=_FII_READ_UNAVAILABLE) from exc

    avisos: list[str] = []
    if snapshot is None:
        avisos.append("Nenhum snapshot consolidado disponível para este FII.")
    elif snapshot.campos_revisao_necessaria:
        avisos.append(
            "Campos em revisão necessária: "
            + ", ".join(snapshot.campos_revisao_necessaria)
            + "."
        )
    return FiiDetailResponse(
        ticker=norm,
        cadastro=cadastro,
        snapshot=snapshot,
        avisos=avisos,
    )

