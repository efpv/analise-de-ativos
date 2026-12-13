from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_pagina_metodologia():
    response = client.get("/metodologia")
    assert response.status_code == 200
    assert "Metodologia de análise" in response.text
    for text in (
        "Critérios de avaliação",
        "Fórmulas utilizadas",
        "Fontes dos dados",
        "Limitações",
        "ROE",
        "P/VP",
        "Dividend Yield",
        "CAGR",
        "Liquidez",
        "Endividamento",
        "Yahoo Finance",
        "Demonstrações financeiras públicas",
        "RSS de notícias",
    ):
        assert text in response.text
    assert 'href="/metodologia" aria-current="page"' in response.text


def test_alias_como_funciona_renderiza_metodologia():
    response = client.get("/como-funciona")
    assert response.status_code == 200
    assert "Metodologia de análise" in response.text


def test_navegacao_principal_usa_novo_menu():
    for path in ("/", "/noticias", "/bancos", "/empresas", "/calculadora", "/cash-yield", "/gerarlista"):
        response = client.get(path)
        assert response.status_code == 200
        for href in ("/empresas", "/bancos", "/noticias", "/metodologia"):
            assert f'href="{href}"' in response.text
