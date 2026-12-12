from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from google.api_core.exceptions import GoogleAPICallError
from google.auth.exceptions import DefaultCredentialsError

from app.core.config import settings
from app.repositories.valuation_repository import ValuationRepository
from app.models.bank_screening import BankScreeningItem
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
from app.services.news_service import HOME_CATEGORIES, NewsService
from app.services.ticker_service import TickerService
from app.services.sector_peer_service import SectorPeerService
from app.services.valuation_service import ValuationService
from src.config import ConfigurationError, load_settings, pilot_tickers
from src.repositories import market_repository
from src.utils.dates import today_b3

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
repository = ValuationRepository()
ticker_service = TickerService()
valuation_service = ValuationService()
sector_peer_service = SectorPeerService()
cash_yield_service = CashYieldService(ticker_service)
bank_screening_service = BankScreeningService(ticker_service)
news_service = NewsService()
CASH_YIELD_LIMIT = 30
RANKING_TICKERS = ("BBAS3", "BBSE3", "ITSA4", "PETR4", "TAEE11", "CMIG4", "TRPL4", "SAPR4")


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
def refresh_cash_yield(escopo: Literal["catalogo", "piloto"] = Query(default="catalogo")):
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


@router.get("/como-funciona", response_class=HTMLResponse)
def data_sources_page(request: Request):
    return templates.TemplateResponse(
        request, "fontes_dados.html", {"ranking_enabled": settings.ranking_enabled}
    )


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(
        request,
        "home.html",
        {"ranking_enabled": settings.ranking_enabled, "news_categories": HOME_CATEGORIES},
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


@router.get("/gerarlista", response_class=HTMLResponse)
def cash_yield_update_page(request: Request):
    return templates.TemplateResponse(
        request, "cash_yield_update.html", {"ranking_enabled": settings.ranking_enabled}
    )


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
