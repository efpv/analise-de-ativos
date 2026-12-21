"""Cliente HTTP seguro para o pipeline de FIIs.

Implementa:
- rate limit por host;
- retry apenas para 429/500/502/503/504, timeout e erros de transporte
  (``max_retries=3`` -> até 4 tentativas no total);
- respeito ao header ``Retry-After`` (segundos inteiros ou HTTP-date), limitado
  a ``max_retry_after_seconds``;
- backoff exponencial com jitter +-20% quando ``Retry-After`` está ausente;
- streaming com limite de tamanho (``max_bytes``) e validação de esquema/redirects;
- sanitização de logs e mensagens de erro (sem query string nem corpo bruto).
"""

from __future__ import annotations

import logging
import random
import threading
import time
from email.utils import parsedate_to_datetime
from typing import Callable, Mapping
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_ALLOWED_SCHEMES = frozenset({"http", "https"})
_DEFAULT_USER_AGENT = "bazin-fii-pipeline/1.0 (+public-data-ingestion)"


class HttpClientError(RuntimeError):
    """Erro HTTP sanitizado."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _sanitize_url(url: str) -> tuple[str, str]:
    parsed = urlparse(url)
    return parsed.netloc.lower(), parsed.path or "/"


def _validate_url(url: str) -> tuple[str, str]:
    parsed = urlparse(url)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.netloc:
        raise HttpClientError("url_invalida", "URL inválida ou esquema não suportado.")
    return parsed.netloc.lower(), parsed.path or "/"


def _parse_retry_after(value: str | None, max_seconds: float) -> float | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        delay = float(text)
    except ValueError:
        try:
            target = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        delay = target.timestamp() - time.time()
    if delay <= 0:
        return 0.0
    return min(delay, max_seconds)


class SafeHttpClient:
    """Cliente ``httpx`` com rate limit por host, ``Retry-After`` e limite de payload."""

    def __init__(
        self,
        *,
        timeout: float = 15.0,
        rate_limit_rps: float = 0.5,
        max_retries: int = 3,
        retry_backoff: float = 1.5,
        max_retry_after_seconds: float = 60.0,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        jitter: Callable[[float, float], float] = random.uniform,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout deve ser maior que zero.")
        if rate_limit_rps <= 0:
            raise ValueError("rate_limit_rps deve ser maior que zero.")
        if max_retries < 0:
            raise ValueError("max_retries não pode ser negativo.")
        if retry_backoff <= 0:
            raise ValueError("retry_backoff deve ser maior que zero.")
        if max_retry_after_seconds <= 0:
            raise ValueError("max_retry_after_seconds deve ser maior que zero.")

        self._min_interval = 1.0 / rate_limit_rps
        self._max_retries = max_retries
        self._retry_backoff = retry_backoff
        self._max_retry_after = max_retry_after_seconds
        self._sleep = sleep
        self._monotonic = monotonic
        self._jitter = jitter
        self._lock = threading.Lock()
        self._last_request_by_host: dict[str, float] = {}
        # Evita vazamento de query strings (ex.: tokens) emitidas pelo logger INFO do httpx.
        httpx_logger = logging.getLogger("httpx")
        if httpx_logger.level == logging.NOTSET or httpx_logger.level < logging.WARNING:
            httpx_logger.setLevel(logging.WARNING)

        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            max_redirects=5,
            headers={"User-Agent": _DEFAULT_USER_AGENT},
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "SafeHttpClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _wait_rate_limit(self, host: str) -> None:
        with self._lock:
            now = self._monotonic()
            last = self._last_request_by_host.get(host)
            wait = 0.0
            if last is not None:
                elapsed = now - last
                if elapsed < self._min_interval:
                    wait = self._min_interval - elapsed
            scheduled = now + wait
            self._last_request_by_host[host] = scheduled
        if wait > 0:
            self._sleep(wait)

    def _backoff_delay(self, attempt_index: int) -> float:
        base = self._retry_backoff * (2 ** attempt_index)
        factor = self._jitter(0.8, 1.2)
        return min(self._max_retry_after, max(0.0, base * factor))

    def _content_type_allowed(
        self, content_type: str, allowed_content_types: tuple[str, ...] | None
    ) -> bool:
        if not allowed_content_types:
            return True
        media = content_type.split(";", 1)[0].strip().lower()
        return any(media == item.lower() or media.endswith(item.lower()) for item in allowed_content_types)

    def get_bytes(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        max_bytes: int | None = None,
        allowed_content_types: tuple[str, ...] | None = None,
    ) -> tuple[bytes, dict[str, str]]:
        """Executa GET com streaming, rate limit e retry seguro.

        ``max_retries=3`` significa até 4 tentativas (1 inicial + 3 retentativas).
        """
        host, path = _validate_url(url)
        total_attempts = self._max_retries + 1

        for attempt in range(total_attempts):
            self._wait_rate_limit(host)
            started = self._monotonic()
            try:
                with self._client.stream(
                    "GET", url, params=params, headers=headers
                ) as response:
                    status = response.status_code
                    final_url = str(response.url)
                    if final_url:
                        _validate_url(final_url)
                    headers = {k.lower(): v for k, v in response.headers.items()}
                    duration_ms = int((self._monotonic() - started) * 1000)

                    if status in _RETRYABLE_STATUS:
                        if attempt < self._max_retries:
                            delay = _parse_retry_after(
                                headers.get("retry-after"), self._max_retry_after
                            )
                            if delay is None:
                                delay = self._backoff_delay(attempt)
                            logger.warning(
                                "fii_http_retry",
                                extra={
                                    "host": host,
                                    "path": path,
                                    "status_code": status,
                                    "tentativa": attempt + 1,
                                    "delay_s": round(delay, 2),
                                    "duracao_ms": duration_ms,
                                },
                            )
                            self._sleep(delay)
                            continue
                        raise HttpClientError(
                            f"http_{status}",
                            f"Falha HTTP {status} ao acessar {host}{path}.",
                            status_code=status,
                        )

                    if status >= 400:
                        logger.warning(
                            "fii_http_error",
                            extra={
                                "host": host,
                                "path": path,
                                "status_code": status,
                                "duracao_ms": duration_ms,
                            },
                        )
                        raise HttpClientError(
                            "http_4xx" if status < 500 else f"http_{status}",
                            f"Falha HTTP {status} ao acessar {host}{path}.",
                            status_code=status,
                        )

                    content_type = headers.get("content-type", "")
                    if not self._content_type_allowed(content_type, allowed_content_types):
                        raise HttpClientError(
                            "content_type_invalido",
                            f"Tipo de conteúdo inesperado de {host}{path}.",
                            status_code=status,
                        )

                    if max_bytes is not None:
                        cl_header = headers.get("content-length")
                        if cl_header:
                            try:
                                if int(cl_header) > max_bytes:
                                    raise HttpClientError(
                                        "tamanho_excedido",
                                        f"Resposta excedeu o limite de {max_bytes} bytes.",
                                        status_code=status,
                                    )
                            except ValueError:
                                pass

                    chunks: list[bytes] = []
                    total = 0
                    for chunk in response.iter_bytes():
                        total += len(chunk)
                        if max_bytes is not None and total > max_bytes:
                            raise HttpClientError(
                                "tamanho_excedido",
                                f"Resposta excedeu o limite de {max_bytes} bytes.",
                                status_code=status,
                            )
                        chunks.append(chunk)

                    logger.info(
                        "fii_http_ok",
                        extra={
                            "host": host,
                            "path": path,
                            "status_code": status,
                            "bytes": total,
                            "duracao_ms": int((self._monotonic() - started) * 1000),
                        },
                    )
                    return b"".join(chunks), headers

            except HttpClientError:
                raise
            except httpx.TooManyRedirects as exc:
                raise HttpClientError(
                    "redirect_invalido",
                    f"Limite de redirecionamentos excedido em {host}{path}.",
                ) from exc
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                duration_ms = int((self._monotonic() - started) * 1000)
                is_timeout = isinstance(exc, httpx.TimeoutException)
                code = "timeout" if is_timeout else "erro_transporte"
                if attempt < self._max_retries:
                    delay = self._backoff_delay(attempt)
                    logger.warning(
                        "fii_http_retry",
                        extra={
                            "host": host,
                            "path": path,
                            "erro_codigo": code,
                            "tentativa": attempt + 1,
                            "delay_s": round(delay, 2),
                            "duracao_ms": duration_ms,
                        },
                    )
                    self._sleep(delay)
                    continue
                raise HttpClientError(
                    code,
                    f"Erro de comunicação ({code}) ao acessar {host}{path}.",
                ) from exc

        # pragma: no cover - inalcançável pela lógica do loop
        raise HttpClientError("erro_desconhecido", f"Falha ao acessar {host}{path}.")

    def get_json(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> object:
        """Executa GET e desserializa JSON com erro sanitizado em payload inválido."""
        import json

        raw, _ = self.get_bytes(url, params=params, headers=headers)
        host, path = _sanitize_url(url)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise HttpClientError(
                "json_invalido",
                f"Resposta JSON inválida de {host}{path}.",
            ) from exc
