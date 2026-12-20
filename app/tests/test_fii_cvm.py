"""Testes do adaptador CVM (schema RCVM 175, versões, negativos e colisão de ISIN)."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from app.tests.fii_fakes import build_zip
from src.fii.http_client import SafeHttpClient
from src.fii.sources.cvm import (
    load_cvm_bundle,
    parse_cadastro_payload,
    parse_inf_mensal_payload,
    resolve_cnpj_for_ticker,
)

_GERAL_CSV = "\n".join(
    [
        "Tipo_Fundo_Classe;CNPJ_Fundo_Classe;Data_Referencia;Versao;Nome_Fundo_Classe;Codigo_ISIN;Quantidade_Cotas_Emitidas;Nome_Administrador;Segmento_Atuacao;Site",
        "FII;11.839.593/0001-09;2026-11-01;1;BTGP LOG OLD;BRBTLGCTF000;70000000;BTG;Multicategoria;www.btg.com",
        "FII;11.839.593/0001-09;2026-11-01;2;BTGP LOGISTICA FII;BRBTLGCTF000;78512350;BTG;Multicategoria;www.btg.com",
        "FII;97.521.225/0001-25;2026-11-01;1;FII MAXI RENDA RL;BRMXRFCTF008;567206273;BTG;Logística;www.btg.com",
        "FII;28.548.288/0001-52;2026-09-01;1;TRX REAL ESTATE;BRTRXFCTF003;62430701;BRL;Multicategoria;www.brl.com",
        "FII;63.134.454/0001-75;2026-11-01;1;LIQUIDEZ PROJETOS GD;BRTRXFCTF003;228742505;IDSF;Multicategoria;www.idsf.com",
    ]
)

_ATIVO_PASSIVO_CSV = "\n".join(
    [
        "CNPJ_Fundo_Classe;Data_Referencia;Versao;Disponibilidades;Titulos_Publicos;Titulos_Privados;Fundos_Renda_Fixa;Obrigacoes_Securitizacao_Recebiveis;Total_Passivo",
        "11.839.593/0001-09;2026-11-01;1;0;0;0;0;0;500.00",
        "11.839.593/0001-09;2026-11-01;2;10.5;20.0;0;0;0;580272560.57",
        "97.521.225/0001-25;2026-11-01;1;;;;;;184753304.43",
    ]
)

_COMPLEMENTO_CSV = "\n".join(
    [
        "CNPJ_Fundo_Classe;Data_Referencia;Versao;Valor_Ativo;Patrimonio_Liquido;Cotas_Emitidas;Valor_Patrimonial_Cotas;Percentual_Dividend_Yield_Mes",
        "11.839.593/0001-09;2026-11-01;2;8918191610.28;8337919049.71;78512350;106.198;0",
        "97.521.225/0001-25;2026-11-01;1;5456456589.6;5271703285.17;567206273;9.294155;-0.008199",
    ]
)


def test_parse_inf_mensal_rcvm175_versao_e_nulos():
    payload = build_zip(
        {
            "inf_mensal_fii_geral_2026.csv": _GERAL_CSV,
            "inf_mensal_fii_ativo_passivo_2026.csv": _ATIVO_PASSIVO_CSV,
            "inf_mensal_fii_complemento_2026.csv": _COMPLEMENTO_CSV,
        }
    )
    bundle = parse_inf_mensal_payload(
        payload,
        history_months=12,
        coletado_em="2026-12-19T12:00:00+00:00",
        now=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )
    assert not bundle.erros

    # BTLG11 selecionou Versao=2 e não confundiu "106.198" com 106198.
    btlg = bundle.indicadores_by_cnpj["11839593000109"]["2026-11"]
    assert btlg["valor_patrimonial_cota"]["valor"] == 106.198
    assert btlg["passivo_total"]["valor"] == 580272560.57
    assert btlg["caixa_tvm"]["valor"] == 30.5
    assert bundle.cadastro_by_cnpj["11839593000109"].nome == "BTGP LOGISTICA FII"

    # MXRF11: vazios em ativo_passivo não viram 0; DY negativo gera aviso.
    mxrf = bundle.indicadores_by_cnpj["97521225000125"]["2026-11"]
    assert "caixa_tvm" not in mxrf
    assert "obrigacoes_cri" not in mxrf
    assert any("cvm_dy_mes_negativo:97521225000125:2026-11" == a for a in bundle.avisos)

    # Colisão de ISIN em TRXF11 é detectada sem CNPJ explícito.
    cnpj_amb, warn = resolve_cnpj_for_ticker("TRXF11", configured_cnpj=None, bundle=bundle)
    assert cnpj_amb is None
    assert warn == "isin_ambiguo:TRXF11:2"

    # CNPJ explícito prevalece.
    cnpj_ok, warn_ok = resolve_cnpj_for_ticker(
        "TRXF11", configured_cnpj="28.548.288/0001-52", bundle=bundle
    )
    assert cnpj_ok == "28548288000152"
    assert warn_ok is None


def test_parse_cadastro_e_urls_vazias():
    cad_zip = build_zip(
        {
            "registro_fundo.csv": "\n".join(
                [
                    "CNPJ_Fundo;Codigo_CVM;Tipo_Fundo;Denominacao_Social;Situacao;Classificacao_Anbima",
                    "11.839.593/0001-09;12345;FII;BTGP LOGISTICA FII;EM FUNCIONAMENTO NORMAL;Logística",
                    "00.000.000/0001-00;99999;FIF;FUNDO NAO FII;EM FUNCIONAMENTO NORMAL;",
                ]
            ),
            "registro_subclasse.csv": "ID_Subclasse;CNPJ_Fundo\n1;11.839.593/0001-09",
        }
    )
    records, erros = parse_cadastro_payload(cad_zip)
    assert not erros
    assert list(records.keys()) == ["11839593000109"]
    assert records["11839593000109"].codigo_cvm == "12345"

    client = SafeHttpClient(client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    empty = load_cvm_bundle(cadastro_url="", inf_mensal_url="", client=client)
    assert empty.avisos == ("fonte_nao_configurada",)


def test_schema_inesperado_nao_quebra():
    bundle = parse_inf_mensal_payload(b"col_a;col_b\n1;2")
    assert bundle.erros == ("cvm_schema_inesperado",)
