"""Triagem de risco de FIIs sobre a projeção ``fii_snapshots`` (F4).

Este módulo é puro: não importa ``src.fii``, não acessa Firestore e não faz
I/O. As rotas leem os snapshots pela camada de serviço existente e passam os
documentos para :func:`build_triage`; a persistência continua concentrada em
``fii_refresh_service``.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Literal

FiiRiskStatus = Literal["verde", "amarelo", "vermelho"]

RISK_ORDER: dict[str, int] = {"verde": 0, "amarelo": 1, "vermelho": 2}
RISK_LABELS: dict[str, str] = {
    "verde": "Verde",
    "amarelo": "Atenção",
    "vermelho": "Risco",
}
TRIAGE_FIELDS: tuple[str, ...] = (
    "ticker",
    "competencia",
    "categoria",
    "segmento",
    "patrimonio_liquido",
    "valor_mercado",
    "p_vp",
    "liquidez_diaria_media",
    "qtd_ativos",
    "qtd_inquilinos",
    "peso_maior_inquilino_pct",
    "receita_atipica_pct",
    "wale_anos",
    "passivo_total",
    "obrigacoes_cri",
    "caixa_tvm",
    "resultado_caixa_cota",
    "rendimento_distribuido_cota",
    "reserva_acumulada_cota",
    "guidance_min_cota",
    "guidance_max_cota",
    "ativo_total",
    "vacancia_fisica_pct",
    "vacancia_financeira_pct",
    "cris_high_grade_pct",
    "cris_high_yield_pct",
    "max_cri_exposure_pct",
    "legacy_cri_cutoff_flag",
)

MIN_EQUITY_BRL = 1_000_000_000.0
MIN_AVG_DAILY_VOLUME_BRL = 500_000.0
MAX_VACANCY_PCT = 10.0
MIN_DIVERSIFICATION_COUNT = 10
MAX_LEVERAGE_PCT = 30.0
MIN_DIVIDEND_COVERAGE_PCT = 100.0
MIN_HIGH_GRADE_PCT = 70.0
MAX_CRI_EXPOSURE_PCT = 20.0


def _number(value: object) -> float | None:
    """Retorna ``float`` finito ou ``None``; nunca converte ausência em zero."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _status_le(value: float | None, green: float, yellow: float) -> FiiRiskStatus | None:
    if value is None:
        return None
    if value <= green:
        return "verde"
    if value <= yellow:
        return "amarelo"
    return "vermelho"


def _status_ge(value: float | None, green: float, yellow: float) -> FiiRiskStatus | None:
    if value is None:
        return None
    if value >= green:
        return "verde"
    if value >= yellow:
        return "amarelo"
    return "vermelho"


def _worst(statuses: Iterable[FiiRiskStatus | None]) -> FiiRiskStatus | None:
    worst: FiiRiskStatus | None = None
    for status in statuses:
        if status is None:
            continue
        if worst is None or RISK_ORDER[status] > RISK_ORDER[worst]:
            worst = status
    return worst


def _append_aviso(avisos: list[str], message: str) -> None:
    if message not in avisos:
        avisos.append(message)


def _missing_fields(snapshot: Mapping[str, object]) -> list[str]:
    return [field for field in TRIAGE_FIELDS if snapshot.get(field) is None]


def build_triage(snapshot: Mapping[str, object]) -> dict[str, object]:
    """Calcula métricas derivadas, semáforos e concentração de um snapshot.

    Todos os operandos são verificados antes do cálculo. Quando falta qualquer
    operando obrigatório, a métrica correspondente permanece ``None`` e um
    aviso explícito é adicionado — nunca há preenchimento com ``0``.
    """
    item: dict[str, object] = dict(snapshot)
    for field in TRIAGE_FIELDS:
        item.setdefault(field, None)
    avisos: list[str] = []

    passivo = _number(snapshot.get("passivo_total"))
    ativo = _number(snapshot.get("ativo_total"))
    if passivo is not None and ativo is not None and ativo > 0:
        passivo_sobre_ativo = round((passivo / ativo) * 100.0, 4)
    else:
        passivo_sobre_ativo = None
        _append_aviso(
            avisos,
            "Passivo/Ativo indisponível: passivo_total e ativo_total válidos são obrigatórios.",
        )

    obrigacoes = _number(snapshot.get("obrigacoes_cri"))
    caixa = _number(snapshot.get("caixa_tvm"))
    patrimonio = _number(snapshot.get("patrimonio_liquido"))
    if obrigacoes is not None and caixa is not None and patrimonio is not None and patrimonio > 0:
        divida_liquida = max(0.0, obrigacoes - caixa)
        alavancagem_liquida = round((divida_liquida / patrimonio) * 100.0, 4)
    else:
        alavancagem_liquida = None
        _append_aviso(
            avisos,
            "Dívida líquida/PL indisponível: obrigacoes_cri, caixa_tvm e patrimônio líquido válidos são obrigatórios.",
        )

    resultado_caixa = _number(snapshot.get("resultado_caixa_cota"))
    rendimento = _number(snapshot.get("rendimento_distribuido_cota"))
    if resultado_caixa is not None and rendimento is not None:
        cobertura = round((resultado_caixa / rendimento) * 100.0, 4) if rendimento > 0 else 0.0
    else:
        cobertura = None
        _append_aviso(
            avisos,
            "Cobertura de caixa indisponível: resultado_caixa_cota e rendimento_distribuido_cota são obrigatórios.",
        )

    reserva = _number(snapshot.get("reserva_acumulada_cota"))
    if reserva is not None and rendimento is not None and rendimento > 0:
        reserva_ratio = round(reserva / rendimento, 4)
        status_reserva = _status_ge(reserva_ratio, 1.0, 0.2)
    else:
        reserva_ratio = None
        status_reserva = None
        _append_aviso(
            avisos,
            "Reserva acumulada indisponível: reserva_acumulada_cota e rendimento_distribuido_cota > 0 são obrigatórios.",
        )

    peso_maior = _number(snapshot.get("peso_maior_inquilino_pct"))
    receita_atipica = _number(snapshot.get("receita_atipica_pct"))
    qtd_inquilinos = _number(snapshot.get("qtd_inquilinos"))
    if peso_maior is not None and peso_maior > 12.0:
        flag_concentracao: bool | None = True
    elif (
        peso_maior is not None
        and receita_atipica is not None
        and qtd_inquilinos is not None
    ):
        flag_concentracao = receita_atipica > 50.0 and qtd_inquilinos < 15
    else:
        flag_concentracao = None
        _append_aviso(
            avisos,
            "Concentração indisponível: peso_maior_inquilino_pct, receita_atipica_pct e qtd_inquilinos são necessários.",
        )

    status_alavancagem = _status_le(passivo_sobre_ativo, 10.0, 20.0)
    status_cobertura = _status_ge(cobertura, 100.0, 90.0)
    status_geral = _worst((status_alavancagem, status_cobertura, status_reserva))
    tem_alerta = status_geral in {"amarelo", "vermelho"} or flag_concentracao is True

    categoria_raw = str(snapshot.get("categoria") or snapshot.get("segmento") or "").strip().lower()
    categoria = categoria_raw if categoria_raw in {"tijolo", "papel", "hibrido", "desconhecido"} else "desconhecido"
    if categoria == "desconhecido":
        categoria = "desconhecido"

    eligibility_details: dict[str, str] = {}
    eligibility_reasons: dict[str, str] = {}
    vacancia_fisica = _number(snapshot.get("vacancia_fisica_pct"))
    vacancia_financeira = _number(snapshot.get("vacancia_financeira_pct"))
    p_vp = _number(snapshot.get("p_vp"))
    liquidez = _number(snapshot.get("liquidez_diaria_media"))
    qtd_ativos = _number(snapshot.get("qtd_ativos"))
    qtd_inquilinos = _number(snapshot.get("qtd_inquilinos"))
    high_grade = _number(snapshot.get("cris_high_grade_pct"))
    max_cri = _number(snapshot.get("max_cri_exposure_pct"))
    legacy_safra = str(snapshot.get("legacy_cri_cutoff_flag") or "").strip().lower()

    eligibility_details["classe"] = "passed" if categoria in {"tijolo", "papel", "hibrido"} else "failed_missing"
    if categoria == "desconhecido":
        eligibility_reasons["classe"] = "Classe do ativo indisponível (N/D)."

    size_passes = patrimonio is not None and patrimonio >= MIN_EQUITY_BRL
    liquidity_passes = liquidez is not None and liquidez >= MIN_AVG_DAILY_VOLUME_BRL
    if patrimonio is None or liquidez is None:
        eligibility_details["tamanho_liquidez"] = "failed_missing"
        eligibility_reasons["tamanho_liquidez"] = "Patrimônio líquido ou liquidez média indisponível (N/D)."
    elif size_passes and liquidity_passes:
        eligibility_details["tamanho_liquidez"] = "passed"
    else:
        eligibility_details["tamanho_liquidez"] = "failed"

    if categoria == "papel":
        eligibility_details["ocupacao_diversificacao"] = "not_applicable"
    else:
        vacancy_values = [value for value in (vacancia_fisica, vacancia_financeira) if value is not None]
        vacancy_ok = bool(vacancy_values) and max(vacancy_values) <= MAX_VACANCY_PCT
        diversification_ok = (
            (qtd_ativos is not None and qtd_ativos >= MIN_DIVERSIFICATION_COUNT)
            or (qtd_inquilinos is not None and qtd_inquilinos >= MIN_DIVERSIFICATION_COUNT)
        )
        if not vacancy_values or (qtd_ativos is None and qtd_inquilinos is None):
            eligibility_details["ocupacao_diversificacao"] = "failed_missing"
            eligibility_reasons["ocupacao_diversificacao"] = "Vacância ou diversificação indisponível (N/D)."
        elif vacancy_ok and diversification_ok:
            eligibility_details["ocupacao_diversificacao"] = "passed"
        else:
            eligibility_details["ocupacao_diversificacao"] = "failed"

    if passivo_sobre_ativo is None:
        eligibility_details["alavancagem"] = "failed_missing"
        eligibility_reasons["alavancagem"] = "Alavancagem bruta indisponível (N/D)."
    elif passivo_sobre_ativo <= MAX_LEVERAGE_PCT:
        eligibility_details["alavancagem"] = "passed"
    else:
        eligibility_details["alavancagem"] = "failed"

    if p_vp is None:
        eligibility_details["p_vp"] = "failed_missing"
        eligibility_reasons["p_vp"] = "P/VP indisponível (N/D)."
    elif p_vp < 1.0:
        eligibility_details["p_vp"] = "passed"
    else:
        eligibility_details["p_vp"] = "failed"

    if categoria == "papel":
        paper_values = (high_grade, max_cri)
        if high_grade is None or max_cri is None or legacy_safra not in {"ate_2026", "misto", "recentes"}:
            eligibility_details["sustentabilidade"] = "failed_missing"
            eligibility_reasons["sustentabilidade"] = "Métricas de crédito ou safra indisponíveis (N/D)."
        elif high_grade >= MIN_HIGH_GRADE_PCT and max_cri <= MAX_CRI_EXPOSURE_PCT:
            eligibility_details["sustentabilidade"] = "passed"
        else:
            eligibility_details["sustentabilidade"] = "failed"
    elif categoria in {"tijolo", "hibrido"}:
        if cobertura is None:
            eligibility_details["sustentabilidade"] = "failed_missing"
            eligibility_reasons["sustentabilidade"] = "Cobertura de renda indisponível (N/D)."
        elif cobertura >= MIN_DIVIDEND_COVERAGE_PCT:
            eligibility_details["sustentabilidade"] = "passed"
        else:
            eligibility_details["sustentabilidade"] = "failed"
    else:
        eligibility_details["sustentabilidade"] = "failed_missing"

    applicable = [
        status for status in eligibility_details.values()
        if status != "not_applicable"
    ]
    passed = sum(status == "passed" for status in applicable)
    eligibility_flag = f"{passed}/{len(applicable)}"

    campos_ausentes = _missing_fields(snapshot)
    if campos_ausentes:
        _append_aviso(
            avisos,
            "Campos ausentes preservados como N/D: " + ", ".join(campos_ausentes) + ".",
        )

    item.update(
        {
            "passivo_sobre_ativo_pct": passivo_sobre_ativo,
            "alavancagem_liquida_pl_pct": alavancagem_liquida,
            "cobertura_caixa_pct": cobertura,
            "reserva_sobre_rendimento": reserva_ratio,
            "flag_concentracao": flag_concentracao,
            "status_alavancagem": status_alavancagem,
            "status_cobertura": status_cobertura,
            "status_reserva": status_reserva,
            "status_geral": status_geral,
            "tem_alerta": tem_alerta,
            "eligibility_details": eligibility_details,
            "eligibility_reasons": eligibility_reasons,
            "eligibility_flag": eligibility_flag,
            "categoria": categoria,
            "legacy_cri_cutoff_flag": legacy_safra if legacy_safra in {"ate_2026", "misto", "recentes"} else "indisponivel",
            "campos_ausentes": campos_ausentes,
            "avisos": avisos,
            "fontes_por_campo": dict(snapshot.get("fontes_por_campo") or {}),
            "campos_revisao_necessaria": list(snapshot.get("campos_revisao_necessaria") or []),
            "gerado_em": snapshot.get("gerado_em"),
            "origem_projecao": snapshot.get("origem_projecao"),
        }
    )
    return item


DERIVED_FIELDS: tuple[str, ...] = (
    "passivo_sobre_ativo_pct",
    "alavancagem_liquida_pl_pct",
    "cobertura_caixa_pct",
    "reserva_sobre_rendimento",
)


def build_manual_snapshot(
    payload: Mapping[str, object],
    *,
    fonte: str = "manual",
    gerado_em: str | None = None,
    origem: str = "manual_snapshot_v1",
) -> dict[str, object]:
    """Monta o documento ``fii_snapshots`` a partir de um payload manual.

    Campos ausentes são persistidos como ``None`` (ausência explícita, nunca
    zero) e derivados só entram quando todos os operandos existem. Cada valor
    recebe proveniência em ``fontes_por_campo`` (``derivado:<fonte>`` para
    métricas calculadas).
    """
    data = dict(payload)
    ticker = str(data.get("ticker") or "").strip().upper()
    competencia = str(data.get("competencia") or "").strip()
    data["ticker"] = ticker
    data["competencia"] = competencia

    triage = build_triage(data)
    clean_fonte = str(fonte or "manual").strip() or "manual"
    fontes: dict[str, str] = {}
    persisted: dict[str, object] = {
        "ticker": ticker,
        "competencia": competencia,
    }
    for field in TRIAGE_FIELDS:
        if field in {"ticker", "competencia"}:
            continue
        value = triage.get(field)
        persisted[field] = value
        if value is not None:
            fontes[field] = clean_fonte
    for field in DERIVED_FIELDS:
        value = triage.get(field)
        persisted[field] = value
        if value is not None:
            fontes[field] = f"derivado:{clean_fonte}"
    persisted["fontes_por_campo"] = fontes
    persisted["campos_revisao_necessaria"] = list(
        triage.get("campos_revisao_necessaria") or []
    )
    persisted["gerado_em"] = gerado_em or triage.get("gerado_em")
    persisted["origem_projecao"] = origem
    return persisted


def latest_by_ticker(snapshots: Iterable[Mapping[str, object]]) -> list[dict[str, object]]:
    """Mantém apenas a maior ``competencia`` de cada ticker."""
    latest: dict[str, Mapping[str, object]] = {}
    for snapshot in snapshots:
        ticker = str(snapshot.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        current = latest.get(ticker)
        if current is None or str(snapshot.get("competencia") or "") > str(
            current.get("competencia") or ""
        ):
            latest[ticker] = snapshot
    return [build_triage(snapshot) for snapshot in latest.values()]


def filter_triage(
    items: Iterable[Mapping[str, object]],
    *,
    status_alavancagem: str | None = None,
    status_cobertura: str | None = None,
    p_vp_max: float | None = None,
    apenas_com_alerta: bool = False,
    categoria: str | None = None,
) -> list[dict[str, object]]:
    """Aplica os filtros públicos da triagem sem descartar campos N/D por engano."""
    filtered: list[dict[str, object]] = []
    for item in items:
        if status_alavancagem and item.get("status_alavancagem") != status_alavancagem:
            continue
        if status_cobertura and item.get("status_cobertura") != status_cobertura:
            continue
        if p_vp_max is not None:
            p_vp = _number(item.get("p_vp"))
            if p_vp is None or p_vp > p_vp_max:
                continue
        if categoria:
            fund_categoria = str(item.get("categoria") or "desconhecido").strip().lower()
            if fund_categoria != categoria:
                continue
        if apenas_com_alerta and not item.get("tem_alerta"):
            continue
        filtered.append(dict(item))
    filtered.sort(key=lambda row: str(row.get("ticker") or ""))
    return filtered
