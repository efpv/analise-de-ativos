from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
import json
import logging
from math import isfinite
import os
from pathlib import Path
import threading

from app.core.config import settings
from app.models.company_screening import (
    CompanyIndicators,
    CompanyScreeningItem,
    CompanyScreeningSnapshot,
    CompanyStatements,
)
from app.models.valuation import AssetData, Fundamentals
from app.repositories.asset_cache_repository import AssetCacheRepository
from app.repositories.firestore_store import FirestoreAssetCache, FirestoreStateStore
from app.services.company_metrics_cache import (
    CompanyMetricsCache,
    CompanyMetricsEntry,
    FirestoreCompanyMetricsCache,
    JsonCompanyMetricsCache,
)
from app.services.company_screening_metrics import (
    calculate_company_indicators,
    rank_items,
    score_company,
)
from app.services.company_universe_service import CompanyCandidate, CompanyUniverseService
from app.services.ticker_service import TickerService

logger = logging.getLogger(__name__)

SNAPSHOT_VERSION = 2
DIVIDENDS_TTL = timedelta(days=30)
PRICE_TTL = timedelta(days=1)
STALE_SCAN = timedelta(minutes=10)
PROGRESS_EVERY = 1


class CompanyScreeningService:
    def __init__(
        self,
        ticker_service: TickerService | None = None,
        universe_service: CompanyUniverseService | None = None,
        cache_path: str | None = None,
        metrics_cache: CompanyMetricsCache | None = None,
        asset_cache: AssetCacheRepository | FirestoreAssetCache | None = None,
        state_store: FirestoreStateStore | None = None,
    ) -> None:
        self.ticker_service = ticker_service or TickerService()
        self.universe_service = universe_service or CompanyUniverseService()
        use_firestore = settings.storage_backend == "firestore"
        self._asset_cache = asset_cache or (FirestoreAssetCache() if use_firestore else None)
        self._state_store = state_store or (
            FirestoreStateStore(collection="empresas_screening") if use_firestore else None
        )
        self._metrics_cache = metrics_cache or (
            FirestoreCompanyMetricsCache() if use_firestore else JsonCompanyMetricsCache()
        )
        self._cache_path = cache_path
        self._lock = threading.Lock()
        self._running = False
        self._processed = 0
        self._total = 0
        self._snapshot: CompanyScreeningSnapshot | None = None
        self._loaded = False
        self._cache_warnings: list[str] = []

    @property
    def cache_path(self) -> Path:
        return Path(self._cache_path or settings.company_screening_cache_path)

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
            if not cached.encontrado:
                if age < PRICE_TTL:
                    raise LookupError("Ativo não encontrado.")
            elif age < DIVIDENDS_TTL and cached.dividendos_em.year == now.year:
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
                logger.warning("Não foi possível salvar progresso do screening de empresas.")

    def status(self) -> tuple[bool, int, int, CompanyScreeningSnapshot | None]:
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
        forcar: bool = True,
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
        worker = threading.Thread(
            target=self._scan,
            args=(candidate_pairs, escopo, forcar),
            daemon=True,
        )
        worker.start()
        if wait:
            worker.join()
        return True

    def _scan(
        self,
        candidate_pairs: tuple[tuple[str, str], ...],
        escopo: str = "universo",
        forcar: bool = True,
    ) -> None:
        config_warnings: list[str] = list(self.universe_service.warnings)
        workers = settings.company_screening_workers
        if workers < 1:
            workers = 1
            config_warnings.append("COMPANY_SCREENING_WORKERS inválido; usando 1 worker.")
        if settings.company_statements_timeout <= 0:
            config_warnings.append("COMPANY_STATEMENTS_TIMEOUT inválido; usando 20 segundos.")
        if settings.company_screening_metrics_ttl_hours < 1:
            config_warnings.append("COMPANY_SCREENING_METRICS_TTL_HOURS inválido; usando 24 horas.")

        prepared: list[tuple[CompanyCandidate, CompanyMetricsEntry | None, Fundamentals | None]] = []
        phase1_failures = 0

        def load_candidate_fundamentals(entry: tuple[str, str]) -> None:
            nonlocal phase1_failures
            ticker, company = entry
            try:
                normalized = self.ticker_service.validate(ticker)
                cached_metrics = None if forcar else self._safe_metrics_get(normalized)
                fundamentos = (
                    cached_metrics.fundamentos
                    if cached_metrics is not None
                    else self.ticker_service.get_fundamentals(normalized)
                )
                candidate = CompanyCandidate(
                    ticker=normalized,
                    empresa=company,
                    tipo=self.universe_service.asset_type(normalized),
                    setor=fundamentos.setor if fundamentos else None,
                    segmento=fundamentos.industria if fundamentos else None,
                    volume_financeiro=fundamentos.volume_financeiro if fundamentos else None,
                )
                with self._lock:
                    prepared.append((candidate, cached_metrics, fundamentos))
            except Exception as exc:
                logger.warning(
                    "Falha na coleta inicial de empresa: ticker=%s tipo=%s",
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
                list(executor.map(load_candidate_fundamentals, candidate_pairs))

            by_ticker = {cand.ticker: (metrics, fund) for cand, metrics, fund in prepared}
            selected = self.universe_service.select([cand for cand, _, _ in prepared])

            with self._lock:
                self._processed = 0
                self._total = len(selected)
            self._save_progress(True, 0, len(selected))

            items: list[CompanyScreeningItem] = []
            failures = 0

            def enrich_company(candidate: CompanyCandidate) -> None:
                nonlocal failures
                try:
                    cached_metrics, fundamentos = by_ticker.get(candidate.ticker, (None, None))
                    asset = self.load_asset(candidate.ticker, fundamentos=fundamentos)
                    if not isfinite(asset.preco_atual) or asset.preco_atual <= 0:
                        raise ValueError("Preço atual indisponível.")

                    effective_fund = fundamentos or asset.fundamentos
                    setor = self.universe_service.setor(
                        candidate.ticker, effective_fund.setor if effective_fund else None
                    )
                    segmento = self.universe_service.segmento(
                        candidate.ticker, effective_fund.industria if effective_fund else None
                    )

                    phase1_excluded = bool(
                        effective_fund
                        and (
                            (effective_fund.roe is not None and isfinite(effective_fund.roe) and effective_fund.roe <= 0)
                            or (effective_fund.p_l is not None and isfinite(effective_fund.p_l) and effective_fund.p_l <= 0)
                            or (effective_fund.lpa is not None and isfinite(effective_fund.lpa) and effective_fund.lpa <= 0)
                            or (
                                effective_fund.lucro_liquido is not None
                                and isfinite(effective_fund.lucro_liquido)
                                and effective_fund.lucro_liquido <= 0
                            )
                        )
                    )

                    statements: CompanyStatements | None = None
                    if phase1_excluded:
                        if cached_metrics is not None:
                            statements = cached_metrics.statements
                    elif cached_metrics is not None and cached_metrics.statements is not None:
                        statements = cached_metrics.statements
                    else:
                        statements = self.ticker_service.get_company_statements(candidate.ticker)
                        if effective_fund is not None:
                            self._safe_metrics_set(
                                candidate.ticker,
                                CompanyMetricsEntry(
                                    coletado_em=datetime.now(timezone.utc),
                                    fundamentos=effective_fund,
                                    statements=statements,
                                ),
                            )

                    indicadores, item_warnings = calculate_company_indicators(
                        asset=asset,
                        asset_type=candidate.tipo,
                        fundamentos=effective_fund,
                        statements=statements,
                        setor=setor,
                    )
                    combined_warnings = list(item_warnings)
                    if effective_fund is None:
                        combined_warnings.append(
                            "Fundamentos estáticos indisponíveis na fonte; indicadores podem estar incompletos."
                        )

                    fonte = (
                        f"{asset.fonte} + Yahoo Finance"
                        if asset.fonte != "Yahoo Finance"
                        else "Yahoo Finance"
                    )
                    item = score_company(
                        ticker=candidate.ticker,
                        empresa=asset.empresa or candidate.empresa,
                        setor=setor,
                        segmento=segmento,
                        preco_atual=asset.preco_atual,
                        indicadores=indicadores,
                        fonte=fonte,
                        avisos=tuple(dict.fromkeys(combined_warnings)),
                        classes_ignoradas=candidate.classes_ignoradas,
                        volume_financeiro=effective_fund.volume_financeiro if effective_fund else None,
                        fundamentos=effective_fund,
                        statements=statements,
                    )
                    with self._lock:
                        items.append(item)
                except Exception as exc:
                    if not isinstance(exc, (LookupError, ValueError)):
                        logger.warning(
                            "Falha no enriquecimento de empresa: ticker=%s tipo=%s",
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
                list(executor.map(enrich_company, selected))

            ranked = rank_items(items)
            scores = [item.score for item in ranked if item.score is not None]
            media_score = round(sum(scores) / len(scores), 1) if scores else None

            missing_cagr = sum(1 for item in ranked if item.indicadores.cagr_lucros is None)
            warnings: list[str] = []
            if escopo == "piloto":
                warnings.append(
                    f"Lista piloto: análise limitada a {len(candidate_pairs)} ativo(s) de validação."
                )
            warnings.extend(config_warnings)
            if phase1_failures:
                warnings.append(f"{phase1_failures} candidato(s) falharam na coleta inicial.")
            if failures:
                warnings.append(f"{failures} empresa(s) falharam ao carregar cotação ou dividendos.")
            if missing_cagr:
                warnings.append(
                    f"{missing_cagr} empresa(s) ficaram sem demonstrativos anuais consecutivos; indicadores derivados ficaram indisponíveis."
                )

            snapshot = CompanyScreeningSnapshot(
                atualizado_em=datetime.now(timezone.utc),
                total_candidatos=len(candidate_pairs),
                total_empresas=len(selected),
                total_analisados=len(ranked),
                total_elegiveis=sum(1 for item in ranked if item.elegivel),
                total_aprovados=sum(1 for item in ranked if item.aprovado),
                total_falhas=failures,
                media_score=media_score,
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

    def _safe_metrics_get(self, ticker: str) -> CompanyMetricsEntry | None:
        try:
            return self._metrics_cache.get(ticker)
        except Exception as exc:
            logger.warning(
                "Falha ao consultar cache de métricas: ticker=%s tipo=%s",
                ticker,
                type(exc).__name__,
            )
            return None

    def _safe_metrics_set(self, ticker: str, entry: CompanyMetricsEntry) -> None:
        try:
            self._metrics_cache.set(ticker, entry)
        except Exception as exc:
            logger.warning(
                "Falha ao salvar cache de métricas: ticker=%s tipo=%s",
                ticker,
                type(exc).__name__,
            )

    def _safe_snapshot_from_dict(self, data: dict) -> CompanyScreeningSnapshot | None:
        try:
            self._cache_warnings = []
            return self._snapshot_from_dict(data)
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("Cache screening de empresas inválido: tipo=%s", type(exc).__name__)
            self._cache_warnings = ["Cache de screening de empresas inválido; gere o ranking novamente."]
            return None

    @staticmethod
    def _snapshot_from_dict(data: dict) -> CompanyScreeningSnapshot:
        if not isinstance(data, dict):
            raise ValueError("Snapshot deve ser um objeto JSON.")
        version = data.get("versao", 1)
        if version != SNAPSHOT_VERSION:
            raise ValueError(f"Versão de snapshot desconhecida: {version}")

        parsed_items: list[CompanyScreeningItem] = []
        for raw in data["itens"]:
            ind_raw = raw["indicadores"]
            indicadores = CompanyIndicators(
                roe=ind_raw.get("roe"),
                roic=ind_raw.get("roic"),
                cagr_lucros=ind_raw.get("cagr_lucros"),
                cagr_receita=ind_raw.get("cagr_receita"),
                margem_liquida=ind_raw.get("margem_liquida"),
                divida_liquida_ebitda=ind_raw.get("divida_liquida_ebitda"),
                p_l=ind_raw.get("p_l"),
                p_vp=ind_raw.get("p_vp"),
                dy=ind_raw.get("dy"),
                valor_mercado=ind_raw.get("valor_mercado"),
                margem_ebitda=ind_raw.get("margem_ebitda"),
                ev_ebitda=ind_raw.get("ev_ebitda"),
                divida_liquida=ind_raw.get("divida_liquida"),
                ebitda=ind_raw.get("ebitda"),
                lpa=ind_raw.get("lpa"),
                roe_origem=ind_raw.get("roe_origem", "indisponivel"),
                roic_origem=ind_raw.get("roic_origem", "indisponivel"),
                cagr_lucros_origem=ind_raw.get("cagr_lucros_origem", "indisponivel"),
                cagr_receita_origem=ind_raw.get("cagr_receita_origem", "indisponivel"),
                margem_liquida_origem=ind_raw.get("margem_liquida_origem", "indisponivel"),
                divida_liquida_ebitda_origem=ind_raw.get("divida_liquida_ebitda_origem", "indisponivel"),
                p_l_origem=ind_raw.get("p_l_origem", "indisponivel"),
                p_vp_origem=ind_raw.get("p_vp_origem", "indisponivel"),
                dy_origem=ind_raw.get("dy_origem", "indisponivel"),
                valor_mercado_origem=ind_raw.get("valor_mercado_origem", "indisponivel"),
                roe_data_base=ind_raw.get("roe_data_base"),
                cagr_lucros_ano_inicial=ind_raw.get("cagr_lucros_ano_inicial"),
                cagr_lucros_ano_final=ind_raw.get("cagr_lucros_ano_final"),
                cagr_lucros_janela_anos=ind_raw.get("cagr_lucros_janela_anos"),
                cagr_receita_ano_inicial=ind_raw.get("cagr_receita_ano_inicial"),
                cagr_receita_ano_final=ind_raw.get("cagr_receita_ano_final"),
                cagr_receita_janela_anos=ind_raw.get("cagr_receita_janela_anos"),
            )
            parsed_items.append(
                CompanyScreeningItem(
                    ticker=raw["ticker"],
                    empresa=raw["empresa"],
                    setor=raw["setor"],
                    segmento=raw["segmento"],
                    preco_atual=float(raw["preco_atual"]),
                    indicadores=indicadores,
                    score=raw.get("score"),
                    classificacao=raw["classificacao"],
                    elegivel=bool(raw["elegivel"]),
                    aprovado=bool(raw["aprovado"]),
                    excluida=bool(raw["excluida"]),
                    motivos=tuple(raw.get("motivos", ())),
                    motivos_exclusao=tuple(raw.get("motivos_exclusao", ())),
                    status_roe=raw["status_roe"],
                    status_roic=raw["status_roic"],
                    status_cagr=raw["status_cagr"],
                    status_margem=raw["status_margem"],
                    status_divida=raw["status_divida"],
                    status_p_l=raw["status_p_l"],
                    status_p_vp=raw["status_p_vp"],
                    status_dy=raw["status_dy"],
                    normalizados=dict(raw["normalizados"]),
                    contribuicoes=dict(raw["contribuicoes"]),
                    fonte=raw["fonte"],
                    avisos=tuple(raw.get("avisos", ())),
                    classes_ignoradas=tuple(raw.get("classes_ignoradas", ())),
                    volume_financeiro=raw.get("volume_financeiro"),
                )
            )

        return CompanyScreeningSnapshot(
            atualizado_em=datetime.fromisoformat(data["atualizado_em"]),
            total_candidatos=int(data["total_candidatos"]),
            total_empresas=int(data["total_empresas"]),
            total_analisados=int(data["total_analisados"]),
            total_elegiveis=int(data["total_elegiveis"]),
            total_aprovados=int(data["total_aprovados"]),
            total_falhas=int(data["total_falhas"]),
            media_score=data.get("media_score"),
            itens=tuple(parsed_items),
            avisos=tuple(data.get("avisos", ())),
        )

    def _read_cache(self) -> CompanyScreeningSnapshot | None:
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._cache_warnings = []
            return None
        except (OSError, ValueError) as exc:
            logger.warning("Cache screening de empresas ilegível: tipo=%s", type(exc).__name__)
            self._cache_warnings = ["Cache de screening de empresas inválido; gere o ranking novamente."]
            return None
        return self._safe_snapshot_from_dict(raw)

    def _write_cache(self, snapshot: CompanyScreeningSnapshot) -> str | None:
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
                logger.warning("Não foi possível gravar snapshot de empresas no state store.")
                return "Não foi possível persistir o snapshot no armazenamento remoto."
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.cache_path.with_name(
                f".{self.cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
            )
            tmp_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp_path, self.cache_path)
            return None
        except OSError:
            logger.warning("Não foi possível gravar o cache de screening de empresas.")
            return "Não foi possível gravar o cache local do screening de empresas."
