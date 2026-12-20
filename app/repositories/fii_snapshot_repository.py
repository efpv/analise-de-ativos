import json
import logging
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app.core.config import settings
from app.models.fii_analysis import (
    FiiAnalysisItem,
    FiiAnalysisSnapshot,
    FiiSourceHealth,
    MetricSnapshot,
    PaperMetrics,
)

logger = logging.getLogger(__name__)
SNAPSHOT_VERSION = 1


class FiiSnapshotRepository:
    """Snapshot local versionado, com histórico e opção Firestore."""

    def __init__(
        self,
        snapshot_path: str | Path | None = None,
        history_path: str | Path | None = None,
        state_store=None,
    ) -> None:
        self.path = Path(snapshot_path or settings.fii_analysis_snapshot_path)
        self.history_path = Path(history_path or settings.fii_analysis_history_path)
        if state_store is not None:
            self.state_store = state_store
        elif settings.storage_backend == "firestore":
            from app.repositories.firestore_store import FirestoreStateStore

            self.state_store = FirestoreStateStore(collection="fiis_analysis")
        else:
            self.state_store = None
        self.warnings: list[str] = []

    @staticmethod
    def to_dict(snapshot: FiiAnalysisSnapshot) -> dict:
        return {
            "versao": SNAPSHOT_VERSION,
            "atualizado_em": snapshot.atualizado_em.isoformat(),
            "competencia": (
                snapshot.itens[0].as_of_date.isoformat() if snapshot.itens else None
            ),
            "total_processados": snapshot.total_processados,
            "total": snapshot.total,
            "avisos": list(snapshot.avisos),
            "source_health": [
                {
                    "nome": item.nome,
                    "status": item.status,
                    "competencia": item.competencia.isoformat() if item.competencia else None,
                    "observacao": item.observacao,
                }
                for item in snapshot.source_health
            ],
            "itens": [
                {
                    "ticker": item.ticker,
                    "empresa": item.empresa,
                    "segment": item.segment,
                    "share_price_brl": item.share_price_brl,
                    "dividend_yield_12m_pct": item.dividend_yield_12m_pct,
                    "variation_12m_pct": item.variation_12m_pct,
                    "p_vp": item.p_vp,
                    "equity_brl": item.equity_brl,
                    "avg_daily_volume_brl": item.avg_daily_volume_brl,
                    "vacancy_pct": item.vacancy_pct,
                    "tenants_count": item.tenants_count,
                    "leverage_pct": item.leverage_pct,
                    "dividend_coverage_ratio": item.dividend_coverage_ratio,
                    "paper_metrics": (
                        {
                            "high_grade_pct": item.paper_metrics.high_grade_pct,
                            "max_cri_exposure_pct": item.paper_metrics.max_cri_exposure_pct,
                            "legacy_cri_cutoff_flag": item.paper_metrics.legacy_cri_cutoff_flag,
                        }
                        if item.paper_metrics else None
                    ),
                    "as_of_date": item.as_of_date.isoformat(),
                    "source_notes": list(item.source_notes),
                    "metrics": {
                        key: {
                            "value": metric.value,
                            "as_of_date": (
                                metric.as_of_date.isoformat() if metric.as_of_date else None
                            ),
                            "source": metric.source,
                            "quality": metric.quality,
                            "note": metric.note,
                        }
                        for key, metric in item.metrics.items()
                    },
                }
                for item in snapshot.itens
            ],
        }

    @staticmethod
    def from_dict(data: dict) -> FiiAnalysisSnapshot:
        if not isinstance(data, dict):
            raise ValueError("Snapshot deve ser um objeto JSON.")
        version = data.get("versao", 1)
        if version != SNAPSHOT_VERSION:
            raise ValueError(f"Versão de snapshot desconhecida: {version}")
        parsed_items: list[FiiAnalysisItem] = []
        for raw in data["itens"]:
            paper = raw.get("paper_metrics")
            metrics: dict[str, MetricSnapshot] = {}
            for key, metric in (raw.get("metrics") or {}).items():
                metrics[key] = MetricSnapshot(
                    value=metric.get("value"),
                    as_of_date=(
                        date.fromisoformat(metric["as_of_date"])
                        if metric.get("as_of_date") else None
                    ),
                    source=metric.get("source", "indisponivel"),
                    quality=metric.get("quality", "indisponivel"),
                    note=metric.get("note"),
                )
            parsed_items.append(
                FiiAnalysisItem(
                    ticker=raw["ticker"],
                    empresa=raw.get("empresa", ""),
                    segment=raw["segment"],
                    share_price_brl=raw.get("share_price_brl"),
                    dividend_yield_12m_pct=raw.get("dividend_yield_12m_pct"),
                    variation_12m_pct=raw.get("variation_12m_pct"),
                    p_vp=raw.get("p_vp"),
                    equity_brl=raw.get("equity_brl"),
                    avg_daily_volume_brl=raw.get("avg_daily_volume_brl"),
                    vacancy_pct=raw.get("vacancy_pct"),
                    tenants_count=raw.get("tenants_count"),
                    leverage_pct=raw.get("leverage_pct"),
                    dividend_coverage_ratio=raw.get("dividend_coverage_ratio"),
                    paper_metrics=(
                        PaperMetrics(
                            paper.get("high_grade_pct"),
                            paper.get("max_cri_exposure_pct"),
                            paper.get("legacy_cri_cutoff_flag", "indisponivel"),
                        )
                        if paper else None
                    ),
                    as_of_date=date.fromisoformat(raw["as_of_date"]),
                    source_notes=tuple(raw.get("source_notes", ())),
                    metrics=metrics,
                )
            )
        return FiiAnalysisSnapshot(
            atualizado_em=datetime.fromisoformat(data["atualizado_em"]),
            total_processados=int(data.get("total_processados", len(parsed_items))),
            total=int(data.get("total", len(parsed_items))),
            itens=tuple(parsed_items),
            avisos=tuple(data.get("avisos", ())),
            source_health=tuple(
                FiiSourceHealth(
                    nome=item["nome"],
                    status=item.get("status", "indisponivel"),
                    competencia=(
                        date.fromisoformat(item["competencia"])
                        if item.get("competencia") else None
                    ),
                    observacao=item.get("observacao", ""),
                )
                for item in data.get("source_health", ())
            ),
            versao=int(data.get("versao", 1)),
        )

    def load(self) -> FiiAnalysisSnapshot | None:
        self.warnings = []
        try:
            data = (
                self.state_store.get_snapshot()
                if self.state_store
                else json.loads(self.path.read_text(encoding="utf-8"))
            )
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            logger.warning("Cache de FIIs ilegível: tipo=%s", type(exc).__name__)
            self.warnings.append("Cache de FIIs inválido; gere o snapshot novamente.")
            return None
        if not data:
            return None
        try:
            snapshot = self.from_dict(data)
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("Cache de FIIs em formato inválido: tipo=%s", type(exc).__name__)
            self.warnings.append("Cache de FIIs inválido; gere o snapshot novamente.")
            return None

        ttl = getattr(settings, "fii_analysis_ttl_hours", 24)
        if ttl > 0 and datetime.now(timezone.utc) - snapshot.atualizado_em > timedelta(hours=ttl):
            self.warnings.append("Snapshot de FIIs expirado; atualize os dados.")
            return None
        return snapshot

    def _archive_previous(self) -> None:
        if self.state_store or not self.path.exists():
            return
        try:
            self.history_path.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            shutil.copy2(self.path, self.history_path / f"fiis-{stamp}.json")
        except OSError as exc:
            logger.warning("Não foi possível arquivar snapshot anterior de FIIs: tipo=%s", type(exc).__name__)

    def save(self, snapshot: FiiAnalysisSnapshot) -> None:
        data = self.to_dict(snapshot)
        if self.state_store:
            self.state_store.set_snapshot(data)
            return
        self._archive_previous()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_name(self.path.name + ".tmp")
        temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp_path.replace(self.path)
