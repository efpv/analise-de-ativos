"""Extrator de campos comuns em relatórios gerenciais PDF de FIIs."""

from __future__ import annotations

import re

from src.fii.models import FieldObservation
from src.fii.pdf.evidence import (
    build_pdf_observation,
    extract_single_numeric_field,
    extract_snippet,
    parse_ptbr_number,
)
from src.fii.pdf.reader import PageText

_VAL = r"(?P<val>\d{1,3}(?:\.\d{3})*,\d+|\d+,\d+|\d+(?:\.\d+)?)"
_SCALE = r"(?:\s*(?P<scale>bilh[oõ]es|bilh[aã]o|bi|milh[oõ]es|milh[aã]o|mi))?"

_PATTERNS: dict[str, tuple[tuple[re.Pattern[str], ...], str]] = {
    "patrimonio_liquido": (
        (
            re.compile(rf"patrim[oô]nio\s+l[ií]quido\s*[:\-]?\s*R\$\s*{_VAL}{_SCALE}", re.IGNORECASE),
        ),
        "BRL",
    ),
    "ativo_total": (
        (
            re.compile(rf"ativo\s+total\s*[:\-]?\s*R\$\s*{_VAL}{_SCALE}", re.IGNORECASE),
        ),
        "BRL",
    ),
    "passivo_total": (
        (
            re.compile(rf"passivo\s+total\s*[:\-]?\s*R\$\s*{_VAL}{_SCALE}", re.IGNORECASE),
        ),
        "BRL",
    ),
    "obrigacoes_cri": (
        (
            re.compile(
                rf"obriga[cç][oõ]es\s+(?:de\s+)?(?:cri|securitiza[cç][aã]o)\s*[:\-]?\s*R\$\s*{_VAL}{_SCALE}",
                re.IGNORECASE,
            ),
        ),
        "BRL",
    ),
    "caixa_tvm": (
        (
            re.compile(
                rf"(?:caixa\s*(?:e\s*tvm|/tvm)?|disponibilidades)\s*[:\-]?\s*R\$\s*{_VAL}{_SCALE}",
                re.IGNORECASE,
            ),
        ),
        "BRL",
    ),
    "valor_patrimonial_cota": (
        (
            re.compile(
                rf"(?:valor\s+patrimonial\s+(?:por\s+|/\s*)cota|vp\s*/\s*cota)\s*[:\-]?\s*R\$\s*{_VAL}",
                re.IGNORECASE,
            ),
        ),
        "BRL/cota",
    ),
    "rendimento_distribuido_cota": (
        (
            re.compile(
                rf"rendimento(?:s)?\s+(?:distribu[ií]do(?:s)?|anunciado(?:s)?)(?:\s+por\s+cota)?\s*[:\-]?\s*R\$\s*{_VAL}",
                re.IGNORECASE,
            ),
        ),
        "BRL/cota",
    ),
    "resultado_contabil_cota": (
        (
            re.compile(
                rf"resultado\s+cont[aá]bil(?:\s+por\s+cota)?\s*[:\-]?\s*R\$\s*{_VAL}",
                re.IGNORECASE,
            ),
        ),
        "BRL/cota",
    ),
    "resultado_caixa_cota": (
        (
            re.compile(
                rf"resultado\s+(?:caixa|recorrente)(?:\s+por\s+cota)?\s*[:\-]?\s*R\$\s*{_VAL}",
                re.IGNORECASE,
            ),
        ),
        "BRL/cota",
    ),
    "reserva_acumulada_cota": (
        (
            re.compile(
                rf"reserva\s+acumulada(?:\s+por\s+cota)?\s*[:\-]?\s*R\$\s*{_VAL}",
                re.IGNORECASE,
            ),
        ),
        "BRL/cota",
    ),
}

_GUIDANCE_RANGE_RE = re.compile(
    rf"guidance(?:\s+de\s+rendimento(?:s)?)?[^\n\r]{{0,40}}?R\$\s*(?P<min>\d+,\d+|\d+\.\d+)\s*(?:a|at[eé]|-)\s*R\$\s*(?P<max>\d+,\d+|\d+\.\d+)",
    re.IGNORECASE,
)


def extract_common_fields(
    pages: tuple[PageText, ...],
    *,
    competencia: str | None,
    fonte: str,
    coletado_em: str,
) -> tuple[dict[str, FieldObservation], list[str]]:
    """Extrai indicadores comuns (patrimônio, cota, resultado, reserva e guidance)."""
    fields: dict[str, FieldObservation] = {}
    avisos: list[str] = []

    for key, (patterns, unit) in _PATTERNS.items():
        obs, field_avisos = extract_single_numeric_field(
            pages,
            patterns=patterns,
            unidade=unit,
            competencia=competencia,
            fonte=fonte,
            coletado_em=coletado_em,
        )
        if obs is not None:
            fields[key] = obs
        avisos.extend(f"{key}:{a}" for a in field_avisos)

    for page in pages:
        match = _GUIDANCE_RANGE_RE.search(page.texto)
        if not match:
            continue
        min_val = parse_ptbr_number(match.group("min"))
        max_val = parse_ptbr_number(match.group("max"))
        snippet = extract_snippet(page.texto, match.start(), match.end())
        if min_val is not None and max_val is not None and min_val <= max_val:
            fields["guidance_min_cota"] = build_pdf_observation(
                valor=round(min_val, 4),
                valor_reportado=f"R$ {match.group('min')}",
                unidade="BRL/cota",
                competencia=competencia,
                fonte=fonte,
                pagina=page.pagina,
                trecho=snippet,
                confianca=0.86,
                coletado_em=coletado_em,
            )
            fields["guidance_max_cota"] = build_pdf_observation(
                valor=round(max_val, 4),
                valor_reportado=f"R$ {match.group('max')}",
                unidade="BRL/cota",
                competencia=competencia,
                fonte=fonte,
                pagina=page.pagina,
                trecho=snippet,
                confianca=0.86,
                coletado_em=coletado_em,
            )
        else:
            avisos.append("guidance:faixa_invalida")
        break

    return fields, list(dict.fromkeys(avisos))
