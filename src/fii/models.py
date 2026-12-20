"""Modelos de domínio e contratos do pipeline de FIIs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, TypedDict

CategoriaFii = Literal["tijolo", "papel", "hibrido", "outro", "desconhecido"]
ValidationState = Literal[
    "extraido_auto",
    "validado_manual",
    "revisao_necessaria",
    "ausente",
    "rejeitado",
]
DocumentStatus = Literal[
    "descoberto",
    "baixado",
    "processado",
    "ignorado_duplicado",
    "falha_download",
    "falha_parse",
    "revisao_necessaria",
]
RunStatus = Literal[
    "enfileirado",
    "executando",
    "concluido",
    "concluido_parcial",
    "falha",
    "erro_configuracao",
]
RunMode = Literal["incremental", "completa"]
RunScope = Literal["piloto", "universo"]
TipoFonte = Literal["regulatorio", "relatorio_oficial", "mercado"]


class FieldObservation(TypedDict):
    valor: float | int | str | list | None
    valor_reportado: str | None
    unidade: str | None
    competencia: str | None
    fonte: str
    coletado_em: str
    metodologia: str | None
    pagina: int | None
    trecho_evidencia: str | None
    metodo_extracao: str
    confianca: float | None
    estado_validacao: ValidationState
    inputs_derivacao: list[str] | None


class ConflictRecord(TypedDict):
    campo: str
    valor_existente: float | int | str | list | None
    valor_novo: float | int | str | list | None
    fonte_conflitante: str
    detectado_em: str
    diferenca_pct: float | None


@dataclass(frozen=True)
class OfficialTickerConfig:
    ticker: str
    cnpj: str | None = None
    categoria: CategoriaFii | None = None
    urls_relatorios: tuple[str, ...] = ()


@dataclass(frozen=True)
class DiscoveredReport:
    ticker: str
    url_oficial: str
    fonte_descoberta: str
    data_publicacao: str | None = None
    competencia_sugerida: str | None = None
    nome_arquivo: str | None = None


@dataclass(frozen=True)
class UniverseEntry:
    ticker: str
    nome: str | None = None
    cnpj: str | None = None
    categoria: CategoriaFii = "desconhecido"
    categoria_origem: str = "nao_classificado"
    fontes_cadastro: tuple[str, ...] = ()
    urls_oficiais: tuple[str, ...] = ()


@dataclass(frozen=True)
class TickerRunResult:
    ticker: str
    status: Literal["ok", "parcial", "falha"]
    competencias_atualizadas: tuple[str, ...] = ()
    relatorios_novos: int = 0
    campos_extraidos: int = 0
    campos_revisao: int = 0
    conflitos: int = 0
    erros: tuple[str, ...] = ()
    avisos: tuple[str, ...] = ()
    duracao_ms: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "ticker": self.ticker,
            "status": self.status,
            "competencias_atualizadas": list(self.competencias_atualizadas),
            "relatorios_novos": self.relatorios_novos,
            "campos_extraidos": self.campos_extraidos,
            "campos_revisao": self.campos_revisao,
            "conflitos": self.conflitos,
            "erros": list(self.erros),
            "avisos": list(self.avisos),
            "duracao_ms": self.duracao_ms,
        }


@dataclass(frozen=True)
class FiiRunSummary:
    run_id: str
    status: RunStatus
    modo: RunMode
    escopo: RunScope
    origem: str
    iniciado_em: str
    atualizado_em: str
    finalizado_em: str | None
    duracao_ms: int
    etapa_atual: str
    ticker_atual: str | None
    total_tickers: int
    processados: int
    contadores: dict[str, int] = field(default_factory=dict)
    fontes_status: dict[str, dict[str, object]] = field(default_factory=dict)
    resultados_por_ticker: tuple[TickerRunResult, ...] = ()
    erro_resumo: str | None = None
    dry_run: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "modo": self.modo,
            "escopo": self.escopo,
            "origem": self.origem,
            "iniciado_em": self.iniciado_em,
            "atualizado_em": self.atualizado_em,
            "finalizado_em": self.finalizado_em,
            "duracao_ms": self.duracao_ms,
            "etapa_atual": self.etapa_atual,
            "ticker_atual": self.ticker_atual,
            "total_tickers": self.total_tickers,
            "processados": self.processados,
            "contadores": dict(self.contadores),
            "fontes_status": {k: dict(v) for k, v in self.fontes_status.items()},
            "resultados_por_ticker": [r.to_dict() for r in self.resultados_por_ticker],
            "erro_resumo": self.erro_resumo,
        }
