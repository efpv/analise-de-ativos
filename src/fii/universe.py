"""Resolução do universo de FIIs e configurações oficiais (CNPJ, categoria, URLs)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Mapping
from urllib.parse import urlparse

from src.fii.config import FiiConfigurationError, FiiSettings
from src.fii.models import CategoriaFii, OfficialTickerConfig, RunScope, UniverseEntry
from src.transformers.ticker import normalize_ticker

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ALLOWED_CATEGORIES = frozenset({"tijolo", "papel", "hibrido", "outro", "desconhecido"})
_ALLOWED_SCHEMES = frozenset({"http", "https"})
_PILOT_METADATA: dict[str, tuple[str, CategoriaFii]] = {
    "BTLG11": ("11839593000109", "tijolo"),
    "HGLG11": ("11728688000147", "tijolo"),
    "XPML11": ("28757546000100", "tijolo"),
    "KNRI11": ("12005956000165", "hibrido"),
    "TRXF11": ("28548288000152", "tijolo"),
    "MXRF11": ("97521225000125", "papel"),
}


def _resolve_repo_path(value: str) -> Path:
    candidate = Path(value)
    if candidate.is_absolute():
        return candidate
    return _REPO_ROOT / candidate


def normalize_cnpj(value: str | None) -> str | None:
    """Retorna CNPJ apenas com 14 dígitos ou ``None`` se vazio."""
    if value is None:
        return None
    digits = re.sub(r"\D", "", str(value))
    if not digits:
        return None
    if len(digits) != 14:
        raise FiiConfigurationError("CNPJ inválido: esperado 14 dígitos.")
    return digits


def _validate_public_url(url: str) -> str:
    text = str(url).strip()
    parsed = urlparse(text)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.netloc:
        raise FiiConfigurationError("URL oficial inválida na configuração.")
    return text


def load_catalog_fiis(path: str | Path) -> dict[str, UniverseEntry]:
    """Carrega FIIs (``type == 'FII'``) do catálogo local ``data/ativos_b3.json``."""
    file_path = _resolve_repo_path(str(path))
    try:
        with file_path.open(encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise FiiConfigurationError(f"Não foi possível ler o catálogo de FIIs: {path}") from exc

    if not isinstance(payload, list):
        raise FiiConfigurationError("O catálogo de ativos deve ser uma lista JSON.")

    entries: dict[str, UniverseEntry] = {}
    for item in payload:
        if not isinstance(item, dict):
            continue
        raw_type = str(item.get("type") or item.get("tipo") or "").strip().upper()
        if raw_type != "FII":
            continue
        raw_ticker = item.get("ticker") or item.get("stock")
        if not raw_ticker:
            continue
        try:
            ticker = normalize_ticker(str(raw_ticker))
        except ValueError:
            continue
        nome = str(item.get("company") or item.get("name") or "").strip() or None
        entries[ticker] = UniverseEntry(
            ticker=ticker,
            nome=nome,
            categoria="desconhecido",
            categoria_origem="nao_classificado",
            fontes_cadastro=("catalogo_b3",),
        )
    return entries


def read_fii_tickers_file(path: str | Path) -> tuple[str, ...]:
    """Lê tickers de um ``.json`` (strings ou ``{ticker}``) ou ``.txt`` (1 por linha)."""
    file_path = _resolve_repo_path(str(path))
    try:
        if file_path.suffix.lower() == ".json":
            with file_path.open(encoding="utf-8") as fh:
                payload = json.load(fh)
            if not isinstance(payload, list):
                raise FiiConfigurationError("O arquivo de tickers deve conter uma lista.")
            raw_items = [
                item.get("ticker") if isinstance(item, dict) else item for item in payload
            ]
        else:
            raw_items = [
                line.strip()
                for line in file_path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
    except FiiConfigurationError:
        raise
    except (OSError, json.JSONDecodeError) as exc:
        raise FiiConfigurationError(f"Não foi possível ler o arquivo de tickers: {path}") from exc

    tickers: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if item is None:
            continue
        try:
            normalized = normalize_ticker(str(item))
        except ValueError as exc:
            raise FiiConfigurationError(str(exc)) from exc
        if normalized not in seen:
            seen.add(normalized)
            tickers.append(normalized)
    if not tickers:
        raise FiiConfigurationError("O arquivo de tickers está vazio.")
    return tuple(tickers)


def load_official_configs(path: str | Path | None) -> dict[str, OfficialTickerConfig]:
    """Lê JSON mapeando ``ticker -> {cnpj?, categoria?, urls_relatorios: [...]}``."""
    if not path or not str(path).strip():
        return {}
    file_path = _resolve_repo_path(str(path).strip())
    try:
        with file_path.open(encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise FiiConfigurationError(
            f"Não foi possível ler o arquivo de URLs oficiais: {path}"
        ) from exc

    if not isinstance(payload, dict):
        raise FiiConfigurationError("O arquivo de URLs oficiais deve ser um objeto JSON.")

    configs: dict[str, OfficialTickerConfig] = {}
    for raw_ticker, data in payload.items():
        try:
            ticker = normalize_ticker(str(raw_ticker))
        except ValueError as exc:
            raise FiiConfigurationError(str(exc)) from exc
        if not isinstance(data, dict):
            raise FiiConfigurationError(f"Entrada inválida para {ticker} em URLs oficiais.")

        cnpj = normalize_cnpj(data.get("cnpj"))
        raw_cat = data.get("categoria")
        categoria: CategoriaFii | None = None
        if raw_cat is not None and str(raw_cat).strip():
            cat_text = str(raw_cat).strip().lower()
            if cat_text not in _ALLOWED_CATEGORIES:
                raise FiiConfigurationError(f"Categoria inválida para {ticker}: {cat_text}.")
            categoria = cat_text  # type: ignore[assignment]

        raw_urls = data.get("urls_relatorios") or []
        if not isinstance(raw_urls, list):
            raise FiiConfigurationError(
                f"urls_relatorios deve ser uma lista para {ticker}."
            )
        urls = tuple(_validate_public_url(u) for u in raw_urls if str(u).strip())
        configs[ticker] = OfficialTickerConfig(
            ticker=ticker,
            cnpj=cnpj,
            categoria=categoria,
            urls_relatorios=urls,
        )
    return configs


def resolve_default_category(
    ticker: str,
    *,
    official_configs: Mapping[str, OfficialTickerConfig] | None = None,
) -> tuple[CategoriaFii, str] | None:
    """Retorna categoria e origem locais (config oficial > piloto validado)."""
    try:
        norm = normalize_ticker(ticker)
    except ValueError:
        return None
    cfg = (official_configs or {}).get(norm)
    if cfg and cfg.categoria:
        return cfg.categoria, "config_oficial"
    seed = _PILOT_METADATA.get(norm)
    if seed:
        return seed[1], "mapeamento_piloto_validado"
    return None


def resolve_universe(
    settings: FiiSettings,
    *,
    escopo: RunScope = "piloto",
    explicit_tickers: tuple[str, ...] | None = None,
    official_configs: Mapping[str, OfficialTickerConfig] | None = None,
) -> list[UniverseEntry]:
    """Resolve a lista ordenada de :class:`UniverseEntry` para a execução."""
    catalog: dict[str, UniverseEntry] = {}
    try:
        catalog = load_catalog_fiis(settings.catalog_path)
    except FiiConfigurationError:
        if settings.universe_source == "catalogo" and not explicit_tickers and escopo != "piloto":
            raise

    official = official_configs or {}

    if explicit_tickers:
        tickers: list[str] = []
        seen: set[str] = set()
        for raw in explicit_tickers:
            try:
                norm = normalize_ticker(raw)
            except ValueError as exc:
                raise FiiConfigurationError(str(exc)) from exc
            if norm not in seen:
                seen.add(norm)
                tickers.append(norm)
    elif escopo == "piloto" or settings.universe_source == "piloto":
        tickers = list(settings.pilot_tickers)
    elif settings.universe_source == "catalogo":
        tickers = sorted(catalog.keys())
    elif settings.universe_source == "arquivo":
        if not settings.tickers_file:
            raise FiiConfigurationError(
                "FII_TICKERS_FILE é obrigatório quando FII_UNIVERSE_SOURCE=arquivo."
            )
        tickers = list(read_fii_tickers_file(settings.tickers_file))
    elif settings.universe_source == "cvm":
        # A CVM não publica ticker; usa seeds conhecidos (config oficial > catálogo).
        tickers = sorted(set(catalog.keys()) | set(official.keys()))
    else:  # pragma: no cover - protegido por load_fii_settings
        raise FiiConfigurationError(f"FII_UNIVERSE_SOURCE inválido: {settings.universe_source}.")

    if not tickers:
        raise FiiConfigurationError("Universo de FIIs vazio.")

    entries: list[UniverseEntry] = []
    for ticker in tickers:
        base = catalog.get(ticker)
        cfg = official.get(ticker)
        sources: list[str] = []
        if base:
            sources.extend(base.fontes_cadastro)
        if cfg:
            sources.append("config_oficial")
        seed = _PILOT_METADATA.get(ticker)
        if seed:
            sources.append("mapeamento_piloto_validado")
        if cfg and cfg.categoria:
            categoria: CategoriaFii = cfg.categoria
            categoria_origem = "config_oficial"
        elif seed:
            categoria = seed[1]
            categoria_origem = "mapeamento_piloto_validado"
        elif base:
            categoria = base.categoria
            categoria_origem = base.categoria_origem
        else:
            categoria = "desconhecido"
            categoria_origem = "nao_classificado"
        entries.append(
            UniverseEntry(
                ticker=ticker,
                nome=base.nome if base else None,
                cnpj=(cfg.cnpj if cfg and cfg.cnpj else seed[0] if seed else None),
                categoria=categoria,
                categoria_origem=categoria_origem,
                fontes_cadastro=tuple(dict.fromkeys(sources)),
                urls_oficiais=cfg.urls_relatorios if cfg else (),
            )
        )
    return entries
