from dataclasses import dataclass
from datetime import datetime
from typing import Literal

BankCategory = Literal[
    "banco_comercial",
    "banco_investimento",
    "banco_digital",
    "holding_bancaria",
    "instituicao_financeira",
]
IndicatorStatus = Literal["excelente", "bom", "regular", "ruim", "indisponivel"]
ScoreClass = Literal["excelente", "muito_bom", "bom", "regular", "nao_recomendado", "indisponivel"]
Origin = Literal["ttm_pl_recente", "anual_pl_recente", "yahoo", "demonstrativo", "indisponivel"]
DyOrigin = Literal["ltm", "ultimo_ano_civil", "sem_dividendos", "indisponivel"]
LpaStatus = Literal["positivo", "negativo", "indisponivel"]


@dataclass(frozen=True)
class AnnualProfit:
    ano: int
    lucro_liquido: float


@dataclass(frozen=True)
class BankStatements:
    lucros: tuple[AnnualProfit, ...]
    patrimonio_liquido: float | None = None
    acoes_emitidas: float | None = None
    fonte: str = "Yahoo Finance"
    # Base usada pelo ROE calculado pela aplicação: lucro TTM atribuível aos
    # acionistas e patrimônio líquido total consolidado do balanço mais recente.
    lucro_ttm: float | None = None
    patrimonio_recente: float | None = None
    data_base: str | None = None


@dataclass(frozen=True)
class BankIndicators:
    roe: float | None
    p_vp: float | None
    dy: float | None
    dy_origem: DyOrigin
    cagr_lucros: float | None
    cagr_ano_inicial: int | None
    cagr_ano_final: int | None
    cagr_janela_anos: int | None
    lpa: float | None
    lpa_yield: float | None
    roe_origem: Origin = "indisponivel"
    p_vp_origem: Origin = "indisponivel"
    lpa_origem: Origin = "indisponivel"
    roe_data_base: str | None = None


@dataclass(frozen=True)
class BankScreeningItem:
    ticker: str
    empresa: str
    categoria: BankCategory
    preco_atual: float
    indicadores: BankIndicators
    score: float | None
    classificacao: ScoreClass
    aprovado: bool
    elegivel: bool
    motivos: tuple[str, ...]
    status_roe: IndicatorStatus
    status_p_vp: IndicatorStatus
    status_dy: IndicatorStatus
    status_cagr: IndicatorStatus
    status_lpa: LpaStatus
    normalizados: dict[str, float | None]
    contribuicoes: dict[str, float | None]
    fonte: str
    avisos: tuple[str, ...] = ()


@dataclass(frozen=True)
class BankScreeningSnapshot:
    atualizado_em: datetime
    total_candidatos: int
    total_bancos: int
    total_analisados: int
    total_aprovados: int
    total_falhas: int
    itens: tuple[BankScreeningItem, ...]
    avisos: tuple[str, ...] = ()
