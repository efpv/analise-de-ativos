"""Orquestrador de extração de PDF por categoria de FII (comum, tijolo, papel, híbrido)."""

from __future__ import annotations

from dataclasses import dataclass, field

from src.fii.models import CategoriaFii, FieldObservation
from src.fii.pdf.classifier import PdfClassification, classify_pdf
from src.fii.pdf.extract_common import extract_common_fields
from src.fii.pdf.extract_papel import extract_papel_fields
from src.fii.pdf.extract_tijolo import extract_tijolo_fields
from src.fii.pdf.reader import PageText


@dataclass(frozen=True)
class PdfExtractionBundle:
    classification: PdfClassification
    extracao: dict[str, FieldObservation] = field(default_factory=dict)
    resumo_informativo: str = ""
    avisos: tuple[str, ...] = ()


def _build_factual_summary(
    ticker: str,
    classification: PdfClassification,
    extracao: dict[str, FieldObservation],
) -> str:
    """Gera resumo factual curto a partir dos campos extraídos (zero recomendação)."""
    parts = [f"{ticker.upper()} (categoria={classification.categoria_aplicada}"]
    if classification.competencia:
        parts[-1] += f", competencia={classification.competencia}"
    parts[-1] += ")"

    extracted = sum(1 for obs in extracao.values() if obs.get("valor") is not None)
    review = sum(
        1 for obs in extracao.values() if obs.get("estado_validacao") == "revisao_necessaria"
    )
    parts.append(f"{extracted} campo(s) extraído(s), {review} em revisão.")

    highlights: list[str] = []
    for key, label in (
        ("vacancia_fisica_pct", "vacância física"),
        ("vacancia_financeira_pct", "vacância financeira"),
        ("qtd_ativos", "ativos"),
        ("indexador_ipca_pct", "IPCA"),
        ("indexador_cdi_pct", "CDI"),
        ("rendimento_distribuido_cota", "rendimento/cota"),
    ):
        obs = extracao.get(key)
        if obs and obs.get("valor") is not None:
            unit = obs.get("unidade") or ""
            highlights.append(f"{label}={obs['valor']}{unit if unit == '%' else ''}")
    if highlights:
        parts.append("Destaques: " + ", ".join(highlights) + ".")
    return " ".join(parts)


def extract_pdf_report(
    pages: tuple[PageText, ...],
    *,
    expected_ticker: str,
    fonte: str,
    coletado_em: str,
    configured_categoria: CategoriaFii = "desconhecido",
    categoria_override_manual: bool = False,
    competencia_sugerida: str | None = None,
) -> PdfExtractionBundle:
    """Classifica e aplica os extratores adequados à categoria do fundo."""
    classification = classify_pdf(
        pages,
        expected_ticker=expected_ticker,
        configured_categoria=configured_categoria,
        categoria_override_manual=categoria_override_manual,
        competencia_sugerida=competencia_sugerida,
    )
    avisos: list[str] = list(classification.avisos)
    extracao: dict[str, FieldObservation] = {}

    common_fields, common_avisos = extract_common_fields(
        pages,
        competencia=classification.competencia,
        fonte=fonte,
        coletado_em=coletado_em,
    )
    extracao.update(common_fields)
    avisos.extend(common_avisos)

    cat = classification.categoria_aplicada
    if cat in ("tijolo", "hibrido"):
        tijolo_fields, tijolo_avisos = extract_tijolo_fields(
            pages,
            competencia=classification.competencia,
            fonte=fonte,
            coletado_em=coletado_em,
        )
        extracao.update(tijolo_fields)
        avisos.extend(tijolo_avisos)

    if cat in ("papel", "hibrido"):
        papel_fields, papel_avisos = extract_papel_fields(
            pages,
            competencia=classification.competencia,
            fonte=fonte,
            coletado_em=coletado_em,
        )
        extracao.update(papel_fields)
        avisos.extend(papel_avisos)

    summary = _build_factual_summary(expected_ticker, classification, extracao)
    return PdfExtractionBundle(
        classification=classification,
        extracao=extracao,
        resumo_informativo=summary,
        avisos=tuple(dict.fromkeys(avisos)),
    )
