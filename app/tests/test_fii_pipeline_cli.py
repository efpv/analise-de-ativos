"""Testes end-to-end (sem rede/Firestore real) do pipeline F1 e CLI."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import httpx
import pytest

from app.tests.fii_fakes import FakeFiiFirestoreClient, build_zip
from src.fii import cli, pipeline
from src.fii.config import load_fii_settings
from src.fii.http_client import SafeHttpClient

_CVM_ZIP = build_zip(
    {
        "inf_mensal_fii_geral_2026.csv": "\n".join(
            [
                "Tipo_Fundo_Classe;CNPJ_Fundo_Classe;Data_Referencia;Versao;Nome_Fundo_Classe;Codigo_ISIN;Quantidade_Cotas_Emitidas;Nome_Administrador;Segmento_Atuacao",
                "FII;11.839.593/0001-09;2026-11-01;2;BTGP LOGISTICA FII;BRBTLGCTF000;78512350;BTG;Multicategoria",
                "FII;97.521.225/0001-25;2026-11-01;1;FII MAXI RENDA RL;BRMXRFCTF008;567206273;BTG;Logística",
            ]
        ),
        "inf_mensal_fii_ativo_passivo_2026.csv": "\n".join(
            [
                "CNPJ_Fundo_Classe;Data_Referencia;Versao;Disponibilidades;Total_Passivo",
                "11.839.593/0001-09;2026-11-01;2;1000.0;580272560.57",
                "97.521.225/0001-25;2026-11-01;1;0;184753304.43",
            ]
        ),
        "inf_mensal_fii_complemento_2026.csv": "\n".join(
            [
                "CNPJ_Fundo_Classe;Data_Referencia;Versao;Valor_Ativo;Patrimonio_Liquido;Cotas_Emitidas;Valor_Patrimonial_Cotas",
                "11.839.593/0001-09;2026-11-01;2;8918191610.28;8337919049.71;78512350;106.198822",
                "97.521.225/0001-25;2026-11-01;1;5456456589.6;5271703285.17;567206273;9.294155",
            ]
        ),
    }
)


def _mock_http(request_urls: list[str] | None = None) -> SafeHttpClient:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if request_urls is not None:
            request_urls.append(url)
        if "inf_mensal" in url:
            return httpx.Response(200, content=_CVM_ZIP)
        if "pesquisarGerenciadorDocumentosDados" in url:
            return httpx.Response(200, json={"data": []})
        return httpx.Response(404)

    return SafeHttpClient(client=httpx.Client(transport=httpx.MockTransport(handler)))


class _FailingProvider:
    name = "brapi"

    def fetch_quotes_and_multiples(self, ticker: str, client: SafeHttpClient):
        raise RuntimeError("falha simulada")


def test_dry_run_nao_cria_cliente_firestore(monkeypatch):
    def _boom(*args, **kwargs):
        raise AssertionError("Firestore não deve ser chamado em dry_run")

    monkeypatch.setattr("src.storage.firestore_client.get_client", _boom)
    settings = load_fii_settings(
        env={
            "FII_CVM_INF_MENSAL_URL": "https://dados.cvm.gov.br/inf_mensal_mock.zip",
            "FII_MARKET_PROVIDERS": "off",
        },
        resolve_adc_project=False,
    )
    summary = pipeline.run(
        modo="incremental",
        escopo="piloto",
        tickers=("BTLG11", "MXRF11"),
        settings=settings,
        http_client=_mock_http(),
        dry_run=True,
    )
    assert summary.status == "concluido"
    assert summary.processados == 2
    assert summary.dry_run is True


def test_fontes_publicas_padrao_geram_indicadores_e_snapshots():
    settings = load_fii_settings(
        env={"FII_MARKET_PROVIDERS": "off"},
        resolve_adc_project=False,
    )
    fake = FakeFiiFirestoreClient()
    request_urls: list[str] = []

    summary = pipeline.run(
        tickers=("BTLG11", "MXRF11"),
        settings=settings,
        client=fake,
        http_client=_mock_http(request_urls),
        run_id="public-sources-default",
    )

    assert summary.status == "concluido"
    assert summary.contadores["novos"] == 2
    assert summary.contadores["downloads"] == 0
    assert "https://dados.cvm.gov.br/dados/FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_" in (
        request_urls[0]
    )
    assert any("cnpjFundo=11839593000109" in url for url in request_urls)
    assert any("cnpjFundo=97521225000125" in url for url in request_urls)
    assert "fii_snapshots/BTLG11_2026_11" in fake.data
    assert "fii_snapshots/MXRF11_2026_11" in fake.data
    btlg_snapshot = fake.data["fii_snapshots/BTLG11_2026_11"]
    mxrf_snapshot = fake.data["fii_snapshots/MXRF11_2026_11"]
    assert btlg_snapshot["categoria"] == "tijolo"
    assert btlg_snapshot["segmento"] == "Multicategoria"
    assert btlg_snapshot["passivo_sobre_ativo_pct"] == pytest.approx(
        (580272560.57 / 8918191610.28) * 100.0, abs=0.0001
    )
    assert mxrf_snapshot["categoria"] == "papel"
    assert mxrf_snapshot["segmento"] == "Logística"
    assert mxrf_snapshot["passivo_sobre_ativo_pct"] == pytest.approx(
        (184753304.43 / 5456456589.6) * 100.0, abs=0.0001
    )
    assert mxrf_snapshot["liquidez_diaria_media"] is None
    assert mxrf_snapshot["p_vp"] is None


def test_reexecucao_idempotente_e_preserva_override_manual(tmp_path):
    urls_file = tmp_path / "official.json"
    urls_file.write_text(
        json.dumps(
            {
                "BTLG11": {"cnpj": "11839593000109", "categoria": "tijolo", "urls_relatorios": []},
                "MXRF11": {"cnpj": "97521225000125", "categoria": "papel", "urls_relatorios": []},
            }
        ),
        encoding="utf-8",
    )
    settings = load_fii_settings(
        env={
            "FII_CVM_INF_MENSAL_URL": "https://dados.cvm.gov.br/inf_mensal_mock.zip",
            "FII_OFFICIAL_URLS_FILE": str(urls_file),
            "FII_OPERATOR_TOKEN": "TOKEN_SUPER_SECRETO_XYZ",
            "FII_MARKET_PROVIDERS": "off",
        },
        resolve_adc_project=False,
    )
    fake = FakeFiiFirestoreClient(
        {
            "fiis/MXRF11": {
                "ticker": "MXRF11",
                "categoria": "papel",
                "categoria_origem": "manual",
                "categoria_override_manual": True,
            }
        }
    )

    s1 = pipeline.run(
        tickers=("BTLG11", "MXRF11"),
        settings=settings,
        client=fake,
        http_client=_mock_http(),
        run_id="run-1",
    )
    assert s1.status == "concluido"
    assert s1.contadores["novos"] == 2
    ind_docs_1 = [k for k in fake.data if k.startswith("fii_indicadores_mensais/")]
    snap_docs_1 = [k for k in fake.data if k.startswith("fii_snapshots/")]
    assert len(ind_docs_1) == 2
    assert len(snap_docs_1) == 2
    assert fake.data["fiis/MXRF11"]["categoria"] == "papel"
    assert fake.data["fiis/MXRF11"]["categoria_override_manual"] is True

    # Reexecução idêntica não cria duplicatas nem novos documentos.
    s2 = pipeline.run(
        tickers=("BTLG11", "MXRF11"),
        settings=settings,
        client=fake,
        http_client=_mock_http(),
        run_id="run-2",
    )
    assert s2.status == "concluido"
    assert s2.contadores["novos"] == 0
    assert s2.contadores["conflitos"] == 0
    assert len([k for k in fake.data if k.startswith("fii_indicadores_mensais/")]) == 2
    assert fake.data["fii_execucoes/ultima"]["run_id"] == "run-2"


def test_falha_provedor_nao_interrompe_lote_e_nao_expoe_token(caplog):
    settings = load_fii_settings(
        env={
            "FII_CVM_INF_MENSAL_URL": "https://dados.cvm.gov.br/inf_mensal_mock.zip",
            "FII_OPERATOR_TOKEN": "TOKEN_NAO_LOGAR_999",
            "FII_MARKET_PROVIDERS": "off",
        },
        resolve_adc_project=False,
    )
    caplog.set_level(logging.INFO)
    summary = pipeline.run(
        tickers=("BTLG11", "MXRF11"),
        settings=settings,
        http_client=_mock_http(),
        market_providers=(_FailingProvider(),),
        dry_run=True,
    )
    assert summary.status == "concluido_parcial"
    assert summary.processados == 2
    assert summary.fontes_status["brapi"]["falhas"] == 2
    assert summary.fontes_status["cvm_inf_mensal"]["ok"] == 1
    assert "TOKEN_NAO_LOGAR_999" not in caplog.text


class _MarketProvider:
    name = "bolsai"

    def __init__(self, competence: str) -> None:
        self.competence = competence

    def fetch_quotes_and_multiples(self, ticker: str, client: SafeHttpClient):
        from src.fii.sources.market_common import market_observation

        return {
            "preco": market_observation(
                value=100.0,
                unit="BRL/cota",
                source=self.name,
                competence=self.competence,
                reference_date=f"{self.competence}-30",
                method="teste_preco",
            ),
            "p_vp": market_observation(
                value=0.9,
                unit="razao",
                source=self.name,
                competence=self.competence,
                reference_date=f"{self.competence}-30",
                method="teste_pvp",
            ),
        }


def test_provedor_complementa_somente_a_competencia_oficial_correspondente():
    settings = load_fii_settings(
        env={
            "FII_CVM_INF_MENSAL_URL": "https://dados.cvm.gov.br/inf_mensal_mock.zip",
            "FII_MARKET_PROVIDERS": "bolsai",
        },
        resolve_adc_project=False,
    )
    fake = FakeFiiFirestoreClient()
    summary = pipeline.run(
        tickers=("BTLG11",),
        settings=settings,
        client=fake,
        http_client=_mock_http(),
        market_providers=(_MarketProvider("2026-11"),),
        run_id="market-snapshot-match",
    )

    snapshot = fake.data["fii_snapshots/BTLG11_2026_11"]
    assert summary.fontes_status["bolsai"]["ok"] == 1
    assert snapshot["preco"] == 100.0
    assert snapshot["p_vp"] == pytest.approx(100 / 106.198822, abs=0.0001)
    assert snapshot["fontes_por_campo"]["p_vp"] == (
        "derivado:bolsai+cvm_inf_mensal"
    )
    assert "fii_indicadores_mensais/BTLG11_2026_11_bolsai" in fake.data


def test_provedor_nao_mistura_competencia_de_mercado_com_snapshot_mensal():
    settings = load_fii_settings(
        env={
            "FII_CVM_INF_MENSAL_URL": "https://dados.cvm.gov.br/inf_mensal_mock.zip",
            "FII_MARKET_PROVIDERS": "bolsai",
        },
        resolve_adc_project=False,
    )
    fake = FakeFiiFirestoreClient()
    summary = pipeline.run(
        tickers=("BTLG11",),
        settings=settings,
        client=fake,
        http_client=_mock_http(),
        market_providers=(_MarketProvider("2026-12"),),
        run_id="market-snapshot-mismatch",
    )

    snapshot = fake.data["fii_snapshots/BTLG11_2026_11"]
    assert summary.fontes_status["bolsai"]["indisponivel"] is True
    assert snapshot["preco"] is None
    assert snapshot["p_vp"] is None
    assert "fii_indicadores_mensais/BTLG11_2026_12_bolsai" not in fake.data


def test_cli_exit_codes(monkeypatch):
    monkeypatch.setattr(cli, "run", lambda **kwargs: SimpleNamespace(status="concluido"))

    assert cli.main(["--dry-run", "--tickers", "BTLG11,MXRF11"]) == 0
    assert cli.main(["--dry-run", "--tickers", "INVALIDO!"]) == 2

    def _raise_kb(**kwargs):
        raise KeyboardInterrupt()

    monkeypatch.setattr(cli, "run", _raise_kb)
    assert cli.main(["--dry-run", "--tickers", "BTLG11"]) == 1


def test_fontes_desativadas_nao_resultam_em_conclusao_falsa():
    settings = load_fii_settings(
        env={
            "FII_CVM_INF_MENSAL_URL": "off",
            "FII_FUNDOSNET_URL": "off",
            "FII_MARKET_PROVIDERS": "off",
        },
        resolve_adc_project=False,
    )
    summary = pipeline.run(
        tickers=("BTLG11",),
        settings=settings,
        http_client=_mock_http(),
        dry_run=True,
    )

    assert summary.status == "concluido_parcial"
    assert summary.contadores["processados_docs"] == 0
    assert summary.fontes_status["cvm_inf_mensal"]["motivo_sanitizado"] == (
        "fonte_nao_configurada"
    )
