from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import json
from types import SimpleNamespace
import pytest

from app.api.routes import (
    _company_screening_facets,
    _company_screening_filter,
    _company_screening_summary,
)
from app.models.company_screening import (
    AnnualFinancials,
    CompanyIndicators,
    CompanyStatements,
)
from app.models.valuation import AssetData, DividendPayment, Fundamentals
from app.repositories.asset_cache_repository import AssetCacheRepository
from app.repositories.firestore_store import FirestoreStateStore
from app.schemas.company_screening import CompanyFilters
from app.services.api_client import ApiClient
from app.services.company_metrics_cache import (
    CompanyMetricsEntry,
    FirestoreCompanyMetricsCache,
    JsonCompanyMetricsCache,
)
from app.services.company_screening_metrics import (
    CAGR_ANCHORS,
    DIVIDA_EBITDA_ANCHORS,
    MARGEM_LIQUIDA_ANCHORS,
    PESOS,
    PL_ANCHORS,
    PVP_ANCHORS,
    ROE_ANCHORS,
    ROIC_ANCHORS,
    calculate_cagr,
    calculate_company_indicators,
    calculate_debt_ebitda,
    calculate_dy,
    calculate_ev_ebitda,
    calculate_margem_ebitda,
    calculate_margem_liquida,
    calculate_p_l,
    calculate_p_vp,
    calculate_roe,
    calculate_roic,
    calculate_valor_mercado,
    classify_score,
    normalizar,
    rank_items,
    score_company,
)
from app.services.company_screening_service import CompanyScreeningService
from app.services.company_universe_service import CompanyCandidate, CompanyUniverseService

TODAY = date(2026, 6, 1)


def test_pesos_somam_um():
    assert sum(PESOS.values()) == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(-5.0, 0.0), (0.0, 0.0), (10.0, 40.0), (15.0, 65.0), (20.0, 90.0), (25.0, 100.0), (40.0, 100.0)],
)
def test_normalizar_roe(value, expected):
    assert normalizar(value, ROE_ANCHORS) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(-2.0, 0.0), (0.0, 0.0), (5.0, 40.0), (10.0, 65.0), (15.0, 90.0), (20.0, 100.0), (30.0, 100.0)],
)
def test_normalizar_roic_e_cagr(value, expected):
    assert normalizar(value, ROIC_ANCHORS) == pytest.approx(expected)
    assert normalizar(value, CAGR_ANCHORS) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.0, 0.0), (5.0, 40.0), (10.0, 65.0), (20.0, 90.0), (30.0, 100.0), (45.0, 100.0)],
)
def test_normalizar_margem_liquida(value, expected):
    assert normalizar(value, MARGEM_LIQUIDA_ANCHORS) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(-1.0, 100.0), (0.0, 100.0), (1.0, 90.0), (3.0, 65.0), (5.0, 30.0), (7.0, 0.0), (9.0, 0.0)],
)
def test_normalizar_divida_ebitda(value, expected):
    assert normalizar(value, DIVIDA_EBITDA_ANCHORS) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(2.0, 100.0), (5.0, 100.0), (10.0, 90.0), (15.0, 65.0), (20.0, 30.0), (25.0, 0.0), (35.0, 0.0)],
)
def test_normalizar_p_l(value, expected):
    assert normalizar(value, PL_ANCHORS) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.2, 100.0), (0.5, 100.0), (1.0, 90.0), (2.0, 65.0), (3.0, 30.0), (4.0, 0.0), (6.0, 0.0)],
)
def test_normalizar_p_vp(value, expected):
    assert normalizar(value, PVP_ANCHORS) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (None, "indisponivel"),
        (100.0, "excelente"),
        (90.0, "excelente"),
        (89.9, "muito_boa"),
        (80.0, "muito_boa"),
        (79.9, "boa"),
        (70.0, "boa"),
        (69.9, "regular"),
        (60.0, "regular"),
        (59.9, "fraca"),
        (0.0, "fraca"),
    ],
)
def test_classify_score_fronteiras(score, expected):
    assert classify_score(score) == expected


def test_score_limites_e_exemplo_secao_7_6():
    max_item = score_company(
        "MAXI3", "Maxi S.A.", "Bens Industriais", "Industrial", 20.0,
        CompanyIndicators(
            roe=30.0, roic=25.0, cagr_lucros=25.0, cagr_receita=15.0,
            margem_liquida=35.0, divida_liquida_ebitda=-1.0, p_l=4.0, p_vp=0.4,
            dy=8.0, valor_mercado=10e9, margem_ebitda=30.0, ev_ebitda=4.0,
            divida_liquida=-1e9, ebitda=1e9, lpa=5.0,
        ),
        "Yahoo Finance",
    )
    assert max_item.score == 100.0
    assert max_item.classificacao == "excelente"

    min_item = score_company(
        "MINI3", "Mini S.A.", "Consumo Cíclico", "Retail", 10.0,
        CompanyIndicators(
            roe=0.0, roic=0.0, cagr_lucros=0.0, cagr_receita=0.0,
            margem_liquida=0.0, divida_liquida_ebitda=8.0, p_l=30.0, p_vp=5.0,
            dy=0.0, valor_mercado=1e9, margem_ebitda=5.0, ev_ebitda=15.0,
            divida_liquida=1e9, ebitda=1e8, lpa=0.33,
        ),
        "Yahoo Finance",
    )
    assert min_item.score == 0.0
    assert min_item.classificacao == "fraca"
    assert min_item.excluida is True

    ex_item = score_company(
        "WEGE3", "WEG S.A.", "Bens Industriais", "Electrical", 52.14,
        CompanyIndicators(
            roe=22.0, roic=17.0, cagr_lucros=16.0, cagr_receita=12.4,
            margem_liquida=18.0, divida_liquida_ebitda=0.8, p_l=11.0, p_vp=2.1,
            dy=4.2, valor_mercado=52.3e9, margem_ebitda=23.1, ev_ebitda=13.8,
            divida_liquida=-1.2e9, ebitda=4.3e9, lpa=4.74,
        ),
        "BRAPI + Yahoo Finance",
    )
    # 0.25*94 + 0.25*94 + 0.20*92 + 0.10*85 + 0.10*92 + 0.05*85 + 0.05*61.5 = 90.425 -> 90.4
    assert ex_item.score == 90.4
    assert ex_item.classificacao == "excelente"
    assert ex_item.elegivel is True
    assert ex_item.aprovado is True


def test_roe_ttm_pl_recente_anual_yahoo_e_patrimonio_negativo():
    fund = Fundamentals(roe=21.5)
    assert calculate_roe(fund, None) == (21.5, "yahoo")

    # TTM / PL consolidado recente tem prioridade sobre o ROE pronto do provedor.
    stmts = CompanyStatements(
        anos=(AnnualFinancials(ano=2025, lucro_liquido=200.0, patrimonio_liquido=1000.0),),
        lucro_ttm=250.0,
        patrimonio_recente=1250.0,
        data_base="2026-09-30",
    )
    assert calculate_roe(Fundamentals(roe=21.5, lucro_liquido=250.0), stmts) == (
        pytest.approx(20.0), "ttm_pl_recente"
    )
    assert calculate_roe(None, stmts) == (pytest.approx(20.0), "ttm_pl_recente")

    annual_only = CompanyStatements(
        anos=(AnnualFinancials(ano=2025, lucro_liquido=200.0, patrimonio_liquido=1000.0),)
    )
    assert calculate_roe(None, annual_only) == (pytest.approx(20.0), "anual_pl_recente")
    assert calculate_roe(Fundamentals(roe=21.5), annual_only) == (
        pytest.approx(20.0), "anual_pl_recente"
    )

    neg_eq = CompanyStatements(anos=(AnnualFinancials(ano=2025, lucro_liquido=200.0, patrimonio_liquido=-500.0),))
    assert calculate_roe(None, neg_eq) == (None, "indisponivel")


def test_roic_ebit_imposto_sem_imposto_proxy_capital_e_financeiro():
    with_tax = CompanyStatements(anos=(
        AnnualFinancials(
            ano=2025, ebit=200.0, imposto=50.0, lucro_antes_imposto=200.0,
            divida_total=300.0, patrimonio_liquido=800.0, caixa=100.0,
        ),
    ))
    roic, origin = calculate_roic(with_tax, setor="Bens Industriais")
    # aliquota=0.25, NOPAT=150, cap=1000 -> 15%
    assert roic == pytest.approx(15.0)
    assert origin == "demonstrativo"

    no_tax = CompanyStatements(anos=(
        AnnualFinancials(ano=2025, ebit=150.0, capital_investido=1000.0),
    ))
    assert calculate_roic(no_tax, setor="Energia") == (pytest.approx(15.0), "demonstrativo")

    proxy = CompanyStatements(anos=(
        AnnualFinancials(ano=2025, lucro_liquido=120.0, capital_investido=1000.0),
    ))
    assert calculate_roic(proxy, setor="Energia") == (pytest.approx(12.0), "proxy_lucro_liquido")

    zero_cap = CompanyStatements(anos=(
        AnnualFinancials(ano=2025, ebit=100.0, capital_investido=0.0),
    ))
    assert calculate_roic(zero_cap, setor="Energia") == (None, "indisponivel")
    assert calculate_roic(with_tax, setor="Financeiro") == (None, "indisponivel")


def test_cagr_observacoes_lacuna_e_valores_nao_positivos():
    five_obs = tuple((2021 + i, 100.0 * (1.1 ** i)) for i in range(5))
    cagr5, ini5, fim5, jan5 = calculate_cagr(five_obs)
    assert cagr5 == pytest.approx(10.0)
    assert (ini5, fim5, jan5) == (2021, 2025, 4)

    four_obs = tuple((2022 + i, 100.0 * (1.2 ** i)) for i in range(4))
    cagr4, ini4, fim4, jan4 = calculate_cagr(four_obs)
    assert cagr4 == pytest.approx(20.0)
    assert (ini4, fim4, jan4) == (2022, 2025, 3)

    three_obs = ((2023, 100.0), (2024, 110.0), (2025, 121.0))
    assert calculate_cagr(three_obs) == (None, None, None, None)

    gap = ((2020, 80.0), (2022, 100.0), (2023, 110.0), (2024, 121.0), (2025, 133.1))
    cagr_gap, ini_g, fim_g, jan_g = calculate_cagr(gap)
    assert cagr_gap == pytest.approx(10.0)
    assert (ini_g, fim_g, jan_g) == (2022, 2025, 3)

    non_pos = ((2022, -10.0), (2023, 100.0), (2024, 110.0), (2025, 120.0))
    assert calculate_cagr(non_pos) == (None, None, None, None)


def test_margem_divida_pl_pvp_dy_valor_mercado_e_multiplos_modal():
    stmts = CompanyStatements(anos=(
        AnnualFinancials(
            ano=2025, receita=1000.0, lucro_liquido=200.0, ebitda=300.0,
            divida_total=100.0, caixa=400.0, patrimonio_liquido=1000.0, acoes_emitidas=100.0,
        ),
    ))
    assert calculate_margem_liquida(None, stmts) == (pytest.approx(20.0), "demonstrativo")
    assert calculate_margem_liquida(Fundamentals(margem_liquida=14.0), None) == (14.0, "yahoo")
    assert calculate_margem_liquida(None, CompanyStatements(anos=(AnnualFinancials(ano=2025, receita=0.0, lucro_liquido=10.0),))) == (None, "indisponivel")

    # Dívida líquida negativa = -300, EBITDA = 300 -> -1.0
    ratio, net_debt, ebitda, origin = calculate_debt_ebitda(None, stmts, setor="Energia")
    assert (ratio, net_debt, ebitda, origin) == (pytest.approx(-1.0), -300.0, 300.0, "demonstrativo")
    assert calculate_debt_ebitda(Fundamentals(divida_liquida=200.0, ebitda=0.0), None, setor="Energia")[0] is None
    assert calculate_debt_ebitda(Fundamentals(divida_liquida=200.0, ebitda=100.0), None, setor="Energia") == (pytest.approx(2.0), 200.0, 100.0, "yahoo")
    assert calculate_debt_ebitda(Fundamentals(divida_liquida=200.0, ebitda=100.0), stmts, setor="Financeiro") == (None, None, None, "indisponivel")

    # Valor de mercado
    assert calculate_valor_mercado(20.0, "STOCK", Fundamentals(valor_mercado=3000.0), stmts) == (3000.0, "yahoo")
    assert calculate_valor_mercado(20.0, "STOCK", None, stmts) == (2000.0, "demonstrativo")
    assert calculate_valor_mercado(20.0, "UNIT", None, stmts) == (None, "indisponivel")

    # P/L
    assert calculate_p_l(20.0, "STOCK", Fundamentals(p_l=10.0), stmts) == (10.0, None, "yahoo")
    assert calculate_p_l(20.0, "STOCK", Fundamentals(lpa=2.0), None) == (10.0, 2.0, "yahoo")
    assert calculate_p_l(20.0, "UNIT", None, stmts, valor_mercado=2400.0) == (pytest.approx(12.0), None, "demonstrativo")
    assert calculate_p_l(20.0, "STOCK", None, CompanyStatements(anos=(AnnualFinancials(ano=2025, lucro_liquido=-50.0),)))[0] is None

    # P/VP
    assert calculate_p_vp(20.0, "STOCK", Fundamentals(p_vp=1.8), stmts) == (1.8, "yahoo")
    assert calculate_p_vp(20.0, "UNIT", None, stmts, valor_mercado=2000.0) == (pytest.approx(2.0), "demonstrativo")
    assert calculate_p_vp(20.0, "STOCK", None, stmts) == (pytest.approx(2.0), "demonstrativo")
    assert calculate_p_vp(20.0, "UNIT", None, stmts) == (None, "indisponivel")

    # DY
    asset_ltm = AssetData(
        ticker="WEGE3", empresa="WEG", preco_atual=50.0, dividend_yield=None,
        dividendos_historicos={2025: 1.5},
        pagamentos=(DividendPayment(date(2026, 2, 1), 2.5),),
    )
    assert calculate_dy(asset_ltm, today=TODAY)[:2] == (pytest.approx(5.0), "ltm")
    asset_civil = AssetData(
        ticker="WEGE3", empresa="WEG", preco_atual=50.0, dividend_yield=None,
        dividendos_historicos={2025: 2.0}, pagamentos=None,
    )
    assert calculate_dy(asset_civil, today=TODAY)[:2] == (pytest.approx(4.0), "ultimo_ano_civil")
    asset_zero = AssetData(
        ticker="WEGE3", empresa="WEG", preco_atual=50.0, dividend_yield=None,
        dividendos_historicos={2024: 1.0}, pagamentos=None,
    )
    assert calculate_dy(asset_zero, today=TODAY)[:2] == (0.0, "sem_dividendos")
    asset_none = AssetData(
        ticker="WEGE3", empresa="WEG", preco_atual=50.0, dividend_yield=None,
        dividendos_historicos={}, pagamentos=None,
    )
    assert calculate_dy(asset_none, today=TODAY)[:2] == (None, "indisponivel")

    # Margem EBITDA e EV/EBITDA
    assert calculate_margem_ebitda(None, stmts) == pytest.approx(30.0)
    assert calculate_ev_ebitda(None, 2000.0, -300.0, 300.0) == pytest.approx((2000.0 - 300.0) / 300.0)


def test_elegibilidade_exclusao_ranking_filtros_resumo_e_facetas():
    approved = score_company(
        "WEGE3", "WEG S.A.", "Bens Industriais", "Electrical", 50.0,
        CompanyIndicators(
            roe=22.0, roic=18.0, cagr_lucros=16.0, cagr_receita=12.0,
            margem_liquida=18.0, divida_liquida_ebitda=0.5, p_l=12.0, p_vp=2.5,
            dy=3.0, valor_mercado=50e9, margem_ebitda=22.0, ev_ebitda=10.0,
            divida_liquida=-1e9, ebitda=4e9, lpa=4.16,
        ),
        "Yahoo Finance",
    )
    assert approved.elegivel is True
    assert approved.aprovado is True
    assert approved.excluida is False

    ineligible = score_company(
        "LREN3", "Lojas Renner", "Consumo Cíclico", "Apparel", 15.0,
        CompanyIndicators(
            roe=12.0, roic=8.0, cagr_lucros=7.0, cagr_receita=5.0,
            margem_liquida=6.0, divida_liquida_ebitda=3.5, p_l=18.0, p_vp=1.8,
            dy=4.0, valor_mercado=15e9, margem_ebitda=12.0, ev_ebitda=8.0,
            divida_liquida=2e9, ebitda=1e9, lpa=0.83,
        ),
        "Yahoo Finance",
    )
    assert ineligible.elegivel is False
    assert ineligible.aprovado is False
    assert any("ROE" in m for m in ineligible.motivos)
    assert any("ROIC" in m for m in ineligible.motivos)
    assert any("CAGR" in m for m in ineligible.motivos)
    assert any("Margem" in m for m in ineligible.motivos)
    assert any("Dívida" in m for m in ineligible.motivos)
    assert any("P/L" in m for m in ineligible.motivos)

    excluded = score_company(
        "MGLU3", "Magazine Luiza", "Consumo Cíclico", "Retail", 8.0,
        CompanyIndicators(
            roe=-5.0, roic=-2.0, cagr_lucros=None, cagr_receita=None,
            margem_liquida=-1.0, divida_liquida_ebitda=4.0, p_l=None, p_vp=1.2,
            dy=0.0, valor_mercado=5e9, margem_ebitda=4.0, ev_ebitda=9.0,
            divida_liquida=1e9, ebitda=2.5e8, lpa=-0.5,
        ),
        "Yahoo Finance",
        fundamentos=Fundamentals(p_l=-10.0, lucro_liquido=-100.0),
    )
    assert excluded.excluida is True
    assert len(excluded.motivos_exclusao) >= 3

    # Desempate: score igual -> ROIC desc -> ROE desc -> ticker asc
    tie_a = score_company(
        "BBBB3", "B", "Energia", "Oil", 10.0,
        CompanyIndicators(
            roe=20.0, roic=15.0, cagr_lucros=12.0, cagr_receita=10.0,
            margem_liquida=15.0, divida_liquida_ebitda=1.0, p_l=10.0, p_vp=1.5,
            dy=5.0, valor_mercado=1e9, margem_ebitda=20.0, ev_ebitda=6.0,
            divida_liquida=1e8, ebitda=1e8, lpa=1.0,
        ),
        "Yahoo Finance",
    )
    tie_b = score_company(
        "AAAA3", "A", "Energia", "Oil", 10.0,
        CompanyIndicators(
            roe=20.0, roic=15.0, cagr_lucros=12.0, cagr_receita=10.0,
            margem_liquida=15.0, divida_liquida_ebitda=1.0, p_l=10.0, p_vp=1.5,
            dy=5.0, valor_mercado=1e9, margem_ebitda=20.0, ev_ebitda=6.0,
            divida_liquida=1e8, ebitda=1e8, lpa=1.0,
        ),
        "Yahoo Finance",
    )
    ranked = rank_items([excluded, tie_a, tie_b, approved])
    assert [i.ticker for i in ranked] == ["WEGE3", "AAAA3", "BBBB3", "MGLU3"]

    default_filtered = _company_screening_filter(ranked, CompanyFilters())
    assert [i.ticker for i in default_filtered] == ["WEGE3", "AAAA3", "BBBB3"]

    with_rejected = _company_screening_filter(ranked, CompanyFilters(incluir_reprovadas=True))
    assert "MGLU3" in [i.ticker for i in with_rejected]

    by_sector = _company_screening_filter(ranked, CompanyFilters(setor="bens industriais"))
    assert [i.ticker for i in by_sector] == ["WEGE3"]

    snapshot_mock = SimpleNamespace(
        total_analisados=4, total_aprovados=3, media_score=85.2, itens=tuple(ranked),
    )
    summary = _company_screening_summary(snapshot_mock, default_filtered)
    assert summary.melhor_score.ticker == "WEGE3"
    assert summary.media_score == 85.2
    facets = _company_screening_facets(snapshot_mock)
    assert facets.setores == ["Bens Industriais", "Consumo Cíclico", "Energia"]


def test_universo_filtros_classes_e_overrides(tmp_path):
    catalog = tmp_path / "ativos.json"
    catalog.write_text(json.dumps([
        {"ticker": "PETR3", "company": "Petrobras ON", "type": "STOCK"},
        {"ticker": "PETR4", "company": "Petrobras PN", "type": "STOCK"},
        {"ticker": "PETR4F", "company": "Petrobras Frac", "type": "STOCK"},
        {"ticker": "ITUB3", "company": "Itaú ON", "type": "STOCK"},
        {"ticker": "ITUB4", "company": "Itaú PN", "type": "STOCK"},
        {"ticker": "SANB3", "company": "Santander ON", "type": "STOCK"},
        {"ticker": "SANB4", "company": "Santander PN", "type": "STOCK"},
        {"ticker": "SANB11", "company": "Santander Unit", "type": "UNIT"},
        {"ticker": "IVVB11", "company": "ETF SP500", "type": "ETF"},
        {"ticker": "HGLG11", "company": "FII Log", "type": "FII"},
        {"ticker": "AAPL34", "company": "Apple BDR", "type": "BDR"},
        {"ticker": "FIDC1", "company": "FIDC X", "type": "FIDC"},
        {"ticker": "XYZ3", "company": "Excluida S.A.", "type": "STOCK"},
    ]), encoding="utf-8")
    overrides = tmp_path / "universo.json"
    overrides.write_text(json.dumps({
        "versao": 1,
        "incluir": [{"ticker": "ITUB4"}],
        "excluir": [{"ticker": "XYZ3"}],
        "preferidos": {"PETR": "PETR4", "ITUB": "ITUB4", "SANB": "SANB11"},
        "setor_override": {"ITUB4": "Financeiro"},
        "segmento_override": {"ITUB4": "Bancos"},
    }), encoding="utf-8")

    universe = CompanyUniverseService(catalog_path=catalog, universe_path=overrides)
    tickers = [t for t, _ in universe.candidates()]
    assert "PETR4F" not in tickers
    assert "IVVB11" not in tickers
    assert "HGLG11" not in tickers
    assert "AAPL34" not in tickers
    assert "FIDC1" not in tickers
    assert "XYZ3" not in tickers

    selected = universe.select([
        CompanyCandidate(ticker=t, empresa=c, tipo=universe.asset_type(t))
        for t, c in universe.candidates()
    ])
    selected_map = {item.ticker: item for item in selected}
    assert set(selected_map.keys()) == {"PETR4", "ITUB4", "SANB11"}
    assert selected_map["PETR4"].classes_ignoradas == ("PETR3",)
    assert selected_map["SANB11"].classes_ignoradas == ("SANB3", "SANB4")
    assert universe.setor("ITUB4", "Industrials") == "Financeiro"
    assert universe.segmento("ITUB4", "Banks") == "Bancos"
    assert universe.setor("PETR4", "Energy") == "Energia"
    assert universe.setor("PETR4", None) == "Não classificado"

    bad_overrides = tmp_path / "bad.json"
    bad_overrides.write_text("{invalido", encoding="utf-8")
    tolerant = CompanyUniverseService(catalog_path=catalog, universe_path=bad_overrides)
    assert len(tolerant.candidates()) > 0
    assert any("inválido" in w for w in tolerant.warnings)


def test_metrics_cache_json_e_firestore(tmp_path):
    cache = JsonCompanyMetricsCache(path=tmp_path / "metrics.json", ttl_hours=24)
    entry = CompanyMetricsEntry(
        coletado_em=datetime.now(timezone.utc),
        fundamentos=Fundamentals(roe=20.0, p_l=10.0),
        statements=CompanyStatements(anos=(AnnualFinancials(ano=2025, receita=100.0, lucro_liquido=20.0),)),
    )
    cache.set("WEGE3", entry)
    loaded = cache.get("WEGE3")
    assert loaded is not None
    assert loaded.fundamentos.roe == 20.0
    assert loaded.statements.anos[0].ano == 2025

    expired = CompanyMetricsEntry(
        coletado_em=datetime.now(timezone.utc) - timedelta(hours=25),
        fundamentos=Fundamentals(roe=10.0),
        statements=None,
    )
    cache.set("EXPD3", expired)
    assert cache.get("EXPD3") is None

    (tmp_path / "corrupt.json").write_text("{broken", encoding="utf-8")
    corrupt_cache = JsonCompanyMetricsCache(path=tmp_path / "corrupt.json")
    assert corrupt_cache.get("WEGE3") is None
    assert corrupt_cache.warnings

    # Firestore fake client
    docs = {}

    class FakeSnap:
        def __init__(self, data):
            self.exists = data is not None
            self._data = data

        def to_dict(self):
            return self._data

    class FakeDoc:
        def __init__(self, name):
            self.name = name

        def get(self):
            return FakeSnap(docs.get(self.name))

        def set(self, data):
            docs[self.name] = data

    class FakeCollection:
        def document(self, name):
            return FakeDoc(name)

    class FakeClient:
        def collection(self, name):
            return FakeCollection()

    fs_cache = FirestoreCompanyMetricsCache(client=FakeClient(), ttl_hours=24)
    fs_cache.set("WEGE3", entry)
    assert fs_cache.get("WEGE3").fundamentos.roe == 20.0


def test_servico_scan_cache_roundtrip_corrupcao_lock_e_firestore(tmp_path, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(
        "app.services.company_screening_service.settings",
        replace(settings, company_screening_workers=2),
    )
    catalog = tmp_path / "ativos.json"
    catalog.write_text(json.dumps([
        {"ticker": "WEGE3", "company": "WEG S.A.", "type": "STOCK"},
        {"ticker": "FAIL3", "company": "Fail S.A.", "type": "STOCK"},
    ]), encoding="utf-8")
    universe = CompanyUniverseService(catalog_path=catalog, universe_path=tmp_path / "missing.json")
    metrics_cache = JsonCompanyMetricsCache(path=tmp_path / "metrics.json", ttl_hours=24)
    asset_cache = AssetCacheRepository(str(tmp_path / "assets.sqlite"))

    stmts = CompanyStatements(anos=(
        AnnualFinancials(ano=2022, receita=100.0, lucro_liquido=15.0, ebit=20.0, ebitda=25.0, divida_total=10.0, caixa=20.0, patrimonio_liquido=100.0, capital_investido=90.0),
        AnnualFinancials(ano=2023, receita=110.0, lucro_liquido=17.0, ebit=22.0, ebitda=28.0, divida_total=10.0, caixa=25.0, patrimonio_liquido=110.0, capital_investido=95.0),
        AnnualFinancials(ano=2024, receita=121.0, lucro_liquido=19.5, ebit=25.0, ebitda=31.0, divida_total=10.0, caixa=30.0, patrimonio_liquido=120.0, capital_investido=100.0),
        AnnualFinancials(ano=2025, receita=133.1, lucro_liquido=22.5, ebit=28.0, ebitda=35.0, divida_total=10.0, caixa=35.0, patrimonio_liquido=130.0, capital_investido=105.0),
    ))
    calls = {"stmt": 0}

    class FakeTickerService:
        def validate(self, t):
            return t.strip().upper()

        def get_fundamentals(self, t):
            if t == "WEGE3":
                return Fundamentals(roe=22.0, p_l=12.0, p_vp=2.5, setor="Industrials", industria="Electrical", valor_mercado=50e9)
            return Fundamentals(roe=10.0)

        def get_asset(self, t):
            if t == "FAIL3":
                raise LookupError("Ativo não encontrado.")
            return AssetData(
                ticker=t, empresa="WEG S.A.", preco_atual=50.0, dividend_yield=None,
                dividendos_historicos={2025: 2.0}, fonte="BRAPI",
                pagamentos=(DividendPayment(date(2026, 3, 1), 2.0),),
            )

        def get_price(self, t):
            return 50.0

        def get_company_statements(self, t):
            calls["stmt"] += 1
            return stmts

    cache_file = tmp_path / "snapshot.json"
    service = CompanyScreeningService(
        ticker_service=FakeTickerService(),
        universe_service=universe,
        cache_path=str(cache_file),
        metrics_cache=metrics_cache,
        asset_cache=asset_cache,
    )
    assert service.start(wait=True, escopo="universo", forcar=True) is True
    running, processed, total, snapshot = service.status()
    assert running is False
    assert snapshot is not None
    assert snapshot.total_analisados == 1
    assert snapshot.total_falhas == 1
    assert snapshot.itens[0].ticker == "WEGE3"
    assert snapshot.itens[0].aprovado is True
    assert calls["stmt"] == 1

    # Nova instância lê snapshot do disco (roundtrip)
    reloaded = CompanyScreeningService(
        ticker_service=FakeTickerService(),
        universe_service=universe,
        cache_path=str(cache_file),
        metrics_cache=metrics_cache,
        asset_cache=asset_cache,
    )
    _, _, _, loaded_snap = reloaded.status()
    assert loaded_snap is not None
    assert loaded_snap.itens[0].ticker == "WEGE3"

    # Reuso do cache de métricas quando forcar=False
    assert reloaded.start(wait=True, escopo="universo", forcar=False) is True
    assert calls["stmt"] == 1
    # forcar=True recoleta
    assert reloaded.start(wait=True, escopo="universo", forcar=True) is True
    assert calls["stmt"] == 2

    # Snapshot corrompido retorna None + aviso
    cache_file.write_text("{corrupt", encoding="utf-8")
    corrupt_svc = CompanyScreeningService(cache_path=str(cache_file), universe_service=universe)
    assert corrupt_svc.status()[3] is None
    assert corrupt_svc.cache_warnings

    # Lock impede varredura concorrente
    with service._lock:
        service._running = True
    assert service.start() is False
    with service._lock:
        service._running = False

    # FirestoreStateStore com coleção empresas_screening
    fs_docs = {}

    class FakeFsSnap:
        def __init__(self, d):
            self.exists = d is not None
            self._d = d

        def to_dict(self):
            return self._d

    class FakeFsDoc:
        def __init__(self, name):
            self.name = name

        def get(self):
            return FakeFsSnap(fs_docs.get(self.name))

        def set(self, data):
            fs_docs[self.name] = data

    class FakeFsClient:
        def collection(self, name):
            assert name.endswith("empresas_screening")
            return SimpleNamespace(document=lambda n: FakeFsDoc(n))

    store = FirestoreStateStore(client=FakeFsClient(), collection="empresas_screening")
    fs_svc = CompanyScreeningService(
        ticker_service=FakeTickerService(),
        universe_service=universe,
        metrics_cache=metrics_cache,
        asset_cache=asset_cache,
        state_store=store,
    )
    assert fs_svc.start(tickers=["WEGE3"], wait=True, escopo="piloto") is True
    assert "snapshot" in fs_docs
    assert fs_svc.status()[3].itens[0].ticker == "WEGE3"


def test_api_client_get_company_statements_e_fundamentals_estendido(monkeypatch):
    client = ApiClient()

    fake_stock = SimpleNamespace(
        info={
            "returnOnEquity": 0.22,
            "priceToBook": 3.5,
            "trailingPE": 18.0,
            "marketCap": 50_000_000_000.0,
            "profitMargins": 0.16,
            "ebitdaMargins": 0.21,
            "enterpriseToEbitda": 14.0,
            "totalRevenue": 30_000_000_000.0,
            "netIncomeToCommon": 4_800_000_000.0,
            "sharesOutstanding": 4_000_000_000.0,
            "sector": "Industrials",
            "industry": "Electrical Equipment & Parts",
            "trailingEps": 2.5,
            "totalDebt": 2_000_000_000.0,
            "totalCash": 3_000_000_000.0,
            "ebitda": 6_300_000_000.0,
            "averageVolume": 5_000_000.0,
            "currentPrice": 45.0,
        },
        income_stmt={
            "Total Revenue": {"2025-12-31": 1000.0, "2024-12-31": 900.0},
            "Net Income": {"2025-12-31": 200.0, "2024-12-31": 150.0},
            "EBIT": {"2025-12-31": 260.0},
            "Pretax Income": {"2025-12-31": 250.0},
            "Tax Provision": {"2025-12-31": 50.0},
        },
        balance_sheet={
            "Total Debt": {"2025-12-31": 100.0},
            "Cash And Cash Equivalents": {"2025-12-31": 150.0},
            "Stockholders Equity": {"2025-12-31": 800.0},
            "Ordinary Shares Number": {"2025-12-31": 500.0},
            "Invested Capital": {"2025-12-31": 750.0},
        },
        cashflow={
            "Depreciation And Amortization": {"2025-12-31": 40.0},
        },
    )

    import sys
    fake_yf = SimpleNamespace(Ticker=lambda symbol: fake_stock)
    monkeypatch.setitem(sys.modules, "yfinance", fake_yf)

    fund = client.get_fundamentals("WEGE3")
    assert fund is not None
    assert fund.p_l == 18.0
    assert fund.valor_mercado == 50_000_000_000.0
    assert fund.margem_liquida == pytest.approx(16.0)
    assert fund.margem_ebitda == pytest.approx(21.0)
    assert fund.ev_ebitda == 14.0
    assert fund.receita == 30_000_000_000.0
    assert fund.lucro_liquido == 4_800_000_000.0
    assert fund.acoes_emitidas == 4_000_000_000.0

    stmts = client.get_company_statements("WEGE3")
    assert stmts is not None
    assert len(stmts.anos) == 2
    assert stmts.anos[1].ano == 2025
    assert stmts.anos[1].receita == 1000.0
    assert stmts.anos[1].capital_investido == 750.0
    assert stmts.anos[1].depreciacao_amortizacao == 40.0
