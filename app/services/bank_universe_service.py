from dataclasses import dataclass
import json
import logging
from pathlib import Path
import unicodedata

from app.core.config import settings
from app.models.bank_screening import BankCategory
from app.models.valuation import Fundamentals

logger = logging.getLogger(__name__)

CATALOG_PATH = Path(__file__).resolve().parents[2] / "data" / "ativos_b3.json"
CATALOG_TYPES = ("STOCK", "UNIT")
VALID_CATEGORIES: frozenset[str] = frozenset({
    "banco_comercial",
    "banco_investimento",
    "banco_digital",
    "holding_bancaria",
    "instituicao_financeira",
})
NAME_KEYWORDS = ("BANCO", "BANCOS", "BANCARI", "FINANCEIR")


def _normalize_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).upper()


@dataclass(frozen=True)
class BankCandidate:
    ticker: str
    empresa: str
    categoria: BankCategory
    volume_financeiro: float | None = None
    tipo: str = "STOCK"


class BankUniverseService:
    """Seleciona e classifica candidatos bancários da B3 sem chamadas de rede."""

    def __init__(
        self,
        catalog_path: str | Path | None = None,
        universe_path: str | Path | None = None,
    ) -> None:
        self.catalog_path = Path(catalog_path) if catalog_path else CATALOG_PATH
        self.universe_path = Path(universe_path or settings.bank_screening_universe_path)
        self.warnings: list[str] = []
        self._catalog: dict[str, tuple[str, str]] = {}
        self._incluir: dict[str, BankCategory] = {}
        self._excluir: set[str] = set()
        self._preferidos: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        self.warnings = []
        self._catalog = self._load_catalog()
        self._load_overrides()

    def _load_catalog(self) -> dict[str, tuple[str, str]]:
        try:
            raw = json.loads(self.catalog_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("Não foi possível carregar catálogo B3: tipo=%s", type(exc).__name__)
            self.warnings.append("Catálogo local de ativos indisponível; usando apenas overrides válidos.")
            return {}
        if not isinstance(raw, list):
            self.warnings.append("Catálogo local de ativos em formato inválido.")
            return {}
        catalog: dict[str, tuple[str, str]] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            ticker = str(item.get("ticker", "")).strip().upper()
            asset_type = str(item.get("type", "")).strip().upper()
            if not ticker or asset_type not in CATALOG_TYPES or ticker.endswith("F"):
                continue
            company = str(item.get("company") or ticker).strip()
            catalog[ticker] = (company, asset_type)
        return catalog

    def _load_overrides(self) -> None:
        self._incluir = {}
        self._excluir = set()
        self._preferidos = {}
        try:
            raw = json.loads(self.universe_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.warnings.append("Arquivo de overrides bancários ausente; usando descoberta automática.")
            return
        except (OSError, ValueError) as exc:
            logger.warning("Arquivo de overrides bancários inválido: tipo=%s", type(exc).__name__)
            self.warnings.append("Arquivo de overrides bancários inválido; usando descoberta automática.")
            return

        if not isinstance(raw, dict):
            self.warnings.append("Arquivo de overrides bancários em formato inválido; usando descoberta automática.")
            return

        raw_excluir = raw.get("excluir", [])
        if isinstance(raw_excluir, list):
            for entry in raw_excluir:
                if isinstance(entry, dict) and entry.get("ticker"):
                    self._excluir.add(str(entry["ticker"]).strip().upper())

        raw_incluir = raw.get("incluir", [])
        if isinstance(raw_incluir, list):
            for entry in raw_incluir:
                if not isinstance(entry, dict):
                    continue
                ticker = str(entry.get("ticker", "")).strip().upper()
                categoria = str(entry.get("categoria", "")).strip()
                if not ticker or categoria not in VALID_CATEGORIES:
                    self.warnings.append(f"Override inválido ignorado para '{ticker or '?'}'.")
                    continue
                if ticker in self._excluir:
                    continue
                if self._catalog and ticker not in self._catalog:
                    self.warnings.append(f"Ticker '{ticker}' do override não existe no catálogo; ignorado.")
                    continue
                self._incluir[ticker] = categoria  # type: ignore[assignment]

        raw_preferidos = raw.get("preferidos", {})
        if isinstance(raw_preferidos, dict):
            for prefix, preferred in raw_preferidos.items():
                prefix_norm = str(prefix).strip().upper()
                preferred_norm = str(preferred).strip().upper()
                if prefix_norm and preferred_norm:
                    self._preferidos[prefix_norm] = preferred_norm

    def asset_type(self, ticker: str) -> str:
        normalized = ticker.strip().upper()
        if normalized in self._catalog:
            return self._catalog[normalized][1]
        return "UNIT" if normalized.endswith("11") else "STOCK"

    def company_name(self, ticker: str) -> str:
        normalized = ticker.strip().upper()
        if normalized in self._catalog:
            return self._catalog[normalized][0]
        return normalized

    def candidates(self) -> tuple[tuple[str, str], ...]:
        selected: list[tuple[str, str]] = []
        for ticker, (company, _asset_type) in sorted(self._catalog.items()):
            if ticker in self._excluir:
                continue
            norm_company = _normalize_text(company)
            if ticker in self._incluir:
                selected.append((ticker, company))
                continue
            if any(keyword in norm_company for keyword in NAME_KEYWORDS):
                selected.append((ticker, company))
                continue
            if "HOLDING" in norm_company and ticker in self._incluir:
                selected.append((ticker, company))
        return tuple(selected)

    def classify_with_warning(
        self, ticker: str, empresa: str, fundamentos: Fundamentals | None
    ) -> tuple[BankCategory | None, str | None]:
        normalized = ticker.strip().upper()
        if normalized in self._excluir:
            return None, None

        industry = (fundamentos.industria or "").strip() if fundamentos else ""
        sector = (fundamentos.setor or "").strip() if fundamentos else ""

        if industry.startswith("Insurance"):
            return None, None

        if normalized in self._incluir:
            return self._incluir[normalized], None

        norm_name = _normalize_text(empresa)
        if industry.startswith("Banks"):
            return "banco_comercial", None

        if industry == "Financial Conglomerates":
            if any(token in norm_name for token in ("BANCO", "HOLDING", "FINANCEIR")):
                return "holding_bancaria", None
            return None, None

        if industry in ("Capital Markets", "Credit Services", "Asset Management"):
            return None, None

        if sector == "Financial Services" and not industry:
            if "BANCO" in norm_name:
                return (
                    "instituicao_financeira",
                    f"{normalized}: classificação heurística por setor Financial Services sem indústria.",
                )
            return None, None

        if not sector and not industry:
            if "BANCO" in norm_name:
                return (
                    "instituicao_financeira",
                    f"{normalized}: setor e indústria indisponíveis; incluído pelo nome.",
                )
            return None, None

        return None, None

    def classify(
        self, ticker: str, empresa: str, fundamentos: Fundamentals | None
    ) -> BankCategory | None:
        category, _warning = self.classify_with_warning(ticker, empresa, fundamentos)
        return category

    def select(self, candidates: list[BankCandidate]) -> list[BankCandidate]:
        groups: dict[str, list[BankCandidate]] = {}
        for candidate in candidates:
            prefix = candidate.ticker[:4].upper()
            groups.setdefault(prefix, []).append(candidate)

        chosen: list[BankCandidate] = []
        for prefix in sorted(groups):
            group = groups[prefix]
            preferred_ticker = self._preferidos.get(prefix)
            if preferred_ticker:
                match = next((item for item in group if item.ticker == preferred_ticker), None)
                if match is not None:
                    chosen.append(match)
                    continue
            chosen.append(max(group, key=self._candidate_priority))
        return chosen

    @staticmethod
    def _candidate_priority(candidate: BankCandidate) -> tuple[int, float, int, str]:
        volume = candidate.volume_financeiro
        has_volume = 1 if volume is not None else 0
        volume_value = volume if volume is not None else -1.0
        class_rank = BankUniverseService._class_rank(candidate.ticker, candidate.tipo)
        # Usar negativo de ticker para desempate ascendente dentro do max()
        return (has_volume, volume_value, class_rank, "".join(chr(255 - ord(c)) for c in candidate.ticker))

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
