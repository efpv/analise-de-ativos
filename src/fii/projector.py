"""Projeção materializada ``fii_snapshots/{ticker}_{YYYY}_{MM}``.

Resolução da decisão pendente #6 do PRD (D5 na SPEC):
- ``fii_indicadores_mensais`` é a **única fonte de verdade**.
- ``fii_snapshots`` é derivada exclusivamente por este módulo usando precedência
  explícita por domínio, preservando ``None`` para qualquer campo ausente e
  registrando ``fontes_por_campo`` e ``campos_revisao_necessaria``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Mapping, Sequence

from src.fii.models import FieldObservation

REGULATORY_PRECEDENCE = ("cvm_inf_mensal", "ri_pdf", "fundosnet_pdf")
REPORT_PRECEDENCE = ("ri_pdf", "fundosnet_pdf", "cvm_inf_mensal")
DEFAULT_MARKET_PRECEDENCE = ("brapi", "bolsai")

REGULATORY_FIELDS = frozenset(
    {
        "patrimonio_liquido",
        "ativo_total",
        "passivo_total",
        "obrigacoes_cri",
        "caixa_tvm",
        "qtd_cotas",
        "valor_patrimonial_cota",
    }
)
REPORT_FIELDS = frozenset(
    {
        "qtd_ativos",
        "qtd_inquilinos",
        "peso_maior_inquilino_pct",
        "receita_atipica_pct",
        "receita_tipica_pct",
        "wale_anos",
        "vacancia_fisica_pct",
        "vacancia_financeira_pct",
        "resultado_caixa_cota",
        "resultado_contabil_cota",
        "rendimento_distribuido_cota",
        "reserva_acumulada_cota",
        "cobertura_caixa_pct",
        "guidance_min_cota",
        "guidance_max_cota",
    }
)
MARKET_FIELDS = frozenset(
    {
        "preco",
        "p_vp",
        "liquidez_diaria_media",
        "dy_12m",
        "valor_mercado",
    }
)

SNAPSHOT_NUMERIC_FIELDS = tuple(sorted(REGULATORY_FIELDS | REPORT_FIELDS | MARKET_FIELDS))


def _precedence_for(
    field: str, market_providers: tuple[str, ...] | None
) -> tuple[str, ...]:
    market = (
        DEFAULT_MARKET_PRECEDENCE
        if market_providers is None
        else market_providers
    )
    if field in REGULATORY_FIELDS:
        return REGULATORY_PRECEDENCE + tuple(p for p in market if p not in REGULATORY_PRECEDENCE)
    if field in REPORT_FIELDS:
        return REPORT_PRECEDENCE + tuple(p for p in market if p not in REPORT_PRECEDENCE)
    if field in MARKET_FIELDS:
        return market
    return REGULATORY_PRECEDENCE + market


def _pick_observation(
    docs_by_source: Mapping[str, Mapping[str, object]],
    field: str,
    precedence: tuple[str, ...],
    *,
    strict_sources: bool = False,
) -> tuple[str | None, FieldObservation | None]:
    ordered_sources = list(precedence)
    if not strict_sources:
        ordered_sources.extend(
            src for src in sorted(docs_by_source.keys()) if src not in precedence
        )
    for source in ordered_sources:
        doc = docs_by_source.get(source)
        if not doc:
            continue
        campos = doc.get("campos")
        if not isinstance(campos, Mapping):
            continue
        obs = campos.get(field)
        if not isinstance(obs, Mapping):
            continue
        if obs.get("estado_validacao") == "rejeitado":
            continue
        if obs.get("valor") is None:
            continue
        return source, obs  # type: ignore[return-value]
    return None, None


def build_snapshot(
    ticker: str,
    competencia: str,
    monthly_docs: Sequence[Mapping[str, object]],
    *,
    market_providers: tuple[str, ...] | None = None,
    gerado_em: str | None = None,
    categoria: str | None = None,
    segmento: str | None = None,
) -> dict[str, object]:
    """Deriva um documento ``fii_snapshots/{ticker}_{YYYY}_{MM}`` sem inventar zeros.

    ``categoria`` e ``segmento`` vêm do cadastro/configuração (nunca de
    ``Segmento_Atuacao`` da CVM) e são persistidos no snapshot para que a
    triagem não dependa de releitura do cadastro a cada consulta.
    """
    docs_by_source: dict[str, Mapping[str, object]] = {}
    for doc in monthly_docs:
        source = str(doc.get("fonte") or "").strip()
        if not source:
            continue
        docs_by_source[source] = doc

    category_clean = str(categoria).strip().lower() if categoria is not None else ""
    segment_clean = str(segmento).strip() if segmento is not None else ""
    snapshot: dict[str, object] = {
        "ticker": ticker,
        "competencia": competencia,
        "categoria": category_clean or None,
        "segmento": segment_clean or None,
    }
    fontes_por_campo: dict[str, str] = {}
    campos_revisao: list[str] = []

    for field in SNAPSHOT_NUMERIC_FIELDS:
        source, obs = _pick_observation(
            docs_by_source,
            field,
            _precedence_for(field, market_providers),
            strict_sources=field in MARKET_FIELDS,
        )
        if source is None or obs is None:
            snapshot[field] = None
            continue
        snapshot[field] = obs["valor"]
        fontes_por_campo[field] = source
        if obs.get("estado_validacao") == "revisao_necessaria":
            campos_revisao.append(field)

    preco = snapshot.get("preco")
    valor_patrimonial_cota = snapshot.get("valor_patrimonial_cota")
    snapshot["p_vp"] = None
    fontes_por_campo.pop("p_vp", None)
    preco_source = fontes_por_campo.get("preco")
    nav_source = fontes_por_campo.get("valor_patrimonial_cota")
    allowed_market_sources = (
        DEFAULT_MARKET_PRECEDENCE
        if market_providers is None
        else market_providers
    )
    if (
        preco_source in allowed_market_sources
        and nav_source == "cvm_inf_mensal"
        and isinstance(preco, (int, float))
        and not isinstance(preco, bool)
        and isinstance(valor_patrimonial_cota, (int, float))
        and not isinstance(valor_patrimonial_cota, bool)
        and preco > 0
        and valor_patrimonial_cota > 0
    ):
        snapshot["p_vp"] = round(preco / valor_patrimonial_cota, 4)
        fontes_por_campo["p_vp"] = (
            f"derivado:{fontes_por_campo.get('preco', 'indisponivel')}+"
            f"{fontes_por_campo.get('valor_patrimonial_cota', 'indisponivel')}"
        )

    # Derivados opcionais de triagem: somente quando todos os operandos são não nulos.
    passivo = snapshot.get("passivo_total")
    ativo = snapshot.get("ativo_total")
    if isinstance(passivo, (int, float)) and isinstance(ativo, (int, float)) and ativo > 0:
        snapshot["passivo_sobre_ativo_pct"] = round((passivo / ativo) * 100.0, 4)
    else:
        snapshot["passivo_sobre_ativo_pct"] = None

    obrig = snapshot.get("obrigacoes_cri")
    caixa = snapshot.get("caixa_tvm")
    pl = snapshot.get("patrimonio_liquido")
    if (
        isinstance(obrig, (int, float))
        and isinstance(caixa, (int, float))
        and isinstance(pl, (int, float))
        and pl > 0
    ):
        divida_liquida = max(0.0, float(obrig) - float(caixa))
        snapshot["alavancagem_liquida_pl_pct"] = round(
            (divida_liquida / float(pl)) * 100.0, 4
        )
    else:
        snapshot["alavancagem_liquida_pl_pct"] = None

    res_caixa = snapshot.get("resultado_caixa_cota")
    rend = snapshot.get("rendimento_distribuido_cota")
    if (
        isinstance(res_caixa, (int, float))
        and isinstance(rend, (int, float))
        and rend > 0
    ):
        snapshot["cobertura_caixa_pct"] = round((res_caixa / rend) * 100.0, 4)
    elif snapshot.get("cobertura_caixa_pct") is None:
        snapshot["cobertura_caixa_pct"] = None

    snapshot["fontes_por_campo"] = fontes_por_campo
    snapshot["campos_revisao_necessaria"] = sorted(set(campos_revisao))
    snapshot["gerado_em"] = gerado_em or datetime.now(timezone.utc).isoformat()
    snapshot["origem_projecao"] = "pipeline_fiis_v1"
    return snapshot
