from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

FiiSegment = Literal["galpoes", "shoppings", "lajes", "hibrido", "papel"]
LegacyCriCutoffFlag = Literal["ate_2026", "recentes", "misto", "indisponivel"]
MetricQuality = Literal["disponivel", "desatualizado", "divergente", "indisponivel"]
FiiEligibilityStatus = Literal[
    "passed", "failed", "failed_missing", "not_applicable", "neutral", "unknown"
]
SourceStatus = Literal["disponivel", "indisponivel", "divergente"]


@dataclass(frozen=True)
class MetricSnapshot:
    """Valor normalizado e metadados de competência/qualidade da métrica."""

    value: float | int | None
    as_of_date: date | None
    source: str
    quality: MetricQuality
    note: str | None = None


@dataclass(frozen=True)
class PaperMetrics:
    high_grade_pct: float | None
    max_cri_exposure_pct: float | None
    legacy_cri_cutoff_flag: LegacyCriCutoffFlag


@dataclass(frozen=True)
class FiiSourceHealth:
    nome: str
    status: SourceStatus
    competencia: date | None
    observacao: str


@dataclass(frozen=True)
class FiiAnalysisItem:
    ticker: str
    segment: FiiSegment
    p_vp: float | None
    equity_brl: float | None
    avg_daily_volume_brl: float | None
    vacancy_pct: float | None
    tenants_count: int | None
    leverage_pct: float | None
    dividend_coverage_ratio: float | None
    paper_metrics: PaperMetrics | None
    as_of_date: date
    source_notes: tuple[str, ...] = ()
    empresa: str = ""
    metrics: dict[str, MetricSnapshot] = field(default_factory=dict)
    share_price_brl: float | None = None
    dividend_yield_12m_pct: float | None = None
    variation_12m_pct: float | None = None


@dataclass(frozen=True)
class FiiAnalysisSnapshot:
    atualizado_em: datetime
    total_processados: int
    total: int
    itens: tuple[FiiAnalysisItem, ...]
    avisos: tuple[str, ...] = ()
    source_health: tuple[FiiSourceHealth, ...] = ()
    versao: int = 1
