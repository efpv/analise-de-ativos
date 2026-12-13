from datetime import date
from math import isfinite

from app.core.config import settings
from app.models.company_screening import (
    AnnualFinancials,
    CompanyIndicators,
    CompanyScreeningItem,
    CompanyStatements,
    DyOrigin,
    IndicatorStatus,
    Origin,
    ScoreClass,
)
from app.models.valuation import AssetData, Fundamentals

PESOS: dict[str, float] = {
    "roe": 0.25,
    "roic": 0.25,
    "cagr_lucros": 0.20,
    "margem_liquida": 0.10,
    "divida_liquida_ebitda": 0.10,
    "p_l": 0.05,
    "p_vp": 0.05,
}

ROE_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (10.0, 40.0),
    (15.0, 65.0),
    (20.0, 90.0),
    (25.0, 100.0),
)
ROIC_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (5.0, 40.0),
    (10.0, 65.0),
    (15.0, 90.0),
    (20.0, 100.0),
)
CAGR_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (5.0, 40.0),
    (10.0, 65.0),
    (15.0, 90.0),
    (20.0, 100.0),
)
MARGEM_LIQUIDA_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (5.0, 40.0),
    (10.0, 65.0),
    (20.0, 90.0),
    (30.0, 100.0),
)
DIVIDA_EBITDA_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.0, 100.0),
    (1.0, 90.0),
    (3.0, 65.0),
    (5.0, 30.0),
    (7.0, 0.0),
)
PL_ANCHORS: tuple[tuple[float, float], ...] = (
    (5.0, 100.0),
    (10.0, 90.0),
    (15.0, 65.0),
    (20.0, 30.0),
    (25.0, 0.0),
)
PVP_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.5, 100.0),
    (1.0, 90.0),
    (2.0, 65.0),
    (3.0, 30.0),
    (4.0, 0.0),
)


def _fmt_pt(value: float, decimals: int = 1) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")


def pilot_company_tickers() -> list[str]:
    seen: list[str] = []
    for raw in settings.company_screening_pilot_tickers.split(","):
        ticker = raw.strip().upper()
        if ticker and ticker not in seen:
            seen.append(ticker)
    return seen


def normalizar(valor: float, ancoras: tuple[tuple[float, float], ...]) -> float:
    if valor <= ancoras[0][0]:
        return ancoras[0][1]
    if valor >= ancoras[-1][0]:
        return ancoras[-1][1]
    for (x0, y0), (x1, y1) in zip(ancoras, ancoras[1:]):
        if x0 <= valor <= x1:
            if x1 == x0:
                return y1
            t = (valor - x0) / (x1 - x0)
            return y0 + t * (y1 - y0)
    return ancoras[-1][1]


def classify_score(score: float | None) -> ScoreClass:
    if score is None:
        return "indisponivel"
    if score >= 90.0:
        return "excelente"
    if score >= 80.0:
        return "muito_boa"
    if score >= 70.0:
        return "boa"
    if score >= 60.0:
        return "regular"
    return "fraca"


def status_roe(value: float | None) -> IndicatorStatus:
    if value is None:
        return "indisponivel"
    if value >= 20.0:
        return "excelente"
    if value >= 15.0:
        return "bom"
    if value >= 10.0:
        return "regular"
    return "ruim"


def status_roic(value: float | None) -> IndicatorStatus:
    if value is None:
        return "indisponivel"
    if value >= 15.0:
        return "excelente"
    if value >= 10.0:
        return "bom"
    if value >= 5.0:
        return "regular"
    return "ruim"


def status_cagr(value: float | None) -> IndicatorStatus:
    if value is None:
        return "indisponivel"
    if value >= 15.0:
        return "excelente"
    if value >= 10.0:
        return "bom"
    if value >= 5.0:
        return "regular"
    return "ruim"


def status_margem(value: float | None) -> IndicatorStatus:
    if value is None:
        return "indisponivel"
    if value >= 20.0:
        return "excelente"
    if value >= 10.0:
        return "bom"
    if value >= 5.0:
        return "regular"
    return "ruim"


def status_divida(value: float | None) -> IndicatorStatus:
    if value is None:
        return "indisponivel"
    if value < 1.0:
        return "excelente"
    if value < 3.0:
        return "bom"
    if value <= 5.0:
        return "regular"
    return "ruim"


def status_p_l(value: float | None) -> IndicatorStatus:
    if value is None or value <= 0:
        return "indisponivel"
    if value < 10.0:
        return "excelente"
    if value < 15.0:
        return "bom"
    if value <= 20.0:
        return "regular"
    return "ruim"


def status_p_vp(value: float | None) -> IndicatorStatus:
    if value is None or value <= 0:
        return "indisponivel"
    if value < 1.0:
        return "excelente"
    if value < 2.0:
        return "bom"
    if value <= 3.0:
        return "regular"
    return "ruim"


def status_dy(value: float | None) -> IndicatorStatus:
    if value is None:
        return "indisponivel"
    if value >= 8.0:
        return "excelente"
    if value >= 6.0:
        return "bom"
    if value >= 3.0:
        return "regular"
    return "ruim"


def calculate_cagr(
    values: tuple[tuple[int, float], ...],
) -> tuple[float | None, int | None, int | None, int | None]:
    """CAGR = ((valor_final / valor_inicial) ** (1 / anos) - 1) * 100.

    Usa até 5 exercícios, a maior sequência consecutiva terminando no mais recente,
    mínimo de 4 observações e valores inicial/final positivos.
    """
    valid: dict[int, float] = {}
    for year, amount in values:
        if isfinite(amount):
            valid[year] = amount
    if not valid:
        return None, None, None, None

    recent = sorted(valid.items())[-5:]
    consecutive = [recent[-1]]
    for year, amount in reversed(recent[:-1]):
        if year == consecutive[-1][0] - 1:
            consecutive.append((year, amount))
        else:
            break
    consecutive.reverse()

    if len(consecutive) < 4:
        return None, None, None, None

    ano_inicial, valor_inicial = consecutive[0]
    ano_final, valor_final = consecutive[-1]
    if valor_inicial <= 0 or valor_final <= 0:
        return None, None, None, None

    janela = ano_final - ano_inicial
    if janela <= 0:
        return None, None, None, None

    cagr = ((valor_final / valor_inicial) ** (1.0 / janela) - 1.0) * 100.0
    if not isfinite(cagr):
        return None, None, None, None
    return cagr, ano_inicial, ano_final, janela


def calculate_dy(
    asset: AssetData, today: date | None = None
) -> tuple[float | None, DyOrigin, tuple[str, ...]]:
    """Dividend Yield = proventos de 12 meses / preço atual, em %.

    Ordem de prioridade:
    1. proventos datados por data ex (`eventos_dividendos`), base comparável aos
       provedores de mercado;
    2. pagamentos datados (`pagamentos`), quando não há série por data ex;
    3. total do último ano civil encerrado (`dividendos_historicos`);
    4. zero ou indisponível.

    A janela é sempre `(hoje - 1 ano, hoje]`; eventos futuros nunca entram.
    """
    today = today or date.today()
    if not isfinite(asset.preco_atual) or asset.preco_atual <= 0:
        return None, "indisponivel", ()

    try:
        cutoff = today.replace(year=today.year - 1)
    except ValueError:
        cutoff = today.replace(year=today.year - 1, day=28)

    ltm_warnings = tuple(
        warning
        for warning in asset.avisos
        if "LTM" in warning or "ex-dividendo" in warning.lower() or "incompleto" in warning.lower()
    )

    # A série por data ex é a base comparável ao conceito de "últimos 12 meses"
    # usado por Status Invest/Investidor10. Ela tem prioridade sobre as datas de
    # pagamento porque um provento pago dentro da janela pode ter data ex fora dela.
    if asset.eventos_dividendos:
        ltm_events = [
            item.valor
            for item in asset.eventos_dividendos
            if cutoff < item.data <= today and isfinite(item.valor) and item.valor >= 0
        ]
        if ltm_events:
            return (sum(ltm_events) / asset.preco_atual) * 100.0, "ltm", ltm_warnings

    if asset.pagamentos is not None:
        ltm_payments = [
            item.valor
            for item in asset.pagamentos
            if cutoff < item.data <= today and isfinite(item.valor) and item.valor >= 0
        ]
        if ltm_payments:
            return (sum(ltm_payments) / asset.preco_atual) * 100.0, "ltm", ltm_warnings

    last_closed_year = today.year - 1
    if asset.dividendos_historicos:
        last_year_div = asset.dividendos_historicos.get(last_closed_year, 0.0)
        if isfinite(last_year_div) and last_year_div > 0:
            return (last_year_div / asset.preco_atual) * 100.0, "ultimo_ano_civil", ()
        return 0.0, "sem_dividendos", ()

    if asset.pagamentos is not None:
        return 0.0, "sem_dividendos", ltm_warnings

    return None, "indisponivel", ()


def _sorted_years(statements: CompanyStatements | None) -> list[AnnualFinancials]:
    if not statements or not statements.anos:
        return []
    return sorted(statements.anos, key=lambda entry: entry.ano, reverse=True)


def _is_financial_sector(setor: str, fundamentos: Fundamentals | None) -> bool:
    if setor.strip().casefold() == "financeiro":
        return True
    if fundamentos and fundamentos.setor and fundamentos.setor.strip() == "Financial Services":
        return True
    return False


def calculate_roe(
    fundamentos: Fundamentals | None,
    statements: CompanyStatements | None,
) -> tuple[float | None, Origin]:
    """ROE = 100 × (lucro líquido dos últimos 12 meses atribuível aos acionistas)
    ÷ (patrimônio líquido total consolidado do balanço mais recente).

    A aplicação calcula o indicador a partir dos dados brutos. O lucro TTM vem
    do provedor (``netIncomeToCommon``) e o patrimônio, do balanço trimestral
    mais recente (incluindo participação de não controladores). Se faltar um
    dos dois, usa o último exercício anual sobre o patrimônio do mesmo balanço.
    O ROE pronto do Yahoo só é usado como último recurso.
    """
    recent_equity = (
        statements.patrimonio_recente
        if statements and statements.patrimonio_recente is not None
        else None
    )
    ttm_profit: float | None = None
    if fundamentos and fundamentos.lucro_liquido is not None:
        ttm_profit = fundamentos.lucro_liquido
    elif statements is not None:
        ttm_profit = statements.lucro_ttm

    if (
        ttm_profit is not None
        and isfinite(ttm_profit)
        and recent_equity is not None
        and isfinite(recent_equity)
        and recent_equity > 0
    ):
        roe = (ttm_profit / recent_equity) * 100.0
        if isfinite(roe):
            return roe, "ttm_pl_recente"

    for entry in _sorted_years(statements):
        equity = entry.patrimonio_liquido
        if (
            entry.lucro_liquido is not None
            and isfinite(entry.lucro_liquido)
            and entry.lucro_liquido > 0
            and equity is not None
            and isfinite(equity)
            and equity > 0
        ):
            roe = (entry.lucro_liquido / equity) * 100.0
            if isfinite(roe):
                return roe, "anual_pl_recente"

    if fundamentos and fundamentos.roe is not None and isfinite(fundamentos.roe):
        return fundamentos.roe, "yahoo"
    return None, "indisponivel"


def calculate_roic(
    statements: CompanyStatements | None,
    setor: str = "",
    fundamentos: Fundamentals | None = None,
) -> tuple[float | None, Origin]:
    if _is_financial_sector(setor, fundamentos):
        return None, "indisponivel"
    for entry in _sorted_years(statements):
        cap: float | None = None
        if entry.capital_investido is not None and isfinite(entry.capital_investido):
            cap = entry.capital_investido
        elif (
            entry.divida_total is not None
            and isfinite(entry.divida_total)
            and entry.patrimonio_liquido is not None
            and isfinite(entry.patrimonio_liquido)
            and entry.caixa is not None
            and isfinite(entry.caixa)
        ):
            cap = entry.divida_total + entry.patrimonio_liquido - entry.caixa

        if cap is None:
            continue

        nopat: float | None = None
        origin: Origin = "indisponivel"
        if entry.ebit is not None and isfinite(entry.ebit):
            aliquota = 0.0
            if (
                entry.imposto is not None
                and isfinite(entry.imposto)
                and entry.lucro_antes_imposto is not None
                and isfinite(entry.lucro_antes_imposto)
                and entry.lucro_antes_imposto > 0
            ):
                aliquota = min(max(entry.imposto / entry.lucro_antes_imposto, 0.0), 0.5)
            nopat = entry.ebit * (1.0 - aliquota)
            origin = "demonstrativo"
        elif entry.lucro_liquido is not None and isfinite(entry.lucro_liquido):
            nopat = entry.lucro_liquido
            origin = "proxy_lucro_liquido"

        if nopat is None:
            continue
        if cap <= 0 or not isfinite(cap):
            return None, "indisponivel"
        roic = (nopat / cap) * 100.0
        if isfinite(roic):
            return roic, origin
    return None, "indisponivel"


def calculate_margem_liquida(
    fundamentos: Fundamentals | None,
    statements: CompanyStatements | None,
) -> tuple[float | None, Origin]:
    for entry in _sorted_years(statements):
        if entry.receita is not None and isfinite(entry.receita):
            if entry.receita <= 0:
                return None, "indisponivel"
            if entry.lucro_liquido is not None and isfinite(entry.lucro_liquido):
                margem = (entry.lucro_liquido / entry.receita) * 100.0
                if isfinite(margem):
                    return margem, "demonstrativo"
    if (
        fundamentos
        and fundamentos.margem_liquida is not None
        and isfinite(fundamentos.margem_liquida)
        and (fundamentos.receita is None or fundamentos.receita > 0)
    ):
        return fundamentos.margem_liquida, "yahoo"
    return None, "indisponivel"


def _entry_ebitda(entry: AnnualFinancials) -> float | None:
    if entry.ebitda is not None and isfinite(entry.ebitda):
        return entry.ebitda
    if (
        entry.ebit is not None
        and isfinite(entry.ebit)
        and entry.depreciacao_amortizacao is not None
        and isfinite(entry.depreciacao_amortizacao)
    ):
        return entry.ebit + entry.depreciacao_amortizacao
    return None


def calculate_debt_ebitda(
    fundamentos: Fundamentals | None,
    statements: CompanyStatements | None,
    setor: str = "",
) -> tuple[float | None, float | None, float | None, Origin]:
    if _is_financial_sector(setor, fundamentos):
        return None, None, None, "indisponivel"

    fallback_net_debt: float | None = None
    fallback_ebitda: float | None = None
    for entry in _sorted_years(statements):
        net_debt = (
            entry.divida_total - entry.caixa
            if entry.divida_total is not None
            and isfinite(entry.divida_total)
            and entry.caixa is not None
            and isfinite(entry.caixa)
            else None
        )
        ebitda = _entry_ebitda(entry)
        if fallback_net_debt is None and net_debt is not None:
            fallback_net_debt = net_debt
        if fallback_ebitda is None and ebitda is not None:
            fallback_ebitda = ebitda
        if net_debt is not None and ebitda is not None:
            if ebitda <= 0:
                return None, net_debt, ebitda, "indisponivel"
            ratio = net_debt / ebitda
            if isfinite(ratio):
                return ratio, net_debt, ebitda, "demonstrativo"

    if fundamentos:
        net_debt = (
            fundamentos.divida_liquida
            if fundamentos.divida_liquida is not None and isfinite(fundamentos.divida_liquida)
            else fallback_net_debt
        )
        ebitda = (
            fundamentos.ebitda
            if fundamentos.ebitda is not None and isfinite(fundamentos.ebitda)
            else fallback_ebitda
        )
        if net_debt is not None and ebitda is not None and ebitda > 0:
            ratio = net_debt / ebitda
            if isfinite(ratio):
                return ratio, net_debt, ebitda, "yahoo"
        return None, net_debt, ebitda, "indisponivel"

    return None, fallback_net_debt, fallback_ebitda, "indisponivel"


def _latest_value(statements: CompanyStatements | None, attr: str) -> float | None:
    for entry in _sorted_years(statements):
        value = getattr(entry, attr)
        if value is not None and isfinite(value):
            return value
    return None


def calculate_valor_mercado(
    preco_atual: float,
    asset_type: str,
    fundamentos: Fundamentals | None,
    statements: CompanyStatements | None,
) -> tuple[float | None, Origin]:
    if (
        fundamentos
        and fundamentos.valor_mercado is not None
        and isfinite(fundamentos.valor_mercado)
        and fundamentos.valor_mercado > 0
    ):
        return fundamentos.valor_mercado, "yahoo"
    if asset_type == "STOCK" and isfinite(preco_atual) and preco_atual > 0:
        shares_stmt = _latest_value(statements, "acoes_emitidas")
        if shares_stmt is not None and shares_stmt > 0:
            return preco_atual * shares_stmt, "demonstrativo"
        if (
            fundamentos
            and fundamentos.acoes_emitidas is not None
            and isfinite(fundamentos.acoes_emitidas)
            and fundamentos.acoes_emitidas > 0
        ):
            return preco_atual * fundamentos.acoes_emitidas, "yahoo"
    return None, "indisponivel"


def calculate_p_l(
    preco_atual: float,
    asset_type: str,
    fundamentos: Fundamentals | None,
    statements: CompanyStatements | None,
    valor_mercado: float | None = None,
) -> tuple[float | None, float | None, Origin]:
    lpa = (
        fundamentos.lpa
        if fundamentos and fundamentos.lpa is not None and isfinite(fundamentos.lpa)
        else None
    )
    if (
        fundamentos
        and fundamentos.p_l is not None
        and isfinite(fundamentos.p_l)
        and fundamentos.p_l > 0
    ):
        return fundamentos.p_l, lpa, "yahoo"

    if isfinite(preco_atual) and preco_atual > 0 and lpa is not None and lpa > 0:
        return preco_atual / lpa, lpa, "yahoo"

    lucro_stmt = _latest_value(statements, "lucro_liquido")
    lucro_eff = (
        lucro_stmt
        if lucro_stmt is not None
        else (
            fundamentos.lucro_liquido
            if fundamentos and fundamentos.lucro_liquido is not None and isfinite(fundamentos.lucro_liquido)
            else None
        )
    )
    lucro_origin: Origin = "demonstrativo" if lucro_stmt is not None else "yahoo"

    if (
        valor_mercado is not None
        and isfinite(valor_mercado)
        and valor_mercado > 0
        and lucro_eff is not None
        and lucro_eff > 0
    ):
        return valor_mercado / lucro_eff, lpa, lucro_origin

    if asset_type == "STOCK" and isfinite(preco_atual) and preco_atual > 0 and lucro_eff is not None and lucro_eff > 0:
        shares = _latest_value(statements, "acoes_emitidas")
        if shares is None and fundamentos and fundamentos.acoes_emitidas is not None and isfinite(fundamentos.acoes_emitidas):
            shares = fundamentos.acoes_emitidas
        if shares is not None and shares > 0:
            calc_lpa = lucro_eff / shares
            if calc_lpa > 0:
                return preco_atual / calc_lpa, calc_lpa, lucro_origin

    return None, lpa, "indisponivel"


def calculate_p_vp(
    preco_atual: float,
    asset_type: str,
    fundamentos: Fundamentals | None,
    statements: CompanyStatements | None,
    valor_mercado: float | None = None,
) -> tuple[float | None, Origin]:
    if (
        fundamentos
        and fundamentos.p_vp is not None
        and isfinite(fundamentos.p_vp)
        and fundamentos.p_vp > 0
    ):
        return fundamentos.p_vp, "yahoo"

    patrimonio = _latest_value(statements, "patrimonio_liquido")
    if patrimonio is None or patrimonio <= 0:
        return None, "indisponivel"

    if valor_mercado is not None and isfinite(valor_mercado) and valor_mercado > 0:
        return valor_mercado / patrimonio, "demonstrativo"

    if asset_type == "STOCK" and isfinite(preco_atual) and preco_atual > 0:
        shares = _latest_value(statements, "acoes_emitidas")
        if shares is not None and shares > 0:
            vpa = patrimonio / shares
            if vpa > 0:
                return preco_atual / vpa, "demonstrativo"

    return None, "indisponivel"


def calculate_margem_ebitda(
    fundamentos: Fundamentals | None,
    statements: CompanyStatements | None,
) -> float | None:
    for entry in _sorted_years(statements):
        ebitda = _entry_ebitda(entry)
        if ebitda is not None and entry.receita is not None and isfinite(entry.receita) and entry.receita > 0:
            margem = (ebitda / entry.receita) * 100.0
            if isfinite(margem):
                return margem
    if fundamentos and fundamentos.margem_ebitda is not None and isfinite(fundamentos.margem_ebitda):
        return fundamentos.margem_ebitda
    return None


def calculate_ev_ebitda(
    fundamentos: Fundamentals | None,
    valor_mercado: float | None,
    divida_liquida: float | None,
    ebitda: float | None,
) -> float | None:
    if (
        fundamentos
        and fundamentos.ev_ebitda is not None
        and isfinite(fundamentos.ev_ebitda)
    ):
        return fundamentos.ev_ebitda
    if (
        valor_mercado is not None
        and isfinite(valor_mercado)
        and divida_liquida is not None
        and isfinite(divida_liquida)
        and ebitda is not None
        and isfinite(ebitda)
        and ebitda > 0
    ):
        ev_ebitda = (valor_mercado + divida_liquida) / ebitda
        if isfinite(ev_ebitda):
            return ev_ebitda
    return None


def calculate_company_indicators(
    asset: AssetData,
    asset_type: str,
    fundamentos: Fundamentals | None,
    statements: CompanyStatements | None,
    setor: str = "",
    today: date | None = None,
) -> tuple[CompanyIndicators, tuple[str, ...]]:
    roe, roe_origem = calculate_roe(fundamentos, statements)
    roic, roic_origem = calculate_roic(statements, setor=setor, fundamentos=fundamentos)

    profit_pairs = tuple(
        (entry.ano, entry.lucro_liquido)
        for entry in (statements.anos if statements else ())
        if entry.lucro_liquido is not None and isfinite(entry.lucro_liquido)
    )
    cagr_lucros, cagr_l_ini, cagr_l_fim, cagr_l_jan = calculate_cagr(profit_pairs)
    cagr_lucros_origem: Origin = "demonstrativo" if cagr_lucros is not None else "indisponivel"

    revenue_pairs = tuple(
        (entry.ano, entry.receita)
        for entry in (statements.anos if statements else ())
        if entry.receita is not None and isfinite(entry.receita)
    )
    cagr_receita, cagr_r_ini, cagr_r_fim, cagr_r_jan = calculate_cagr(revenue_pairs)
    cagr_receita_origem: Origin = "demonstrativo" if cagr_receita is not None else "indisponivel"

    margem_liquida, margem_liquida_origem = calculate_margem_liquida(fundamentos, statements)
    div_ebitda, divida_liquida, ebitda, div_ebitda_origem = calculate_debt_ebitda(
        fundamentos, statements, setor=setor
    )
    valor_mercado, valor_mercado_origem = calculate_valor_mercado(
        asset.preco_atual, asset_type, fundamentos, statements
    )
    p_l, lpa, p_l_origem = calculate_p_l(
        asset.preco_atual, asset_type, fundamentos, statements, valor_mercado=valor_mercado
    )
    p_vp, p_vp_origem = calculate_p_vp(
        asset.preco_atual, asset_type, fundamentos, statements, valor_mercado=valor_mercado
    )
    dy, dy_origem, dy_warnings = calculate_dy(asset, today=today)
    margem_ebitda = calculate_margem_ebitda(fundamentos, statements)
    ev_ebitda = calculate_ev_ebitda(fundamentos, valor_mercado, divida_liquida, ebitda)

    warnings = list(dy_warnings)
    if roic_origem == "proxy_lucro_liquido":
        warnings.append("ROIC calculado com lucro líquido como proxy de NOPAT por ausência de EBIT.")

    return (
        CompanyIndicators(
            roe=roe,
            roic=roic,
            cagr_lucros=cagr_lucros,
            cagr_receita=cagr_receita,
            margem_liquida=margem_liquida,
            divida_liquida_ebitda=div_ebitda,
            p_l=p_l,
            p_vp=p_vp,
            dy=dy,
            valor_mercado=valor_mercado,
            margem_ebitda=margem_ebitda,
            ev_ebitda=ev_ebitda,
            divida_liquida=divida_liquida,
            ebitda=ebitda,
            lpa=lpa,
            roe_origem=roe_origem,
            roic_origem=roic_origem,
            cagr_lucros_origem=cagr_lucros_origem,
            cagr_receita_origem=cagr_receita_origem,
            margem_liquida_origem=margem_liquida_origem,
            divida_liquida_ebitda_origem=div_ebitda_origem,
            p_l_origem=p_l_origem,
            p_vp_origem=p_vp_origem,
            dy_origem=dy_origem,
            valor_mercado_origem=valor_mercado_origem,
            roe_data_base=(
                statements.data_base
                if statements is not None and roe_origem == "ttm_pl_recente"
                else None
            ),
            cagr_lucros_ano_inicial=cagr_l_ini,
            cagr_lucros_ano_final=cagr_l_fim,
            cagr_lucros_janela_anos=cagr_l_jan,
            cagr_receita_ano_inicial=cagr_r_ini,
            cagr_receita_ano_final=cagr_r_fim,
            cagr_receita_janela_anos=cagr_r_jan,
        ),
        tuple(dict.fromkeys(warnings)),
    )


def score_company(
    ticker: str,
    empresa: str,
    setor: str,
    segmento: str,
    preco_atual: float,
    indicadores: CompanyIndicators,
    fonte: str,
    avisos: tuple[str, ...] = (),
    classes_ignoradas: tuple[str, ...] = (),
    volume_financeiro: float | None = None,
    fundamentos: Fundamentals | None = None,
    statements: CompanyStatements | None = None,
) -> CompanyScreeningItem:
    is_financial = _is_financial_sector(setor, fundamentos)

    exact_norm: dict[str, float | None] = {
        "roe": normalizar(indicadores.roe, ROE_ANCHORS) if indicadores.roe is not None else None,
        "roic": (
            None
            if is_financial or indicadores.roic is None
            else normalizar(indicadores.roic, ROIC_ANCHORS)
        ),
        "cagr_lucros": (
            normalizar(indicadores.cagr_lucros, CAGR_ANCHORS)
            if indicadores.cagr_lucros is not None
            else None
        ),
        "margem_liquida": (
            normalizar(indicadores.margem_liquida, MARGEM_LIQUIDA_ANCHORS)
            if indicadores.margem_liquida is not None
            else None
        ),
        "divida_liquida_ebitda": (
            None
            if is_financial or indicadores.divida_liquida_ebitda is None
            else normalizar(indicadores.divida_liquida_ebitda, DIVIDA_EBITDA_ANCHORS)
        ),
        "p_l": (
            normalizar(indicadores.p_l, PL_ANCHORS)
            if indicadores.p_l is not None and indicadores.p_l > 0
            else None
        ),
        "p_vp": (
            normalizar(indicadores.p_vp, PVP_ANCHORS)
            if indicadores.p_vp is not None and indicadores.p_vp > 0
            else None
        ),
    }

    normalizados = {
        key: round(value, 1) if value is not None else None for key, value in exact_norm.items()
    }
    contribuicoes = {
        key: round(PESOS[key] * value, 2) if value is not None else None
        for key, value in exact_norm.items()
    }

    if all(value is not None for value in exact_norm.values()):
        total_score = round(sum(PESOS[key] * float(exact_norm[key]) for key in PESOS), 1)
    else:
        total_score = None

    classificacao = classify_score(total_score)

    motivos_exclusao: list[str] = []
    if indicadores.roe is not None and indicadores.roe <= 0:
        motivos_exclusao.append(f"ROE de {_fmt_pt(indicadores.roe)}% menor ou igual a zero.")
    if not is_financial and indicadores.roic is not None and indicadores.roic <= 0:
        motivos_exclusao.append(f"ROIC de {_fmt_pt(indicadores.roic)}% menor ou igual a zero.")

    latest_profit = _latest_value(statements, "lucro_liquido")
    if latest_profit is None and fundamentos and fundamentos.lucro_liquido is not None and isfinite(fundamentos.lucro_liquido):
        latest_profit = fundamentos.lucro_liquido
    if latest_profit is not None and latest_profit <= 0:
        motivos_exclusao.append("Lucro líquido menor ou igual a zero.")

    raw_pl_non_positive = (
        (indicadores.p_l is not None and indicadores.p_l <= 0)
        or (fundamentos is not None and fundamentos.p_l is not None and isfinite(fundamentos.p_l) and fundamentos.p_l <= 0)
        or (indicadores.lpa is not None and indicadores.lpa <= 0)
    )
    if raw_pl_non_positive:
        motivos_exclusao.append("P/L menor ou igual a zero.")

    excluida = len(motivos_exclusao) > 0

    elegivel = (
        not is_financial
        and not excluida
        and indicadores.roe is not None
        and indicadores.roe >= 15.0
        and indicadores.roic is not None
        and indicadores.roic >= 10.0
        and indicadores.cagr_lucros is not None
        and indicadores.cagr_lucros >= 10.0
        and indicadores.margem_liquida is not None
        and indicadores.margem_liquida >= 10.0
        and indicadores.divida_liquida_ebitda is not None
        and indicadores.divida_liquida_ebitda <= 3.0
        and indicadores.p_l is not None
        and 0.0 < indicadores.p_l <= 15.0
    )
    aprovado = bool(elegivel and total_score is not None and total_score >= 70.0)

    motivos: list[str] = []
    if indicadores.roe is None:
        motivos.append(f"ROE indisponível (origem tentada: {indicadores.roe_origem}).")
    elif indicadores.roe < 15.0:
        motivos.append(f"ROE de {_fmt_pt(indicadores.roe)}% abaixo do mínimo de 15%.")

    if is_financial:
        motivos.append("ROIC não aplicável ao setor financeiro.")
    elif indicadores.roic is None:
        motivos.append("ROIC indisponível na fonte consultada.")
    elif indicadores.roic < 10.0:
        motivos.append(f"ROIC de {_fmt_pt(indicadores.roic)}% abaixo do mínimo de 10%.")

    if indicadores.cagr_lucros is None:
        motivos.append("CAGR de lucros indisponível na fonte consultada.")
    elif indicadores.cagr_lucros < 10.0:
        motivos.append(f"CAGR de lucros de {_fmt_pt(indicadores.cagr_lucros)}% abaixo do mínimo de 10%.")

    if indicadores.margem_liquida is None:
        motivos.append("Margem líquida indisponível na fonte consultada.")
    elif indicadores.margem_liquida < 10.0:
        motivos.append(f"Margem líquida de {_fmt_pt(indicadores.margem_liquida)}% abaixo do mínimo de 10%.")

    if is_financial:
        motivos.append("Dívida líquida/EBITDA não aplicável ao setor financeiro.")
    elif indicadores.divida_liquida_ebitda is None:
        motivos.append("Dívida líquida/EBITDA indisponível na fonte consultada.")
    elif indicadores.divida_liquida_ebitda > 3.0:
        motivos.append(
            f"Dívida líquida/EBITDA de {_fmt_pt(indicadores.divida_liquida_ebitda, 2)} acima do máximo de 3,00."
        )

    if indicadores.p_l is None or indicadores.p_l <= 0:
        motivos.append(f"P/L indisponível (origem tentada: {indicadores.p_l_origem}).")
    elif indicadores.p_l > 15.0:
        motivos.append(f"P/L de {_fmt_pt(indicadores.p_l, 2)} acima do máximo de 15,0.")

    if indicadores.p_vp is None or indicadores.p_vp <= 0:
        motivos.append(f"P/VP indisponível (origem tentada: {indicadores.p_vp_origem}).")

    if total_score is not None and total_score < 70.0:
        motivos.append(f"Score de {_fmt_pt(total_score)} abaixo do mínimo de 70,0.")

    return CompanyScreeningItem(
        ticker=ticker,
        empresa=empresa,
        setor=setor or "Não classificado",
        segmento=segmento or "Não classificado",
        preco_atual=preco_atual,
        indicadores=indicadores,
        score=total_score,
        classificacao=classificacao,
        elegivel=elegivel,
        aprovado=aprovado,
        excluida=excluida,
        motivos=tuple(motivos),
        motivos_exclusao=tuple(motivos_exclusao),
        status_roe=status_roe(indicadores.roe),
        status_roic=status_roic(indicadores.roic),
        status_cagr=status_cagr(indicadores.cagr_lucros),
        status_margem=status_margem(indicadores.margem_liquida),
        status_divida=status_divida(indicadores.divida_liquida_ebitda),
        status_p_l=status_p_l(indicadores.p_l),
        status_p_vp=status_p_vp(indicadores.p_vp),
        status_dy=status_dy(indicadores.dy),
        normalizados=normalizados,
        contribuicoes=contribuicoes,
        fonte=fonte,
        avisos=avisos,
        classes_ignoradas=classes_ignoradas,
        volume_financeiro=volume_financeiro,
    )


def rank_items(items: list[CompanyScreeningItem]) -> list[CompanyScreeningItem]:
    return sorted(
        items,
        key=lambda item: (
            item.score is None,
            -(item.score if item.score is not None else 0.0),
            -(item.indicadores.roic if item.indicadores.roic is not None else float("-inf")),
            -(item.indicadores.roe if item.indicadores.roe is not None else float("-inf")),
            item.ticker,
        ),
    )
