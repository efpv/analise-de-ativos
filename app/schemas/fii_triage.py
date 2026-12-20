"""Schemas aditivos da triagem de risco de FIIs (F4).

Contrato derivado de ``docs/spec_triagem_e_alertas_de_fiis.md``. Regras
preservadas: ausência nunca vira zero, campos opcionais permanecem ``None`` e
nenhum texto bruto ou segredo é exposto.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

FiiRiskStatus = Literal["verde", "amarelo", "vermelho"]

_NUMERIC_FIELDS: tuple[str, ...] = (
    "patrimonio_liquido",
    "valor_mercado",
    "p_vp",
    "liquidez_diaria_media",
    "qtd_ativos",
    "qtd_inquilinos",
    "peso_maior_inquilino_pct",
    "receita_atipica_pct",
    "receita_tipica_pct",
    "wale_anos",
    "vacancia_fisica_pct",
    "vacancia_financeira_pct",
    "passivo_total",
    "ativo_total",
    "obrigacoes_cri",
    "caixa_tvm",
    "qtd_cotas",
    "valor_patrimonial_cota",
    "preco",
    "dy_12m",
    "resultado_caixa_cota",
    "resultado_contabil_cota",
    "rendimento_distribuido_cota",
    "reserva_acumulada_cota",
    "guidance_min_cota",
    "guidance_max_cota",
    "cris_high_grade_pct",
    "cris_high_yield_pct",
    "max_cri_exposure_pct",
)


class FiiSnapshotUpsertRequest(BaseModel):
    """Payload manual de snapshot mensal (``POST /api/v1/fiis/snapshots``).

    Todos os indicadores são opcionais no contrato HTTP para que o operador
    possa registrar apenas o que o relatório gerencial publicou. O que faltar
    permanece ``None`` e é sinalizado em ``campos_ausentes``/``avisos``.
    """

    ticker: str = Field(min_length=4, max_length=12)
    competencia: str = Field(min_length=7, max_length=7)
    fonte: str | None = Field(default=None, max_length=80)
    categoria: Literal["tijolo", "papel", "hibrido", "desconhecido"] = "desconhecido"
    segmento: str | None = Field(default=None, max_length=40)
    cris_high_grade_pct: float | None = None
    cris_high_yield_pct: float | None = None
    max_cri_exposure_pct: float | None = None
    legacy_cri_cutoff_flag: Literal["ate_2026", "recentes", "misto", "indisponivel"] = "indisponivel"

    patrimonio_liquido: float | None = None
    valor_mercado: float | None = None
    p_vp: float | None = None
    liquidez_diaria_media: float | None = None
    qtd_ativos: float | None = None
    qtd_inquilinos: float | None = None
    peso_maior_inquilino_pct: float | None = None
    receita_atipica_pct: float | None = None
    receita_tipica_pct: float | None = None
    wale_anos: float | None = None
    vacancia_fisica_pct: float | None = None
    vacancia_financeira_pct: float | None = None
    passivo_total: float | None = None
    ativo_total: float | None = None
    obrigacoes_cri: float | None = None
    caixa_tvm: float | None = None
    qtd_cotas: float | None = None
    valor_patrimonial_cota: float | None = None
    preco: float | None = None
    dy_12m: float | None = None
    resultado_caixa_cota: float | None = None
    resultado_contabil_cota: float | None = None
    rendimento_distribuido_cota: float | None = None
    reserva_acumulada_cota: float | None = None
    guidance_min_cota: float | None = None
    guidance_max_cota: float | None = None

    @field_validator(*_NUMERIC_FIELDS)
    @classmethod
    def _finite(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("valor numérico inválido")
        if not math.isfinite(float(value)):
            raise ValueError("valor numérico não finito")
        return float(value)

    @field_validator("competencia")
    @classmethod
    def _competencia(cls, value: str) -> str:
        cleaned = value.strip()
        parts = cleaned.split("-")
        if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2:
            raise ValueError("competência deve usar o formato AAAA-MM")
        if not parts[0].isdigit() or not parts[1].isdigit():
            raise ValueError("competência deve usar o formato AAAA-MM")
        if not 1 <= int(parts[1]) <= 12:
            raise ValueError("competência deve usar o formato AAAA-MM")
        return cleaned

    @model_validator(mode="after")
    def _no_negative_counts(self) -> "FiiSnapshotUpsertRequest":
        for field in ("qtd_ativos", "qtd_inquilinos", "qtd_cotas"):
            value = getattr(self, field)
            if value is not None and value < 0:
                raise ValueError(f"{field} não pode ser negativo")
        return self


class FiiTriageItem(BaseModel):
    """Snapshot consolidado + métricas derivadas + semáforo de risco."""

    ticker: str = ""
    competencia: str = ""
    categoria: Literal["tijolo", "papel", "hibrido", "desconhecido"] = "desconhecido"
    segmento: str | None = None
    patrimonio_liquido: float | int | None = None
    valor_mercado: float | int | None = None
    p_vp: float | int | None = None
    liquidez_diaria_media: float | int | None = None
    qtd_ativos: float | int | None = None
    qtd_inquilinos: float | int | None = None
    peso_maior_inquilino_pct: float | int | None = None
    receita_atipica_pct: float | int | None = None
    receita_tipica_pct: float | int | None = None
    wale_anos: float | int | None = None
    vacancia_fisica_pct: float | int | None = None
    vacancia_financeira_pct: float | int | None = None
    passivo_total: float | int | None = None
    ativo_total: float | int | None = None
    obrigacoes_cri: float | int | None = None
    caixa_tvm: float | int | None = None
    qtd_cotas: float | int | None = None
    valor_patrimonial_cota: float | int | None = None
    preco: float | int | None = None
    dy_12m: float | int | None = None
    resultado_caixa_cota: float | int | None = None
    resultado_contabil_cota: float | int | None = None
    rendimento_distribuido_cota: float | int | None = None
    reserva_acumulada_cota: float | int | None = None
    guidance_min_cota: float | int | None = None
    guidance_max_cota: float | int | None = None
    cris_high_grade_pct: float | int | None = None
    cris_high_yield_pct: float | int | None = None
    max_cri_exposure_pct: float | int | None = None
    legacy_cri_cutoff_flag: Literal["ate_2026", "recentes", "misto", "indisponivel"] = "indisponivel"

    passivo_sobre_ativo_pct: float | int | None = None
    alavancagem_liquida_pl_pct: float | int | None = None
    cobertura_caixa_pct: float | int | None = None
    reserva_sobre_rendimento: float | int | None = None
    flag_concentracao: bool | None = None
    status_alavancagem: FiiRiskStatus | None = None
    status_cobertura: FiiRiskStatus | None = None
    status_reserva: FiiRiskStatus | None = None
    status_geral: FiiRiskStatus | None = None
    tem_alerta: bool = False
    eligibility_flag: str = "0/0"
    eligibility_details: dict[str, str] = Field(default_factory=dict)
    eligibility_reasons: dict[str, str] = Field(default_factory=dict)
    campos_ausentes: list[str] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list)
    fontes_por_campo: dict[str, str] = Field(default_factory=dict)
    campos_revisao_necessaria: list[str] = Field(default_factory=list)
    gerado_em: str | None = None
    origem_projecao: str | None = None


class FiiTriageResponse(BaseModel):
    total: int = 0
    itens: list[FiiTriageItem] = Field(default_factory=list)


class FiiTriageHistoricoResponse(BaseModel):
    ticker: str
    total: int = 0
    itens: list[FiiTriageItem] = Field(default_factory=list)
