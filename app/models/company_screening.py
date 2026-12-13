from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Setor = str
Segmento = str
IndicatorStatus = Literal["excelente", "bom", "regular", "ruim", "indisponivel"]
ScoreClass = Literal["excelente", "muito_boa", "boa", "regular", "fraca", "indisponivel"]
Origin = Literal[
    "ttm_pl_recente",
    "anual_pl_recente",
    "yahoo",
    "demonstrativo",
    "proxy_lucro_liquido",
    "indisponivel",
]
DyOrigin = Literal["ltm", "ultimo_ano_civil", "sem_dividendos", "indisponivel"]


@dataclass(frozen=True)
class AnnualFinancials:
    ano: int
    receita: float | None = None
    lucro_liquido: float | None = None
    ebit: float | None = None
    ebitda: float | None = None
    lucro_antes_imposto: float | None = None
    imposto: float | None = None
    divida_total: float | None = None
    caixa: float | None = None
    patrimonio_liquido: float | None = None
    acoes_emitidas: float | None = None
    depreciacao_amortizacao: float | None = None
    capital_investido: float | None = None


@dataclass(frozen=True)
class CompanyStatements:
    anos: tuple[AnnualFinancials, ...]
    fonte: str = "Yahoo Finance"
    avisos: tuple[str, ...] = ()
    # Base usada pelo ROE calculado pela aplicação: lucro TTM atribuível aos
    # acionistas e patrimônio líquido total consolidado do balanço mais recente.
    lucro_ttm: float | None = None
    patrimonio_recente: float | None = None
    data_base: str | None = None


@dataclass(frozen=True)
class CompanyIndicators:
    roe: float | None
    roic: float | None
    cagr_lucros: float | None
    cagr_receita: float | None
    margem_liquida: float | None
    divida_liquida_ebitda: float | None
    p_l: float | None
    p_vp: float | None
    dy: float | None
    valor_mercado: float | None
    margem_ebitda: float | None
    ev_ebitda: float | None
    divida_liquida: float | None
    ebitda: float | None
    lpa: float | None
    roe_origem: Origin = "indisponivel"
    roic_origem: Origin = "indisponivel"
    cagr_lucros_origem: Origin = "indisponivel"
    cagr_receita_origem: Origin = "indisponivel"
    margem_liquida_origem: Origin = "indisponivel"
    divida_liquida_ebitda_origem: Origin = "indisponivel"
    p_l_origem: Origin = "indisponivel"
    p_vp_origem: Origin = "indisponivel"
    dy_origem: DyOrigin = "indisponivel"
    valor_mercado_origem: Origin = "indisponivel"
    roe_data_base: str | None = None
    cagr_lucros_ano_inicial: int | None = None
    cagr_lucros_ano_final: int | None = None
    cagr_lucros_janela_anos: int | None = None
    cagr_receita_ano_inicial: int | None = None
    cagr_receita_ano_final: int | None = None
    cagr_receita_janela_anos: int | None = None


@dataclass(frozen=True)
class CompanyScreeningItem:
    ticker: str
    empresa: str
    setor: Setor
    segmento: Segmento
    preco_atual: float
    indicadores: CompanyIndicators
    score: float | None
    classificacao: ScoreClass
    elegivel: bool
    aprovado: bool
    excluida: bool
    motivos: tuple[str, ...]
    motivos_exclusao: tuple[str, ...]
    status_roe: IndicatorStatus
    status_roic: IndicatorStatus
    status_cagr: IndicatorStatus
    status_margem: IndicatorStatus
    status_divida: IndicatorStatus
    status_p_l: IndicatorStatus
    status_p_vp: IndicatorStatus
    status_dy: IndicatorStatus
    normalizados: dict[str, float | None]
    contribuicoes: dict[str, float | None]
    fonte: str
    avisos: tuple[str, ...] = ()
    classes_ignoradas: tuple[str, ...] = ()
    volume_financeiro: float | None = None


@dataclass(frozen=True)
class CompanyScreeningSnapshot:
    atualizado_em: datetime
    total_candidatos: int
    total_empresas: int
    total_analisados: int
    total_elegiveis: int
    total_aprovados: int
    total_falhas: int
    media_score: float | None
    itens: tuple[CompanyScreeningItem, ...]
    avisos: tuple[str, ...] = ()
