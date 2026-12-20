"""Extrator dedicado para FIIs de papel (indexadores CRI e classificação de risco declarada).

Regra PRD §8.1: ``cris_high_grade_pct`` e ``cris_high_yield_pct`` só são
preenchidos quando explicitamente declarados pelo administrador no documento.
Nunca inferir rating a partir de devedor ou indexador.
"""

from __future__ import annotations

import re

from src.fii.models import FieldObservation
from src.fii.pdf.evidence import extract_single_numeric_field
from src.fii.pdf.reader import PageText

_VAL = r"(?P<val>\d{1,3}(?:\.\d{3})*,\d+|\d+,\d+|\d+(?:\.\d+)?)"
_INDEXER_KEYS = (
    "indexador_ipca_pct",
    "indexador_cdi_pct",
    "indexador_igpm_pct",
    "indexador_outros_pct",
)

_FIELD_SPECS: dict[str, tuple[re.Pattern[str], ...]] = {
    "indexador_ipca_pct": (
        re.compile(rf"\bipca(?:\s*\+)?\s*[:\-]?\s*{_VAL}\s*%", re.IGNORECASE),
    ),
    "indexador_cdi_pct": (
        re.compile(rf"\bcdi(?:\s*\+)?\s*[:\-]?\s*{_VAL}\s*%", re.IGNORECASE),
    ),
    "indexador_igpm_pct": (
        re.compile(rf"\bigp[\-\s]?m(?:\s*\+)?\s*[:\-]?\s*{_VAL}\s*%", re.IGNORECASE),
    ),
    "indexador_outros_pct": (
        re.compile(rf"\boutros\s+indexadores?\s*[:\-]?\s*{_VAL}\s*%", re.IGNORECASE),
    ),
    "cris_high_grade_pct": (
        re.compile(rf"high\s*[\-\s]?\s*grade\s*[:\-]?\s*{_VAL}\s*%", re.IGNORECASE),
    ),
    "cris_high_yield_pct": (
        re.compile(rf"high\s*[\-\s]?\s*yield\s*[:\-]?\s*{_VAL}\s*%", re.IGNORECASE),
    ),
}


def extract_papel_fields(
    pages: tuple[PageText, ...],
    *,
    competencia: str | None,
    fonte: str,
    coletado_em: str,
) -> tuple[dict[str, FieldObservation], list[str]]:
    """Extrai exposição a indexadores e classificação de risco explicitamente reportada."""
    fields: dict[str, FieldObservation] = {}
    avisos: list[str] = []

    for key, patterns in _FIELD_SPECS.items():
        obs, field_avisos = extract_single_numeric_field(
            pages,
            patterns=patterns,
            unidade="%",
            competencia=competencia,
            fonte=fonte,
            coletado_em=coletado_em,
            as_percentage=True,
        )
        if obs is not None:
            fields[key] = obs
        avisos.extend(f"{key}:{a}" for a in field_avisos)

    # Validação de sanidade (PRD §13): soma de indexadores > 105% sinaliza revisão.
    indexer_vals = [
        float(fields[k]["valor"])  # type: ignore[arg-type]
        for k in _INDEXER_KEYS
        if k in fields and isinstance(fields[k].get("valor"), (int, float))
    ]
    if indexer_vals and sum(indexer_vals) > 105.0:
        avisos.append("indexadores_soma_acima_105")
        for k in _INDEXER_KEYS:
            if k in fields and fields[k].get("valor") is not None:
                flagged = dict(fields[k])
                flagged["estado_validacao"] = "revisao_necessaria"
                fields[k] = flagged  # type: ignore[assignment]

    return fields, list(dict.fromkeys(avisos))
