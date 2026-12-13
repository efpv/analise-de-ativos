from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone
import json
import logging
from math import isfinite
from pathlib import Path
import threading

from app.core.config import settings
from app.models.bank_screening import (
    AnnualProfit,
    BankCategory,
    BankIndicators,
    BankScreeningItem,
    BankScreeningSnapshot,
    BankStatements,
    DyOrigin,
    IndicatorStatus,
    LpaStatus,
    Origin,
    ScoreClass,
)
from app.models.valuation import AssetData, Fundamentals
from app.repositories.asset_cache_repository import AssetCacheRepository
from app.repositories.firestore_store import FirestoreAssetCache, FirestoreStateStore
from app.services.bank_universe_service import BankCandidate, BankUniverseService
from app.services.company_screening_metrics import calculate_dy, normalizar
from app.services.ticker_service import TickerService

logger = logging.getLogger(__name__)

SNAPSHOT_VERSION = 2
DIVIDENDS_TTL = timedelta(days=30)
PRICE_TTL = timedelta(days=1)
STALE_SCAN = timedelta(minutes=10)
PROGRESS_EVERY = 1

PESOS: dict[str, float] = {
    "roe": 0.30,
    "p_vp": 0.30,
    "cagr": 0.20,
    "dy": 0.10,
    "lpa": 0.10,
}

ROE_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (10.0, 40.0),
    (15.0, 65.0),
    (20.0, 90.0),
    (25.0, 100.0),
)
PVP_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.7, 100.0),
    (1.0, 90.0),
    (1.5, 65.0),
    (2.0, 30.0),
    (2.5, 0.0),
)
CAGR_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (5.0, 40.0),
    (10.0, 65.0),
    (15.0, 90.0),
    (20.0, 100.0),
)
DY_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (3.0, 40.0),
    (6.0, 70.0),
    (8.0, 90.0),
    (10.0, 100.0),
)
LPA_YIELD_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (5.0, 40.0),
    (10.0, 65.0),
    (15.0, 90.0),
    (20.0, 100.0),
)


def _fmt_pt(value: float, decimals: int = 1) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")


def pilot_bank_tickers() -> list[str]:
    seen: list[str] = []
    for raw in settings.bank_screening_pilot_tickers.split(","):
        ticker = raw.strip().upper()
        if ticker and ticker not in seen:
            seen.append(ticker)
    return seen


def classify_score(score: float | None) -> ScoreClass:
    if score is None:
        return "indisponivel"
    if score >= 90.0:
        return "excelente"
    if score >= 80.0:
        return "muito_bom"
    if score >= 70.0:
        return "bom"
    if score >= 60.0:
        return "regular"
    return "nao_recomendado"


def status_roe(value: float | None) -> IndicatorStatus:
    if value is None:
        return "indisponivel"
    if value >= 20.0:
        return "excelente"
    if value >= 15.0:
        return "bom"
    if value >= 10.0:
        return "regular"
    return "ruim"


def status_p_vp(value: float | None) -> IndicatorStatus:
    if value is None or value <= 0:
        return "indisponivel"
    if value < 1.0:
        return "excelente"
    if value <= 1.5:
        return "bom"
    if value <= 2.0:
        return "regular"
    return "ruim"


def status_dy(value: float | None) -> IndicatorStatus:
    if value is None:
        return "indisponivel"
    if value >= 8.0:
        return "excelente"
    if value >= 6.0:
        return "bom"
    if value >= 3.0:
        return "regular"
    return "ruim"


def status_cagr(value: float | None) -> IndicatorStatus:
    if value is None:
        return "indisponivel"
    if value >= 15.0:
        return "excelente"
    if value >= 10.0:
        return "bom"
    if value >= 5.0:
        return "regular"
    return "ruim"


def status_lpa(value: float | None) -> LpaStatus:
    if value is None:
        return "indisponivel"
    return "positivo" if value >= 0 else "negativo"


def calculate_cagr(
    lucros: tuple[AnnualProfit, ...],
) -> tuple[float | None, int | None, int | None, int | None]:
    """CAGR de lucros na maior janela consecutiva disponível (até 5 exercícios).

    Fórmula: ((lucro_final / lucro_inicial) ** (1 / (ano_final - ano_inicial)) - 1) * 100.
    Exige pelo menos 4 observações anuais (3 intervalos) e lucros inicial/final positivos.
    O retorno inclui (cagr, ano_inicial, ano_final, janela_em_anos) para que a UI
    nunca rotule uma janela de 3 anos como se fosse de 5 anos.
    """
    valid: dict[int, float] = {}
    for entry in lucros:
        if isfinite(entry.lucro_liquido):
            valid[entry.ano] = entry.lucro_liquido
    if not valid:
        return None, None, None, None

    recent = sorted(valid.items())[-5:]
    consecutive = [recent[-1]]
    for year, profit in reversed(recent[:-1]):
        if year == consecutive[-1][0] - 1:
            consecutive.append((year, profit))
        else:
            break
    consecutive.reverse()

    if len(consecutive) < 4:
        return None, None, None, None

    ano_inicial, lucro_inicial = consecutive[0]
    ano_final, lucro_final = consecutive[-1]
    if lucro_inicial <= 0 or lucro_final <= 0:
        return None, None, None, None

    janela = ano_final - ano_inicial
    if janela <= 0:
        return None, None, None, None

    cagr = ((lucro_final / lucro_inicial) ** (1.0 / janela) - 1.0) * 100.0
    if not isfinite(cagr):
        return None, None, None, None
    return cagr, ano_inicial, ano_final, janela


def calculate_roe(
    fundamentos: Fundamentals | None, statements: BankStatements | None
) -> tuple[float | None, Origin]:
    """ROE = 100 × (lucro líquido dos últimos 12 meses atribuível aos acionistas)
    ÷ (patrimônio líquido total consolidado do balanço mais recente).

    A aplicação calcula o indicador a partir dos dados brutos. O lucro TTM vem
    do provedor (``netIncomeToCommon``) e o patrimônio, do balanço trimestral
    mais recente (incluindo participação de não controladores). Se faltar um
    dos dois, usa o último exercício anual sobre o patrimônio do mesmo balanço.
    O ROE pronto do Yahoo só é usado como último recurso e é sinalizado como
    metodologia do provedor.
    """
    recent_equity = (
        statements.patrimonio_recente
        if statements and statements.patrimonio_recente is not None
        else None
    )
    ttm_profit: float | None = None
    if fundamentos and fundamentos.lucro_liquido is not None:
        ttm_profit = fundamentos.lucro_liquido
    elif statements is not None:
        ttm_profit = statements.lucro_ttm

    if (
        ttm_profit is not None
        and isfinite(ttm_profit)
        and recent_equity is not None
        and isfinite(recent_equity)
        and recent_equity > 0
    ):
        roe = (ttm_profit / recent_equity) * 100.0
        if isfinite(roe):
            return roe, "ttm_pl_recente"

    if statements and statements.lucros:
        # Base anual consistente: lucro do exercício / PL do mesmo exercício.
        equity = statements.patrimonio_liquido
        latest = max(statements.lucros, key=lambda entry: entry.ano)
        if (
            equity is not None
            and isfinite(equity)
            and equity > 0
            and isfinite(latest.lucro_liquido)
            and latest.lucro_liquido > 0
        ):
            roe = (latest.lucro_liquido / equity) * 100.0
            if isfinite(roe):
                return roe, "anual_pl_recente"

    if fundamentos and fundamentos.roe is not None and isfinite(fundamentos.roe):
        return fundamentos.roe, "yahoo"
    return None, "indisponivel"


def calculate_p_vp(
    preco_atual: float,
    asset_type: str,
    fundamentos: Fundamentals | None,
    statements: BankStatements | None,
) -> tuple[float | None, Origin]:
    """P/VP = preço / valor patrimonial por ação.

    Prioridade: priceToBook do Yahoo. Fallback: preço / (PL / ações emitidas),
    apenas para STOCK; em UNIT a cotação e a quantidade de ações não têm a mesma base.
    """
    if fundamentos and fundamentos.p_vp is not None and isfinite(fundamentos.p_vp) and fundamentos.p_vp > 0:
        return fundamentos.p_vp, "yahoo"
    if (
        asset_type == "STOCK"
        and preco_atual > 0
        and statements
        and statements.patrimonio_liquido is not None
        and statements.patrimonio_liquido > 0
        and statements.acoes_emitidas is not None
        and statements.acoes_emitidas > 0
    ):
        vpa = statements.patrimonio_liquido / statements.acoes_emitidas
        if vpa > 0:
            return preco_atual / vpa, "demonstrativo"
    return None, "indisponivel"


def calculate_lpa(
    preco_atual: float,
    asset_type: str,
    fundamentos: Fundamentals | None,
    statements: BankStatements | None,
) -> tuple[float | None, float | None, Origin]:
    """LPA = lucro por ação; LPA yield = LPA / preço, em %.

    Prioridade: trailingEps do Yahoo. Fallback: último lucro anual / ações emitidas,
    apenas para STOCK (em UNIT a base de ações não é comparável).
    """
    lpa: float | None = None
    lpa_origem: Origin = "indisponivel"
    if fundamentos and fundamentos.lpa is not None and isfinite(fundamentos.lpa):
        lpa = fundamentos.lpa
        lpa_origem = "yahoo"
    elif (
        asset_type == "STOCK"
        and statements
        and statements.lucros
        and statements.acoes_emitidas is not None
        and statements.acoes_emitidas > 0
    ):
        latest = max(statements.lucros, key=lambda entry: entry.ano)
        if isfinite(latest.lucro_liquido):
            lpa = latest.lucro_liquido / statements.acoes_emitidas
            lpa_origem = "demonstrativo"

    lpa_yield = (
        (lpa / preco_atual) * 100.0
        if lpa is not None and lpa > 0 and isfinite(preco_atual) and preco_atual > 0
        else None
    )
    return lpa, lpa_yield, lpa_origem


def calculate_indicators(
    asset: AssetData,
    asset_type: str,
    fundamentos: Fundamentals | None,
    statements: BankStatements | None,
    today: date | None = None,
) -> tuple[BankIndicators, tuple[str, ...]]:
    roe, roe_origem = calculate_roe(fundamentos, statements)
    p_vp, p_vp_origem = calculate_p_vp(asset.preco_atual, asset_type, fundamentos, statements)
    dy, dy_origem, dy_warnings = calculate_dy(asset, today=today)
    cagr, ano_inicial, ano_final, janela = calculate_cagr(statements.lucros if statements else ())
    lpa, lpa_yield, lpa_origem = calculate_lpa(asset.preco_atual, asset_type, fundamentos, statements)

    avisos = list(dy_warnings)
    if cagr is not None and janela is not None and janela < 4:
        avisos.append(
            f"CAGR de lucros calculado em janela de {janela} anos porque a fonte "
            "forneceu menos de cinco exercícios fiscais; não é diretamente comparável "
            "ao CAGR de 5 anos de outros provedores."
        )
    if cagr is not None and statements and ano_inicial is not None and ano_final is not None:
        lucros_por_ano = {entry.ano: entry.lucro_liquido for entry in statements.lucros}
        lucro_inicial = lucros_por_ano.get(ano_inicial)
        lucro_final = lucros_por_ano.get(ano_final)
        if (
            lucro_inicial is not None
            and lucro_final is not None
            and lucro_inicial > 0
            and lucro_final > 0
            and lucro_inicial / lucro_final < 0.2
        ):
            avisos.append(
                "CAGR de lucros pode estar inflado: o lucro do ano inicial é menos "
                "de 20% do lucro do ano final. Interprete com cautela."
            )

    return (
        BankIndicators(
            roe=roe,
            p_vp=p_vp,
            dy=dy,
            dy_origem=dy_origem,
            cagr_lucros=cagr,
            cagr_ano_inicial=ano_inicial,
            cagr_ano_final=ano_final,
            cagr_janela_anos=janela,
            lpa=lpa,
            lpa_yield=lpa_yield,
            roe_origem=roe_origem,
            p_vp_origem=p_vp_origem,
            lpa_origem=lpa_origem,
            roe_data_base=(
                statements.data_base
                if statements is not None and roe_origem == "ttm_pl_recente"
                else None
            ),
        ),
        tuple(avisos),
    )


def score_bank(
    ticker: str,
    empresa: str,
    categoria: BankCategory,
    preco_atual: float,
    indicadores: BankIndicators,
    fonte: str,
    avisos: tuple[str, ...] = (),
) -> BankScreeningItem:
    exact_norm: dict[str, float | None] = {
        "roe": normalizar(indicadores.roe, ROE_ANCHORS) if indicadores.roe is not None else None,
        "p_vp": (
            normalizar(indicadores.p_vp, PVP_ANCHORS)
            if indicadores.p_vp is not None and indicadores.p_vp > 0
            else None
        ),
        "cagr": (
            normalizar(indicadores.cagr_lucros, CAGR_ANCHORS)
            if indicadores.cagr_lucros is not None
            else None
        ),
        "dy": normalizar(indicadores.dy, DY_ANCHORS) if indicadores.dy is not None else None,
        "lpa": (
            0.0
            if indicadores.lpa is not None and indicadores.lpa <= 0
            else normalizar(indicadores.lpa_yield, LPA_YIELD_ANCHORS)
            if indicadores.lpa_yield is not None
            else None
        ),
    }

    normalizados = {
        key: round(value, 1) if value is not None else None for key, value in exact_norm.items()
    }
    contribuicoes = {
        key: round(PESOS[key] * value, 2) if value is not None else None
        for key, value in exact_norm.items()
    }

    if all(value is not None for value in exact_norm.values()):
        total_score = round(sum(PESOS[key] * float(exact_norm[key]) for key in PESOS), 1)
    else:
        total_score = None

    classificacao = classify_score(total_score)

    elegivel = (
        indicadores.roe is not None
        and indicadores.roe >= 15.0
        and indicadores.p_vp is not None
        and 0 < indicadores.p_vp <= 1.5
        and indicadores.cagr_lucros is not None
        and indicadores.cagr_lucros >= 5.0
    )
    aprovado = (
        elegivel
        and indicadores.dy is not None
        and indicadores.dy >= 3.0
        and total_score is not None
        and total_score >= 70.0
    )

    motivos: list[str] = []
    if indicadores.roe is None:
        motivos.append(f"ROE indisponível (origem tentada: {indicadores.roe_origem}).")
    elif indicadores.roe < 15.0:
        motivos.append(f"ROE de {_fmt_pt(indicadores.roe)}% abaixo do mínimo de 15%.")

    if indicadores.p_vp is None or indicadores.p_vp <= 0:
        motivos.append(f"P/VP indisponível (origem tentada: {indicadores.p_vp_origem}).")
    elif indicadores.p_vp > 1.5:
        motivos.append(f"P/VP de {_fmt_pt(indicadores.p_vp, 2)} acima do máximo de 1,50.")

    if indicadores.cagr_lucros is None:
        motivos.append("CAGR de lucros indisponível na fonte consultada.")
    elif indicadores.cagr_lucros < 5.0:
        motivos.append(f"CAGR de {_fmt_pt(indicadores.cagr_lucros)}% abaixo do mínimo de 5%.")

    if indicadores.dy is None:
        motivos.append(f"Dividend Yield indisponível (origem tentada: {indicadores.dy_origem}).")
    elif indicadores.dy < 3.0:
        motivos.append(f"Dividend Yield de {_fmt_pt(indicadores.dy)}% abaixo do mínimo de 3% para aprovação.")

    if indicadores.lpa is None:
        motivos.append(f"LPA indisponível (origem tentada: {indicadores.lpa_origem}).")

    if total_score is not None and total_score < 70.0:
        motivos.append(f"Score de {_fmt_pt(total_score)} abaixo do mínimo de 70,0.")

    return BankScreeningItem(
        ticker=ticker,
        empresa=empresa,
        categoria=categoria,
        preco_atual=preco_atual,
        indicadores=indicadores,
        score=total_score,
        classificacao=classificacao,
        aprovado=aprovado,
        elegivel=elegivel,
        motivos=tuple(motivos),
        status_roe=status_roe(indicadores.roe),
        status_p_vp=status_p_vp(indicadores.p_vp),
        status_dy=status_dy(indicadores.dy),
        status_cagr=status_cagr(indicadores.cagr_lucros),
        status_lpa=status_lpa(indicadores.lpa),
        normalizados=normalizados,
        contribuicoes=contribuicoes,
        fonte=fonte,
        avisos=avisos,
    )


def rank_items(items: list[BankScreeningItem]) -> list[BankScreeningItem]:
    return sorted(
        items,
        key=lambda item: (
            item.score is None,
            -(item.score if item.score is not None else 0.0),
            -(item.indicadores.lpa_yield if item.indicadores.lpa_yield is not None else float("-inf")),
            item.ticker,
        ),
    )


class BankScreeningService:
    def __init__(
        self,
        ticker_service: TickerService | None = None,
        universe_service: BankUniverseService | None = None,
        cache_path: str | None = None,
        asset_cache: AssetCacheRepository | FirestoreAssetCache | None = None,
        state_store: FirestoreStateStore | None = None,
    ) -> None:
        self.ticker_service = ticker_service or TickerService()
        self.universe_service = universe_service or BankUniverseService()
        use_firestore = settings.storage_backend == "firestore"
        self._asset_cache = asset_cache or (FirestoreAssetCache() if use_firestore else None)
        self._state_store = state_store or (
            FirestoreStateStore(collection="bank_screening") if use_firestore else None
        )
        self._cache_path = cache_path
        self._lock = threading.Lock()
        self._running = False
        self._processed = 0
        self._total = 0
        self._snapshot: BankScreeningSnapshot | None = None
        self._loaded = False
        self._cache_warnings: list[str] = []

    @property
    def cache_path(self) -> Path:
        return Path(self._cache_path or settings.bank_screening_cache_path)

    @property
    def asset_cache(self) -> AssetCacheRepository | FirestoreAssetCache:
        if self._asset_cache is None:
            self._asset_cache = AssetCacheRepository()
        return self._asset_cache

    @property
    def cache_warnings(self) -> tuple[str, ...]:
        return tuple(self._cache_warnings)

    def load_asset(self, ticker: str, fundamentos: Fundamentals | None = None) -> AssetData:
        now = datetime.now(timezone.utc)
        cached = self.asset_cache.get(ticker)
        if cached:
            age = now - cached.dividendos_em
            # Caches antigos guardavam apenas o histórico anual. Sem a série datada,
            # o DY cairia no último ano civil; força uma atualização única.
            dated_ok = cached.asset is not None and (
                cached.asset.eventos_dividendos is not None
                or cached.asset.pagamentos is not None
                or not cached.asset.dividendos_historicos
            )
            if not cached.encontrado:
                if age < PRICE_TTL:
                    raise LookupError("Ativo não encontrado.")
            elif age < DIVIDENDS_TTL and cached.dividendos_em.year == now.year and dated_ok:
                if cached.preco_em and now - cached.preco_em < PRICE_TTL:
                    asset = cached.asset
                    if fundamentos is not None and asset.fundamentos != fundamentos:
                        self.asset_cache.update_fundamentals(ticker, fundamentos)
                        asset = replace(asset, fundamentos=fundamentos)
                    return asset
                price = self.ticker_service.get_price(ticker)
                if price:
                    self.asset_cache.update_price(ticker, price, now)
                    asset = replace(cached.asset, preco_atual=price)
                    if fundamentos is not None and asset.fundamentos != fundamentos:
                        self.asset_cache.update_fundamentals(ticker, fundamentos)
                        asset = replace(asset, fundamentos=fundamentos)
                    return asset
        try:
            asset = self.ticker_service.get_asset(ticker)
        except LookupError:
            self.asset_cache.save_missing(ticker, now)
            raise
        if fundamentos is not None:
            asset = replace(asset, fundamentos=fundamentos)
        self.asset_cache.save_asset(asset, now)
        return asset

    def _remote_progress(self) -> tuple[bool, int, int]:
        data = self._state_store.get_progress()
        if not data:
            return False, 0, 0
        try:
            fresh = datetime.now(timezone.utc) - datetime.fromisoformat(data["atualizado_em"]) < STALE_SCAN
            return bool(data["executando"]) and fresh, int(data["processados"]), int(data["total"])
        except (KeyError, TypeError, ValueError):
            return False, 0, 0

    def _save_progress(self, running: bool, processed: int, total: int) -> None:
        if self._state_store:
            try:
                self._state_store.set_progress({
                    "executando": running,
                    "processados": processed,
                    "total": total,
                    "atualizado_em": datetime.now(timezone.utc).isoformat(),
                })
            except OSError:
                logger.warning("Não foi possível salvar progresso do screening bancário.")

    def status(self) -> tuple[bool, int, int, BankScreeningSnapshot | None]:
        if self._state_store:
            running, processed, total = self._remote_progress()
            data = self._state_store.get_snapshot()
            if not data:
                self._cache_warnings = []
                return running, processed, total, None
            snapshot = self._safe_snapshot_from_dict(data)
            return running, processed, total, snapshot
        with self._lock:
            if not self._loaded:
                self._snapshot = self._read_cache()
                self._loaded = True
            return self._running, self._processed, self._total, self._snapshot

    def start(
        self,
        tickers: list[str] | None = None,
        wait: bool = False,
        escopo: str = "universo",
    ) -> bool:
        if self._state_store and self._remote_progress()[0]:
            return False
        with self._lock:
            if self._running:
                return False
            if tickers is not None:
                candidate_pairs = tuple(
                    (
                        normalized,
                        self.universe_service.company_name(normalized),
                    )
                    for normalized in dict.fromkeys(
                        t.strip().upper() for t in tickers if t and t.strip()
                    )
                )
            else:
                candidate_pairs = self.universe_service.candidates()
            self._running = True
            self._processed = 0
            self._total = len(candidate_pairs)
        self._save_progress(True, 0, len(candidate_pairs))
        worker = threading.Thread(target=self._scan, args=(candidate_pairs, escopo), daemon=True)
        worker.start()
        if wait:
            worker.join()
        return True

    def _scan(self, candidate_pairs: tuple[tuple[str, str], ...], escopo: str = "universo") -> None:
        config_warnings: list[str] = list(self.universe_service.warnings)
        workers = settings.bank_screening_workers
        if workers < 1:
            workers = 1
            config_warnings.append("BANK_SCREENING_WORKERS inválido; usando 1 worker.")
        if settings.bank_statements_timeout <= 0:
            config_warnings.append("BANK_STATEMENTS_TIMEOUT inválido; usando 15 segundos.")

        classified: list[tuple[BankCandidate, Fundamentals | None]] = []
        classification_warnings: list[str] = []
        phase1_failures = 0

        def classify_candidate(entry: tuple[str, str]) -> None:
            nonlocal phase1_failures
            ticker, company = entry
            try:
                normalized = self.ticker_service.validate(ticker)
                fundamentos = self.ticker_service.get_fundamentals(normalized)
                category, warning = self.universe_service.classify_with_warning(
                    normalized, company, fundamentos
                )
                if warning:
                    with self._lock:
                        classification_warnings.append(warning)
                if category is not None:
                    candidate = BankCandidate(
                        ticker=normalized,
                        empresa=company,
                        categoria=category,
                        volume_financeiro=fundamentos.volume_financeiro if fundamentos else None,
                        tipo=self.universe_service.asset_type(normalized),
                    )
                    with self._lock:
                        classified.append((candidate, fundamentos))
            except Exception as exc:
                logger.warning(
                    "Falha na classificação de candidato bancário: ticker=%s tipo=%s",
                    ticker,
                    type(exc).__name__,
                    extra={"ticker": ticker, "error_type": type(exc).__name__},
                )
                with self._lock:
                    phase1_failures += 1
            finally:
                with self._lock:
                    self._processed += 1
                    processed = self._processed
                    total = self._total
                if processed % PROGRESS_EVERY == 0:
                    self._save_progress(True, processed, total)

        try:
            with ThreadPoolExecutor(max_workers=workers) as executor:
                list(executor.map(classify_candidate, candidate_pairs))

            fundamentals_by_ticker = {cand.ticker: fund for cand, fund in classified}
            selected = self.universe_service.select([cand for cand, _ in classified])

            with self._lock:
                self._processed = 0
                self._total = len(selected)
            self._save_progress(True, 0, len(selected))

            items: list[BankScreeningItem] = []
            failures = 0

            def enrich_bank(candidate: BankCandidate) -> None:
                nonlocal failures
                try:
                    fundamentos = fundamentals_by_ticker.get(candidate.ticker)
                    asset = self.load_asset(candidate.ticker, fundamentos=fundamentos)
                    if not isfinite(asset.preco_atual) or asset.preco_atual <= 0:
                        raise ValueError("Preço atual indisponível.")
                    effective_fund = fundamentos or asset.fundamentos
                    statements = self.ticker_service.get_bank_statements(candidate.ticker)
                    indicadores, dy_warnings = calculate_indicators(
                        asset, candidate.tipo, effective_fund, statements
                    )
                    fonte = (
                        f"{asset.fonte} + Yahoo Finance"
                        if asset.fonte != "Yahoo Finance"
                        else "Yahoo Finance"
                    )
                    item = score_bank(
                        ticker=candidate.ticker,
                        empresa=asset.empresa or candidate.empresa,
                        categoria=candidate.categoria,
                        preco_atual=asset.preco_atual,
                        indicadores=indicadores,
                        fonte=fonte,
                        avisos=dy_warnings,
                    )
                    with self._lock:
                        items.append(item)
                except Exception as exc:
                    if not isinstance(exc, (LookupError, ValueError)):
                        logger.warning(
                            "Falha no enriquecimento bancário: ticker=%s tipo=%s",
                            candidate.ticker,
                            type(exc).__name__,
                            extra={"ticker": candidate.ticker, "error_type": type(exc).__name__},
                        )
                    with self._lock:
                        failures += 1
                finally:
                    with self._lock:
                        self._processed += 1
                        processed = self._processed
                        total = self._total
                    if processed % PROGRESS_EVERY == 0:
                        self._save_progress(True, processed, total)

            with ThreadPoolExecutor(max_workers=workers) as executor:
                list(executor.map(enrich_bank, selected))

            ranked = rank_items(items)
            missing_cagr = sum(1 for item in ranked if item.indicadores.cagr_lucros is None)
            warnings: list[str] = []
            if escopo == "piloto":
                warnings.append(
                    f"Lista piloto: análise limitada a {len(candidate_pairs)} ativo(s) de validação."
                )
            warnings.extend(config_warnings)
            warnings.extend(classification_warnings)
            if phase1_failures:
                warnings.append(f"{phase1_failures} candidato(s) falharam na classificação inicial.")
            if failures:
                warnings.append(f"{failures} banco(s) falharam ao carregar cotação ou dividendos.")
            if missing_cagr:
                warnings.append(
                    f"{missing_cagr} banco(s) ficaram sem CAGR de lucros por falta de demonstrativos anuais consecutivos."
                )

            snapshot = BankScreeningSnapshot(
                atualizado_em=datetime.now(timezone.utc),
                total_candidatos=len(candidate_pairs),
                total_bancos=len(selected),
                total_analisados=len(ranked),
                total_aprovados=sum(1 for item in ranked if item.aprovado),
                total_falhas=failures,
                itens=tuple(ranked),
                avisos=tuple(dict.fromkeys(warnings)),
            )

            cache_warning = self._write_cache(snapshot)
            if cache_warning:
                snapshot = replace(snapshot, avisos=snapshot.avisos + (cache_warning,))

            with self._lock:
                self._snapshot = snapshot
                self._loaded = True
                self._cache_warnings = []
        finally:
            with self._lock:
                self._running = False
                processed = self._processed
                total = self._total
            self._save_progress(False, processed, total)

    def _safe_snapshot_from_dict(self, data: dict) -> BankScreeningSnapshot | None:
        try:
            self._cache_warnings = []
            return self._snapshot_from_dict(data)
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("Cache screening bancário inválido: tipo=%s", type(exc).__name__)
            self._cache_warnings = ["Cache de screening bancário inválido; gere o ranking novamente."]
            return None

    @staticmethod
    def _snapshot_from_dict(data: dict) -> BankScreeningSnapshot:
        if not isinstance(data, dict):
            raise ValueError("Snapshot deve ser um objeto JSON.")
        version = data.get("versao", 1)
        if version != SNAPSHOT_VERSION:
            raise ValueError(f"Versão de snapshot desconhecida: {version}")

        parsed_items: list[BankScreeningItem] = []
        for raw in data["itens"]:
            ind_raw = raw["indicadores"]
            indicadores = BankIndicators(
                roe=ind_raw.get("roe"),
                p_vp=ind_raw.get("p_vp"),
                dy=ind_raw.get("dy"),
                dy_origem=ind_raw["dy_origem"],
                cagr_lucros=ind_raw.get("cagr_lucros"),
                cagr_ano_inicial=ind_raw.get("cagr_ano_inicial"),
                cagr_ano_final=ind_raw.get("cagr_ano_final"),
                cagr_janela_anos=ind_raw.get("cagr_janela_anos"),
                lpa=ind_raw.get("lpa"),
                lpa_yield=ind_raw.get("lpa_yield"),
                roe_origem=ind_raw.get("roe_origem", "indisponivel"),
                p_vp_origem=ind_raw.get("p_vp_origem", "indisponivel"),
                lpa_origem=ind_raw.get("lpa_origem", "indisponivel"),
                roe_data_base=ind_raw.get("roe_data_base"),
            )
            parsed_items.append(
                BankScreeningItem(
                    ticker=raw["ticker"],
                    empresa=raw["empresa"],
                    categoria=raw["categoria"],
                    preco_atual=float(raw["preco_atual"]),
                    indicadores=indicadores,
                    score=raw.get("score"),
                    classificacao=raw["classificacao"],
                    aprovado=bool(raw["aprovado"]),
                    elegivel=bool(raw["elegivel"]),
                    motivos=tuple(raw.get("motivos", ())),
                    status_roe=raw["status_roe"],
                    status_p_vp=raw["status_p_vp"],
                    status_dy=raw["status_dy"],
                    status_cagr=raw["status_cagr"],
                    status_lpa=raw["status_lpa"],
                    normalizados=dict(raw["normalizados"]),
                    contribuicoes=dict(raw["contribuicoes"]),
                    fonte=raw["fonte"],
                    avisos=tuple(raw.get("avisos", ())),
                )
            )

        return BankScreeningSnapshot(
            atualizado_em=datetime.fromisoformat(data["atualizado_em"]),
            total_candidatos=int(data["total_candidatos"]),
            total_bancos=int(data["total_bancos"]),
            total_analisados=int(data["total_analisados"]),
            total_aprovados=int(data["total_aprovados"]),
            total_falhas=int(data["total_falhas"]),
            itens=tuple(parsed_items),
            avisos=tuple(data.get("avisos", ())),
        )

    def _read_cache(self) -> BankScreeningSnapshot | None:
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._cache_warnings = []
            return None
        except (OSError, ValueError) as exc:
            logger.warning("Cache screening bancário ilegível: tipo=%s", type(exc).__name__)
            self._cache_warnings = ["Cache de screening bancário inválido; gere o ranking novamente."]
            return None
        return self._safe_snapshot_from_dict(raw)

    def _write_cache(self, snapshot: BankScreeningSnapshot) -> str | None:
        data = {
            "versao": SNAPSHOT_VERSION,
            **asdict(snapshot),
            "atualizado_em": snapshot.atualizado_em.isoformat(),
        }
        if self._state_store:
            try:
                self._state_store.set_snapshot(data)
                return None
            except OSError:
                logger.warning("Não foi possível gravar snapshot bancário no state store.")
                return "Não foi possível persistir o snapshot no armazenamento remoto."
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return None
        except OSError:
            logger.warning("Não foi possível gravar o cache de screening bancário.")
            return "Não foi possível gravar o cache local do screening bancário."
