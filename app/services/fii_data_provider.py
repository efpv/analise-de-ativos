"""Provedor local e determinístico de FIIs normalizados para a triagem.

A v1 não faz scraping e não consulta corretoras. Os registros abaixo formam um
snapshot versionado de referência: valores ausentes permanecem ``None`` e são
explicitamente sinalizados, sem estimativa.
"""

from dataclasses import dataclass
from datetime import date

from app.models.fii_analysis import (
    FiiAnalysisItem,
    FiiSegment,
    FiiSourceHealth,
    LegacyCriCutoffFlag,
    MetricSnapshot,
    PaperMetrics,
)

AS_OF_DATE = date(2026, 12, 18)
SOURCE = "Amostra local versionada (SPEC 1.0)"
DIVERGENT_DATE = date(2026, 11, 30)


@dataclass(frozen=True)
class FiiProviderResult:
    itens: tuple[FiiAnalysisItem, ...]
    source_health: tuple[FiiSourceHealth, ...]
    avisos: tuple[str, ...]


def _missing_note() -> str:
    return f"N/D — métrica não disponível no snapshot de {AS_OF_DATE.isoformat()}"


def _metric(
    value: float | int | None,
    source: str = SOURCE,
    as_of_date: date | None = AS_OF_DATE,
    note: str | None = None,
) -> MetricSnapshot:
    if value is None and note is None:
        note = _missing_note()
    quality = "indisponivel" if value is None else "disponivel"
    if as_of_date is not None and value is not None and as_of_date != AS_OF_DATE:
        quality = "divergente"
    return MetricSnapshot(
        value=value,
        as_of_date=as_of_date,
        source=source,
        quality=quality,  # type: ignore[arg-type]
        note=note,
    )


def _not_applicable() -> MetricSnapshot:
    return MetricSnapshot(
        value=None,
        as_of_date=AS_OF_DATE,
        source=SOURCE,
        quality="indisponivel",
        note="Métrica não aplicável a fundos de papel.",
    )


def _build_item(
    ticker: str,
    empresa: str,
    segment: FiiSegment,
    p_vp: float | None,
    equity_brl: float | None,
    avg_daily_volume_brl: float | None,
    vacancy_pct: float | None,
    tenants_count: int | None,
    leverage_pct: float | None,
    dividend_coverage_ratio: float | None,
    paper: tuple[float | None, float | None, LegacyCriCutoffFlag] | None = None,
    p_vp_date: date | None = None,
    equity_date: date | None = None,
    notes: tuple[str, ...] = (),
) -> FiiAnalysisItem:
    source_notes: list[str] = list(notes)
    pvp_date = p_vp_date or AS_OF_DATE
    eq_date = equity_date or AS_OF_DATE
    if pvp_date != AS_OF_DATE or eq_date != AS_OF_DATE:
        source_notes.append(
            "Data-base divergente: P/VP e/ou patrimônio líquido de "
            f"{min(pvp_date, eq_date).isoformat()} enquanto a competência gerencial é "
            f"{AS_OF_DATE.isoformat()}; valores mantidos conforme a fonte."
        )
    missing = [
        name
        for name, value in (
            ("P/VP", p_vp),
            ("Patrimônio líquido", equity_brl),
            ("Liquidez diária", avg_daily_volume_brl),
            ("Vacância", vacancy_pct),
            ("Inquilinos/ativos", tenants_count),
            ("Alavancagem", leverage_pct),
            ("Cobertura de renda", dividend_coverage_ratio),
        )
        if value is None and segment != "papel" or (
            value is None and segment == "papel" and name in {"P/VP", "Patrimônio líquido", "Liquidez diária"}
        )
    ]
    if missing:
        source_notes.append("N/D: " + ", ".join(missing) + ".")

    metrics: dict[str, MetricSnapshot] = {
        "p_vp": _metric(p_vp, as_of_date=pvp_date),
        "equity_brl": _metric(equity_brl, as_of_date=eq_date),
        "share_price_brl": _metric(None),
        "dividend_yield_12m_pct": _metric(None),
        "variation_12m_pct": _metric(None),
        "avg_daily_volume_brl": _metric(avg_daily_volume_brl),
        "vacancy_pct": _not_applicable() if segment == "papel" else _metric(vacancy_pct),
        "tenants_count": _not_applicable() if segment == "papel" else _metric(tenants_count),
        "leverage_pct": _metric(leverage_pct),
        "dividend_coverage_ratio": (
            _not_applicable() if segment == "papel" else _metric(dividend_coverage_ratio)
        ),
    }
    paper_metrics: PaperMetrics | None = None
    if paper is not None:
        high_grade, max_cri, legacy_flag = paper
        paper_metrics = PaperMetrics(high_grade, max_cri, legacy_flag)
        metrics.update({
            "paper.high_grade_pct": _metric(high_grade),
            "paper.max_cri_exposure_pct": _metric(max_cri),
            "paper.legacy_cri_cutoff_flag": _metric(
                None if legacy_flag == "indisponivel" else 1.0,
                note=(
                    "Safra tributária indisponível no snapshot de "
                    f"{AS_OF_DATE.isoformat()}."
                    if legacy_flag == "indisponivel" else None
                ),
            ),
        })

    return FiiAnalysisItem(
        ticker=ticker,
        segment=segment,
        p_vp=p_vp,
        equity_brl=equity_brl,
        avg_daily_volume_brl=avg_daily_volume_brl,
        vacancy_pct=vacancy_pct,
        tenants_count=tenants_count,
        leverage_pct=leverage_pct,
        dividend_coverage_ratio=dividend_coverage_ratio,
        paper_metrics=paper_metrics,
        as_of_date=AS_OF_DATE,
        source_notes=tuple(source_notes),
        empresa=empresa,
        metrics=metrics,
        share_price_brl=None,
        dividend_yield_12m_pct=None,
        variation_12m_pct=None,
    )


class FiiDataProvider:
    """Fonte normalizada em memória, sem I/O de rede na v1."""

    def load(self) -> FiiProviderResult:
        itens = (
            _build_item(
                "BTLG11", "BTG Pactual Logística", "galpoes",
                0.88, 2_120_000_000.0, 4_500_000.0, 4.2, 23, 8.5, 1.35,
            ),
            _build_item(
                "HGLG11", "CSHG Logística", "galpoes",
                0.94, 3_400_000_000.0, 12_000_000.0, 5.1, 31, 11.2, 1.22,
            ),
            _build_item(
                "XPML11", "XP Malls", "shoppings",
                1.06, 2_800_000_000.0, 9_000_000.0, 8.4, 40, 22.0, 0.95,
            ),
            _build_item(
                "KNRI11", "Kinea Renda Imobiliária", "hibrido",
                0.91, 3_100_000_000.0, 7_000_000.0, 6.7, 28, 18.5, 1.08,
                p_vp_date=DIVERGENT_DATE,
                equity_date=DIVERGENT_DATE,
            ),
            _build_item(
                "ALZR11", "Alianza Trust Renda Imobiliária", "galpoes",
                0.86, 980_000_000.0, 1_200_000.0, 3.8, 14, 5.0, 1.41,
            ),
            _build_item(
                "BRCO11", "Bresco Logística", "galpoes",
                0.97, 1_500_000_000.0, 2_400_000.0, None, None, None, None,
            ),
            _build_item(
                "HGRE11", "CSHG Real Estate", "lajes",
                1.12, 1_200_000_000.0, 800_000.0, 11.5, 9, 35.0, 0.88,
            ),
            _build_item(
                "RURA11", "CSHG Brasil Shopping", "lajes",
                0.82, 750_000_000.0, 300_000.0, 2.1, 6, 6.0, 1.50,
            ),
            _build_item(
                "KNIP11", "Kinea IPO & Secondary Properties", "papel",
                0.93, 1_800_000_000.0, 6_000_000.0, None, None, 4.0, None,
                paper=(78.0, 12.0, "ate_2026"),
            ),
            _build_item(
                "HGCR11", "CSHG Recebíveis Imobiliários", "papel",
                1.04, 1_100_000_000.0, 2_500_000.0, None, None, 9.0, None,
                paper=(65.0, 22.0, "misto"),
            ),
            _build_item(
                "BTCI11", "BTG Pactual Credito Imobiliario", "papel",
                0.89, 920_000_000.0, 1_800_000.0, None, None, 3.0, None,
                paper=(None, None, "indisponivel"),
            ),
            _build_item(
                "SPSW11", "SPDI Shopping", "papel",
                0.84, 1_300_000_000.0, 900_000.0, None, None, 15.0, None,
                paper=(55.0, 28.0, "recentes"),
            ),
        )
        source_health = (
            FiiSourceHealth(
                nome="Snapshot normalizado local",
                status="disponivel",
                competencia=AS_OF_DATE,
                observacao="Dados de referência da SPEC; nenhuma fonte externa foi consultada.",
            ),
            FiiSourceHealth(
                nome="Relatórios gerenciais dos fundos",
                status="divergente",
                competencia=AS_OF_DATE,
                observacao="KNRI11 possui P/VP e patrimônio com data-base anterior à competência gerencial.",
            ),
        )
        avisos = (
            "Snapshot ilustrativo de referência; substitua por fonte autorizada antes de uso decisório.",
            "Nenhum indicador ausente foi estimado; valores N/D permanecem sinalizados.",
        )
        return FiiProviderResult(itens=itens, source_health=source_health, avisos=avisos)
