"""Testes da API aditiva `/api/v1/fiis/*` e do serviço de refresh (F3, sem rede)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from google.api_core.exceptions import GoogleAPICallError
from google.auth.exceptions import DefaultCredentialsError

from app.api import routes
from app.main import app
from app.services import fii_refresh_service as refresh_module
from app.services.fii_refresh_service import (
    FiiInvalidOperatorTokenError,
    FiiOperatorTokenNotConfiguredError,
    FiiRefreshService,
    RefreshAlreadyRunningError,
    RefreshTriggerError,
    extract_operator_token,
)
from app.tests.fii_fakes import FakeFiiFirestoreClient
from src.fii.config import load_fii_settings
from src.fii.repository import FiiRepository

TOKEN = "TOKEN_OPERADOR_SECRETO_123"
READ_ERROR = "Não foi possível consultar a base de FIIs no momento."
REFRESH_ERROR = "Atualização de FIIs indisponível no ambiente atual."


def _settings(env: dict[str, str] | None = None, *, token: str | None = TOKEN):
    values = {
        "GOOGLE_CLOUD_PROJECT": "projeto-teste",
        "FII_OPERATOR_TOKEN": token if token is not None else TOKEN,
    }
    if env:
        values.update(env)
    return load_fii_settings(env=values, resolve_adc_project=False)


class _CapturingThread:
    def __init__(self, calls: list["_CapturingThread"]):
        self.calls = calls
        self.kwargs = None

    def __call__(self, *args, **kwargs):
        self.kwargs = kwargs
        self.calls.append(self)
        return self

    def start(self) -> None:  # não executa de verdade
        pass


def _service(
    fake: FakeFiiFirestoreClient,
    *,
    env: dict[str, str] | None = None,
    token: str | None = TOKEN,
    pipeline_runner=None,
    threads: list | None = None,
    cloud_trigger=None,
    loader_override=None,
    repo_override=None,
) -> FiiRefreshService:
    settings_holder = {"settings": _settings(env, token=token)}
    loader = loader_override or (lambda **kwargs: settings_holder["settings"])
    repo_factory = repo_override or (lambda settings: FiiRepository(settings, client=fake))
    thread_factory = None
    if threads is not None:
        thread_factory = _CapturingThread(threads)
    kwargs = {
        "settings_loader": loader,
        "repository_factory": repo_factory,
        "thread_factory": thread_factory or (lambda **kwargs: (_ for _ in ()).throw(AssertionError("thread inesperada"))),
    }
    if pipeline_runner is not None:
        kwargs["pipeline_runner"] = pipeline_runner
    if cloud_trigger is not None:
        kwargs["cloud_trigger"] = cloud_trigger
    return FiiRefreshService(**kwargs)


def _install_service(monkeypatch, service: FiiRefreshService) -> None:
    monkeypatch.setattr(routes, "fii_refresh_service", service)


def _seed_firestore() -> FakeFiiFirestoreClient:
    return FakeFiiFirestoreClient(
        {
            "fiis/BTLG11": {
                "ticker": "BTLG11",
                "nome": "BTG LOGISTICA FII",
                "cnpj": "11839593000109",
                "situacao": "EM FUNCIONAMENTO NORMAL",
                "categoria": "tijolo",
                "categoria_origem": "config_oficial",
                "categoria_override_manual": False,
                "fontes_cadastro": ["cvm_cadastro", "catalogo_b3"],
                "urls_oficiais": ["https://ri.exemplo.com/btlg11"],
                "identificadores_regulatorios": {"codigo_cvm": "123"},
                "ultima_competencia": "2026-11",
            },
            "fiis/MXRF11": {
                "ticker": "MXRF11",
                "nome": "MAXI RENDA",
                "situacao": "EM FUNCIONAMENTO NORMAL",
                "categoria": "papel",
                "categoria_origem": "config_oficial",
            },
            "fiis/HGLG11": {
                "ticker": "HGLG11",
                "nome": "CSHG LOGISTICA",
                "situacao": "CANCELADA",
                "categoria": "tijolo",
                "categoria_origem": "manual",
                "categoria_override_manual": True,
            },
            "fii_snapshots/BTLG11_2026_11": {
                "ticker": "BTLG11",
                "competencia": "2026-11",
                "patrimonio_liquido": None,
                "preco": 10.5,
                "valor_mercado": None,
                "p_vp": None,
                "vacancia_fisica_pct": 8.2,
                "campos_revisao_necessaria": ["vacancia_fisica_pct"],
                "fontes_por_campo": {"preco": "brapi", "vacancia_fisica_pct": "ri_pdf"},
                "gerado_em": "2026-12-19T12:00:00+00:00",
                "origem_projecao": "pipeline_fiis_v1",
            },
            "fii_indicadores_mensais/BTLG11_2026_11_ri_pdf": {
                "doc_id": "BTLG11_2026_11_ri_pdf",
                "ticker": "BTLG11",
                "competencia": "2026-11",
                "fonte": "ri_pdf",
                "tipo_fonte": "relatorio_oficial",
                "coletado_em": "2026-12-19T12:00:00+00:00",
                "documento_id": "BTLG11_abcdef123456789012345678",
                "campos": {
                    "patrimonio_liquido": {
                        "valor": None,
                        "valor_reportado": None,
                        "unidade": "BRL",
                        "competencia": "2026-11",
                        "fonte": "ri_pdf",
                        "coletado_em": "2026-12-19T12:00:00+00:00",
                        "metodologia": None,
                        "pagina": None,
                        "trecho_evidencia": None,
                        "metodo_extracao": "pdf_regex_v1",
                        "confianca": None,
                        "estado_validacao": "ausente",
                        "inputs_derivacao": None,
                    },
                    "vacancia_fisica_pct": {
                        "valor": 8.2,
                        "valor_reportado": "8,2%",
                        "unidade": "%",
                        "competencia": "2026-11",
                        "fonte": "ri_pdf",
                        "coletado_em": "2026-12-19T12:00:00+00:00",
                        "metodologia": "media_ponderada",
                        "pagina": 3,
                        "trecho_evidencia": "Vacância física de 8,2%",
                        "metodo_extracao": "pdf_regex_v1",
                        "confianca": 0.91,
                        "estado_validacao": "extraido_auto",
                        "inputs_derivacao": None,
                    },
                },
                "conflitos": [],
                "avisos": [],
            },
            "fii_indicadores_mensais/BTLG11_2026_10_cvm_inf_mensal": {
                "doc_id": "BTLG11_2026_10_cvm_inf_mensal",
                "ticker": "BTLG11",
                "competencia": "2026-10",
                "fonte": "cvm_inf_mensal",
                "tipo_fonte": "regulatorio",
                "campos": {},
                "conflitos": [],
                "avisos": [],
            },
            "fii_indicadores_mensais/BTLG11_2026_09_ri_pdf": {
                "doc_id": "BTLG11_2026_09_ri_pdf",
                "ticker": "BTLG11",
                "competencia": "2026-09",
                "fonte": "ri_pdf",
                "tipo_fonte": "relatorio_oficial",
                "campos": {},
                "conflitos": [],
                "avisos": [],
            },
            "fii_relatorios_gerenciais/BTLG11_abcdef123456789012345678": {
                "relatorio_id": "BTLG11_abcdef123456789012345678",
                "ticker": "BTLG11",
                "competencia": "2026-11",
                "data_publicacao": "2026-11-30",
                "tipo_documento": "relatorio_gerencial",
                "fonte_descoberta": "ri_oficial",
                "url_oficial": "https://ri.exemplo.com/btlg11/relatorio.pdf",
                "nome_arquivo": "relatorio.pdf",
                "formato": "pdf",
                "tamanho_bytes": 12345,
                "sha256": "a" * 64,
                "categoria_aplicada": "tijolo",
                "descoberto_em": "2026-12-19T12:00:00+00:00",
                "baixado_em": "2026-12-19T12:00:01+00:00",
                "processado_em": "2026-12-19T12:00:02+00:00",
                "status": "processado",
                "paginas_total": 12,
                "texto_extraivel": True,
                "resumo_informativo": "Resumo factual do relatório.",
                "extracao": {
                    "vacancia_fisica_pct": {
                        "valor": 8.2,
                        "valor_reportado": "8,2%",
                        "unidade": "%",
                        "competencia": "2026-11",
                        "fonte": "ri_pdf",
                        "coletado_em": "2026-12-19T12:00:00+00:00",
                        "metodologia": "media_ponderada",
                        "pagina": 3,
                        "trecho_evidencia": "Vacância física de 8,2%",
                        "metodo_extracao": "pdf_regex_v1",
                        "confianca": 0.91,
                        "estado_validacao": "extraido_auto",
                        "inputs_derivacao": None,
                    }
                },
                "texto_bruto": "TEXTO BRUTO CONFIDENCIAL DO PDF",
                "texto_completo": "TEXTO COMPLETO DO PDF",
                "stack_trace": "Traceback interno",
                "erro_codigo": None,
                "erro_mensagem": None,
            },
            "fii_relatorios_gerenciais/BTLG11_falha": {
                "relatorio_id": "BTLG11_falha",
                "ticker": "BTLG11",
                "status": "falha_download",
                "erro_codigo": "http_404",
                "erro_mensagem": "linha1\nlinha2\rlinha3",
                "extracao": {},
            },
        }
    )


# ---------------------------------------------------------------------------
# Serviço: token, lock e disparo assíncrono
# ---------------------------------------------------------------------------
def test_extract_operator_token_formas_e_sem_segredo_em_logs():
    assert extract_operator_token({"X-Operator-Token": "abc"}) == "abc"
    assert extract_operator_token({"x-operator-token": "  abc  "}) == "abc"
    assert extract_operator_token({"Authorization": "Bearer xyz"}) == "xyz"
    assert extract_operator_token({"authorization": "bearer  xyz"}) == "xyz"
    assert extract_operator_token({"Authorization": "Basic xyz"}) is None
    assert extract_operator_token({}) is None
    assert extract_operator_token(None) is None


def test_verify_token_fail_closed_401_e_comparacao_unicode():
    fake = FakeFiiFirestoreClient()
    configured = _service(fake)
    with pytest.raises(FiiOperatorTokenNotConfiguredError):
        _service(fake, token="").verify_operator_token(TOKEN)
    with pytest.raises(FiiInvalidOperatorTokenError):
        configured.verify_operator_token("")
    with pytest.raises(FiiInvalidOperatorTokenError):
        configured.verify_operator_token("errado")
    with pytest.raises(FiiInvalidOperatorTokenError):
        configured.verify_operator_token("tökén-ünïcode-ñão-ascii")
    configured.verify_operator_token(TOKEN)


def test_start_refresh_fila_thread_lock_e_runner(monkeypatch):
    fake = FakeFiiFirestoreClient()
    threads: list[_CapturingThread] = []
    pipeline_calls: list[dict] = []

    def fake_pipeline(**kwargs):
        pipeline_calls.append(kwargs)
        return {"status": "concluido"}

    service = _service(fake, pipeline_runner=fake_pipeline, threads=threads)
    started = service.start_refresh(header_token=TOKEN, modo="incremental", escopo="piloto")
    assert started["status"] == "enfileirado"
    assert started["modo"] == "incremental"
    assert started["escopo"] == "piloto"
    run_id = started["run_id"]
    assert fake.data[f"fii_execucoes/{run_id}"]["status"] == "enfileirado"
    assert fake.data["fii_execucoes/lock"]["run_id"] == run_id
    assert fake.data["fii_execucoes/lock"]["status"] == "executando"
    assert len(threads) == 1
    assert threads[0].kwargs["daemon"] is True

    # Enquanto a thread não termina, o lock local + Firestore bloqueiam o próximo disparo.
    with pytest.raises(RefreshAlreadyRunningError) as excinfo:
        service.start_refresh(header_token=TOKEN)
    assert excinfo.value.active_run_id == run_id

    # Outra instância (sem lock local) também recebe 409 pelo lock distribuído.
    other = _service(fake, pipeline_runner=fake_pipeline, threads=[])
    with pytest.raises(RefreshAlreadyRunningError):
        other.start_refresh(header_token=TOKEN)

    # Executa o alvo da thread capturada.
    thread = threads[0]
    thread.kwargs["target"](*thread.kwargs["args"])
    assert pipeline_calls and pipeline_calls[0]["run_id"] == run_id
    assert pipeline_calls[0]["origem"] == "ui_gerarlista"
    assert pipeline_calls[0]["modo"] == "incremental"
    assert pipeline_calls[0]["escopo"] == "piloto"
    assert fake.data["fii_execucoes/lock"]["status"] == "livre"


def test_start_refresh_accepts_authenticated_session_without_legacy_token():
    fake = FakeFiiFirestoreClient()
    threads: list[_CapturingThread] = []
    service = _service(
        fake,
        token="",
        pipeline_runner=lambda **kwargs: {"status": "concluido"},
        threads=threads,
    )

    started = service.start_refresh(
        header_token=None,
        authenticated=True,
        modo="incremental",
        escopo="piloto",
    )

    assert started["status"] == "enfileirado"
    assert len(threads) == 1


def test_thread_salva_falha_sanitizada_e_libera_lock():
    fake = FakeFiiFirestoreClient()
    threads: list[_CapturingThread] = []

    def boom(**kwargs):
        raise RuntimeError(f"falha com segredo {TOKEN}")

    service = _service(fake, pipeline_runner=boom, threads=threads)
    started = service.start_refresh(header_token=TOKEN)
    thread = threads[0]
    thread.kwargs["target"](*thread.kwargs["args"])
    execution = fake.data[f"fii_execucoes/{started['run_id']}"]
    assert execution["status"] == "falha"
    assert execution["erro_resumo"] == "falha"
    assert TOKEN not in str(execution)
    assert fake.data["fii_execucoes/lock"]["status"] == "livre"


def test_lock_expirado_pode_ser_substituido():
    fake = FakeFiiFirestoreClient(
        {
            "fii_execucoes/lock": {
                "run_id": "run-antigo",
                "status": "executando",
                "iniciado_em": "2020-01-01T00:00:00+00:00",
                "heartbeat_em": "2020-01-01T00:00:00+00:00",
                "expira_em": "2020-01-01T00:20:00+00:00",
            }
        }
    )
    threads: list[_CapturingThread] = []
    service = _service(fake, threads=threads, pipeline_runner=lambda **kwargs: None)
    started = service.start_refresh(header_token=TOKEN)
    assert fake.data["fii_execucoes/lock"]["run_id"] == started["run_id"]
    assert fake.data["fii_execucoes/lock"].get("lock_expirado_substituido") is True


def test_cloud_run_job_dispara_api_e_lock_distribuido():
    fake = FakeFiiFirestoreClient()
    settings = _settings(
        {
            "FII_RUNNER_BACKEND": "cloud_run_job",
            "FII_CLOUD_RUN_JOB_NAME": "bazin-fii-ingest",
            "FII_CLOUD_RUN_REGION": "us-central1",
        }
    )
    sent: dict = {}
    creds = SimpleNamespace(valid=True, token="access-token-abc")

    import google.auth

    monkeypatch_httpx_post = None

    def fake_post(url, **kwargs):
        sent["url"] = url
        sent.update(kwargs)
        return SimpleNamespace(status_code=200)

    import httpx as httpx_module

    old_auth_default = google.auth.default
    old_post = httpx_module.post
    google.auth.default = lambda **kwargs: (creds, "projeto-teste")
    httpx_module.post = fake_post
    try:
        service = FiiRefreshService(
            settings_loader=lambda **kwargs: settings,
            repository_factory=lambda s: FiiRepository(s, client=fake),
        )
        started = service.start_refresh(header_token=TOKEN, modo="completa", escopo="universo")
    finally:
        google.auth.default = old_auth_default
        httpx_module.post = old_post

    assert sent["url"] == (
        "https://run.googleapis.com/v2/projects/projeto-teste/locations/us-central1/"
        "jobs/bazin-fii-ingest:run"
    )
    assert sent["headers"]["Authorization"] == "Bearer access-token-abc"
    args = sent["json"]["overrides"]["containerOverrides"][0]["args"]
    assert "-m" in args and "src.fii.cli" in args
    assert "--run-id" in args and started["run_id"] in args
    assert "--escopo" in args and "universo" in args
    assert "--completa" in args
    assert "FII_OPERATOR_TOKEN" not in str(sent)
    assert TOKEN not in str(sent)
    # O lock distribuído permanece com o Job até a conclusão dele.
    assert fake.data["fii_execucoes/lock"]["run_id"] == started["run_id"]
    assert fake.data["fii_execucoes/lock"]["status"] == "executando"


def test_cloud_run_job_falha_disparo_retorna_503_e_libera_lock(monkeypatch):
    fake = FakeFiiFirestoreClient()

    class BrokenService(FiiRefreshService):
        pass

    def failing_trigger(*, settings, run_id, modo, escopo):
        raise RefreshTriggerError("cloud_run_http_500")

    service = _service(
        fake,
        env={
            "FII_RUNNER_BACKEND": "cloud_run_job",
            "FII_CLOUD_RUN_JOB_NAME": "bazin-fii-ingest",
            "FII_CLOUD_RUN_REGION": "us-central1",
        },
        cloud_trigger=failing_trigger,
    )
    _install_service(monkeypatch, service)
    response = TestClient(app).post(
        "/api/v1/fiis/refresh", headers={"X-Operator-Token": TOKEN}
    )
    assert response.status_code == 503
    assert response.json()["detail"] == REFRESH_ERROR
    assert fake.data["fii_execucoes/lock"]["status"] == "livre"
    failed_docs = [
        doc for path, doc in fake.data.items()
        if path.startswith("fii_execucoes/")
        and path not in {"fii_execucoes/lock", "fii_execucoes/ultima"}
        and doc.get("status") == "falha"
    ]
    assert len(failed_docs) == 1


# ---------------------------------------------------------------------------
# POST /api/v1/fiis/refresh
# ---------------------------------------------------------------------------
def test_post_refresh_202_aceita_token_header_e_bearer(monkeypatch):
    fake = FakeFiiFirestoreClient()
    threads: list[_CapturingThread] = []
    service = _service(fake, threads=threads, pipeline_runner=lambda **kwargs: None)
    _install_service(monkeypatch, service)
    client = TestClient(app)

    response = client.post(
        "/api/v1/fiis/refresh",
        headers={"X-Operator-Token": TOKEN},
        json={"modo": "incremental", "escopo": "piloto"},
    )
    assert response.status_code == 202
    payload = response.json()
    assert payload["run_id"]
    assert payload["status"] == "enfileirado"
    assert payload["modo"] == "incremental"
    assert payload["escopo"] == "piloto"
    assert TOKEN not in response.text

    # Limpa a trava local apenas para testar o Bearer no mesmo serviço.
    fake.data["fii_execucoes/lock"]["status"] = "livre"
    fake.data["fii_execucoes/lock"]["expira_em"] = "2020-01-01T00:00:00+00:00"
    service._clear_local()
    response2 = client.post(
        "/api/v1/fiis/refresh?modo=completa&escopo=universo",
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    assert response2.status_code == 202
    assert response2.json()["modo"] == "completa"
    assert response2.json()["escopo"] == "universo"


def test_post_refresh_503_fail_closed_sem_token_configurado(monkeypatch):
    fake = FakeFiiFirestoreClient()
    threads: list[_CapturingThread] = []
    service = _service(fake, token="", threads=threads)
    _install_service(monkeypatch, service)
    response = TestClient(app).post(
        "/api/v1/fiis/refresh", headers={"X-Operator-Token": "qualquer"}
    )
    assert response.status_code == 503
    assert response.json()["detail"] == REFRESH_ERROR
    assert "FII_OPERATOR_TOKEN" not in response.text
    assert not threads
    assert not any(key.startswith("fii_execucoes/") for key in fake.data)


@pytest.mark.parametrize("headers", [{}, {"X-Operator-Token": "errado"}, {"Authorization": "Bearer errado"}])
def test_post_refresh_401_token_invalido_ou_ausente(monkeypatch, headers):
    fake = FakeFiiFirestoreClient()
    service = _service(fake, threads=[])
    _install_service(monkeypatch, service)
    response = TestClient(app).post("/api/v1/fiis/refresh", headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"] == "Token de operador inválido ou ausente."
    assert TOKEN not in response.text
    assert "errado" not in response.text


def test_post_refresh_409_execucao_em_andamento(monkeypatch):
    fake = FakeFiiFirestoreClient()
    threads: list[_CapturingThread] = []
    service = _service(fake, threads=threads, pipeline_runner=lambda **kwargs: None)
    _install_service(monkeypatch, service)
    client = TestClient(app)
    first = client.post("/api/v1/fiis/refresh", headers={"X-Operator-Token": TOKEN})
    assert first.status_code == 202

    second = client.post("/api/v1/fiis/refresh", headers={"X-Operator-Token": TOKEN})
    assert second.status_code == 409
    assert second.json()["detail"] == "Já existe uma atualização de FIIs em andamento."
    assert len(threads) == 1
    assert TOKEN not in second.text


@pytest.mark.parametrize(
    "params,body",
    [
        ("modo=invalido", None),
        ("escopo=invalido", None),
        ("", {"modo": "invalido"}),
        ("", {"escopo": "invalido"}),
        ("", {"modo": 1}),
    ],
)
def test_post_refresh_400_parametros_invalidos(monkeypatch, params, body):
    fake = FakeFiiFirestoreClient()
    threads: list[_CapturingThread] = []
    service = _service(fake, threads=threads)
    _install_service(monkeypatch, service)
    url = "/api/v1/fiis/refresh" + (f"?{params}" if params else "")
    response = TestClient(app).post(
        url,
        headers={"X-Operator-Token": TOKEN},
        json=body,
    )
    assert response.status_code == 400
    assert not threads
    assert not any(key.startswith("fii_execucoes/") for key in fake.data)


def test_post_refresh_503_configuracao_invalida_sem_expor_segredo(monkeypatch):
    class LoaderBoom:
        def __call__(self, **kwargs):
            raise ValueError(f"configuracao invalida com {TOKEN}")

    service = FiiRefreshService(
        settings_loader=LoaderBoom(),
        repository_factory=lambda s: (_ for _ in ()).throw(AssertionError("nao chamar repo")),
    )
    _install_service(monkeypatch, service)
    response = TestClient(app).post(
        "/api/v1/fiis/refresh", headers={"X-Operator-Token": TOKEN}
    )
    assert response.status_code == 503
    assert response.json()["detail"] == REFRESH_ERROR
    assert TOKEN not in response.text


def test_post_refresh_503_erros_firestore_adc_e_os(monkeypatch):
    fake = FakeFiiFirestoreClient()
    errors = [GoogleAPICallError("boom"), DefaultCredentialsError("adc"), OSError("io")]
    for error in errors:
        service = _service(fake, threads=[])

        def explode(*args, _error=error, **kwargs):
            raise _error

        service._repository = explode  # type: ignore[method-assign]
        _install_service(monkeypatch, service)
        response = TestClient(app).post(
            "/api/v1/fiis/refresh", headers={"X-Operator-Token": TOKEN}
        )
        assert response.status_code == 503
        assert response.json()["detail"] == REFRESH_ERROR
        assert error.__class__.__name__ not in response.text
        assert "boom" not in response.text


# ---------------------------------------------------------------------------
# GETs: leitura somente Firestore, sem rede/segredos
# ---------------------------------------------------------------------------
def test_get_fiis_lista_filtros_e_sem_rede(monkeypatch):
    fake = _seed_firestore()
    service = _service(fake)
    _install_service(monkeypatch, service)

    def no_network(*args, **kwargs):
        raise AssertionError("GET não pode chamar rede")

    monkeypatch.setattr(httpx, "get", no_network)
    monkeypatch.setattr(httpx, "post", no_network)
    monkeypatch.setattr(httpx, "request", no_network)
    client = TestClient(app)

    all_response = client.get("/api/v1/fiis")
    assert all_response.status_code == 200
    assert all_response.json()["total"] == 3
    assert [item["ticker"] for item in all_response.json()["itens"]] == [
        "BTLG11", "HGLG11", "MXRF11"
    ]

    tijolo = client.get("/api/v1/fiis?categoria=tijolo")
    assert tijolo.status_code == 200
    assert {item["ticker"] for item in tijolo.json()["itens"]} == {"BTLG11", "HGLG11"}

    normal = client.get("/api/v1/fiis?situacao=EM FUNCIONAMENTO NORMAL")
    assert {item["ticker"] for item in normal.json()["itens"]} == {"BTLG11", "MXRF11"}

    limited = client.get("/api/v1/fiis?categoria=tijolo&situacao=EM FUNCIONAMENTO NORMAL&limite=1")
    assert limited.status_code == 200
    assert limited.json()["total"] == 1
    assert limited.json()["itens"][0]["ticker"] == "BTLG11"
    assert TOKEN not in all_response.text


def test_get_fii_detalhe_snapshot_none_preservado_e_avisos(monkeypatch):
    fake = _seed_firestore()
    _install_service(monkeypatch, _service(fake))
    client = TestClient(app)

    response = client.get("/api/v1/fiis/btlg11")
    assert response.status_code == 200
    data = response.json()
    assert data["ticker"] == "BTLG11"
    assert data["cadastro"]["categoria"] == "tijolo"
    snapshot = data["snapshot"]
    assert snapshot["patrimonio_liquido"] is None
    assert snapshot["valor_mercado"] is None
    assert snapshot["p_vp"] is None
    assert snapshot["preco"] == 10.5
    assert snapshot["vacancia_fisica_pct"] == 8.2
    assert any("vacancia_fisica_pct" in aviso for aviso in data["avisos"])
    assert TOKEN not in response.text

    sem_snapshot = client.get("/api/v1/fiis/MXRF11")
    assert sem_snapshot.status_code == 200
    assert sem_snapshot.json()["snapshot"] is None
    assert any("Nenhum snapshot" in aviso for aviso in sem_snapshot.json()["avisos"])

    assert client.get("/api/v1/fiis/INVALIDO").status_code == 400
    assert client.get("/api/v1/fiis/XXXX11").status_code == 404


def test_get_fii_indicadores_filtros_validacao_e_none(monkeypatch):
    fake = _seed_firestore()
    _install_service(monkeypatch, _service(fake))
    client = TestClient(app)

    full = client.get("/api/v1/fiis/BTLG11/indicadores")
    assert full.status_code == 200
    payload = full.json()
    assert payload["ticker"] == "BTLG11"
    assert payload["total"] == 3
    assert [item["competencia"] for item in payload["itens"]] == [
        "2026-11", "2026-10", "2026-09"
    ]
    campos = payload["itens"][0]["campos"]
    assert campos["patrimonio_liquido"]["valor"] is None
    assert campos["vacancia_fisica_pct"]["valor"] == 8.2
    assert campos["vacancia_fisica_pct"]["pagina"] == 3
    assert campos["vacancia_fisica_pct"]["trecho_evidencia"] == "Vacância física de 8,2%"

    by_comp = client.get(
        "/api/v1/fiis/BTLG11/indicadores"
        "?competencia_inicio=2026-09&competencia_fim=2026-10"
    )
    assert [item["competencia"] for item in by_comp.json()["itens"]] == ["2026-10", "2026-09"]

    by_source = client.get("/api/v1/fiis/BTLG11/indicadores?fonte=ri_pdf")
    assert [item["competencia"] for item in by_source.json()["itens"]] == ["2026-11", "2026-09"]

    assert client.get("/api/v1/fiis/BTLG11/indicadores?competencia_inicio=2026-13").status_code == 400
    assert client.get(
        "/api/v1/fiis/BTLG11/indicadores?competencia_inicio=2026-12&competencia_fim=2026-01"
    ).status_code == 400
    assert client.get("/api/v1/fiis/INVALIDO/indicadores").status_code == 400


def test_get_fii_relatorios_sanitiza_erro_e_nao_expoe_texto_bruto(monkeypatch):
    fake = _seed_firestore()
    _install_service(monkeypatch, _service(fake))
    client = TestClient(app)

    response = client.get("/api/v1/fiis/BTLG11/relatorios")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ticker"] == "BTLG11"
    assert payload["total"] == 2
    first = next(item for item in payload["itens"] if item["relatorio_id"].endswith("abcdef123456789012345678"))
    assert first["url_oficial"] == "https://ri.exemplo.com/btlg11/relatorio.pdf"
    assert first["extracao"]["vacancia_fisica_pct"]["pagina"] == 3
    assert first["extracao"]["vacancia_fisica_pct"]["valor"] == 8.2
    assert "texto_bruto" not in first
    assert "texto_completo" not in first
    assert "stack_trace" not in first
    assert "TEXTO BRUTO CONFIDENCIAL" not in response.text
    failure = next(item for item in payload["itens"] if item["relatorio_id"] == "BTLG11_falha")
    assert "\n" not in failure["erro_mensagem"] and "\r" not in failure["erro_mensagem"]
    assert failure["erro_mensagem"].startswith("linha1 linha2")
    assert TOKEN not in response.text
    assert client.get("/api/v1/fiis/INVALIDO/relatorios").status_code == 400


def test_get_execucoes_atual_e_por_run_id(monkeypatch):
    fake = _seed_firestore()
    fake.data.update(
        {
            "fii_execucoes/run-done": {
                "run_id": "run-done",
                "status": "concluido_parcial",
                "modo": "incremental",
                "escopo": "piloto",
                "origem": "ui_gerarlista",
                "etapa_atual": "finalizado",
                "total_tickers": 2,
                "processados": 2,
                "contadores": {
                    "encontrados": 2,
                    "novos": 1,
                    "processados_docs": 2,
                    "ignorados_duplicados": 1,
                    "falhos": 1,
                    "revisao_necessaria": 0,
                    "conflitos": 0,
                    "downloads": 2,
                },
                "fontes_status": {
                    "cvm_inf_mensal": {"ok": 1, "falhas": 0, "indisponivel": False},
                    "fundosnet": {"ok": 0, "falhas": 1, "indisponivel": True, "motivo_sanitizado": "fonte_bloqueada_sem_contorno"},
                },
                "resultados_por_ticker": [
                    {"ticker": "BTLG11", "status": "falha", "erros": ["http_404"], "duracao_ms": 12},
                ],
                "erro_resumo": None,
            },
            "fii_execucoes/ultima": {"run_id": "run-done"},
        }
    )
    service = _service(fake)
    _install_service(monkeypatch, service)
    client = TestClient(app)

    current = client.get("/api/v1/fiis/execucoes/atual")
    assert current.status_code == 200
    assert current.json()["run_id"] == "run-done"
    assert current.json()["status"] == "concluido_parcial"
    assert current.json()["contadores"]["ignorados_duplicados"] == 1
    assert current.json()["fontes_status"]["fundosnet"]["motivo_sanitizado"] == "fonte_bloqueada_sem_contorno"

    detail = client.get("/api/v1/fiis/execucoes/run-done")
    assert detail.status_code == 200
    assert detail.json()["resultados_por_ticker"][0]["erros"] == ["http_404"]
    assert client.get("/api/v1/fiis/execucoes/run-inexistente").status_code == 404
    assert client.get("/api/v1/fiis/execucoes/lock").status_code == 404
    assert client.get("/api/v1/fiis/execucoes/ultima").status_code == 404
    assert TOKEN not in current.text


def test_get_execucoes_atual_prioriza_lock_ativo(monkeypatch):
    fake = _seed_firestore()
    fake.data.update(
        {
            "fii_execucoes/run-active": {
                "run_id": "run-active",
                "status": "executando",
                "modo": "completa",
                "escopo": "piloto",
                "etapa_atual": "extracao",
                "total_tickers": 6,
                "processados": 2,
                "contadores": {"encontrados": 6},
            },
            "fii_execucoes/lock": {
                "run_id": "run-active",
                "status": "executando",
                "expira_em": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
            },
            "fii_execucoes/run-old": {"run_id": "run-old", "status": "concluido"},
            "fii_execucoes/ultima": {"run_id": "run-old"},
        }
    )
    _install_service(monkeypatch, _service(fake))
    response = TestClient(app).get("/api/v1/fiis/execucoes/atual")
    assert response.status_code == 200
    assert response.json()["run_id"] == "run-active"
    assert response.json()["status"] == "executando"
    assert response.json()["etapa_atual"] == "extracao"


def test_get_execucoes_atual_sem_registro_retorna_null(monkeypatch):
    fake = FakeFiiFirestoreClient()
    _install_service(monkeypatch, _service(fake))
    response = TestClient(app).get("/api/v1/fiis/execucoes/atual")
    assert response.status_code == 200
    assert response.json() is None


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/fiis",
        "/api/v1/fiis/BTLG11",
        "/api/v1/fiis/BTLG11/indicadores",
        "/api/v1/fiis/BTLG11/relatorios",
        "/api/v1/fiis/execucoes/atual",
        "/api/v1/fiis/execucoes/run-x",
    ],
)
def test_gets_retornam_503_sanitizado_em_falha_firestore(monkeypatch, path):
    fake = FakeFiiFirestoreClient()
    service = _service(fake)

    def explode(*args, **kwargs):
        raise GoogleAPICallError(f"falha com {TOKEN}")

    service._build_repository = explode  # type: ignore[method-assign]
    _install_service(monkeypatch, service)
    response = TestClient(app).get(path)
    assert response.status_code == 503
    assert response.json()["detail"] == READ_ERROR
    assert TOKEN not in response.text
    assert "GoogleAPICallError" not in response.text


def test_gets_503_para_adc_e_oserror(monkeypatch):
    fake = FakeFiiFirestoreClient()
    for error in (DefaultCredentialsError("sem adc"), OSError("disco")):
        service = _service(fake)

        def explode(*args, _error=error, **kwargs):
            raise _error

        service._build_repository = explode  # type: ignore[method-assign]
        _install_service(monkeypatch, service)
        response = TestClient(app).get("/api/v1/fiis/BTLG11")
        assert response.status_code == 503
        assert response.json()["detail"] == READ_ERROR


def test_servicos_de_modulo_e_helpers_preservados():
    assert hasattr(routes, "_calculate") and hasattr(routes, "_response")
    assert routes.repository is not None
    assert routes.ticker_service is not None
    assert routes.valuation_service is not None
    assert routes.fii_analysis_service is not None
    assert routes.news_service is not None
    assert routes.fii_refresh_service is not None
