from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import threading

from app.core.config import settings
from app.models.company_screening import AnnualFinancials, CompanyStatements
from app.models.valuation import Fundamentals
from app.repositories.firestore_store import create_client

logger = logging.getLogger(__name__)

METRICS_CACHE_VERSION = 2


@dataclass(frozen=True)
class CompanyMetricsEntry:
    coletado_em: datetime
    fundamentos: Fundamentals
    statements: CompanyStatements | None


def _entry_to_dict(entry: CompanyMetricsEntry) -> dict:
    return {
        "coletado_em": entry.coletado_em.isoformat(),
        "fundamentos": asdict(entry.fundamentos),
        "statements": asdict(entry.statements) if entry.statements is not None else None,
    }


def _entry_from_dict(data: dict) -> CompanyMetricsEntry:
    if not isinstance(data, dict):
        raise ValueError("Entrada de cache de métricas inválida.")
    coletado_em = datetime.fromisoformat(data["coletado_em"])
    if coletado_em.tzinfo is None:
        coletado_em = coletado_em.replace(tzinfo=timezone.utc)
    fund_raw = data["fundamentos"]
    if not isinstance(fund_raw, dict):
        raise ValueError("Fundamentos ausentes na entrada de cache.")
    fundamentos = Fundamentals(**fund_raw)

    stmt_raw = data.get("statements")
    statements: CompanyStatements | None = None
    if stmt_raw is not None:
        if not isinstance(stmt_raw, dict):
            raise ValueError("Statements inválidos na entrada de cache.")
        anos = tuple(AnnualFinancials(**item) for item in stmt_raw.get("anos", ()))
        statements = CompanyStatements(
            anos=anos,
            fonte=stmt_raw.get("fonte", "Yahoo Finance"),
            avisos=tuple(stmt_raw.get("avisos", ())),
            lucro_ttm=stmt_raw.get("lucro_ttm"),
            patrimonio_recente=stmt_raw.get("patrimonio_recente"),
            data_base=stmt_raw.get("data_base"),
        )
    return CompanyMetricsEntry(
        coletado_em=coletado_em,
        fundamentos=fundamentos,
        statements=statements,
    )


class CompanyMetricsCache:
    """Contrato base para cache de fundamentos e demonstrativos por ativo."""

    def get(self, ticker: str) -> CompanyMetricsEntry | None:
        raise NotImplementedError

    def set(self, ticker: str, entry: CompanyMetricsEntry) -> None:
        raise NotImplementedError


class JsonCompanyMetricsCache(CompanyMetricsCache):
    def __init__(self, path: str | Path | None = None, ttl_hours: int | None = None) -> None:
        self.path = Path(path or settings.company_screening_metrics_path)
        configured_ttl = ttl_hours if ttl_hours is not None else settings.company_screening_metrics_ttl_hours
        self.ttl = timedelta(hours=configured_ttl if configured_ttl >= 1 else 24)
        self._lock = threading.Lock()
        self.warnings: list[str] = []

    def _read_all(self) -> dict[str, dict]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("Cache de métricas ilegível: tipo=%s", type(exc).__name__)
            self.warnings.append("Cache de métricas corrompido; dados serão recoletados.")
            return {}
        if not isinstance(raw, dict) or raw.get("versao", 1) != METRICS_CACHE_VERSION:
            self.warnings.append("Cache de métricas em formato inválido; dados serão recoletados.")
            return {}
        items = raw.get("itens")
        return items if isinstance(items, dict) else {}

    def _write_all(self, items: dict[str, dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"versao": METRICS_CACHE_VERSION, "itens": items}
        tmp_path = self.path.with_name(f".{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_path, self.path)

    def get(self, ticker: str) -> CompanyMetricsEntry | None:
        normalized = ticker.strip().upper()
        with self._lock:
            items = self._read_all()
            raw_entry = items.get(normalized)
        if raw_entry is None:
            return None
        try:
            entry = _entry_from_dict(raw_entry)
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("Entrada de cache de métricas inválida: ticker=%s tipo=%s", normalized, type(exc).__name__)
            return None
        if datetime.now(timezone.utc) - entry.coletado_em >= self.ttl:
            return None
        return entry

    def set(self, ticker: str, entry: CompanyMetricsEntry) -> None:
        normalized = ticker.strip().upper()
        with self._lock:
            items = self._read_all()
            items[normalized] = _entry_to_dict(entry)
            self._write_all(items)


class FirestoreCompanyMetricsCache(CompanyMetricsCache):
    def __init__(
        self,
        client=None,
        collection: str = "empresas_screening_metricas",
        ttl_hours: int | None = None,
    ) -> None:
        self._client = client
        self.collection_name = collection
        configured_ttl = ttl_hours if ttl_hours is not None else settings.company_screening_metrics_ttl_hours
        self.ttl = timedelta(hours=configured_ttl if configured_ttl >= 1 else 24)

    @property
    def collection(self):
        if self._client is None:
            self._client = create_client()
        return self._client.collection(f"{settings.firestore_prefix}{self.collection_name}")

    def get(self, ticker: str) -> CompanyMetricsEntry | None:
        normalized = ticker.strip().upper()
        try:
            snapshot = self.collection.document(normalized).get()
        except Exception as exc:
            logger.warning(
                "Falha ao ler cache de métricas no Firestore: ticker=%s tipo=%s",
                normalized,
                type(exc).__name__,
            )
            return None
        if not snapshot.exists:
            return None
        try:
            entry = _entry_from_dict(snapshot.to_dict())
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning(
                "Cache de métricas inválido no Firestore: ticker=%s tipo=%s",
                normalized,
                type(exc).__name__,
            )
            return None
        if datetime.now(timezone.utc) - entry.coletado_em >= self.ttl:
            return None
        return entry

    def set(self, ticker: str, entry: CompanyMetricsEntry) -> None:
        normalized = ticker.strip().upper()
        try:
            self.collection.document(normalized).set(_entry_to_dict(entry))
        except Exception as exc:
            logger.warning(
                "Falha ao gravar cache de métricas no Firestore: ticker=%s tipo=%s",
                normalized,
                type(exc).__name__,
            )
