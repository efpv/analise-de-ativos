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
    company_screening_cache_path: str = os.getenv(
        "COMPANY_SCREENING_CACHE_PATH", "data/company_screening_cache.json"
    )
    company_screening_universe_path: str = os.getenv(
        "COMPANY_SCREENING_UNIVERSE_PATH", "data/empresas_universo.json"
    )
    company_screening_metrics_path: str = os.getenv(
        "COMPANY_SCREENING_METRICS_PATH", "data/company_screening_metrics.json"
    )
    company_screening_workers: int = int(os.getenv("COMPANY_SCREENING_WORKERS", "4"))
    company_screening_pilot_tickers: str = os.getenv(
        "COMPANY_SCREENING_PILOT_TICKERS", "WEGE3,ABEV3,PETR4,ITSA4"
    )
    company_statements_timeout: float = float(os.getenv("COMPANY_STATEMENTS_TIMEOUT", "20"))
    company_screening_metrics_ttl_hours: int = int(
        os.getenv("COMPANY_SCREENING_METRICS_TTL_HOURS", "24")
    )
    fii_analysis_snapshot_path: str = os.getenv(
        "FII_ANALYSIS_SNAPSHOT_PATH", "data/fiis_analysis_snapshot.json"
    )
    fii_analysis_history_path: str = os.getenv(
        "FII_ANALYSIS_HISTORY_PATH", "data/fiis_analysis_history"
    )
    fii_analysis_ttl_hours: int = int(os.getenv("FII_ANALYSIS_TTL_HOURS", "24"))


settings = Settings()
