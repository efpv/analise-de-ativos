from dataclasses import dataclass, replace
import json
import logging
from pathlib import Path
import re

from app.core.config import settings

logger = logging.getLogger(__name__)

CATALOG_PATH = Path(__file__).resolve().parents[2] / "data" / "ativos_b3.json"
CATALOG_TYPES = ("STOCK", "UNIT")
EXCLUDED_TYPES = frozenset({"BDR", "FII", "ETF", "FI-AGRO", "FI-INFRA", "FIP", "FUND", "FIDC"})
TICKER_PATTERN = re.compile(r"^[A-Z0-9]{4}[0-9]{1,2}$")

SECTOR_TRANSLATIONS: dict[str, str] = {
    "Basic Materials": "Materiais Básicos",
    "Communication Services": "Comunicação",
    "Consumer Cyclical": "Consumo Cíclico",
    "Consumer Defensive": "Consumo Não Cíclico",
    "Energy": "Energia",
    "Financial Services": "Financeiro",
    "Healthcare": "Saúde",
    "Industrials": "Bens Industriais",
    "Real Estate": "Imobiliário",
    "Technology": "Tecnologia",
    "Utilities": "Utilidades",
}


@dataclass(frozen=True)
class CompanyCandidate:
    ticker: str
    empresa: str
    tipo: str
    setor: str | None = None
    segmento: str | None = None
    volume_financeiro: float | None = None
    classes_ignoradas: tuple[str, ...] = ()


class CompanyUniverseService:
    """Seleciona e deduplica o universo de empresas da B3 sem chamadas de rede."""

    def __init__(
        self,
        catalog_path: str | Path | None = None,
        universe_path: str | Path | None = None,
    ) -> None:
        self.catalog_path = Path(catalog_path) if catalog_path else CATALOG_PATH
        self.universe_path = Path(universe_path or settings.company_screening_universe_path)
        self.warnings: list[str] = []
        self._catalog: dict[str, tuple[str, str]] = {}
        self._all_catalog: dict[str, tuple[str, str]] = {}
        self._incluir: set[str] = set()
        self._excluir: set[str] = set()
        self._preferidos: dict[str, str] = {}
        self._setor_override: dict[str, str] = {}
        self._segmento_override: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        self.warnings = []
        self._catalog, self._all_catalog = self._load_catalog()
        self._load_overrides()

    def _load_catalog(self) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]]]:
        try:
            raw = json.loads(self.catalog_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("Não foi possível carregar catálogo B3: tipo=%s", type(exc).__name__)
            self.warnings.append("Catálogo local de ativos indisponível; usando apenas overrides válidos.")
            return {}, {}
        if not isinstance(raw, list):
            self.warnings.append("Catálogo local de ativos em formato inválido.")
            return {}, {}

        eligible_catalog: dict[str, tuple[str, str]] = {}
        all_catalog: dict[str, tuple[str, str]] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            ticker = str(item.get("ticker", "")).strip().upper()
            asset_type = str(item.get("type", "")).strip().upper()
            company = str(item.get("company") or ticker).strip()
            if not ticker:
                continue
            all_catalog[ticker] = (company, asset_type)
            if asset_type in EXCLUDED_TYPES or asset_type not in CATALOG_TYPES:
                continue
            if ticker.endswith("F") or not TICKER_PATTERN.fullmatch(ticker):
                continue
            eligible_catalog[ticker] = (company, asset_type)
        return eligible_catalog, all_catalog

    def _load_overrides(self) -> None:
        self._incluir = set()
        self._excluir = set()
        self._preferidos = {}
        self._setor_override = {}
        self._segmento_override = {}

        try:
            raw = json.loads(self.universe_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.warnings.append("Arquivo de overrides de empresas ausente; usando descoberta automática.")
            return
        except (OSError, ValueError) as exc:
            logger.warning("Arquivo de overrides de empresas inválido: tipo=%s", type(exc).__name__)
            self.warnings.append("Arquivo de overrides de empresas inválido; usando descoberta automática.")
            return

        if not isinstance(raw, dict):
            self.warnings.append("Arquivo de overrides de empresas em formato inválido; usando descoberta automática.")
            return

        raw_excluir = raw.get("excluir", [])
        if isinstance(raw_excluir, list):
            for entry in raw_excluir:
                if not isinstance(entry, dict):
                    continue
                ticker = str(entry.get("ticker", "")).strip().upper()
                if not ticker:
                    continue
                if self._all_catalog and ticker not in self._all_catalog:
                    self.warnings.append(f"Ticker '{ticker}' em excluir não existe no catálogo; ignorado.")
                    continue
                self._excluir.add(ticker)

        raw_incluir = raw.get("incluir", [])
        if isinstance(raw_incluir, list):
            for entry in raw_incluir:
                if not isinstance(entry, dict):
                    continue
                ticker = str(entry.get("ticker", "")).strip().upper()
                if not ticker:
                    continue
                if ticker in self._excluir:
                    continue
                if self._all_catalog and ticker not in self._all_catalog:
                    self.warnings.append(f"Ticker '{ticker}' em incluir não existe no catálogo; ignorado.")
                    continue
                if ticker in self._all_catalog:
                    _, asset_type = self._all_catalog[ticker]
                    if asset_type in EXCLUDED_TYPES or asset_type not in CATALOG_TYPES:
                        self.warnings.append(
                            f"Ticker '{ticker}' em incluir possui tipo '{asset_type}' fora do escopo; ignorado."
                        )
                        continue
                if ticker.endswith("F") or not TICKER_PATTERN.fullmatch(ticker):
                    self.warnings.append(f"Ticker '{ticker}' em incluir tem formato inválido; ignorado.")
                    continue
                self._incluir.add(ticker)

        raw_preferidos = raw.get("preferidos", {})
        if isinstance(raw_preferidos, dict):
            for prefix, preferred in raw_preferidos.items():
                prefix_norm = str(prefix).strip().upper()
                preferred_norm = str(preferred).strip().upper()
                if prefix_norm and preferred_norm:
                    if self._all_catalog and preferred_norm not in self._all_catalog:
                        self.warnings.append(
                            f"Ticker preferido '{preferred_norm}' não existe no catálogo; ignorado."
                        )
                        continue
                    self._preferidos[prefix_norm] = preferred_norm

        raw_setor = raw.get("setor_override", {})
        if isinstance(raw_setor, dict):
            for ticker, sector in raw_setor.items():
                ticker_norm = str(ticker).strip().upper()
                sector_norm = str(sector).strip()
                if ticker_norm and sector_norm:
                    self._setor_override[ticker_norm] = sector_norm

        raw_segmento = raw.get("segmento_override", {})
        if isinstance(raw_segmento, dict):
            for ticker, segment in raw_segmento.items():
                ticker_norm = str(ticker).strip().upper()
                segment_norm = str(segment).strip()
                if ticker_norm and segment_norm:
                    self._segmento_override[ticker_norm] = segment_norm

    def asset_type(self, ticker: str) -> str:
        normalized = ticker.strip().upper()
        if normalized in self._catalog:
            return self._catalog[normalized][1]
        if normalized in self._all_catalog:
            return self._all_catalog[normalized][1]
        return "UNIT" if normalized.endswith("11") else "STOCK"

    def company_name(self, ticker: str) -> str:
        normalized = ticker.strip().upper()
        if normalized in self._catalog:
            return self._catalog[normalized][0]
        if normalized in self._all_catalog:
            return self._all_catalog[normalized][0]
        return normalized

    def setor(self, ticker: str, setor_yahoo: str | None) -> str:
        normalized = ticker.strip().upper()
        if normalized in self._setor_override:
            return self._setor_override[normalized]
        key = (setor_yahoo or "").strip()
        if not key:
            return "Não classificado"
        return SECTOR_TRANSLATIONS.get(key, "Não classificado")

    def segmento(self, ticker: str, industria_yahoo: str | None) -> str:
        normalized = ticker.strip().upper()
        if normalized in self._segmento_override:
            return self._segmento_override[normalized]
        value = (industria_yahoo or "").strip()
        return value if value else "Não classificado"

    def candidates(self) -> tuple[tuple[str, str], ...]:
        selected: dict[str, str] = {}
        for ticker, (company, _asset_type) in self._catalog.items():
            if ticker in self._excluir:
                continue
            selected[ticker] = company
        for ticker in self._incluir:
            if ticker in self._excluir or ticker in selected:
                continue
            selected[ticker] = self.company_name(ticker)
        return tuple((ticker, selected[ticker]) for ticker in sorted(selected))

    def select(self, candidates: list[CompanyCandidate]) -> list[CompanyCandidate]:
        groups: dict[str, list[CompanyCandidate]] = {}
        for candidate in candidates:
            ticker = candidate.ticker.strip().upper()
            if ticker in self._excluir:
                continue
            prefix = ticker[:4]
            groups.setdefault(prefix, []).append(replace(candidate, ticker=ticker))

        chosen: list[CompanyCandidate] = []
        for prefix in sorted(groups):
            group = groups[prefix]
            preferred_ticker = self._preferidos.get(prefix)
            winner: CompanyCandidate | None = None
            if preferred_ticker:
                winner = next((item for item in group if item.ticker == preferred_ticker), None)
            if winner is None:
                winner = max(group, key=self._candidate_priority)
            ignored = tuple(
                sorted(item.ticker for item in group if item.ticker != winner.ticker)
            )
            chosen.append(replace(winner, classes_ignoradas=ignored))
        return chosen

    @staticmethod
    def _candidate_priority(candidate: CompanyCandidate) -> tuple[int, float, int, str]:
        volume = candidate.volume_financeiro
        has_volume = 1 if volume is not None else 0
        volume_value = volume if volume is not None else -1.0
        class_rank = CompanyUniverseService._class_rank(candidate.ticker, candidate.tipo)
        return (
            has_volume,
            volume_value,
            class_rank,
            "".join(chr(255 - ord(c)) for c in candidate.ticker),
        )

    @staticmethod
    def _class_rank(ticker: str, asset_type: str) -> int:
        if asset_type == "UNIT" or ticker.endswith("11"):
            return 3
        suffix = "".join(ch for ch in ticker[4:] if ch.isdigit())
        if suffix in ("4", "5", "6"):
            return 2
        if suffix == "3":
            return 1
        return 0
