from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.models.company_screening import (
    DyOrigin,
    IndicatorStatus,
    Origin,
    ScoreClass,
)

CompanySortField = Literal["score", "roe", "roic", "cagr_lucros", "dy", "p_l", "p_vp"]
SortDirection = Literal["asc", "desc"]
CompanyExportFormat = Literal["csv", "xlsx", "pdf"]


class CompanyFilters(BaseModel):
    setor: str | None = None
    segmento: str | None = None
    score_min: float | None = None
    roe_min: float | None = None
    roic_min: float | None = None
    pl_max: float | None = None
    p_vp_max: float | None = None
    margem_liquida_min: float | None = None
    divida_liquida_ebitda_max: float | None = None
    dy_min: float | None = None
    cagr_min: float | None = None
    cash_yield_min: float | None = None
    somente_aprovadas: bool = False
    incluir_reprovadas: bool = False
    ordenar_por: CompanySortField = "score"
    direcao: SortDirection = "desc"


class CompanyScoreDetail(BaseModel):
    normalizados: dict[str, float | None]
    pesos: dict[str, float]
    contribuicoes: dict[str, float | None]


class CompanyScreeningItemResponse(BaseModel):
    posicao: int
    ticker: str
    empresa: str
    setor: str
    segmento: str
    preco_atual: float
    score: float | None
    classificacao: ScoreClass
    elegivel: bool
    aprovado: bool
    excluida: bool
    motivos: list[str]
    motivos_exclusao: list[str]
    roe: float | None
    roe_origem: Origin
    roe_data_base: str | None = None
    roic: float | None
    roic_origem: Origin
    cagr_lucros: float | None
    cagr_ano_inicial: int | None
    cagr_ano_final: int | None
    cagr_janela_anos: int | None
    cagr_receita: float | None
    cagr_receita_ano_inicial: int | None
    cagr_receita_ano_final: int | None
    cagr_receita_janela_anos: int | None
    margem_liquida: float | None
    margem_liquida_origem: Origin
    divida_liquida_ebitda: float | None
    divida_liquida_ebitda_origem: Origin
    p_l: float | None
    p_l_origem: Origin
    p_vp: float | None
    p_vp_origem: Origin
    dy: float | None
    dy_origem: DyOrigin
    valor_mercado: float | None
    valor_mercado_origem: Origin
    margem_ebitda: float | None
    ev_ebitda: float | None
    divida_liquida: float | None
    ebitda: float | None
    status_roe: IndicatorStatus
    status_roic: IndicatorStatus
    status_cagr: IndicatorStatus
    status_margem: IndicatorStatus
    status_divida: IndicatorStatus
    status_p_l: IndicatorStatus
    status_p_vp: IndicatorStatus
    status_dy: IndicatorStatus
    score_detalhe: CompanyScoreDetail
    fonte: str
    avisos: list[str]
    classes_ignoradas: list[str] = []
    volume_financeiro: float | None = None
    preco_teto_bazin: float | None = None
    margem_seguranca: float | None = None
    cash_yield: float | None = None
    status_valuation: Literal["barata", "justa", "cara", "indisponivel"] = "indisponivel"


class CompanyBestScore(BaseModel):
    ticker: str
    empresa: str
    score: float


class CompanySummary(BaseModel):
    total_analisados: int
    total_aprovados: int
    melhor_score: CompanyBestScore | None = None
    media_score: float | None = None


class CompanyFacets(BaseModel):
    setores: list[str]
    segmentos: list[str]


class CompanyScreeningResponse(BaseModel):
    status: Literal["vazio", "calculando", "pronto"]
    processados: int
    total: int
    atualizado_em: datetime | None
    total_candidatos: int | None
    total_empresas: int | None
    total_analisados: int | None
    total_elegiveis: int | None
    total_aprovados: int | None
    total_falhas: int | None
    total_filtrados: int
    resumo: CompanySummary
    facetas: CompanyFacets
    filtros: CompanyFilters
    itens: list[CompanyScreeningItemResponse]
    avisos: list[str]
