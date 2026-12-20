"""Extrator dedicado para FIIs de tijolo (vacância, imóveis, inquilinos, contratos, WALE)."""

from __future__ import annotations

import re

from src.fii.models import FieldObservation
from src.fii.pdf.evidence import extract_single_numeric_field
from src.fii.pdf.reader import PageText

_VAL = r"(?P<val>\d{1,3}(?:\.\d{3})*,\d+|\d+,\d+|\d+(?:\.\d+)?)"
_INT = r"(?P<val>\d+(?:\.\d{3})*)"

_FIELD_SPECS: dict[str, tuple[tuple[re.Pattern[str], ...], str, bool, bool]] = {
    "vacancia_fisica_pct": (
        (re.compile(rf"vac[aâ]ncia\s+f[ií]sica\s*[:\-]?\s*{_VAL}\s*%", re.IGNORECASE),),
        "%",
        True,
        False,
    ),
    "vacancia_financeira_pct": (
        (re.compile(rf"vac[aâ]ncia\s+financeira\s*[:\-]?\s*{_VAL}\s*%", re.IGNORECASE),),
        "%",
        True,
        False,
    ),
    "qtd_ativos": (
        (
            re.compile(
                rf"(?:quantidade\s+de\s+(?:im[oó]veis|ativos)|n[uú]mero\s+de\s+(?:im[oó]veis|ativos)|total\s+de\s+(?:im[oó]veis|ativos))\s*[:\-]?\s*{_INT}",
                re.IGNORECASE,
            ),
            re.compile(rf"portf[oó]lio\s+(?:composto\s+por|de)\s+{_INT}\s+(?:im[oó]veis|ativos)", re.IGNORECASE),
        ),
        "unidades",
        False,
        True,
    ),
    "qtd_inquilinos": (
        (
            re.compile(
                rf"(?:quantidade\s+de\s+(?:inquilinos|locat[aá]rios)|n[uú]mero\s+de\s+(?:inquilinos|locat[aá]rios))\s*[:\-]?\s*{_INT}",
                re.IGNORECASE,
            ),
        ),
        "unidades",
        False,
        True,
    ),
    "peso_maior_inquilino_pct": (
        (
            re.compile(
                rf"(?:maior\s+(?:inquilino|locat[aá]rio)|principal\s+(?:inquilino|locat[aá]rio))[^\n\r]{{0,30}}?{_VAL}\s*%",
                re.IGNORECASE,
            ),
        ),
        "%",
        True,
        False,
    ),
    "receita_atipica_pct": (
        (
            re.compile(
                rf"(?:contratos?\s+at[ií]picos?|receita\s+at[ií]pica)\s*[:\-]?\s*{_VAL}\s*%",
                re.IGNORECASE,
            ),
        ),
        "%",
        True,
        False,
    ),
    "receita_tipica_pct": (
        (
            re.compile(
                rf"(?:contratos?\s+t[ií]picos?|receita\s+t[ií]pica)\s*[:\-]?\s*{_VAL}\s*%",
                re.IGNORECASE,
            ),
        ),
        "%",
        True,
        False,
    ),
    "wale_anos": (
        (re.compile(rf"\bwale\s*[:\-]?\s*{_VAL}\s*anos?", re.IGNORECASE),),
        "anos",
        False,
        False,
    ),
}


def extract_tijolo_fields(
    pages: tuple[PageText, ...],
    *,
    competencia: str | None,
    fonte: str,
    coletado_em: str,
) -> tuple[dict[str, FieldObservation], list[str]]:
    """Extrai métricas operacionais de FIIs de tijolo com evidência literal obrigatória."""
    fields: dict[str, FieldObservation] = {}
    avisos: list[str] = []

    for key, (patterns, unit, is_pct, is_int) in _FIELD_SPECS.items():
        obs, field_avisos = extract_single_numeric_field(
            pages,
            patterns=patterns,
            unidade=unit,
            competencia=competencia,
            fonte=fonte,
            coletado_em=coletado_em,
            as_percentage=is_pct,
            as_int=is_int,
        )
        if obs is not None:
            fields[key] = obs
        avisos.extend(f"{key}:{a}" for a in field_avisos)

    return fields, list(dict.fromkeys(avisos))
