from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.fii_analysis import (
    FiiEligibilityStatus,
    FiiSegment,
    LegacyCriCutoffFlag,
    MetricQuality,
    SourceStatus,
)

FiiSegmentFilter = Literal["galpoes", "shoppings", "lajes", "hibrido", "papel", "tijolo"]
FiiLeverageFilter = Literal["sem", "baixa", "todos"]
FiiLegacyFilter = Literal["ate_2026", "misto", "recentes", "todos"]


class FiiFilters(BaseModel):
    segment: list[FiiSegmentFilter] = Field(default_factory=list)
    min_equity_brl: float | None = Field(default=None, ge=0)
    min_avg_daily_volume_brl: float | None = Field(default=None, ge=0)
    max_vacancy_pct: float | None = Field(default=None, ge=0, le=100)
    min_tenants_count: int | None = Field(default=None, ge=0)
    leverage: FiiLeverageFilter = "todos"
    under_nav_only: bool = False
    min_dividend_coverage_ratio: float | None = Field(default=None, ge=0)
    min_high_grade_pct: float | None = Field(default=None, ge=0, le=100)
    max_cri_exposure_pct: float | None = Field(default=None, ge=0, le=100)
    legacy_cri: FiiLegacyFilter = "todos"
    preset: str | None = None


class FiiMetricResponse(BaseModel):
    value: float | int | None
    as_of_date: date | None
    source: str
    quality: MetricQuality
    note: str | None = None


class PaperMetricsResponse(BaseModel):
    high_grade_pct: float | None
    max_cri_exposure_pct: float | None
    legacy_cri_cutoff_flag: LegacyCriCutoffFlag


class FiiEligibilityResponse(BaseModel):
    eligible: bool | None
    eligibility_flag: str
    eligibility_details: dict[str, FiiEligibilityStatus]
    eligibility_reasons: dict[str, str] = Field(default_factory=dict)


class FiiAnalysisItemResponse(FiiEligibilityResponse):
    ticker: str
    empresa: str
    segment: FiiSegment
    share_price_brl: float | None
    dividend_yield_12m_pct: float | None
    variation_12m_pct: float | None
    p_vp: float | None
    equity_brl: float | None
    avg_daily_volume_brl: float | None
    vacancy_pct: float | None
    tenants_count: int | None
    leverage_pct: float | None
    dividend_coverage_ratio: float | None
    paper_metrics: PaperMetricsResponse | None
    as_of_date: date
    source_notes: list[str]
    metrics: dict[str, FiiMetricResponse]
    missing_metrics: list[str] = Field(default_factory=list)
    date_base_divergent: bool = False
    preset_reference: bool = False


class FiiSourceHealthResponse(BaseModel):
    nome: str
    status: SourceStatus
    competencia: date | None
    observacao: str


class FiiPreset(BaseModel):
    id: str
    nome: str
    filtros: FiiFilters
    tickers: list[str]
    aviso: str


class FiiAnalysisResponse(BaseModel):
    status: Literal["vazio", "calculando", "pronto", "erro"]
    processados: int
    total: int
    atualizado_em: datetime | None
    itens: list[FiiAnalysisItemResponse]
    filtros: FiiFilters
    disclaimer: str
    avisos: list[str]
    source_health: list[FiiSourceHealthResponse]
    preset: FiiPreset | None = None
    total_filtrados: int = 0


class FiiPresetsResponse(BaseModel):
    presets: list[FiiPreset]
    disclaimer: str


class FiiPreferencesRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    filters: FiiFilters


class FiiPreferencesResponse(BaseModel):
    name: str
    filters: FiiFilters
    limite: int
    mensagem: str
