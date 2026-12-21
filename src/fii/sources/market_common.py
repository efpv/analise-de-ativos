"""Helpers compartilhados pelos adaptadores de mercado de FIIs."""

from __future__ import annotations

from datetime import date, datetime, timezone
from math import isfinite

from src.fii.models import FieldObservation


def parse_market_reference(raw: object) -> tuple[str, str] | None:
    """Retorna data ISO e competência mensal de uma referência da API."""
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        reference_date = date.fromisoformat(raw[:10])
    except ValueError:
        return None
    return reference_date.isoformat(), reference_date.strftime("%Y-%m")


def finite_number(raw: object, *, positive: bool = False) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not isfinite(value) or (positive and value <= 0):
        return None
    return value


def market_observation(
    *,
    value: float,
    unit: str,
    source: str,
    competence: str,
    reference_date: str,
    method: str,
) -> FieldObservation:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "valor": value,
        "valor_reportado": str(value),
        "unidade": unit,
        "competencia": competence,
        "fonte": source,
        "coletado_em": now,
        "metodologia": f"{method}; data_referencia={reference_date}",
        "pagina": None,
        "trecho_evidencia": None,
        "metodo_extracao": "api_json",
        "confianca": 1.0,
        "estado_validacao": "extraido_auto",
        "inputs_derivacao": None,
    }
