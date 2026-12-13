from datetime import date, datetime, timezone
import json
from types import SimpleNamespace
import pytest

from app.api.routes import _bank_screening_filter, _bank_screening_highlights
from app.models.bank_screening import (
    AnnualProfit,
    BankIndicators,
    BankStatements,
)
from app.models.valuation import AssetData, DividendPayment, Fundamentals
from app.repositories.asset_cache_repository import AssetCacheRepository
from app.repositories.firestore_store import FirestoreStateStore
from app.schemas.bank_screening import BankFilters
from app.services.api_client import ApiClient
from app.services.bank_screening_service import (
    CAGR_ANCHORS,
    DY_ANCHORS,
    LPA_YIELD_ANCHORS,
    PESOS,
    PVP_ANCHORS,
    ROE_ANCHORS,
    BankScreeningService,
    calculate_cagr,
    calculate_dy,
    calculate_indicators,
    calculate_lpa,
    calculate_p_vp,
    calculate_roe,
    classify_score,
    normalizar,
    rank_items,
    score_bank,
)
from app.services.bank_universe_service import BankCandidate, BankUniverseService


TODAY = date(2026, 6, 1)


def test_pesos_somam_um():
    assert sum(PESOS.values()) == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (-5.0, 0.0),
        (0.0, 0.0),
        (10.0, 40.0),
        (15.0, 65.0),
        (20.0, 90.0),
        (25.0, 100.0),
        (35.0, 100.0),
    ],
)
def test_normalizacao_roe_ancoras_e_limites(value, expected):
    assert normalizar(value, ROE_ANCHORS) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.4, 100.0),
        (0.7, 100.0),
        (1.0, 90.0),
        (1.5, 65.0),
        (2.0, 30.0),
        (2.5, 0.0),
        (4.0, 0.0),
    ],
)
def test_normalizacao_pvp_ancoras_e_limites(value, expected):
    assert normalizar(value, PVP_ANCHORS) == pytest.approx(expected)


def test_interpolacao_cagr_dy_lpa_yield_e_score_extremos():
    assert normalizar(7.5, CAGR_ANCHORS) == pytest.approx(52.5)
    assert normalizar(4.5, DY_ANCHORS) == pytest.approx(55.0)
    assert normalizar(12.5, LPA_YIELD_ANCHORS) == pytest.approx(77.5)

    max_ind = BankIndicators(
        roe=30.0, p_vp=0.5, dy=12.0, dy_origem="ltm",
        cagr_lucros=25.0, cagr_ano_inicial=2021, cagr_ano_final=2025, cagr_janela_anos=4,
        lpa=10.0, lpa_yield=25.0, roe_origem="yahoo", p_vp_origem="yahoo", lpa_origem="yahoo",
    )
    min_ind = BankIndicators(
        roe=-5.0, p_vp=3.0, dy=0.0, dy_origem="sem_dividendos",
        cagr_lucros=-10.0, cagr_ano_inicial=2021, cagr_ano_final=2025, cagr_janela_anos=4,
        lpa=-1.0, lpa_yield=None, roe_origem="yahoo", p_vp_origem="yahoo", lpa_origem="yahoo",
    )
    assert score_bank("MAXB3", "Banco Max", "banco_comercial", 40.0, max_ind, "BRAPI").score == 100.0
    assert score_bank("MINB3", "Banco Min", "banco_comercial", 40.0, min_ind, "BRAPI").score == 0.0


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (None, "indisponivel"),
        (59.9, "nao_recomendado"),
        (60.0, "regular"),
        (69.9, "regular"),
        (70.0, "bom"),
        (79.9, "bom"),
        (80.0, "muito_bom"),
        (89.9, "muito_bom"),
        (90.0, "excelente"),
    ],
)
def test_classificacao_score_fronteiras(score, expected):
    assert classify_score(score) == expected


def test_exemplo_calculo_especificacao():
    ind = BankIndicators(
        roe=18.5, p_vp=0.87, dy=8.4, dy_origem="ltm",
        cagr_lucros=15.2, cagr_ano_inicial=2022, cagr_ano_final=2025, cagr_janela_anos=3,
        lpa=9.48, lpa_yield=18.5, roe_origem="yahoo", p_vp_origem="yahoo", lpa_origem="yahoo",
    )
    item = score_bank("BBAS3", "Banco do Brasil S.A.", "banco_comercial", 51.24, ind, "BRAPI + Yahoo Finance")
    assert item.score == 90.0
    assert item.classificacao == "excelente"
    assert item.elegivel is True
    assert item.aprovado is True
    assert item.motivos == ()


def test_roe_ttm_pl_recente_anual_yahoo_e_base_negativa():
    stmts = BankStatements(
        lucros=(AnnualProfit(2025, 200.0),),
        patrimonio_liquido=1000.0,
        acoes_emitidas=100.0,
        lucro_ttm=300.0,
        patrimonio_recente=1200.0,
        data_base="2026-09-30",
    )
    # TTM / PL recente tem prioridade sobre o ROE pronto do provedor.
    assert calculate_roe(Fundamentals(roe=18.0, lucro_liquido=300.0), stmts) == (
        pytest.approx(25.0), "ttm_pl_recente"
    )

    annual_only = BankStatements(
        lucros=(AnnualProfit(2025, 200.0),),
        patrimonio_liquido=1000.0,
        acoes_emitidas=100.0,
    )
    assert calculate_roe(Fundamentals(roe=18.0), annual_only) == (
        pytest.approx(20.0), "anual_pl_recente"
    )

    # Sem demonstrativos, usa o ROE pronto do provedor como último recurso.
    assert calculate_roe(Fundamentals(roe=18.0), None) == (18.0, "yahoo")
    assert calculate_roe(
        Fundamentals(lucro_liquido=300.0),
        BankStatements(lucros=(), patrimonio_recente=0.0),
    ) == (None, "indisponivel")
    assert calculate_roe(
        Fundamentals(lucro_liquido=300.0),
        BankStatements(lucros=(), patrimonio_recente=-50.0),
    ) == (None, "indisponivel")


def test_indicadores_expoem_base_e_data_do_roe():
    asset = AssetData(
        ticker="TEST4", empresa="Banco Teste", preco_atual=10.0, dividend_yield=None,
        dividendos_historicos={}, fonte="Yahoo Finance", pagamentos=None,
    )
    stmts = BankStatements(
        lucros=(AnnualProfit(2025, 100.0),),
        patrimonio_liquido=1000.0,
        lucro_ttm=120.0,
        patrimonio_recente=1000.0,
        data_base="2026-09-30",
    )
    indicadores, _ = calculate_indicators(
        asset, "STOCK", Fundamentals(lucro_liquido=120.0), stmts
    )
    assert indicadores.roe == pytest.approx(12.0)
    assert indicadores.roe_origem == "ttm_pl_recente"
    assert indicadores.roe_data_base == "2026-09-30"


def test_pvp_usa_yahoo_e_fallback_apenas_para_stock():
    stmts = BankStatements(
        lucros=(AnnualProfit(2025, 200.0),),
        patrimonio_liquido=1000.0,
        acoes_emitidas=100.0,
    )
    assert calculate_p_vp(20.0, "UNIT", Fundamentals(p_vp=1.25), stmts) == (1.25, "yahoo")
    assert calculate_p_vp(20.0, "STOCK", Fundamentals(p_vp=None), stmts) == (pytest.approx(2.0), "demonstrativo")
    assert calculate_p_vp(20.0, "UNIT", Fundamentals(p_vp=None), stmts) == (None, "indisponivel")


def test_dy_prefere_ltm_e_respeita_fallbacks():
    ltm_asset = AssetData(
        ticker="BBAS3", empresa="Banco do Brasil", preco_atual=20.0, dividend_yield=None,
        dividendos_historicos={2025: 1.0}, fonte="BRAPI",
        pagamentos=(DividendPayment(date(2026, 3, 1), 1.6), DividendPayment(date(2025, 1, 1), 5.0)),
        avisos=("O LTM inclui apenas pagamentos com data informada; registros sem data válida foram omitidos e o valor pode estar incompleto.",),
    )
    dy, origem, avisos = calculate_dy(ltm_asset, TODAY)
    assert dy == pytest.approx(8.0)
    assert origem == "ltm"
    assert len(avisos) == 1

    civil_asset = AssetData(
        ticker="BBAS3", empresa="Banco do Brasil", preco_atual=20.0, dividend_yield=None,
        dividendos_historicos={2025: 1.4}, fonte="Yahoo Finance", pagamentos=None,
    )
    assert calculate_dy(civil_asset, TODAY) == (pytest.approx(7.0), "ultimo_ano_civil", ())

    zero_asset = AssetData(
        ticker="BBAS3", empresa="Banco do Brasil", preco_atual=20.0, dividend_yield=None,
        dividendos_historicos={2024: 1.0, 2025: 0.0}, fonte="Yahoo Finance", pagamentos=None,
    )
    assert calculate_dy(zero_asset, TODAY) == (0.0, "sem_dividendos", ())

    empty_asset = AssetData(
        ticker="BBAS3", empresa="Banco do Brasil", preco_atual=20.0, dividend_yield=None,
        dividendos_historicos={}, fonte="Yahoo Finance", pagamentos=None,
    )
    assert calculate_dy(empty_asset, TODAY) == (None, "indisponivel", ())


def test_dy_prioriza_eventos_datados_por_data_ex():
    # Mesmo com histórico anual do último ano civil, a série datada (data ex)
    # deve prevalecer para reproduzir o LTM usado pelos provedores de mercado.
    dated = AssetData(
        ticker="PINE4", empresa="Banco Pine", preco_atual=10.0, dividend_yield=None,
        dividendos_historicos={2025: 0.4}, fonte="Yahoo Finance", pagamentos=None,
        eventos_dividendos=(
            DividendPayment(date(2026, 3, 1), 0.5),
            DividendPayment(date(2026, 5, 1), 0.3),
            DividendPayment(date(2025, 3, 1), 9.0),
        ),
        avisos=("O Yahoo Finance fornece datas ex-dividendo; LTM aproximado.",),
    )
    dy, origem, avisos = calculate_dy(dated, TODAY)
    assert dy == pytest.approx(8.0)
    assert origem == "ltm"
    assert any("ex-dividendo" in aviso for aviso in avisos)


def test_dy_eventos_datados_tem_prioridade_sobre_pagamentos():
    asset = AssetData(
        ticker="ITUB4", empresa="Itaú", preco_atual=20.0, dividend_yield=None,
        dividendos_historicos={2025: 1.0}, fonte="BRAPI",
        pagamentos=(DividendPayment(date(2026, 3, 1), 2.0),),
        eventos_dividendos=(DividendPayment(date(2026, 1, 5), 1.0),),
    )
    assert calculate_dy(asset, TODAY) == (pytest.approx(5.0), "ltm", ())


def test_cache_sqlite_preserva_eventos_datados_e_dy_ltm(tmp_path):
    asset = AssetData(
        ticker="TEST4", empresa="Banco Teste", preco_atual=10.0, dividend_yield=None,
        dividendos_historicos={2025: 1.0}, fonte="Yahoo Finance",
        eventos_dividendos=(DividendPayment(date(2026, 3, 1), 0.7),),
        avisos=("O Yahoo Finance fornece datas ex-dividendo.",),
    )
    cache = AssetCacheRepository(str(tmp_path / "assets.sqlite"))
    cache.save_asset(asset, datetime(2026, 6, 1, tzinfo=timezone.utc))
    loaded = cache.get("TEST4")
    assert loaded is not None and loaded.asset is not None
    assert loaded.asset.eventos_dividendos == asset.eventos_dividendos
    assert loaded.asset.avisos == asset.avisos
    assert calculate_dy(loaded.asset, TODAY) == (pytest.approx(7.0), "ltm", ("O Yahoo Finance fornece datas ex-dividendo.",))


def test_cagr_janelas_lacunas_e_prejuizos():
    five = tuple(AnnualProfit(2021 + i, 100.0 * (1.1 ** i)) for i in range(5))
    cagr5, ini5, fim5, jan5 = calculate_cagr(five)
    assert cagr5 == pytest.approx(10.0)
    assert (ini5, fim5, jan5) == (2021, 2025, 4)

    four = tuple(AnnualProfit(2022 + i, 100.0 * (1.1 ** i)) for i in range(4))
    cagr4, ini4, fim4, jan4 = calculate_cagr(four)
    assert cagr4 == pytest.approx(10.0)
    assert (ini4, fim4, jan4) == (2022, 2025, 3)

    three = tuple(AnnualProfit(2023 + i, 100.0) for i in range(3))
    assert calculate_cagr(three) == (None, None, None, None)

    with_gap_valid = (
        AnnualProfit(2020, 50.0),
        AnnualProfit(2022, 100.0),
        AnnualProfit(2023, 110.0),
        AnnualProfit(2024, 121.0),
        AnnualProfit(2025, 133.1),
    )
    cagr_g, ini_g, fim_g, jan_g = calculate_cagr(with_gap_valid)
    assert cagr_g == pytest.approx(10.0)
    assert (ini_g, fim_g, jan_g) == (2022, 2025, 3)

    with_gap_short = (AnnualProfit(2021, 90.0), AnnualProfit(2022, 100.0), AnnualProfit(2024, 121.0), AnnualProfit(2025, 133.1))
    assert calculate_cagr(with_gap_short) == (None, None, None, None)

    loss_start = (AnnualProfit(2022, -10.0), AnnualProfit(2023, 100.0), AnnualProfit(2024, 110.0), AnnualProfit(2025, 121.0))
    assert calculate_cagr(loss_start) == (None, None, None, None)

    loss_end = (AnnualProfit(2022, 100.0), AnnualProfit(2023, 110.0), AnnualProfit(2024, 121.0), AnnualProfit(2025, -5.0))
    assert calculate_cagr(loss_end) == (None, None, None, None)


def test_indicadores_avisam_cagr_curto_e_base_baixa():
    asset = AssetData(
        ticker="PINE4", empresa="Banco Pine", preco_atual=10.0, dividend_yield=None,
        dividendos_historicos={2025: 0.4}, fonte="Yahoo Finance",
        pagamentos=None,
        eventos_dividendos=(DividendPayment(date(2026, 3, 1), 0.4),),
    )
    statements = BankStatements(
        lucros=(
            AnnualProfit(2022, 40.0),
            AnnualProfit(2023, 180.0),
            AnnualProfit(2024, 258.0),
            AnnualProfit(2025, 443.0),
        ),
        patrimonio_liquido=1405.0,
        acoes_emitidas=232.0,
    )
    indicadores, avisos = calculate_indicators(
        asset, "STOCK", Fundamentals(roe=41.0, p_vp=1.47, lpa=2.73), statements
    )
    assert indicadores.cagr_janela_anos == 3
    assert any("janela de 3 anos" in aviso for aviso in avisos)
    assert any("pode estar inflado" in aviso for aviso in avisos)


def test_lpa_fallback_lpa_yield_e_lpa_negativo():
    stmts = BankStatements(lucros=(AnnualProfit(2025, 500.0),), patrimonio_liquido=2000.0, acoes_emitidas=100.0)
    assert calculate_lpa(50.0, "STOCK", Fundamentals(lpa=4.5), stmts) == (4.5, pytest.approx(9.0), "yahoo")
    assert calculate_lpa(50.0, "STOCK", Fundamentals(lpa=None), stmts) == (5.0, pytest.approx(10.0), "demonstrativo")
    assert calculate_lpa(50.0, "UNIT", Fundamentals(lpa=None), stmts) == (None, None, "indisponivel")

    neg_ind = BankIndicators(
        roe=18.0, p_vp=1.0, dy=6.0, dy_origem="ltm",
        cagr_lucros=10.0, cagr_ano_inicial=2022, cagr_ano_final=2025, cagr_janela_anos=3,
        lpa=-2.0, lpa_yield=None, roe_origem="yahoo", p_vp_origem="yahoo", lpa_origem="yahoo",
    )
    item = score_bank("TEST4", "Banco Teste", "banco_comercial", 20.0, neg_ind, "BRAPI")
    assert item.status_lpa == "negativo"
    assert item.normalizados["lpa"] == 0.0
    assert item.score is not None


def test_elegibilidade_aprovacao_motivos_e_ausencia():
    ind_elegivel_sem_dy = BankIndicators(
        roe=18.0, p_vp=1.1, dy=2.4, dy_origem="ltm",
        cagr_lucros=10.0, cagr_ano_inicial=2022, cagr_ano_final=2025, cagr_janela_anos=3,
        lpa=2.0, lpa_yield=10.0, roe_origem="yahoo", p_vp_origem="yahoo", lpa_origem="yahoo",
    )
    item = score_bank("TEST4", "Banco Teste", "banco_comercial", 20.0, ind_elegivel_sem_dy, "BRAPI")
    assert item.elegivel is True
    assert item.aprovado is False
    assert any("Dividend Yield de 2,4%" in m for m in item.motivos)

    ind_sem_cagr = BankIndicators(
        roe=12.3, p_vp=1.72, dy=5.0, dy_origem="ltm",
        cagr_lucros=None, cagr_ano_inicial=None, cagr_ano_final=None, cagr_janela_anos=None,
        lpa=1.5, lpa_yield=7.5, roe_origem="yahoo", p_vp_origem="yahoo", lpa_origem="yahoo",
    )
    missing = score_bank("MISS4", "Banco Miss", "banco_comercial", 20.0, ind_sem_cagr, "BRAPI")
    assert missing.score is None
    assert missing.classificacao == "indisponivel"
    assert missing.aprovado is False
    assert any("ROE de 12,3%" in m for m in missing.motivos)
    assert any("P/VP de 1,72" in m for m in missing.motivos)
    assert any("CAGR de lucros indisponível" in m for m in missing.motivos)


def test_ordenacao_filtros_e_destaques():
    def make_item(ticker, score, roe=16.0, p_vp=1.2, dy=6.0, cagr=8.0, lpa_yield=10.0, aprovado=True):
        ind = BankIndicators(
            roe=roe, p_vp=p_vp, dy=dy, dy_origem="ltm",
            cagr_lucros=cagr, cagr_ano_inicial=2022, cagr_ano_final=2025, cagr_janela_anos=3,
            lpa=2.0, lpa_yield=lpa_yield, roe_origem="yahoo", p_vp_origem="yahoo", lpa_origem="yahoo",
        )
        return BankScreeningItem_with_score(ticker, score, ind, aprovado)

    def BankScreeningItem_with_score(ticker, score, ind, aprovado):
        item = score_bank(ticker, f"Banco {ticker}", "banco_comercial", 20.0, ind, "BRAPI")
        from dataclasses import replace
        return replace(item, score=score, aprovado=aprovado)

    a = make_item("BBBB4", 80.0, roe=22.0, p_vp=1.4, dy=9.0, cagr=6.0, lpa_yield=12.0)
    b = make_item("AAAA4", 80.0, roe=18.0, p_vp=0.8, dy=5.0, cagr=15.0, lpa_yield=12.0)
    c = make_item("CCCC4", 80.0, roe=17.0, p_vp=1.1, dy=4.0, cagr=10.0, lpa_yield=14.0, aprovado=False)
    d = make_item("DDDD4", None, roe=None, p_vp=0.9, dy=7.0, cagr=None, lpa_yield=None, aprovado=False)

    ordered = rank_items([d, a, b, c])
    assert [i.ticker for i in ordered] == ["CCCC4", "AAAA4", "BBBB4", "DDDD4"]

    filtered = _bank_screening_filter(ordered, BankFilters(roe_min=18.0, p_vp_max=1.3, somente_aprovados=True))
    assert [i.ticker for i in filtered] == ["AAAA4"]

    highlights = _bank_screening_highlights(ordered)
    assert highlights.melhor_roe.ticker == "BBBB4"
    assert highlights.banco_mais_barato.ticker == "AAAA4"
    assert highlights.melhor_dy.ticker == "BBBB4"
    assert highlights.maior_crescimento.ticker == "AAAA4"

    empty_highlights = _bank_screening_highlights([])
    assert empty_highlights.melhor_roe is None
    assert empty_highlights.banco_mais_barato is None


def test_universo_candidatos_classificacao_e_deduplicacao(tmp_path):
    universe = BankUniverseService()
    candidates = dict(universe.candidates())
    assert "BBAS3" in candidates
    assert "ITSA4" in candidates
    assert "BPAC11" in candidates
    assert "ANIM3" not in candidates
    assert "PDTC3" not in candidates

    assert universe.classify("ITSA4", "Itaúsa S.A.", Fundamentals(setor="Industrials", industria="Conglomerates")) == "holding_bancaria"
    assert universe.classify("BPAC11", "Banco BTG Pactual S.A.", Fundamentals(setor="Financial Services", industria="Capital Markets")) == "banco_investimento"
    assert universe.classify("PSSA3", "Porto Seguro S.A.", Fundamentals(setor="Financial Services", industria="Insurance - Diversified")) is None
    assert universe.classify("BBAS3", "Banco do Brasil S.A.", Fundamentals(setor="Financial Services", industria="Banks - Regional")) == "banco_comercial"

    selected = universe.select([
        BankCandidate("BBDC3", "Bradesco ON", "banco_comercial", 10_000_000.0, "STOCK"),
        BankCandidate("BBDC4", "Bradesco PN", "banco_comercial", 5_000_000.0, "STOCK"),
        BankCandidate("SANB3", "Santander ON", "banco_comercial", 1_000_000.0, "STOCK"),
        BankCandidate("SANB4", "Santander PN", "banco_comercial", 2_000_000.0, "STOCK"),
        BankCandidate("SANB11", "Santander UNIT", "banco_comercial", 1_500_000.0, "UNIT"),
        BankCandidate("XXXX3", "Banco X ON", "banco_comercial", 1_000_000.0, "STOCK"),
        BankCandidate("XXXX4", "Banco X PN", "banco_comercial", 9_000_000.0, "STOCK"),
    ])
    selected_tickers = {item.ticker for item in selected}
    assert selected_tickers == {"BBDC4", "SANB11", "XXXX4"}

    corrupt = tmp_path / "bancos.json"
    corrupt.write_text("{invalido", encoding="utf-8")
    fallback_universe = BankUniverseService(universe_path=corrupt)
    assert fallback_universe.warnings
    assert any(t == "BBAS3" for t, _ in fallback_universe.candidates())


def test_api_client_lpa_e_bank_statements(monkeypatch):
    class FakeRow:
        def __init__(self, mapping):
            self._mapping = mapping

        def items(self):
            return list(self._mapping.items())

    class FakeFrame:
        empty = False

        def __init__(self, rows):
            self._rows = rows
            self.index = list(rows.keys())

        @property
        def loc(self):
            rows = self._rows

            class Loc:
                def __getitem__(self, key):
                    return FakeRow(rows[key])

            return Loc()

    class FakeTicker:
        info = {"returnOnEquity": 0.21, "priceToBook": 1.8, "trailingEps": 4.23, "sector": "Financial Services", "industry": "Banks - Regional"}
        income_stmt = FakeFrame({
            "Net Income": {
                "2025-12-31": 35_000_000_000.0,
                "2024-12-31": 32_000_000_000.0,
                "2023-12-31": 30_000_000_000.0,
                "2022-12-31": 28_000_000_000.0,
            }
        })
        balance_sheet = FakeFrame({
            "Stockholders Equity": {"2025-12-31": 180_000_000_000.0, "2024-12-31": 160_000_000_000.0},
            "Ordinary Shares Number": {"2025-12-31": 5_700_000_000.0},
        })
        quarterly_balance_sheet = FakeFrame({
            "Total Equity Gross Minority Interest": {
                "2026-06-30": 190_000_000_000.0,
                "2026-03-31": 185_000_000_000.0,
            },
            "Stockholders Equity": {"2026-06-30": 189_000_000_000.0},
        })
        ttm_income_stmt = FakeFrame({
            "Net Income Common Stockholders": {"2026-06-30": 36_000_000_000.0},
        })
        quarterly_income_stmt = FakeFrame({
            "Net Income Common Stockholders": {
                "2026-06-30": 9_000_000_000.0,
                "2026-03-31": 9_000_000_000.0,
                "2025-12-31": 9_000_000_000.0,
                "2025-09-30": 9_000_000_000.0,
            },
        })

    import sys
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=lambda symbol: FakeTicker()))

    client = ApiClient()
    fundamentals = client.get_fundamentals("BBAS3")
    assert fundamentals is not None
    assert fundamentals.lpa == pytest.approx(4.23)

    stmts = client.get_bank_statements("BBAS3")
    assert stmts is not None
    assert len(stmts.lucros) == 4
    assert stmts.lucros[-1] == AnnualProfit(2025, 35_000_000_000.0)
    assert stmts.patrimonio_liquido == pytest.approx(180_000_000_000.0)
    assert stmts.acoes_emitidas == pytest.approx(5_700_000_000.0)
    assert stmts.lucro_ttm == pytest.approx(36_000_000_000.0)
    assert stmts.patrimonio_recente == pytest.approx(190_000_000_000.0)
    assert stmts.data_base == "2026-06-30"
    roe, origem = calculate_roe(fundamentals, stmts)
    assert origem == "ttm_pl_recente"
    assert roe == pytest.approx((36_000_000_000.0 / 190_000_000_000.0) * 100.0)

    def broken_ticker(symbol):
        raise RuntimeError("boom")

    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=broken_ticker))
    assert client.get_bank_statements("BBAS3") is None


def test_api_client_ttm_trimestral_e_data_do_balanco():
    quarterly = {
        "Net Income": {
            "2026-06-30": 10.0,
            "2026-03-31": 20.0,
            "2025-12-31": 30.0,
            "2025-09-30": 40.0,
            "2025-06-30": 50.0,
        }
    }
    # Soma apenas os quatro trimestres mais recentes.
    assert ApiClient._ttm_profit(None, quarterly) == pytest.approx(100.0)
    assert ApiClient._ttm_profit(None, {"Net Income": {"2026-06-30": 10.0}}) is None

    balance = {
        "Total Equity Gross Minority Interest": {
            "2026-06-30": 500.0,
            "2026-03-31": 400.0,
        }
    }
    value, data_base = ApiClient._extract_latest_metric_with_date(
        balance, ("Total Equity Gross Minority Interest",)
    )
    assert value == pytest.approx(500.0)
    assert data_base == "2026-06-30"
    assert ApiClient._column_date_iso(datetime(2026, 6, 30)) == "2026-06-30"
    assert ApiClient._column_date_iso("2026-13-40") is None


def test_servico_scan_cache_falha_e_firestore(tmp_path):
    year = date.today().year
    assets = {
        "BBAS3": AssetData(
            ticker="BBAS3", empresa="Banco do Brasil S.A.", preco_atual=50.0, dividend_yield=None,
            dividendos_historicos={year - 1: 4.0}, fonte="BRAPI",
            pagamentos=(DividendPayment(date(year, 2, 1), 4.2),),
        ),
        "ITUB4": AssetData(
            ticker="ITUB4", empresa="Itaú Unibanco", preco_atual=35.0, dividend_yield=None,
            dividendos_historicos={year - 1: 2.5}, fonte="BRAPI",
            pagamentos=(DividendPayment(date(year, 2, 1), 2.8),),
        ),
    }
    fundamentals = {
        "BBAS3": Fundamentals(roe=18.5, p_vp=0.87, setor="Financial Services", industria="Banks - Regional", lpa=9.48),
        "ITUB4": Fundamentals(roe=21.4, p_vp=1.65, setor="Financial Services", industria="Banks - Regional", lpa=3.95),
    }
    statements = {
        "BBAS3": BankStatements(
            lucros=tuple(AnnualProfit(year - 4 + i, 100.0 * (1.15 ** i)) for i in range(4)),
            patrimonio_liquido=1000.0, acoes_emitidas=100.0,
        ),
        "ITUB4": BankStatements(
            lucros=tuple(AnnualProfit(year - 4 + i, 100.0 * (1.12 ** i)) for i in range(4)),
            patrimonio_liquido=1000.0, acoes_emitidas=100.0,
        ),
    }

    class FakeTickerService:
        def __init__(self):
            self.asset_calls = []

        def validate(self, ticker):
            return ticker.strip().upper()

        def get_fundamentals(self, ticker):
            return fundamentals.get(ticker)

        def get_asset(self, ticker):
            self.asset_calls.append(ticker)
            if ticker == "FALHA3":
                raise LookupError("Não encontrado")
            return assets[ticker]

        def get_price(self, ticker):
            return assets[ticker].preco_atual

        def get_bank_statements(self, ticker):
            return statements.get(ticker)

    cache_file = tmp_path / "bank_cache.json"
    asset_cache = AssetCacheRepository(str(tmp_path / "assets.sqlite"))
    fake_ticker = FakeTickerService()
    fundamentals["FALHA3"] = Fundamentals(roe=10.0, p_vp=1.0, setor="Financial Services", industria="Banks - Regional")

    service = BankScreeningService(
        ticker_service=fake_ticker,
        universe_service=BankUniverseService(),
        cache_path=str(cache_file),
        asset_cache=asset_cache,
    )
    assert service.start(["BBAS3", "ITUB4", "FALHA3"], wait=True) is True
    running, processed, total, snapshot = service.status()
    assert not running and processed == total == 3
    assert snapshot is not None
    assert snapshot.total_analisados == 2
    assert snapshot.total_falhas == 1
    assert [item.ticker for item in snapshot.itens] == ["BBAS3", "ITUB4"]

    # Roundtrip JSON cache
    reloaded = BankScreeningService(ticker_service=fake_ticker, cache_path=str(cache_file)).status()[3]
    assert reloaded == snapshot

    # Reuse asset cache on second scan
    calls_before = list(fake_ticker.asset_calls)
    assert service.start(["BBAS3", "ITUB4"], wait=True) is True
    assert fake_ticker.asset_calls == calls_before

    # Corrupted cache returns None + warning
    cache_file.write_text("{corrupted", encoding="utf-8")
    corrupt_service = BankScreeningService(ticker_service=fake_ticker, cache_path=str(cache_file))
    assert corrupt_service.status()[3] is None
    assert corrupt_service.cache_warnings

    # Concurrent scan blocked by _running lock
    with service._lock:
        service._running = True
    assert service.start(["BBAS3"]) is False
    with service._lock:
        service._running = False


def test_firestore_state_store_usa_colecao_bank_screening():
    docs = {}

    class FakeDoc:
        def __init__(self, key):
            self.key = key

        def get(self):
            payload = docs.get(self.key)
            return SimpleNamespace(exists=payload is not None, to_dict=lambda: payload)

        def set(self, data):
            docs[self.key] = data

    class FakeCollection:
        def __init__(self, name):
            self.name = name

        def document(self, doc_name):
            return FakeDoc(f"{self.name}/{doc_name}")

    fake_client = SimpleNamespace(collection=lambda name: FakeCollection(name))
    store = FirestoreStateStore(client=fake_client, collection="bank_screening")
    store.set_snapshot({"versao": 1, "atualizado_em": datetime.now(timezone.utc).isoformat()})
    assert "bank_screening/snapshot" in docs
    assert store.get_snapshot()["versao"] == 1


def test_classificacao_heuristica_e_pilot_tickers(monkeypatch, tmp_path):
    from app.core import config as config_mod
    from app.services import bank_screening_service as bss

    universe = BankUniverseService()
    cat1, warn1 = universe.classify_with_warning(
        "TEST3", "Banco Teste S.A.", Fundamentals(setor="Financial Services", industria=None)
    )
    assert cat1 == "instituicao_financeira"
    assert warn1 and "heurística" in warn1

    cat2, warn2 = universe.classify_with_warning("TEST3", "Banco Teste S.A.", None)
    assert cat2 == "instituicao_financeira"
    assert warn2 and "indisponíveis" in warn2

    assert universe.classify("GEN3", "Empresa Genérica S.A.", Fundamentals(setor="Financial Services")) is None
    assert universe.classify("CONG3", "Banco Conglomerado S.A.", Fundamentals(industria="Financial Conglomerates")) == "holding_bancaria"
    assert universe.classify("CAP3", "XPTO Capital", Fundamentals(industria="Capital Markets")) is None

    monkeypatch.setattr(
        bss,
        "settings",
        SimpleNamespace(**{
            **config_mod.settings.__dict__,
            "bank_screening_pilot_tickers": " bbas3, ITUB4 ,bbas3, ",
        }),
    )
    assert bss.pilot_bank_tickers() == ["BBAS3", "ITUB4"]

    # Falha ao gravar cache não derruba varredura e registra aviso
    service = BankScreeningService(cache_path=str(tmp_path / "cache.json"))
    monkeypatch.setattr(service, "_write_cache", lambda snap: "Não foi possível gravar o cache local.")
    snap = bss.BankScreeningSnapshot(
        atualizado_em=datetime.now(timezone.utc),
        total_candidatos=1, total_bancos=0, total_analisados=0, total_aprovados=0, total_falhas=0, itens=(),
    )
    assert service._write_cache(snap) == "Não foi possível gravar o cache local."
