"""Coordenação da atualização manual da base de FIIs (F3).

Responsabilidades:
- suporte ao token de operador legado (``FII_OPERATOR_TOKEN``);
- trava local + distribuída no Firestore (``fii_execucoes/lock``);
- disparo assíncrono em thread (local/dev) ou Cloud Run Job (nuvem);
- leitura somente Firestore para os endpoints ``GET /api/v1/fiis/*``.

Nenhum segredo, cabeçalho, URL autenticada ou corpo bruto de resposta é
registrado em log ou incluído em mensagem de erro.
"""

from __future__ import annotations

import hmac
import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping

from src.fii.config import FiiConfigurationError, FiiSettings, load_fii_settings
from src.fii.repository import FiiRepository, LockAlreadyHeldError
from src.fii.snapshot_enrichment import FiiSnapshotReadEnricher

logger = logging.getLogger(__name__)


class FiiOperatorTokenNotConfiguredError(RuntimeError):
    """Token de operador ausente: o endpoint de disparo deve falhar fechado."""


class FiiInvalidOperatorTokenError(RuntimeError):
    """Token de operador ausente ou inválido na requisição."""


class RefreshAlreadyRunningError(RuntimeError):
    """Já existe uma execução ativa de atualização de FIIs."""

    def __init__(self, active_run_id: str | None = None) -> None:
        super().__init__("Já existe uma atualização de FIIs em andamento.")
        self.active_run_id = active_run_id or ""


class RefreshTriggerError(RuntimeError):
    """Falha ao disparar o Job de atualização de FIIs."""


def _generate_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}_{uuid.uuid4().hex[:8]}"


def _case_insensitive_header(headers: Mapping[str, str] | Any, key: str) -> str | None:
    if headers is None or not hasattr(headers, "get"):
        return None
    value = headers.get(key)
    if value is None:
        value = headers.get(key.lower())
    if value is None and isinstance(headers, Mapping):
        lowered = key.lower()
        for candidate, candidate_value in headers.items():
            if str(candidate).lower() == lowered:
                value = candidate_value
                break
    return value if isinstance(value, str) else None


def extract_operator_token(headers: Mapping[str, str] | Any) -> str | None:
    """Extrai o token de ``X-Operator-Token`` ou ``Authorization: Bearer``.

    A comparação com o segredo esperado é feita depois por
    :func:`hmac.compare_digest`, sem jamais registrar o valor recebido.
    """
    token = _case_insensitive_header(headers, "X-Operator-Token")
    if not token:
        authorization = _case_insensitive_header(headers, "Authorization")
        if isinstance(authorization, str):
            prefix, separator, remainder = authorization.partition(" ")
            if separator and prefix.lower() == "bearer":
                token = remainder.strip()
    if not isinstance(token, str):
        return None
    cleaned = token.strip()
    return cleaned or None


def _empty_counters() -> dict[str, int]:
    return {
        "encontrados": 0,
        "novos": 0,
        "processados_docs": 0,
        "ignorados_duplicados": 0,
        "falhos": 0,
        "revisao_necessaria": 0,
        "conflitos": 0,
        "downloads": 0,
    }


class FiiRefreshService:
    """Serviço de coordenação do refresh manual de FIIs."""

    def __init__(
        self,
        *,
        settings_loader: Callable[..., FiiSettings] = load_fii_settings,
        repository_factory: Callable[[FiiSettings], FiiRepository] | None = None,
        pipeline_runner: Callable[..., Any] | None = None,
        thread_factory: Callable[..., Any] = threading.Thread,
        now_fn: Callable[[], datetime] | None = None,
        cloud_trigger: Callable[..., Any] | None = None,
    ) -> None:
        self._settings_loader = settings_loader
        self._repository_factory = repository_factory or (lambda settings: FiiRepository(settings))
        self._pipeline_runner = pipeline_runner
        self._thread_factory = thread_factory
        self._now = now_fn or (lambda: datetime.now(timezone.utc))
        self._cloud_trigger = cloud_trigger
        self._local_guard = threading.Lock()
        self._active_run_id: str | None = None
        self._active_expires: datetime | None = None

    # ------------------------------------------------------------------
    # Configuração e autenticação
    # ------------------------------------------------------------------
    def _load_settings(self) -> FiiSettings:
        # Nunca resolve ADC no carregamento: autenticação e leitura devem ser
        # decididas pelo endpoint (fail-closed) e não pelo loader de config.
        return self._settings_loader(resolve_adc_project=False)

    @staticmethod
    def _check_token(settings: FiiSettings, header_token: str | None) -> None:
        expected = (settings.operator_token or "").strip()
        if not expected:
            raise FiiOperatorTokenNotConfiguredError(
                "Atualização de FIIs indisponível no ambiente atual."
            )
        presented = (header_token or "").strip()
        same = bool(presented) and hmac.compare_digest(
            presented.encode("utf-8"), expected.encode("utf-8")
        )
        if not same:
            raise FiiInvalidOperatorTokenError("Token de operador inválido ou ausente.")

    def verify_operator_token(self, header_token: str | None) -> None:
        """Valida o token; ``503`` fail-closed se ausente na config, ``401`` se inválido."""
        settings = self._load_settings()
        self._check_token(settings, header_token)

    def _repository(self, settings: FiiSettings) -> FiiRepository:
        return self._repository_factory(settings)

    # ------------------------------------------------------------------
    # Trava local
    # ------------------------------------------------------------------
    def _claim_local(self, run_id: str, now: datetime, settings: FiiSettings) -> None:
        expires = now + timedelta(seconds=settings.stale_run_seconds)
        with self._local_guard:
            if (
                self._active_run_id
                and self._active_expires
                and now < self._active_expires
            ):
                raise RefreshAlreadyRunningError(self._active_run_id)
            self._active_run_id = run_id
            self._active_expires = expires

    def _clear_local(self, run_id: str | None = None) -> None:
        with self._local_guard:
            if run_id is None or self._active_run_id == run_id:
                self._active_run_id = None
                self._active_expires = None

    # ------------------------------------------------------------------
    # Execução
    # ------------------------------------------------------------------
    def start_refresh(
        self,
        *,
        header_token: str | None = None,
        authenticated: bool = False,
        modo: str = "incremental",
        escopo: str = "piloto",
    ) -> dict[str, Any]:
        """Autoriza o operador, adquire a trava e dispara a execução assíncrona."""
        if modo not in {"incremental", "completa"}:
            raise FiiConfigurationError("Modo de atualização inválido.")
        if escopo not in {"piloto", "universo"}:
            raise FiiConfigurationError("Escopo de atualização inválido.")

        settings = self._load_settings()
        if not authenticated:
            self.verify_operator_token(header_token)

        now = self._now()
        run_id = _generate_run_id()
        self._claim_local(run_id, now, settings)
        try:
            repo = self._repository(settings)
        except Exception:
            self._clear_local(run_id)
            raise

        try:
            lock_expired_replaced = repo.acquire_lock(run_id, now=now)
        except LockAlreadyHeldError as exc:
            self._clear_local(run_id)
            raise RefreshAlreadyRunningError(exc.active_run_id) from exc
        except Exception:
            self._clear_local(run_id)
            raise

        iniciado_em = now.isoformat()
        total_piloto = len(settings.pilot_tickers) if escopo == "piloto" else 0
        payload: dict[str, Any] = {
            "run_id": run_id,
            "status": "enfileirado",
            "modo": modo,
            "escopo": escopo,
            "origem": "ui_gerarlista",
            "iniciado_em": iniciado_em,
            "atualizado_em": iniciado_em,
            "finalizado_em": None,
            "duracao_ms": None,
            "etapa_atual": "universo",
            "ticker_atual": None,
            "total_tickers": total_piloto,
            "processados": 0,
            "contadores": _empty_counters(),
            "fontes_status": {},
            "resultados_por_ticker": [],
            "erro_resumo": None,
            "lock_expirado_substituido": bool(lock_expired_replaced),
        }
        try:
            repo.save_execution(run_id, payload)
        except Exception:
            self._release_lock_quietly(repo, run_id)
            self._clear_local(run_id)
            raise

        try:
            if settings.runner_backend == "cloud_run_job":
                self._start_cloud_job(settings, repo, run_id, modo, escopo)
            else:
                self._start_thread(settings, repo, run_id, modo, escopo)
        except Exception:
            self._mark_failed(repo, run_id, "falha_ao_disparar")
            self._release_lock_quietly(repo, run_id)
            self._clear_local(run_id)
            raise

        logger.info(
            "fii_refresh_enfileirado",
            extra={
                "run_id": run_id,
                "modo": modo,
                "escopo": escopo,
                "backend": settings.runner_backend,
                "lock_expirado_substituido": bool(lock_expired_replaced),
            },
        )
        return {
            "run_id": run_id,
            "status": "enfileirado",
            "modo": modo,
            "escopo": escopo,
            "iniciado_em": iniciado_em,
        }

    def _get_runner(self) -> Callable[..., Any]:
        if self._pipeline_runner is not None:
            return self._pipeline_runner

        def _runner(**kwargs: Any):
            # Import explícito apenas no disparo da thread (invariante de dependências).
            from src.fii.pipeline import run as run_pipeline

            return run_pipeline(**kwargs)

        return _runner

    def _start_thread(
        self,
        settings: FiiSettings,
        repo: FiiRepository,
        run_id: str,
        modo: str,
        escopo: str,
    ) -> None:
        worker = self._thread_factory(
            target=self._run_in_thread,
            args=(settings, repo, run_id, modo, escopo),
            daemon=True,
            name=f"fii-refresh-{run_id}",
        )
        worker.start()

    def _run_in_thread(
        self,
        settings: FiiSettings,
        repo: FiiRepository,
        run_id: str,
        modo: str,
        escopo: str,
    ) -> None:
        try:
            runner = self._get_runner()
            runner(
                modo=modo,
                escopo=escopo,
                settings=settings,
                run_id=run_id,
                origem="ui_gerarlista",
            )
        except FiiConfigurationError:
            logger.error(
                "fii_refresh_erro_configuracao",
                extra={"run_id": run_id, "erro_tipo": "FiiConfigurationError"},
            )
            self._mark_failed(repo, run_id, "erro_configuracao")
        except Exception as exc:  # isolamento da thread em background
            logger.error(
                "fii_refresh_falhou",
                extra={"run_id": run_id, "erro_tipo": type(exc).__name__},
            )
            self._mark_failed(repo, run_id, "falha")
        finally:
            self._release_lock_quietly(repo, run_id)
            self._clear_local(run_id)

    def _start_cloud_job(
        self,
        settings: FiiSettings,
        repo: FiiRepository,
        run_id: str,
        modo: str,
        escopo: str,
    ) -> None:
        trigger = self._cloud_trigger or self._trigger_cloud_run_job
        trigger(
            settings=settings,
            run_id=run_id,
            modo=modo,
            escopo=escopo,
        )
        # O Job é o dono do lock a partir daqui; ele mesmo libera ao terminar.
        # Limpa apenas o marcador local para não bloquear novos disparos após
        # a conclusão do Job (o lock distribuído continua sendo a verdade).
        self._clear_local(run_id)

    def _trigger_cloud_run_job(
        self,
        *,
        settings: FiiSettings,
        run_id: str,
        modo: str,
        escopo: str,
    ) -> None:
        """Dispara o Cloud Run Job usando a API oficial REST (run.googleapis.com v2)."""
        if not settings.cloud_run_job_name or not settings.cloud_run_region:
            raise RefreshTriggerError("cloud_run_job_nao_configurado")
        try:
            import google.auth
            from google.auth.transport.requests import Request as GoogleAuthRequest
            import httpx
        except Exception as exc:  # pragma: no cover - dependências ausentes
            raise RefreshTriggerError("cloud_run_cliente_indisponivel") from exc

        try:
            credentials, default_project = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            if not getattr(credentials, "valid", False):
                credentials.refresh(GoogleAuthRequest())
            project = settings.google_cloud_project or default_project or ""
            if not project:
                raise RefreshTriggerError("cloud_run_projeto_ausente")
            job_name = settings.cloud_run_job_name
            region = settings.cloud_run_region
            url = (
                "https://run.googleapis.com/v2/projects/"
                f"{project}/locations/{region}/jobs/{job_name}:run"
            )
            args = [
                "-m",
                "src.fii.cli",
                "--run-id",
                run_id,
                "--escopo",
                escopo,
                "--completa" if modo == "completa" else "--incremental",
            ]
            body = {"overrides": {"containerOverrides": [{"args": args}]}}
            response = httpx.post(
                url,
                headers={"Authorization": f"Bearer {credentials.token}"},
                json=body,
                timeout=settings.http_timeout_seconds,
            )
        except RefreshTriggerError:
            raise
        except Exception as exc:
            logger.warning(
                "fii_cloud_job_disparo_falhou",
                extra={"run_id": run_id, "erro_tipo": type(exc).__name__},
            )
            raise RefreshTriggerError("falha_ao_disparar_job") from exc

        if response.status_code >= 300:
            logger.warning(
                "fii_cloud_job_disparo_rejeitado",
                extra={"run_id": run_id, "status_code": int(response.status_code)},
            )
            raise RefreshTriggerError(f"cloud_run_http_{int(response.status_code)}")
        logger.info(
            "fii_cloud_job_disparado",
            extra={"run_id": run_id, "status_code": int(response.status_code)},
        )

    def _mark_failed(self, repo: FiiRepository, run_id: str, error_code: str) -> None:
        now = self._now()
        try:
            repo.save_execution(
                run_id,
                {
                    "run_id": run_id,
                    "status": "erro_configuracao" if error_code == "erro_configuracao" else "falha",
                    "etapa_atual": "finalizado",
                    "atualizado_em": now.isoformat(),
                    "finalizado_em": now.isoformat(),
                    "erro_resumo": error_code,
                },
                update_latest=True,
            )
        except Exception as exc:
            logger.warning(
                "fii_refresh_marcar_falha_erro",
                extra={"run_id": run_id, "erro_tipo": type(exc).__name__},
            )

    def _release_lock_quietly(self, repo: FiiRepository, run_id: str) -> None:
        try:
            repo.release_lock(run_id)
        except Exception as exc:
            logger.warning(
                "fii_lock_release_falhou",
                extra={"run_id": run_id, "erro_tipo": type(exc).__name__},
            )

    # ------------------------------------------------------------------
    # Leitura (somente Firestore, sem I/O externo)
    # ------------------------------------------------------------------
    def _build_repository(self) -> FiiRepository:
        settings = self._load_settings()
        return self._repository(settings)

    def _read_repo_with_settings(self) -> tuple[FiiRepository, FiiSettings]:
        settings = self._load_settings()
        return self._repository(settings), settings

    def _enricher(
        self, repo: FiiRepository, settings: FiiSettings
    ) -> FiiSnapshotReadEnricher:
        return FiiSnapshotReadEnricher(repo, settings)

    def get_current_execution(self) -> dict[str, Any] | None:
        return self._build_repository().get_current_execution()

    def get_execution(self, run_id: str) -> dict[str, Any] | None:
        cleaned = (run_id or "").strip()
        if not cleaned or cleaned in {"lock", "ultima"} or len(cleaned) > 128:
            return None
        return self._build_repository().get_execution(cleaned)

    def list_fiis(
        self,
        *,
        categoria: str | None = None,
        situacao: str | None = None,
        limite: int = 200,
    ) -> list[dict[str, Any]]:
        return self._build_repository().list_fiis(
            categoria=categoria,
            situacao=situacao,
            limite=limite,
        )

    def get_fii(self, ticker: str) -> dict[str, Any] | None:
        return self._build_repository().get_fii(ticker)

    def get_latest_snapshot(self, ticker: str) -> dict[str, Any] | None:
        repo, settings = self._read_repo_with_settings()
        row = repo.get_latest_snapshot(ticker)
        if row is None:
            return None
        return self._enricher(repo, settings).enrich(row)

    def list_snapshots(self, *, limite: int = 500) -> list[dict[str, Any]]:
        repo, settings = self._read_repo_with_settings()
        rows = repo.list_snapshots(limite=limite)
        enricher = self._enricher(repo, settings)
        return [enricher.enrich(row) for row in rows]

    def list_snapshot_history(self, ticker: str, *, limite: int = 60) -> list[dict[str, Any]]:
        repo, settings = self._read_repo_with_settings()
        rows = repo.list_snapshot_history(ticker, limite=limite)
        enricher = self._enricher(repo, settings)
        return [enricher.enrich(row) for row in rows]

    def save_snapshot(self, doc_id: str, payload: dict[str, Any]) -> None:
        self._build_repository().save_snapshot(doc_id, payload)

    def list_indicadores(
        self,
        ticker: str,
        *,
        competencia_inicio: str | None = None,
        competencia_fim: str | None = None,
        fonte: str | None = None,
    ) -> list[dict[str, Any]]:
        return self._build_repository().list_indicadores(
            ticker,
            competencia_inicio=competencia_inicio,
            competencia_fim=competencia_fim,
            fonte=fonte,
        )

    def list_relatorios(self, ticker: str, *, limite: int = 50) -> list[dict[str, Any]]:
        return self._build_repository().list_relatorios(ticker, limite=limite)
