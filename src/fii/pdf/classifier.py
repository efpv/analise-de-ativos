"""Classificação conservadora de ticker, competência e categoria em PDFs de FIIs."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from src.fii.models import CategoriaFii
from src.fii.pdf.reader import PageText

_MONTHS_PT = {
    "janeiro": "01",
    "jan": "01",
    "fevereiro": "02",
    "fev": "02",
    "marco": "03",
    "mar": "03",
    "abril": "04",
    "abr": "04",
    "maio": "05",
    "mai": "05",
    "junho": "06",
    "jun": "06",
    "julho": "07",
    "jul": "07",
    "agosto": "08",
    "ago": "08",
    "setembro": "09",
    "set": "09",
    "outubro": "10",
    "out": "10",
    "novembro": "11",
    "nov": "11",
    "dezembro": "12",
    "dez": "12",
}

_TICKER_TOKEN_RE = re.compile(r"\b[A-Z]{4}11\b")
_COMP_NAME_RE = re.compile(
    r"\b(" + "|".join(_MONTHS_PT.keys()) + r")\s*(?:de\s+|/|\s)\s*(20\d{2})\b",
    re.IGNORECASE,
)
_COMP_NUM_RE = re.compile(
    r"(?:ref(?:er[eê]ncia|\.)?|compet[eê]ncia)\s*[:\-]?\s*(?:(0[1-9]|1[0-2])\s*/\s*(20\d{2})|(20\d{2})\s*-\s*(0[1-9]|1[0-2]))",
    re.IGNORECASE,
)

_TIJOLO_SIGNALS = ("vacancia fisica", "vacancia financeira", "inquilinos", "area bruta locavel", "abl", "wale", "contratos atipicos")
_PAPEL_SIGNALS = ("carteira de cri", "cris", "indexador", "ipca+", "cdi+", "high grade", "high yield", "ltv")


@dataclass(frozen=True)
class PdfClassification:
    ticker_confirmado: bool
    competencia: str | None
    categoria_aplicada: CategoriaFii
    avisos: tuple[str, ...] = ()


def _normalize_text(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).lower()


def _detect_competencia(pages: tuple[PageText, ...], suggested: str | None) -> tuple[str | None, list[str]]:
    avisos: list[str] = []
    # Prioriza as 2 primeiras páginas (capa / sumário).
    head_text = "\n".join(p.texto for p in pages[:2])
    found: set[str] = set()

    for m in _COMP_NUM_RE.finditer(head_text):
        if m.group(1) and m.group(2):
            found.add(f"{m.group(2)}-{m.group(1)}")
        elif m.group(3) and m.group(4):
            found.add(f"{m.group(3)}-{m.group(4)}")

    if not found:
        norm_head = _normalize_text(head_text)
        for m in _COMP_NAME_RE.finditer(norm_head):
            month = _MONTHS_PT.get(m.group(1).lower())
            if month:
                found.add(f"{m.group(2)}-{month}")

    if len(found) == 1:
        return next(iter(found)), avisos
    if len(found) > 1:
        avisos.append("competencia_ambigua")
        return suggested, avisos
    if suggested:
        return suggested, avisos
    avisos.append("competencia_nao_identificada")
    return None, avisos


def _infer_categoria_from_text(pages: tuple[PageText, ...]) -> CategoriaFii:
    """Usa apenas sinais estruturais claros do relatório; nunca adivinha pelo ticker."""
    norm = _normalize_text("\n".join(p.texto for p in pages))
    tijolo_hits = sum(1 for kw in _TIJOLO_SIGNALS if kw in norm)
    papel_hits = sum(1 for kw in _PAPEL_SIGNALS if kw in norm)
    if tijolo_hits >= 2 and papel_hits >= 2:
        return "hibrido"
    if tijolo_hits >= 2 and papel_hits == 0:
        return "tijolo"
    if papel_hits >= 2 and tijolo_hits == 0:
        return "papel"
    return "desconhecido"


def classify_pdf(
    pages: tuple[PageText, ...],
    *,
    expected_ticker: str,
    configured_categoria: CategoriaFii = "desconhecido",
    categoria_override_manual: bool = False,
    competencia_sugerida: str | None = None,
) -> PdfClassification:
    """Confirma ticker, identifica competência e define o perfil de extrator."""
    avisos: list[str] = []
    expected = expected_ticker.upper()
    full_upper = "\n".join(p.texto for p in pages).upper()
    head_upper = "\n".join(p.texto for p in pages[:2]).upper()

    ticker_ok = expected in full_upper
    if not ticker_ok:
        found_tickers = set(_TICKER_TOKEN_RE.findall(head_upper))
        if found_tickers and expected not in found_tickers:
            avisos.append("ticker_divergente")
        else:
            avisos.append("ticker_nao_encontrado")

    competencia, comp_avisos = _detect_competencia(pages, competencia_sugerida)
    avisos.extend(comp_avisos)

    if categoria_override_manual and configured_categoria != "desconhecido":
        categoria = configured_categoria
    elif configured_categoria != "desconhecido":
        categoria = configured_categoria
    else:
        categoria = _infer_categoria_from_text(pages)
        if categoria == "desconhecido":
            avisos.append("categoria_nao_identificada")

    return PdfClassification(
        ticker_confirmado=ticker_ok,
        competencia=competencia,
        categoria_aplicada=categoria,
        avisos=tuple(dict.fromkeys(avisos)),
    )
