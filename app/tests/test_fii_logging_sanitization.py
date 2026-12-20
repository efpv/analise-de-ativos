"""Testes de sanitização de logs/erros e direção de dependências (F3)."""

from __future__ import annotations

import ast
import logging
from pathlib import Path

import pytest

from app.api import routes
from app.services import fii_refresh_service as service_module
from app.services.fii_refresh_service import FiiRefreshService
from app.tests.fii_fakes import FakeFiiFirestoreClient
from src.fii.config import load_fii_settings
from src.fii.repository import FiiRepository

TOKEN = "TOKEN_ULTRA_SECRETO_NAO_LOGAR_456"
BRAPI_KEY = "BRAPI_KEY_NAO_LOGAR_789"


def _settings(**overrides):
    env = {
        "GOOGLE_CLOUD_PROJECT": "projeto-teste",
        "FII_OPERATOR_TOKEN": TOKEN,
        "BRAPI_API_KEY": BRAPI_KEY,
    }
    env.update(overrides)
    return load_fii_settings(env=env, resolve_adc_project=False)


def _service(fake, *, pipeline_runner=None, threads=None, cloud_trigger=None, env=None):
    settings = _settings(**(env or {}))

    class ThreadFake:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            threads.append(self)

        def start(self):
            pass

    def thread_factory(**kwargs):
        if threads is None:
            raise AssertionError("thread inesperada")
        return ThreadFake(**kwargs)

    return FiiRefreshService(
        settings_loader=lambda **kwargs: settings,
        repository_factory=lambda s: FiiRepository(s, client=fake),
        pipeline_runner=pipeline_runner,
        thread_factory=thread_factory,
        cloud_trigger=cloud_trigger,
    )


def test_token_e_chaves_nunca_aparecem_em_logs_do_servico(caplog):
    caplog.set_level(logging.DEBUG)
    fake = FakeFiiFirestoreClient()
    threads: list = []

    def failing_pipeline(**kwargs):
        raise RuntimeError(
            f"falha simulada Authorization: Bearer {TOKEN} BRAPI_API_KEY={BRAPI_KEY} "
            "https://api.exemplo.com?token=SEGREDO_QUERY"
        )

    service = _service(fake, pipeline_runner=failing_pipeline, threads=threads)
    started = service.start_refresh(header_token=TOKEN)
    thread = threads[0]
    thread.kwargs["target"](*thread.kwargs["args"])

    logs = caplog.text
    assert TOKEN not in logs
    assert BRAPI_KEY not in logs
    assert "SEGREDO_QUERY" not in logs
    assert "Authorization" not in logs
    assert str(thread.kwargs["args"]) not in logs
    # O resumo persistido também não carrega exceção/segredo.
    execution = fake.data[f"fii_execucoes/{started['run_id']}"]
    assert TOKEN not in str(execution)
    assert BRAPI_KEY not in str(execution)
    assert execution["erro_resumo"] == "falha"
    assert any("fii_refresh_enfileirado" in rec.message for rec in caplog.records)
    assert any("fii_refresh_falhou" in rec.message for rec in caplog.records)


def test_falha_no_disparo_cloud_run_nao_loga_excecao_ou_token(caplog):
    caplog.set_level(logging.DEBUG)
    fake = FakeFiiFirestoreClient()

    def failing_trigger(*, settings, run_id, modo, escopo):
        raise service_module.RefreshTriggerError(
            f"http_500 Authorization: Bearer {TOKEN} https://x?key={BRAPI_KEY}"
        )

    service = _service(
        fake,
        cloud_trigger=failing_trigger,
        env={
            "FII_RUNNER_BACKEND": "cloud_run_job",
            "FII_CLOUD_RUN_JOB_NAME": "bazin-fii-ingest",
            "FII_CLOUD_RUN_REGION": "us-central1",
        },
    )
    with pytest.raises(service_module.RefreshTriggerError):
        service.start_refresh(header_token=TOKEN)

    logs = caplog.text
    assert TOKEN not in logs
    assert BRAPI_KEY not in logs
    assert "Authorization" not in logs
    assert "http_500" not in logs  # apenas tipo da exceção é registrado
    assert fake.data["fii_execucoes/lock"]["status"] == "livre"


def test_rota_refresh_503_nao_expoe_detalhe_de_excecao(caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    fake = FakeFiiFirestoreClient()
    service = _service(fake, threads=[])
    service._repository = lambda settings: (_ for _ in ()).throw(  # type: ignore[method-assign]
        RuntimeError(
            f"Firestore falhou com {TOKEN} {BRAPI_KEY} "
            "Authorization: Bearer SEGREDO_HEADER"
        )
    )
    monkeypatch.setattr(routes, "fii_refresh_service", service)
    from fastapi.testclient import TestClient
    from app.main import app

    response = TestClient(app).post(
        "/api/v1/fiis/refresh", headers={"X-Operator-Token": TOKEN}
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "Atualização de FIIs indisponível no ambiente atual."
    body = response.text
    logs = caplog.text
    for secret in (TOKEN, BRAPI_KEY, "SEGREDO_HEADER", "Authorization"):
        assert secret not in body
        assert secret not in logs
    assert "RuntimeError" not in body


def test_rota_get_503_nao_expoe_mensagem_ou_segredo(caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    fake = FakeFiiFirestoreClient()
    service = _service(fake)

    def explode(*args, **kwargs):
        raise OSError(f"disco cheio {TOKEN} Authorization: Bearer {BRAPI_KEY}")

    service._build_repository = explode  # type: ignore[method-assign]
    monkeypatch.setattr(routes, "fii_refresh_service", service)
    from fastapi.testclient import TestClient
    from app.main import app

    response = TestClient(app).get("/api/v1/fiis/BTLG11")
    assert response.status_code == 503
    assert response.json()["detail"] == "Não foi possível consultar a base de FIIs no momento."
    assert TOKEN not in response.text
    assert BRAPI_KEY not in response.text
    assert TOKEN not in caplog.text
    assert BRAPI_KEY not in caplog.text
    assert "Authorization" not in caplog.text
    assert "OSError" not in response.text


def test_logs_estruturados_json_nao_incluem_segredo():
    fake = FakeFiiFirestoreClient()
    threads: list = []
    service = _service(fake, pipeline_runner=lambda **kwargs: None, threads=threads)
    records: list[logging.LogRecord] = []

    class CaptureHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = CaptureHandler()
    logger = logging.getLogger("app.services.fii_refresh_service")
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        service.start_refresh(header_token=TOKEN)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)

    assert records
    serialized = " ".join(str(rec.__dict__) for rec in records)
    assert TOKEN not in serialized
    assert BRAPI_KEY not in serialized
    assert "Authorization" not in serialized


def test_src_nao_importa_app():
    root = Path(__file__).resolve().parents[2] / "src"
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "app" and not alias.name.startswith("app."), path
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module != "app" and not node.module.startswith("app."), path


def test_somente_routes_e_servico_fii_importam_src_fii_no_app():
    app_root = Path(__file__).resolve().parents[1]
    permitidos = {
        (app_root / "api" / "routes.py").resolve(),
        (app_root / "services" / "fii_refresh_service.py").resolve(),
    }
    ofensores: list[tuple[Path, str]] = []
    for path in app_root.rglob("*.py"):
        if path.resolve() in permitidos or "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                if module.startswith("src.fii"):
                    ofensores.append((path, module))
    assert ofensores == []
