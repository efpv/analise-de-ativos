from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.models.bank_screening import (
    BankCategory,
    DyOrigin,
    IndicatorStatus,
    LpaStatus,
    Origin,
    ScoreClass,
)


class BankFilters(BaseModel):
    roe_min: float | None = None
    p_vp_max: float | None = None
    dy_min: float | None = None
    cagr_min: float | None = None
    score_min: float | None = None
    somente_aprovados: bool = False


class ScoreDetail(BaseModel):
    normalizados: dict[str, float | None]
    pesos: dict[str, float]
    contribuicoes: dict[str, float | None]


class BankScreeningItemResponse(BaseModel):
    posicao: int
    ticker: str
    empresa: str
    categoria: BankCategory
    preco_atual: float
    score: float | None
    classificacao: ScoreClass
    aprovado: bool
    elegivel: bool
    motivos: list[str]
    roe: float | None
    roe_origem: Origin
    roe_data_base: str | None = None
    p_vp: float | None
    p_vp_origem: Origin
    dy: float | None
    dy_origem: DyOrigin
    cagr_lucros: float | None
    cagr_ano_inicial: int | None
    cagr_ano_final: int | None
    cagr_janela_anos: int | None
    lpa: float | None
    lpa_origem: Origin
    lpa_yield: float | None
    status_roe: IndicatorStatus
    status_p_vp: IndicatorStatus
    status_dy: IndicatorStatus
    status_cagr: IndicatorStatus
    status_lpa: LpaStatus
    score_detalhe: ScoreDetail
    fonte: str
    avisos: list[str]


class BankHighlight(BaseModel):
    ticker: str
    empresa: str
    valor: float
    unidade: str
    score: float | None


class BankHighlights(BaseModel):
    melhor_roe: BankHighlight | None = None
    banco_mais_barato: BankHighlight | None = None
    melhor_dy: BankHighlight | None = None
    maior_crescimento: BankHighlight | None = None


class BankScreeningResponse(BaseModel):
    status: Literal["vazio", "calculando", "pronto"]
    processados: int
    total: int
    atualizado_em: datetime | None
    total_candidatos: int | None
    total_bancos: int | None
    total_analisados: int | None
    total_aprovados: int | None
    total_falhas: int | None
    total_filtrados: int
    filtros: BankFilters
    destaques: BankHighlights
    itens: list[BankScreeningItemResponse]
    avisos: list[str]
