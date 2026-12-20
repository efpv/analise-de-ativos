"""Builders de evidência e parsing numérico pt-BR para extração de PDF."""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from src.fii.models import FieldObservation, ValidationState

AUTO_CONFIDENCE_THRESHOLD = 0.85
MAX_EVIDENCE_CHARS = 280


def collapse_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def extract_snippet(text: str, start: int, end: int, *, max_len: int = MAX_EVIDENCE_CHARS) -> str:
    """Recorta e colapsa um trecho literal ao redor do match (até ``max_len`` chars)."""
    pad = max(20, (max_len - (end - start)) // 2)
    left = max(0, start - pad)
    right = min(len(text), end + pad)
    snippet = collapse_whitespace(text[left:right])
    if len(snippet) > max_len:
        return snippet[: max_len - 3].rstrip() + "..."
    return snippet


def parse_ptbr_number(raw: str | None) -> float | None:
    """Converte número em português (ex.: ``1.234,56``, ``8,4%``, ``106.5``)."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    text = (
        text.replace("R$", "")
        .replace("%", "")
        .replace("\u00a0", "")
        .replace(" ", "")
        .strip()
    )
    if not text:
        return None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    elif "." in text and len(text.rsplit(".", 1)[-1]) == 3 and text.count(".") >= 1:
        # "1.234" ou "1.234.567" em PDF pt-BR costuma ser milhar.
        text = text.replace(".", "")
    try:
        num = float(text)
    except ValueError:
        return None
    if not math.isfinite(num):
        return None
    return -num if negative else num


def validate_percentage(value: float | None) -> tuple[float | None, bool]:
    if value is None:
        return None, True
    if 0.0 <= value <= 100.0:
        return value, True
    return None, False


def validate_non_negative_int(value: float | None) -> tuple[int | None, bool]:
    if value is None:
        return None, True
    if value < 0 or abs(value - round(value)) > 1e-6:
        return None, False
    return int(round(value)), True


def build_pdf_observation(
    *,
    valor: float | int | str | list | None,
    valor_reportado: str | None,
    unidade: str | None,
    competencia: str | None,
    fonte: str,
    pagina: int | None,
    trecho: str | None,
    metodo: str = "pdf_regex_v1",
    confianca: float | None = 0.85,
    metodologia: str | None = None,
    coletado_em: str | None = None,
    force_review: bool = False,
) -> FieldObservation:
    """Constrói :class:`FieldObservation` exigindo página + trecho para valores não nulos (O3)."""
    collected = coletado_em or datetime.now(timezone.utc).isoformat()
    snippet = collapse_whitespace(trecho or "")
    if len(snippet) > MAX_EVIDENCE_CHARS:
        snippet = snippet[: MAX_EVIDENCE_CHARS - 3].rstrip() + "..."

    final_val = valor
    final_conf = confianca
    state: ValidationState

    if final_val is None:
        state = "revisao_necessaria" if force_review else "ausente"
        final_conf = None
    elif pagina is None or pagina < 1 or not snippet:
        # Invariante O3/RF-08: nunca persistir valor de PDF sem página e evidência literal.
        final_val = None
        final_conf = None
        state = "revisao_necessaria"
    elif force_review or confianca is None or confianca < AUTO_CONFIDENCE_THRESHOLD:
        state = "revisao_necessaria"
    else:
        state = "extraido_auto"

    return {
        "valor": final_val,
        "valor_reportado": valor_reportado,
        "unidade": unidade,
        "competencia": competencia,
        "fonte": fonte,
        "coletado_em": collected,
        "metodologia": metodologia,
        "pagina": pagina if pagina is not None and pagina >= 1 else None,
        "trecho_evidencia": snippet or None,
        "metodo_extracao": metodo,
        "confianca": final_conf,
        "estado_validacao": state,
        "inputs_derivacao": None,
    }


def extract_single_numeric_field(
    pages,
    *,
    patterns: tuple[re.Pattern[str], ...],
    unidade: str | None,
    competencia: str | None,
    fonte: str,
    coletado_em: str,
    multiplier: float = 1.0,
    as_percentage: bool = False,
    as_int: bool = False,
    confianca: float = 0.88,
    tolerance_rel: float = 0.01,
    metodologia: str | None = None,
) -> tuple[FieldObservation | None, list[str]]:
    """Extrai um campo numérico verificando ambiguidade (múltiplos candidatos divergentes)."""
    avisos: list[str] = []
    candidates: list[tuple[float | int, str, int, str, bool]] = []

    for page in pages:
        text = page.texto
        for pattern in patterns:
            for match in pattern.finditer(text):
                raw_num = match.group("val")
                parsed = parse_ptbr_number(raw_num)
                if parsed is None:
                    continue
                unit_word = ""
                if "scale" in match.groupdict() and match.group("scale"):
                    unit_word = match.group("scale").strip().lower()
                scale = multiplier
                if unit_word.startswith("bi"):
                    scale = 1_000_000_000.0
                elif unit_word.startswith("mi"):
                    scale = 1_000_000.0
                scaled = parsed * scale

                snippet = extract_snippet(text, match.start(), match.end())
                reported = match.group(0).strip()
                if as_percentage:
                    checked, ok = validate_percentage(scaled)
                    if not ok:
                        avisos.append("faixa_invalida")
                        candidates.append((scaled, reported, page.pagina, snippet, False))
                        continue
                    final_v: float | int = round(checked, 4) if checked is not None else 0.0
                elif as_int:
                    checked_i, ok = validate_non_negative_int(scaled)
                    if not ok or checked_i is None:
                        avisos.append("faixa_invalida")
                        candidates.append((scaled, reported, page.pagina, snippet, False))
                        continue
                    final_v = checked_i
                else:
                    final_v = round(scaled, 4)
                candidates.append((final_v, reported, page.pagina, snippet, True))

    if not candidates:
        return None, avisos

    valid = [c for c in candidates if c[4]]
    if not valid:
        _, reported, pagina, snippet, _ = candidates[0]
        return (
            build_pdf_observation(
                valor=None,
                valor_reportado=reported,
                unidade=unidade,
                competencia=competencia,
                fonte=fonte,
                pagina=pagina,
                trecho=snippet,
                confianca=None,
                metodologia=metodologia,
                coletado_em=coletado_em,
                force_review=True,
            ),
            list(dict.fromkeys(avisos)),
        )

    first_val = float(valid[0][0])
    divergent = any(
        abs(float(c[0]) - first_val) > max(1e-6, abs(first_val) * tolerance_rel)
        for c in valid[1:]
    )
    if divergent:
        avisos.append("campo_ambiguo")
        _, reported, pagina, snippet, _ = valid[0]
        return (
            build_pdf_observation(
                valor=None,
                valor_reportado=reported,
                unidade=unidade,
                competencia=competencia,
                fonte=fonte,
                pagina=pagina,
                trecho=snippet,
                confianca=None,
                metodologia=metodologia,
                coletado_em=coletado_em,
                force_review=True,
            ),
            list(dict.fromkeys(avisos)),
        )

    val, reported, pagina, snippet, _ = valid[0]
    return (
        build_pdf_observation(
            valor=val,
            valor_reportado=reported,
            unidade=unidade,
            competencia=competencia,
            fonte=fonte,
            pagina=pagina,
            trecho=snippet,
            confianca=confianca,
            metodologia=metodologia,
            coletado_em=coletado_em,
        ),
        list(dict.fromkeys(avisos)),
    )
