"""Testes do cliente HTTP seguro para o pipeline de FIIs."""

from __future__ import annotations

import logging
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from src.fii.http_client import HttpClientError, SafeHttpClient


def _make_client(handler, *, sleeps: list[float] | None = None, **kwargs) -> SafeHttpClient:
    transport = httpx.MockTransport(handler)
    raw_client = httpx.Client(transport=transport, follow_redirects=True, max_redirects=5)
    return SafeHttpClient(
        client=raw_client,
        sleep=(lambda s: sleeps.append(s)) if sleeps is not None else (lambda _: None),
        jitter=lambda a, b: 1.0,
        **kwargs,
    )


def test_retry_after_inteiro_limitado_ao_teto():
    calls = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "120"}, text="too many")
        return httpx.Response(200, content=b"ok")

    clock = {"now": 0.0}

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock["now"] += seconds

    client = SafeHttpClient(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=fake_sleep,
        monotonic=lambda: clock["now"],
        jitter=lambda a, b: 1.0,
        rate_limit_rps=1000.0,
        max_retries=2,
        max_retry_after_seconds=30.0,
    )
    data, _ = client.get_bytes("https://example.org/dados")
    assert data == b"ok"
    assert calls == 2
    assert sleeps == [30.0]


def test_retry_after_http_date():
    calls = 0
    sleeps: list[float] = []
    target = datetime.now(timezone.utc) + timedelta(seconds=5)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, headers={"Retry-After": format_datetime(target, usegmt=True)})
        return httpx.Response(200, content=b"ok")

    client = _make_client(handler, sleeps=sleeps, max_retries=1, max_retry_after_seconds=60.0)
    data, _ = client.get_bytes("https://example.org/a")
    assert data == b"ok"
    assert 0.0 <= sleeps[0] <= 6.0


def test_4xx_nao_faz_retry():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404, text="not found")

    client = _make_client(handler, max_retries=3)
    with pytest.raises(HttpClientError) as exc:
        client.get_bytes("https://example.org/missing")
    assert exc.value.code == "http_4xx"
    assert exc.value.status_code == 404
    assert calls == 1


def test_cap_tamanho_streaming_e_content_length():
    def handler_cl(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Length": "100"}, content=b"x" * 10)

    client = _make_client(handler_cl)
    with pytest.raises(HttpClientError) as exc:
        client.get_bytes("https://example.org/big", max_bytes=50)
    assert exc.value.code == "tamanho_excedido"

    def handler_stream(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 20)

    client2 = _make_client(handler_stream)
    with pytest.raises(HttpClientError) as exc2:
        client2.get_bytes("https://example.org/stream", max_bytes=10)
    assert exc2.value.code == "tamanho_excedido"


def test_rate_limit_por_host():
    now = [10.0]
    sleeps: list[float] = []

    def monotonic() -> float:
        return now[0]

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"ok")

    transport = httpx.MockTransport(handler)
    client = SafeHttpClient(
        client=httpx.Client(transport=transport),
        rate_limit_rps=0.5,  # 2s entre reqs no mesmo host
        sleep=fake_sleep,
        monotonic=monotonic,
    )
    client.get_bytes("https://host-a.example/1")
    client.get_bytes("https://host-a.example/2")
    client.get_bytes("https://host-b.example/1")
    assert sleeps == [pytest.approx(2.0)]


def test_rejeita_esquema_invalido_e_sanitiza_logs(caplog):
    client = _make_client(lambda r: httpx.Response(200, content=b'{"ok": true}'))
    with pytest.raises(HttpClientError) as exc:
        client.get_bytes("file:///etc/passwd")
    assert exc.value.code == "url_invalida"

    caplog.set_level(logging.INFO)
    result = client.get_json("https://api.example/v1/data?token=SUPER_SECRET_123")
    assert result == {"ok": True}
    assert "SUPER_SECRET_123" not in caplog.text


def test_headers_de_autenticacao_nao_aparecem_nos_logs(caplog):
    observed_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        observed_headers["api_key"] = request.headers["X-API-Key"]
        return httpx.Response(200, json={"ok": True})

    caplog.set_level(logging.INFO)
    client = _make_client(handler)
    assert client.get_json(
        "https://api.example/v1/fiis/BTLG11",
        headers={"X-API-Key": "SEGREDO_BOLSAI_456"},
    ) == {"ok": True}
    assert observed_headers["api_key"] == "SEGREDO_BOLSAI_456"
    assert "SEGREDO_BOLSAI_456" not in caplog.text


def test_timeout_retry_e_json_invalido():
    calls = 0

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timed out")

    client = _make_client(timeout_handler, max_retries=1)
    with pytest.raises(HttpClientError) as exc:
        client.get_bytes("https://example.org/slow")
    assert exc.value.code == "timeout"
    assert calls == 2

    bad_json = _make_client(lambda r: httpx.Response(200, content=b"<html>erro</html>"))
    with pytest.raises(HttpClientError) as exc2:
        bad_json.get_json("https://example.org/bad")
    assert exc2.value.code == "json_invalido"
