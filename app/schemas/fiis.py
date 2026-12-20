"""Schemas aditivos do pipeline de FIIs (F3).

Os modelos preservam ``None`` para ausência de dados e nunca expõem segredos,
cabecalhos ou texto bruto completo de PDFs.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FiiRefreshMode = Literal["incremental", "completa"]
FiiRefreshScope = Literal["piloto", "universo"]
FiiRunStatus = Literal[
    "enfileirado",
    "executando",
    "concluido",
    "concluido_parcial",
    "falha",
    "erro_configuracao",
]


class FiiRefreshRequest(BaseModel):
    modo: FiiRefreshMode = "incremental"
    escopo: FiiRefreshScope = "piloto"


class FiiRefreshAcceptedResponse(BaseModel):
    run_id: str
    status: FiiRunStatus = "enfileirado"
    modo: FiiRefreshMode = "incremental"
    escopo: FiiRefreshScope = "piloto"
    iniciado_em: str | None = None


class FiiExecucaoContadores(BaseModel):
    encontrados: int = 0
    novos: int = 0
    processados_docs: int = 0
    ignorados_duplicados: int = 0
    falhos: int = 0
    revisao_necessaria: int = 0
    conflitos: int = 0
    downloads: int = 0


class FiiFonteStatusResponse(BaseModel):
    ok: int = 0
    falhas: int = 0
    indisponivel: bool = False
    motivo_sanitizado: str | None = None


class FiiTickerResultResponse(BaseModel):
    ticker: str = ""
    status: str = ""
    competencias_atualizadas: list[str] = Field(default_factory=list)
    relatorios_novos: int = 0
    campos_extraidos: int = 0
    campos_revisao: int = 0
    conflitos: int = 0
    erros: list[str] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list)
    duracao_ms: int = 0


class FiiExecutionResponse(BaseModel):
    run_id: str = ""
    status: str = "enfileirado"
    modo: str = "incremental"
    escopo: str = "piloto"
    origem: str | None = None
    etapa_atual: str = "universo"
    ticker_atual: str | None = None
    total_tickers: int = 0
    processados: int = 0
    iniciado_em: str | None = None
    atualizado_em: str | None = None
    finalizado_em: str | None = None
    duracao_ms: int | None = None
    contadores: FiiExecucaoContadores = Field(default_factory=FiiExecucaoContadores)
    fontes_status: dict[str, FiiFonteStatusResponse] = Field(default_factory=dict)
    resultados_por_ticker: list[FiiTickerResultResponse] = Field(default_factory=list)
    erro_resumo: str | None = None


class FiiFieldObservationResponse(BaseModel):
    valor: float | int | str | list[object] | None = None
    valor_reportado: str | None = None
    unidade: str | None = None
    competencia: str | None = None
    fonte: str = ""
    coletado_em: str = ""
    metodologia: str | None = None
    pagina: int | None = None
    trecho_evidencia: str | None = None
    metodo_extracao: str = ""
    confianca: float | None = None
    estado_validacao: str = "ausente"
    inputs_derivacao: list[str] | None = None


class FiiCadastroResponse(BaseModel):
    ticker: str = ""
    nome: str | None = None
    cnpj: str | None = None
    identificadores_regulatorios: dict[str, object] = Field(default_factory=dict)
    administrador: str | None = None
    gestor: str | None = None
    segmento: str | None = None
    situacao: str | None = None
    categoria: str = "desconhecido"
    categoria_origem: str = "nao_classificado"
    categoria_override_manual: bool = False
    fontes_cadastro: list[str] = Field(default_factory=list)
    urls_oficiais: list[str] = Field(default_factory=list)
    ultima_competencia: str | None = None
    ultimo_relatorio_id: str | None = None
    ultima_verificacao_em: str | None = None
    atualizado_em: str | None = None


class FiiSnapshotResponse(BaseModel):
    model_config = {"extra": "allow"}

    ticker: str = ""
    competencia: str = ""
    patrimonio_liquido: float | int | None = None
    ativo_total: float | int | None = None
    passivo_total: float | int | None = None
    obrigacoes_cri: float | int | None = None
    caixa_tvm: float | int | None = None
    qtd_cotas: float | int | None = None
    valor_patrimonial_cota: float | int | None = None
    preco: float | int | None = None
    p_vp: float | int | None = None
    liquidez_diaria_media: float | int | None = None
    dy_12m: float | int | None = None
    valor_mercado: float | int | None = None
    qtd_ativos: float | int | None = None
    qtd_inquilinos: float | int | None = None
    peso_maior_inquilino_pct: float | int | None = None
    receita_atipica_pct: float | int | None = None
    receita_tipica_pct: float | int | None = None
    wale_anos: float | int | None = None
    vacancia_fisica_pct: float | int | None = None
    vacancia_financeira_pct: float | int | None = None
    resultado_caixa_cota: float | int | None = None
    resultado_contabil_cota: float | int | None = None
    rendimento_distribuido_cota: float | int | None = None
    reserva_acumulada_cota: float | int | None = None
    cobertura_caixa_pct: float | int | None = None
    guidance_min_cota: float | int | None = None
    guidance_max_cota: float | int | None = None
    passivo_sobre_ativo_pct: float | int | None = None
    alavancagem_liquida_pl_pct: float | int | None = None
    flag_concentracao: object | None = None
    fontes_por_campo: dict[str, str] = Field(default_factory=dict)
    campos_revisao_necessaria: list[str] = Field(default_factory=list)
    gerado_em: str | None = None
    origem_projecao: str | None = None


class FiiIndicadorResponse(BaseModel):
    doc_id: str = ""
    ticker: str = ""
    competencia: str = ""
    fonte: str = ""
    tipo_fonte: str | None = None
    coletado_em: str | None = None
    documento_id: str | None = None
    campos: dict[str, FiiFieldObservationResponse] = Field(default_factory=dict)
    conflitos: list[dict[str, object]] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list)


class FiiReportResponse(BaseModel):
    """Relatório gerencial sem texto bruto completo nem detalhes internos."""

    relatorio_id: str = ""
    ticker: str = ""
    competencia: str | None = None
    data_publicacao: str | None = None
    tipo_documento: str = "relatorio_gerencial"
    fonte_descoberta: str | None = None
    url_oficial: str | None = None
    nome_arquivo: str | None = None
    formato: str = "pdf"
    tamanho_bytes: int | None = None
    sha256: str | None = None
    categoria_aplicada: str = "desconhecido"
    descoberto_em: str | None = None
    baixado_em: str | None = None
    processado_em: str | None = None
    status: str = "descoberto"
    paginas_total: int | None = None
    texto_extraivel: bool | None = None
    resumo_informativo: str | None = None
    extracao: dict[str, FiiFieldObservationResponse] = Field(default_factory=dict)
    erro_codigo: str | None = None
    erro_mensagem: str | None = None


class FiiListResponse(BaseModel):
    total: int = 0
    itens: list[FiiCadastroResponse] = Field(default_factory=list)


class FiiDetailResponse(BaseModel):
    ticker: str
    cadastro: FiiCadastroResponse
    snapshot: FiiSnapshotResponse | None = None
    avisos: list[str] = Field(default_factory=list)


class FiiIndicadoresResponse(BaseModel):
    ticker: str
    total: int = 0
    itens: list[FiiIndicadorResponse] = Field(default_factory=list)


class FiiRelatoriosResponse(BaseModel):
    ticker: str
    total: int = 0
    itens: list[FiiReportResponse] = Field(default_factory=list)
