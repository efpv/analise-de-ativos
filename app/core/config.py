from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    bazin_rate: float = float(os.getenv("BAZIN_RATE", "0.06"))
    database_path: str = os.getenv("DATABASE_PATH", "data/valuation_history.sqlite")
    request_timeout: float = 4.0
    brapi_api_key: str = os.getenv("BRAPI_API_KEY", "")
    cash_yield_cache_path: str = os.getenv("CASH_YIELD_CACHE_PATH", "data/cash_yield_cache.json")
    cash_yield_workers: int = int(os.getenv("CASH_YIELD_WORKERS", "4"))
    storage_backend: str = os.getenv("STORAGE_BACKEND", "sqlite").strip().lower()
    firestore_project: str = os.getenv("FIRESTORE_PROJECT", "")
    firestore_prefix: str = os.getenv("FIRESTORE_PREFIX", "")
    ranking_enabled: bool = os.getenv("ENABLE_RANKING", "false").strip().lower() == "true"
    bank_screening_cache_path: str = os.getenv("BANK_SCREENING_CACHE_PATH", "data/bank_screening_cache.json")
    bank_screening_universe_path: str = os.getenv("BANK_SCREENING_UNIVERSE_PATH", "data/bancos_universo.json")
    bank_screening_workers: int = int(os.getenv("BANK_SCREENING_WORKERS", "4"))
    bank_screening_pilot_tickers: str = os.getenv("BANK_SCREENING_PILOT_TICKERS", "BBAS3,ITUB4,BBDC4,SANB11")
    bank_statements_timeout: float = float(os.getenv("BANK_STATEMENTS_TIMEOUT", "15"))


settings = Settings()
