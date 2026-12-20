"""Repositório Firestore e regras puras de merge/conflito para o pipeline de FIIs."""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from src.fii.config import FiiSettings, fii_collection_name
from src.fii.models import ConflictRecord, FieldObservation
from src.storage.batch_writer import BatchedWriter

logger = logging.getLogger(__name__)

LOCK_DOC_ID = "lock"
LATEST_RUN_DOC_ID = "ultima"
_TOLERANCE_ABS = 1e-6
_TOLERANCE_REL = 0.005


def sanitize_source_slug(fonte: str) -> str:
    """Converte identificador de fonte para slug seguro ``[a-z0-9_]``."""
    slug = re.sub(r"[^a-z0-9_]", "_", str(fonte or "").strip().lower())
    slug = re.sub(r"_+", "_", slug).strip("_")
    return slug or "desconhecida"


def make_indicator_doc_id(ticker: str, competencia: str, fonte: str) -> str:
    """Chave determinística ``{ticker}_{YYYY}_{MM}_{fonte_slug}``."""
    comp_slug = competencia.replace("-", "_")
    return f"{ticker.upper()}_{comp_slug}_{sanitize_source_slug(fonte)}"


def make_snapshot_doc_id(ticker: str, competencia: str) -> str:
    """Chave determinística ``{ticker}_{YYYY}_{MM}``."""
    return f"{ticker.upper()}_{competencia.replace('-', '_')}"


def make_report_id_by_sha256(ticker: str, sha256_hex: str) -> str:
    """Chave determinística de deduplicação por conteúdo (SPEC §4.4)."""
    return f"{ticker.upper()}_{sha256_hex[:24]}"


def make_report_id_by_url(ticker: str, url_oficial: str) -> str:
    """Chave determinística pré-download para falhas de acesso (SPEC §4.4)."""
    url_hash = hashlib.sha256(url_oficial.encode("utf-8")).hexdigest()[:20]
    return f"{ticker.upper()}_url_{url_hash}"


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _values_conflict(old_value: object, new_value: object) -> tuple[bool, float | None]:
    if old_value is None or new_value is None:
        return False, None
    if _is_number(old_value) and _is_number(new_value):
        old_f = float(old_value)  # type: ignore[arg-type]
        new_f = float(new_value)  # type: ignore[arg-type]
        diff = abs(new_f - old_f)
        threshold = max(_TOLERANCE_ABS, abs(old_f) * _TOLERANCE_REL)
        if diff > threshold:
            pct = round(((new_f - old_f) / abs(old_f)) * 100.0, 4) if old_f != 0 else None
            return True, pct
        return False, None
    if old_value != new_value:
        return True, None
    return False, None


def merge_monthly_fields(
    existing_doc: Mapping[str, Any] | None,
    new_campos: Mapping[str, FieldObservation],
    *,
    fonte: str,
    detectado_em: str | None = None,
) -> tuple[dict[str, FieldObservation], list[ConflictRecord], int]:
    """Mescla observações mensais sem sobrescrita silenciosa de conflitos (RF-10).

    Retorna ``(campos_mesclados, conflitos_totais, novos_conflitos)``.
    """
    now_iso = detectado_em or datetime.now(timezone.utc).isoformat()
    existing_campos_raw = (existing_doc or {}).get("campos")
    merged: dict[str, FieldObservation] = {}
    if isinstance(existing_campos_raw, Mapping):
        for k, v in existing_campos_raw.items():
            if isinstance(v, Mapping):
                merged[str(k)] = dict(v)  # type: ignore[assignment]

    existing_conflicts_raw = (existing_doc or {}).get("conflitos")
    conflicts: list[ConflictRecord] = []
    if isinstance(existing_conflicts_raw, list):
        conflicts = [dict(c) for c in existing_conflicts_raw if isinstance(c, Mapping)]  # type: ignore[misc]

    new_conflict_count = 0
    for field, obs in new_campos.items():
        if field not in merged:
            merged[field] = dict(obs)  # type: ignore[assignment]
            continue

        current = merged[field]
        current_state = current.get("estado_validacao")
        old_val = current.get("valor")
        new_val = obs.get("valor")

        if current_state == "validado_manual":
            has_conflict, diff_pct = _values_conflict(old_val, new_val)
            if has_conflict:
                conflicts.append(
                    {
                        "campo": field,
                        "valor_existente": old_val,
                        "valor_novo": new_val,
                        "fonte_conflitante": fonte,
                        "detectado_em": now_iso,
                        "diferenca_pct": diff_pct,
                    }
                )
                new_conflict_count += 1
            continue

        if old_val is None and new_val is not None:
            merged[field] = dict(obs)  # type: ignore[assignment]
            continue

        has_conflict, diff_pct = _values_conflict(old_val, new_val)
        if has_conflict:
            flagged = dict(current)
            flagged["estado_validacao"] = "revisao_necessaria"
            merged[field] = flagged  # type: ignore[assignment]
            conflicts.append(
                {
                    "campo": field,
                    "valor_existente": old_val,
                    "valor_novo": new_val,
                    "fonte_conflitante": fonte,
                    "detectado_em": now_iso,
                    "diferenca_pct": diff_pct,
                }
            )
            new_conflict_count += 1
        elif new_val is not None and current_state != "revisao_necessaria":
            merged[field] = dict(obs)  # type: ignore[assignment]

    return merged, conflicts, new_conflict_count


def _is_failed_precondition(exc: BaseException) -> bool:
    return type(exc).__name__ == "FailedPrecondition"


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class LockAlreadyHeldError(RuntimeError):
    """Já existe uma execução ativa de atualização de FIIs."""

    def __init__(self, active_run_id: str) -> None:
        super().__init__("Já existe uma atualização de FIIs em andamento.")
        self.active_run_id = active_run_id


class FiiRepository:
    """Acesso Firestore para coleções de FIIs (leitura sem I/O externo + escrita ``merge=True``)."""

    def __init__(self, settings: FiiSettings, client=None) -> None:
        self._settings = settings
        self._client = client

    def _get_client(self):
        if self._client is None:
            from src.storage.firestore_client import get_client

            self._client = get_client(self._settings)  # type: ignore[arg-type]
        return self._client

    def _col(self, name: str):
        return self._get_client().collection(fii_collection_name(self._settings, name))

    def get_auth_account(self) -> dict[str, Any] | None:
        doc = self._col("fii_autenticacao").document("owner").get()
        return doc.to_dict() if getattr(doc, "exists", False) else None

    def create_auth_account(self, payload: dict[str, Any]) -> None:
        self._col("fii_autenticacao").document("owner").create(payload)

    def get_fii(self, ticker: str) -> dict[str, Any] | None:
        doc = self._col("fiis").document(ticker.upper()).get()
        return doc.to_dict() if getattr(doc, "exists", False) else None

    def list_fiis(
        self,
        *,
        categoria: str | None = None,
        situacao: str | None = None,
        limite: int = 200,
    ) -> list[dict[str, Any]]:
        query = self._col("fiis")
        if categoria:
            query = query.where("categoria", "==", categoria)
        if situacao:
            query = query.where("situacao", "==", situacao)
        rows = [doc.to_dict() for doc in query.stream() if getattr(doc, "exists", True)]
        rows.sort(key=lambda item: str(item.get("ticker") or ""))
        return rows[: max(1, limite)]

    def get_indicator(self, doc_id: str) -> dict[str, Any] | None:
        doc = self._col("fii_indicadores_mensais").document(doc_id).get()
        return doc.to_dict() if getattr(doc, "exists", False) else None

    def list_indicadores(
        self,
        ticker: str,
        *,
        competencia_inicio: str | None = None,
        competencia_fim: str | None = None,
        fonte: str | None = None,
    ) -> list[dict[str, Any]]:
        ticker = ticker.upper()
        col = self._col("fii_indicadores_mensais")
        try:
            docs = list(col.where("ticker", "==", ticker).order_by("competencia", direction="DESCENDING").stream())
        except Exception as exc:
            if not _is_failed_precondition(exc):
                raise
            logger.warning("fii_indice_ausente_fallback", extra={"colecao": "fii_indicadores_mensais"})
            docs = list(col.where("ticker", "==", ticker).stream())

        rows = [doc.to_dict() for doc in docs if getattr(doc, "exists", True)]
        if fonte:
            rows = [r for r in rows if r.get("fonte") == fonte]
        if competencia_inicio:
            rows = [r for r in rows if str(r.get("competencia") or "") >= competencia_inicio]
        if competencia_fim:
            rows = [r for r in rows if str(r.get("competencia") or "") <= competencia_fim]
        rows.sort(key=lambda r: (str(r.get("competencia") or ""), str(r.get("fonte") or "")), reverse=True)
        return rows

    def get_report(self, relatorio_id: str) -> dict[str, Any] | None:
        doc = self._col("fii_relatorios_gerenciais").document(relatorio_id).get()
        return doc.to_dict() if getattr(doc, "exists", False) else None

    def find_processed_report_by_url(self, ticker: str, url_oficial: str) -> dict[str, Any] | None:
        ticker = ticker.upper()
        for row in self.list_relatorios(ticker, limite=200):
            if row.get("url_oficial") == url_oficial and row.get("status") == "processado":
                return row
        return None

    def list_relatorios(self, ticker: str, *, limite: int = 50) -> list[dict[str, Any]]:
        ticker = ticker.upper()
        col = self._col("fii_relatorios_gerenciais")
        try:
            docs = list(col.where("ticker", "==", ticker).order_by("data_publicacao", direction="DESCENDING").stream())
        except Exception as exc:
            if not _is_failed_precondition(exc):
                raise
            logger.warning("fii_indice_ausente_fallback", extra={"colecao": "fii_relatorios_gerenciais"})
            docs = list(col.where("ticker", "==", ticker).stream())

        rows = [doc.to_dict() for doc in docs if getattr(doc, "exists", True)]
        rows.sort(key=lambda r: str(r.get("data_publicacao") or ""), reverse=True)
        return rows[: max(1, limite)]

    def get_latest_snapshot(self, ticker: str) -> dict[str, Any] | None:
        ticker = ticker.upper()
        col = self._col("fii_snapshots")
        rows = [doc.to_dict() for doc in col.where("ticker", "==", ticker).stream() if getattr(doc, "exists", True)]
        if not rows:
            return None
        rows.sort(key=lambda r: str(r.get("competencia") or ""), reverse=True)
        return rows[0]

    def list_snapshots(self, *, limite: int = 500) -> list[dict[str, Any]]:
        """Lista snapshots da coleção ``fii_snapshots`` (mais recentes primeiro).

        A triagem precisa do snapshot mais recente por ticker. A consulta não
        exige índice composto: ordenamos em memória após uma única leitura.
        """
        col = self._col("fii_snapshots")
        rows = [doc.to_dict() for doc in col.stream() if getattr(doc, "exists", True)]
        rows.sort(
            key=lambda r: (
                str(r.get("competencia") or ""),
                str(r.get("ticker") or ""),
            ),
            reverse=True,
        )
        return rows[: max(1, limite)]

    def list_snapshot_history(self, ticker: str, *, limite: int = 60) -> list[dict[str, Any]]:
        ticker = ticker.upper()
        col = self._col("fii_snapshots")
        rows = [
            doc.to_dict()
            for doc in col.where("ticker", "==", ticker).stream()
            if getattr(doc, "exists", True)
        ]
        rows.sort(key=lambda r: str(r.get("competencia") or ""), reverse=True)
        return rows[: max(1, limite)]

    def save_snapshot(self, doc_id: str, payload: dict[str, Any]) -> None:
        """Persiste um snapshot manual/importado com ``merge=True``."""
        self.write_documents([("fii_snapshots", doc_id, payload)])

    def get_execution(self, run_id: str) -> dict[str, Any] | None:
        doc = self._col("fii_execucoes").document(run_id).get()
        return doc.to_dict() if getattr(doc, "exists", False) else None

    def get_current_execution(self) -> dict[str, Any] | None:
        lock_doc = self.get_execution(LOCK_DOC_ID)
        if lock_doc and lock_doc.get("status") == "executando" and lock_doc.get("run_id"):
            expires = _parse_iso(lock_doc.get("expira_em"))
            still_active = expires is None or datetime.now(timezone.utc) < expires
            if still_active:
                active = self.get_execution(str(lock_doc["run_id"]))
                if active:
                    return active
        latest = self.get_execution(LATEST_RUN_DOC_ID)
        if latest and latest.get("run_id"):
            detail = self.get_execution(str(latest["run_id"]))
            return detail or latest
        return latest

    def write_documents(self, items: list[tuple[str, str, dict[str, Any]]]) -> None:
        """Grava ``(colecao, doc_id, payload)`` em lotes de até 500 ops com ``merge=True``."""
        if not items:
            return
        with BatchedWriter(
            self._get_client(),
            batch_size=self._settings.batch_size,
            max_retries=max(1, self._settings.max_retries),
            base_delay=self._settings.retry_backoff,
        ) as writer:
            for collection, doc_id, payload in items:
                ref = self._col(collection).document(doc_id)
                writer.set(ref, payload, merge=True)

    def save_execution(self, run_id: str, payload: dict[str, Any], *, update_latest: bool = False) -> None:
        items: list[tuple[str, str, dict[str, Any]]] = [("fii_execucoes", run_id, payload)]
        if update_latest:
            items.append(
                (
                    "fii_execucoes",
                    LATEST_RUN_DOC_ID,
                    {
                        "run_id": run_id,
                        "status": payload.get("status"),
                        "modo": payload.get("modo"),
                        "escopo": payload.get("escopo"),
                        "iniciado_em": payload.get("iniciado_em"),
                        "atualizado_em": payload.get("atualizado_em"),
                        "finalizado_em": payload.get("finalizado_em"),
                        "duracao_ms": payload.get("duracao_ms"),
                        "contadores": payload.get("contadores"),
                    },
                )
            )
        self.write_documents(items)

    def acquire_lock(self, run_id: str, *, now: datetime | None = None) -> bool:
        """Adquire ``fii_execucoes/lock`` atomicamente via transação quando suportado."""
        current_time = now or datetime.now(timezone.utc)
        expires = current_time + timedelta(seconds=self._settings.stale_run_seconds)
        lock_ref = self._col("fii_execucoes").document(LOCK_DOC_ID)
        client = self._get_client()

        def _payload(replaced: bool) -> dict[str, Any]:
            data: dict[str, Any] = {
                "run_id": run_id,
                "status": "executando",
                "iniciado_em": current_time.isoformat(),
                "heartbeat_em": current_time.isoformat(),
                "expira_em": expires.isoformat(),
            }
            if replaced:
                data["lock_expirado_substituido"] = True
            return data

        if hasattr(client, "transaction"):
            try:
                from google.cloud import firestore as gc_firestore

                transaction = client.transaction()

                @gc_firestore.transactional
                def _txn(txn):
                    snap = lock_ref.get(transaction=txn)
                    replaced = False
                    if getattr(snap, "exists", False):
                        existing = snap.to_dict() or {}
                        exp_dt = _parse_iso(existing.get("expira_em"))
                        if existing.get("status") == "executando" and exp_dt and current_time < exp_dt:
                            raise LockAlreadyHeldError(str(existing.get("run_id") or ""))
                        replaced = True
                    txn.set(lock_ref, _payload(replaced), merge=True)
                    return replaced

                return bool(_txn(transaction))
            except LockAlreadyHeldError:
                raise
            except ImportError:  # pragma: no cover - fallback em testes sem google-cloud-firestore
                pass

        snap = lock_ref.get()
        replaced = False
        if getattr(snap, "exists", False):
            existing = snap.to_dict() or {}
            exp_dt = _parse_iso(existing.get("expira_em"))
            if existing.get("status") == "executando" and exp_dt and current_time < exp_dt:
                raise LockAlreadyHeldError(str(existing.get("run_id") or ""))
            replaced = True
        lock_ref.set(_payload(replaced), merge=True)
        return replaced

    def heartbeat_lock(self, run_id: str, *, now: datetime | None = None) -> None:
        current_time = now or datetime.now(timezone.utc)
        expires = current_time + timedelta(seconds=self._settings.stale_run_seconds)
        self._col("fii_execucoes").document(LOCK_DOC_ID).set(
            {
                "run_id": run_id,
                "status": "executando",
                "heartbeat_em": current_time.isoformat(),
                "expira_em": expires.isoformat(),
            },
            merge=True,
        )

    def release_lock(self, run_id: str, *, now: datetime | None = None) -> None:
        current_time = now or datetime.now(timezone.utc)
        lock_ref = self._col("fii_execucoes").document(LOCK_DOC_ID)
        snap = lock_ref.get()
        if getattr(snap, "exists", False):
            existing = snap.to_dict() or {}
            if existing.get("run_id") and existing.get("run_id") != run_id:
                return
        lock_ref.set(
            {
                "run_id": run_id,
                "status": "livre",
                "finalizado_em": current_time.isoformat(),
                "expira_em": current_time.isoformat(),
            },
            merge=True,
        )
