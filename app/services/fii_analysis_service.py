import logging
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Literal

from app.core.config import settings
from app.models.fii_analysis import FiiAnalysisItem, FiiAnalysisSnapshot
from app.repositories.fii_snapshot_repository import FiiSnapshotRepository
from app.services.fii_data_provider import FiiDataProvider

logger = logging.getLogger(__name__)

TIJOLO_SEGMENTS: tuple[str, ...] = ("galpoes", "shoppings", "lajes")
BRICK_SEGMENTS: tuple[str, ...] = (*TIJOLO_SEGMENTS, "hibrido")
GROUPS: tuple[str, ...] = (
    "segment",
    "size_liquidity",
    "vacancy_diversification",
    "leverage",
    "p_vp",
    "paper_metrics",
)
GROUP_LABELS: dict[str, str] = {
    "segment": "Classe e segmento",
    "size_liquidity": "Tamanho e liquidez",
    "vacancy_diversification": "Ocupação e diversificação",
    "leverage": "Alavancagem",
    "p_vp": "Preço sobre patrimônio",
    "paper_metrics": "Cobertura ou métricas de papel",
}
Status = Literal["passed", "failed", "failed_missing", "not_applicable", "neutral"]

PRESET_TIJOLO_DESCONTO = "tijolo-com-desconto-ref-2026"
PRESETS: dict[str, dict] = {
    PRESET_TIJOLO_DESCONTO: {
        "id": PRESET_TIJOLO_DESCONTO,
        "nome": "Tijolo com desconto — Ref. 2026",
        "filtros": {
            "segment": ["tijolo"],
            "under_nav_only": True,
            "max_vacancy_pct": 10,
            "leverage": "baixa",
            "min_equity_brl": 1_000_000_000,
            "min_avg_daily_volume_brl": 500_000,
            "min_dividend_coverage_ratio": 1.0,
        },
        "tickers": ["BTLG11", "HGLG11", "XPML11", "KNRI11"],
        "aviso": (
            "Exemplo ilustrativo, não constitui recomendação de compra. Os tickers são usados "
            "para demonstrar o preset e não representam recomendação individual."
        ),
    }
}
DISCLAIMER = (
    "Ferramenta de caráter exclusivamente educacional. A triagem não recomenda compra ou venda, "
    "não prevê renda futura e não substitui a leitura dos demonstrativos e relatórios oficiais."
)
LEGACY_RULES: dict[str, tuple[str, ...]] = {
    "ate_2026": ("ate_2026", "misto"),
    "misto": ("misto",),
    "recentes": ("recentes", "misto"),
}


def preset_definition(preset_id: str | None) -> dict | None:
    if not preset_id:
        return None
    return PRESETS.get(preset_id)


def presets() -> tuple[dict, ...]:
    return tuple(PRESETS.values())


def target_segments(segments: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    selected: list[str] = []
    for segment in segments or ():
        if segment == "tijolo":
            selected.extend(TIJOLO_SEGMENTS)
        elif segment not in selected:
            selected.append(segment)
    return tuple(selected)


def has_active_filters(filters: Mapping) -> bool:
    return any(
        (
            bool(filters.get("segment")),
            filters.get("min_equity_brl") is not None,
            filters.get("min_avg_daily_volume_brl") is not None,
            filters.get("max_vacancy_pct") is not None,
            filters.get("min_tenants_count") is not None,
            filters.get("leverage", "todos") != "todos",
            bool(filters.get("under_nav_only")),
            filters.get("min_dividend_coverage_ratio") is not None,
            filters.get("min_high_grade_pct") is not None,
            filters.get("max_cri_exposure_pct") is not None,
            filters.get("legacy_cri", "todos") != "todos",
        )
    )


def _worst(statuses: list[Status]) -> Status:
    if not statuses:
        return "not_applicable"
    if "failed_missing" in statuses:
        return "failed_missing"
    if "failed" in statuses:
        return "failed"
    if "passed" in statuses:
        return "passed"
    return "not_applicable"


def _metric_reason(item: FiiAnalysisItem, key: str) -> str:
    metric = item.metrics.get(key)
    if metric and metric.note:
        return metric.note
    return f"N/D — métrica não disponível no snapshot de {item.as_of_date.isoformat()}"


def _value_state(
    item: FiiAnalysisItem,
    key: str,
    value: float | int | None,
    *,
    minimum: float | int | None = None,
    maximum: float | int | None = None,
    exclusive_maximum: float | int | None = None,
    reason: str,
) -> tuple[Status, str | None]:
    if value is None:
        return "failed_missing", _metric_reason(item, key)
    outside = (
        (minimum is not None and value < minimum)
        or (maximum is not None and value > maximum)
        or (exclusive_maximum is not None and value >= exclusive_maximum)
    )
    return ("failed", reason) if outside else ("passed", None)


def _is_paper(item: FiiAnalysisItem) -> bool:
    return item.segment == "papel"


def _date_base_divergent(item: FiiAnalysisItem) -> bool:
    for key in ("p_vp", "equity_brl"):
        metric = item.metrics.get(key)
        if metric and metric.as_of_date and metric.as_of_date != item.as_of_date:
            return True
    return False


def _missing_metrics(item: FiiAnalysisItem) -> list[str]:
    checks: list[tuple[str, float | int | None, bool]] = [
        ("Valor da cota", item.share_price_brl, True),
        ("Dividend Yield (12m)", item.dividend_yield_12m_pct, True),
        ("Variação (12m)", item.variation_12m_pct, True),
        ("P/VP", item.p_vp, True),
        ("Patrimônio líquido", item.equity_brl, True),
        ("Liquidez diária", item.avg_daily_volume_brl, True),
        ("Vacância", item.vacancy_pct, not _is_paper(item)),
        ("Inquilinos/ativos", item.tenants_count, not _is_paper(item)),
        ("Alavancagem", item.leverage_pct, True),
        ("Cobertura de renda", item.dividend_coverage_ratio, not _is_paper(item)),
    ]
    missing = [name for name, value, applicable in checks if value is None and applicable]
    if _is_paper(item):
        paper = item.paper_metrics
        if paper is None:
            missing.extend(["High Grade", "Maior CRI/devedor", "Safra tributária"])
        else:
            if paper.high_grade_pct is None:
                missing.append("High Grade")
            if paper.max_cri_exposure_pct is None:
                missing.append("Maior CRI/devedor")
            if paper.legacy_cri_cutoff_flag == "indisponivel":
                missing.append("Safra tributária")
    return missing


def evaluate_item(
    item: FiiAnalysisItem,
    filters: Mapping,
    *,
    preset_reference: bool = False,
) -> dict:
    """Avalia os seis grupos, sem descartar métricas ausentes."""
    active = has_active_filters(filters)
    details: dict[str, Status] = {group: "neutral" for group in GROUPS}
    reasons: dict[str, str] = {}

    if not active:
        return {
            "eligible": None,
            "eligibility_flag": "N/A",
            "eligibility_details": details,
            "eligibility_reasons": {},
            "missing_metrics": _missing_metrics(item),
            "date_base_divergent": _date_base_divergent(item),
            "has_failed": False,
            "preset_reference": preset_reference,
        }

    # 1. Classe e segmento.
    if filters.get("segment"):
        targets = target_segments(filters["segment"])
        details["segment"] = "passed" if item.segment in targets else "failed"
        if details["segment"] == "failed":
            reasons["segment"] = (
                f"Segmento {item.segment} fora da seleção: {', '.join(targets)}."
            )
    else:
        details["segment"] = "not_applicable"

    # 2. Tamanho e liquidez.
    size_statuses: list[Status] = []
    min_equity = filters.get("min_equity_brl")
    if min_equity is not None:
        status, reason = _value_state(
            item,
            "equity_brl",
            item.equity_brl,
            minimum=min_equity,
            reason=f"Patrimônio líquido abaixo de R$ {min_equity:,.0f}.",
        )
        size_statuses.append(status)
        if reason:
            reasons["size_liquidity"] = reason
    min_volume = filters.get("min_avg_daily_volume_brl")
    if min_volume is not None:
        status, reason = _value_state(
            item,
            "avg_daily_volume_brl",
            item.avg_daily_volume_brl,
            minimum=min_volume,
            reason=f"Liquidez diária abaixo de R$ {min_volume:,.0f}.",
        )
        size_statuses.append(status)
        if reason and "size_liquidity" not in reasons:
            reasons["size_liquidity"] = reason
    details["size_liquidity"] = _worst(size_statuses)

    # 3. Ocupação e diversificação (não se aplica a papel).
    if _is_paper(item):
        details["vacancy_diversification"] = "not_applicable"
    else:
        occupancy_statuses: list[Status] = []
        max_vacancy = filters.get("max_vacancy_pct")
        if max_vacancy is not None:
            status, reason = _value_state(
                item,
                "vacancy_pct",
                item.vacancy_pct,
                maximum=max_vacancy,
                reason=f"Vacância acima de {max_vacancy:.1f}%.",
            )
            occupancy_statuses.append(status)
            if reason:
                reasons["vacancy_diversification"] = reason
        min_tenants = filters.get("min_tenants_count")
        if min_tenants is not None:
            status, reason = _value_state(
                item,
                "tenants_count",
                item.tenants_count,
                minimum=min_tenants,
                reason=f"Quantidade de inquilinos/ativos abaixo de {min_tenants}.",
            )
            occupancy_statuses.append(status)
            if reason and "vacancy_diversification" not in reasons:
                reasons["vacancy_diversification"] = reason
        details["vacancy_diversification"] = _worst(occupancy_statuses)

    # 4. Alavancagem.
    leverage_filter = filters.get("leverage", "todos")
    if leverage_filter == "sem":
        status, reason = _value_state(
            item,
            "leverage_pct",
            item.leverage_pct,
            maximum=5,
            reason="Alavancagem acima de 5% do patrimônio líquido.",
        )
        details["leverage"] = status
        if reason:
            reasons["leverage"] = reason
    elif leverage_filter == "baixa":
        status, reason = _value_state(
            item,
            "leverage_pct",
            item.leverage_pct,
            maximum=30,
            reason="Alavancagem acima de 30% do patrimônio líquido.",
        )
        details["leverage"] = status
        if reason:
            reasons["leverage"] = reason
    else:
        details["leverage"] = "not_applicable"

    # 5. P/VP.
    if filters.get("under_nav_only"):
        status, reason = _value_state(
            item,
            "p_vp",
            item.p_vp,
            exclusive_maximum=1,
            reason="P/VP não está abaixo de 1,00.",
        )
        details["p_vp"] = status
        if reason:
            reasons["p_vp"] = reason
    else:
        details["p_vp"] = "not_applicable"

    # 6. Cobertura de renda para tijolo/híbrido; métricas de papel para papel.
    if _is_paper(item):
        paper_statuses: list[Status] = []
        paper = item.paper_metrics
        min_high_grade = filters.get("min_high_grade_pct")
        if min_high_grade is not None:
            value = paper.high_grade_pct if paper else None
            status, reason = _value_state(
                item,
                "paper.high_grade_pct",
                value,
                minimum=min_high_grade,
                reason=f"Carteira high grade abaixo de {min_high_grade:.1f}%.",
            )
            paper_statuses.append(status)
            if reason:
                reasons["paper_metrics"] = reason
        max_cri = filters.get("max_cri_exposure_pct")
        if max_cri is not None:
            value = paper.max_cri_exposure_pct if paper else None
            status, reason = _value_state(
                item,
                "paper.max_cri_exposure_pct",
                value,
                maximum=max_cri,
                reason=f"Maior CRI/devedor acima de {max_cri:.1f}%.",
            )
            paper_statuses.append(status)
            if reason and "paper_metrics" not in reasons:
                reasons["paper_metrics"] = reason
        legacy = filters.get("legacy_cri", "todos")
        if legacy != "todos":
            flag = paper.legacy_cri_cutoff_flag if paper else "indisponivel"
            if flag == "indisponivel":
                paper_statuses.append("failed_missing")
                reasons.setdefault("paper_metrics", _metric_reason(item, "paper.legacy_cri_cutoff_flag"))
            else:
                passed = flag in LEGACY_RULES.get(legacy, ())
                paper_statuses.append("passed" if passed else "failed")
                if not passed:
                    reasons.setdefault(
                        "paper_metrics",
                        f"Safra tributária {flag} não atende ao filtro {legacy}.",
                    )
        details["paper_metrics"] = _worst(paper_statuses)
    else:
        min_coverage = filters.get("min_dividend_coverage_ratio")
        if min_coverage is not None:
            status, reason = _value_state(
                item,
                "dividend_coverage_ratio",
                item.dividend_coverage_ratio,
                minimum=min_coverage,
                reason=f"Cobertura de renda abaixo de {min_coverage:.2f}x.",
            )
            details["paper_metrics"] = status
            if reason:
                reasons["paper_metrics"] = reason
        else:
            details["paper_metrics"] = "not_applicable"

    applicable = [
        group for group in GROUPS if details[group] in {"passed", "failed", "failed_missing"}
    ]
    passed = [group for group in applicable if details[group] == "passed"]
    if not applicable:
        eligible = None
        flag = "N/A"
    else:
        eligible = len(passed) == len(applicable)
        flag = f"{len(passed)}/{len(applicable)}"
    has_failed = any(
        details[group] == "failed" for group in applicable
    ) and not preset_reference

    return {
        "eligible": eligible,
        "eligibility_flag": flag,
        "eligibility_details": details,
        "eligibility_reasons": reasons,
        "missing_metrics": _missing_metrics(item),
        "date_base_divergent": _date_base_divergent(item),
        "has_failed": has_failed,
        "preset_reference": preset_reference,
    }


def evaluate_items(
    itens: tuple[FiiAnalysisItem, ...] | list[FiiAnalysisItem],
    filters: Mapping,
    *,
    preset: dict | None = None,
) -> list[dict]:
    """Avalia e mantém itens com N/D; remove apenas reprovações explícitas."""
    forced = set(preset["tickers"]) if preset else set()
    universo = [item for item in itens if not forced or item.ticker in forced]
    resultado: list[dict] = []
    for item in universo:
        evaluation = evaluate_item(
            item, filters, preset_reference=item.ticker in forced
        )
        if evaluation.pop("has_failed"):
            continue
        evaluation["item"] = item
        resultado.append(evaluation)
    return resultado


def build_avisos(
    snapshot: FiiAnalysisSnapshot | None,
    itens: list[dict],
    cache_warnings: tuple[str, ...] = (),
) -> list[str]:
    avisos = list(cache_warnings)
    if snapshot:
        avisos.extend(snapshot.avisos)
    missing_tickers = [
        evaluation["item"].ticker for evaluation in itens if evaluation["missing_metrics"]
    ]
    if missing_tickers:
        avisos.append(
            "Métricas N/D em: " + ", ".join(missing_tickers) + ". Motivos estão nos detalhes de cada linha."
        )
    divergent = [
        evaluation["item"].ticker for evaluation in itens if evaluation["date_base_divergent"]
    ]
    if divergent:
        avisos.append(
            "Data-base divergente em: " + ", ".join(divergent) + ". Valores mantidos conforme a fonte."
        )
    if "Regra tributária" not in " ".join(avisos):
        avisos.append("Regra tributária sujeita a revisão regulatória.")
    return list(dict.fromkeys(avisos))


class FiiAnalysisService:
    def __init__(
        self,
        provider: FiiDataProvider | None = None,
        repository: FiiSnapshotRepository | None = None,
    ) -> None:
        self.provider = provider or FiiDataProvider()
        self.repository = repository or FiiSnapshotRepository()
        self._lock = threading.Lock()
        self._running = False
        self._processed = 0
        self._total = 0
        self._snapshot: FiiAnalysisSnapshot | None = None
        self._loaded = False

    @property
    def cache_warnings(self) -> tuple[str, ...]:
        return tuple(self.repository.warnings)

    def _save_progress(self, running: bool, processed: int, total: int) -> None:
        store = self.repository.state_store
        if not store:
            return
        try:
            store.set_progress({
                "executando": running,
                "processados": processed,
                "total": total,
                "atualizado_em": datetime.now(timezone.utc).isoformat(),
            })
        except OSError:
            logger.warning("Não foi possível salvar progresso dos FIIs.")

    def status(self) -> tuple[bool, int, int, FiiAnalysisSnapshot | None]:
        if self.repository.state_store:
            data = self.repository.state_store.get_snapshot()
            snapshot = self.repository.from_dict(data) if data else None
            progress = self.repository.state_store.get_progress() or {}
            running = bool(progress.get("executando")) and self._running
            return running, int(progress.get("processados", 0)), int(progress.get("total", 0)), snapshot
        with self._lock:
            if not self._loaded:
                self._snapshot = self.repository.load()
                self._loaded = True
            return self._running, self._processed, self._total, self._snapshot

    def start(self, wait: bool = False) -> bool:
        with self._lock:
            if self._running:
                return False
            self._running = True
            self._processed = 0
            self._total = 0
        self._save_progress(True, 0, 0)
        worker = threading.Thread(target=self._scan, daemon=True)
        worker.start()
        if wait:
            worker.join()
        return True

    def _scan(self) -> None:
        try:
            result = self.provider.load()
            with self._lock:
                self._total = len(result.itens)
                self._processed = len(result.itens)
            snapshot = FiiAnalysisSnapshot(
                atualizado_em=datetime.now(timezone.utc),
                total_processados=len(result.itens),
                total=len(result.itens),
                itens=result.itens,
                avisos=result.avisos,
                source_health=result.source_health,
            )
            self.repository.save(snapshot)
            with self._lock:
                self._snapshot = snapshot
                self._loaded = True
            self._save_progress(False, len(result.itens), len(result.itens))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Falha ao gerar snapshot de FIIs: tipo=%s", type(exc).__name__)
            with self._lock:
                self._processed = 0
                self._total = 0
            self._save_progress(False, 0, 0)
        finally:
            with self._lock:
                self._running = False

    def save_preferences(self, name: str, filters: Mapping) -> dict:
        cleaned = name.strip()
        if not cleaned or len(cleaned) > 80:
            raise ValueError("Informe um nome de até 80 caracteres.")
        return {
            "name": cleaned,
            "filters": dict(filters),
            "limite": 5,
            "mensagem": (
                "Combinação aceita. A persistência da v1 é feita no navegador."
            ),
        }
