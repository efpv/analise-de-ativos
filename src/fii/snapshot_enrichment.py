"""Enriquecimento somente leitura de ``fii_snapshots`` para a triagem de FIIs.

Snapshots antigos podem ter sido projetados antes da persistência de
``categoria``/``segmento`` ou sem alguns campos regulatórios. Esta camada
completa lacunas em memória usando:

- cadastro ``fiis/{ticker}`` (categoria/segmento) e configuração local;
- indicadores ``fii_indicadores_mensais`` da mesma competência, projetados pelo
  mesmo ``build_snapshot`` do pipeline.

Nenhum documento é gravado no Firestore. Valores já presentes no snapshot são
preservados e campos sem fonte continuam ``None`` (nunca ``0``).
"""

from __future__ import annotations

from typing import Any, Mapping

from src.fii.config import FiiConfigurationError, FiiSettings
from src.fii.projector import SNAPSHOT_NUMERIC_FIELDS, build_snapshot
from src.fii.repository import FiiRepository
from src.fii.universe import load_official_configs, resolve_default_category

_ALLOWED_CATEGORIES = frozenset({"tijolo", "papel", "hibrido", "desconhecido"})
_KNOWN_CATEGORIES = frozenset({"tijolo", "papel", "hibrido"})
_DERIVED_FIELDS = (
    "passivo_sobre_ativo_pct",
    "alavancagem_liquida_pl_pct",
    "cobertura_caixa_pct",
)


def _clean_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _clean_category(value: object) -> str | None:
    text = _clean_text(value)
    if text is None:
        return None
    return text.lower()


class FiiSnapshotReadEnricher:
    """Completa snapshots na leitura sem escrever no Firestore."""

    def __init__(self, repo: FiiRepository, settings: FiiSettings) -> None:
        self._repo = repo
        self._settings = settings
        self._cadastro_cache: dict[str, dict[str, Any] | None] = {}
        self._indicators_cache: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._official_configs: Mapping[str, Any] | None = None
        self._official_loaded = False

    def _cadastro(self, ticker: str) -> Mapping[str, Any] | None:
        if ticker not in self._cadastro_cache:
            self._cadastro_cache[ticker] = self._repo.get_fii(ticker)
        return self._cadastro_cache[ticker]

    def _official(self) -> Mapping[str, Any]:
        if not self._official_loaded:
            self._official_loaded = True
            try:
                self._official_configs = load_official_configs(
                    self._settings.official_urls_file
                )
            except (FiiConfigurationError, OSError):
                self._official_configs = {}
        return self._official_configs or {}

    def _category_for(
        self, ticker: str, cadastro: Mapping[str, Any] | None
    ) -> str | None:
        cadastro_category = _clean_category((cadastro or {}).get("categoria"))
        if cadastro_category in _KNOWN_CATEGORIES:
            return cadastro_category
        fallback = resolve_default_category(
            ticker, official_configs=self._official()
        )
        if fallback is not None:
            return fallback[0]
        if cadastro_category in _ALLOWED_CATEGORIES:
            return cadastro_category
        return None

    def _indicators(self, ticker: str, competencia: str) -> list[dict[str, Any]]:
        key = (ticker, competencia)
        if key not in self._indicators_cache:
            self._indicators_cache[key] = self._repo.list_indicadores(
                ticker,
                competencia_inicio=competencia,
                competencia_fim=competencia,
            )
        return self._indicators_cache[key]

    @staticmethod
    def _needs_projection(row: Mapping[str, Any]) -> bool:
        for field in SNAPSHOT_NUMERIC_FIELDS:
            if row.get(field) is None:
                return True
        return any(row.get(field) is None for field in _DERIVED_FIELDS)

    def _merge_projection(
        self, row: dict[str, Any], projected: Mapping[str, Any]
    ) -> dict[str, Any]:
        merged = dict(row)
        filled: list[str] = []
        for field in (*SNAPSHOT_NUMERIC_FIELDS, *_DERIVED_FIELDS):
            if merged.get(field) is None and projected.get(field) is not None:
                merged[field] = projected[field]
                filled.append(field)

        if filled:
            fontes = dict(merged.get("fontes_por_campo") or {})
            projected_fontes = projected.get("fontes_por_campo") or {}
            for field in filled:
                source = projected_fontes.get(field)
                if source:
                    fontes[field] = source
            merged["fontes_por_campo"] = fontes

            revisao = list(merged.get("campos_revisao_necessaria") or [])
            projected_revisao = set(projected.get("campos_revisao_necessaria") or [])
            for field in filled:
                if field in projected_revisao and field not in revisao:
                    revisao.append(field)
            merged["campos_revisao_necessaria"] = sorted(set(revisao))
        return merged

    def enrich(self, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        row = dict(snapshot)
        ticker = str(row.get("ticker") or "").strip().upper()
        if not ticker:
            return row
        competencia = _clean_text(row.get("competencia"))
        cadastro = self._cadastro(ticker)

        existing_category = _clean_category(row.get("categoria"))
        if existing_category not in _KNOWN_CATEGORIES:
            resolved = self._category_for(ticker, cadastro)
            if resolved is not None:
                row["categoria"] = resolved

        if _clean_text(row.get("segmento")) is None:
            segmento = _clean_text((cadastro or {}).get("segmento"))
            if segmento is not None:
                row["segmento"] = segmento

        if competencia and self._needs_projection(row):
            docs = self._indicators(ticker, competencia)
            if docs:
                projected = build_snapshot(
                    ticker,
                    competencia,
                    docs,
                    market_providers=self._settings.market_providers,
                    gerado_em=_clean_text(row.get("gerado_em")),
                )
                row = self._merge_projection(row, projected)
        return row
