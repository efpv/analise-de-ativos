"""Orquestração do pipeline de dados de FIIs (F1: cadastro, CVM, mercado opcional e projeção)."""

from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Callable, Mapping, Sequence

from src.fii.config import FiiConfigurationError, FiiSettings, load_fii_settings
from src.fii.http_client import HttpClientError, SafeHttpClient
from src.fii.models import (
    CategoriaFii,
    DiscoveredReport,
    FiiRunSummary,
    RunMode,
    RunScope,
    RunStatus,
    TickerRunResult,
    UniverseEntry,
)
from src.fii.pdf.extractor import extract_pdf_report
from src.fii.pdf.reader import read_pdf_bytes
from src.fii.projector import build_snapshot
from src.fii.repository import (
    FiiRepository,
    make_indicator_doc_id,
    make_report_id_by_sha256,
    make_report_id_by_url,
    make_snapshot_doc_id,
    merge_monthly_fields,
)
from src.fii.sources.base import MarketProvider
from src.fii.sources.cvm import (
    SOURCE_CADASTRO,
    SOURCE_INF_MENSAL,
    CvmMonthlyBundle,
    load_cvm_bundle,
    resolve_cnpj_for_ticker,
)
from src.fii.sources.fundosnet import discover_fundosnet_reports
from src.fii.sources.market_factory import (
    build_market_providers,
    unavailable_provider_reason,
)
from src.fii.sources.official_urls import OfficialUrlsDiscoverer
from src.fii.universe import load_official_configs, resolve_universe

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _generate_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}_{uuid.uuid4().hex[:8]}"


def _build_cadastro_doc(
    entry: UniverseEntry,
    *,
    existing: Mapping[str, object] | None,
    cnpj: str | None,
    cvm_bundle: CvmMonthlyBundle,
    ultima_competencia: str | None,
    ultimo_relatorio_id: str | None,
    now_iso: str,
) -> dict[str, object]:
    cvm_rec = cvm_bundle.cadastro_by_cnpj.get(cnpj) if cnpj else None
    fontes = list(entry.fontes_cadastro)
    if cvm_rec:
        if cvm_rec.codigo_cvm or cvm_rec.situacao:
            fontes.append(SOURCE_CADASTRO)
        fontes.append(SOURCE_INF_MENSAL)

    existing_override = bool((existing or {}).get("categoria_override_manual"))
    if existing_override:
        categoria = (existing or {}).get("categoria") or entry.categoria
        categoria_origem = (existing or {}).get("categoria_origem") or "manual"
    else:
        categoria = entry.categoria
        categoria_origem = entry.categoria_origem

    urls_oficiais = list(
        dict.fromkeys(
            list((existing or {}).get("urls_oficiais") or []) + list(entry.urls_oficiais)
        )
    )
    prev_comp = (existing or {}).get("ultima_competencia")
    latest_comp = max(
        [c for c in (prev_comp, ultima_competencia) if isinstance(c, str) and c],
        default=None,
    )

    identificadores = dict((existing or {}).get("identificadores_regulatorios") or {})
    if cvm_rec:
        if cvm_rec.codigo_cvm:
            identificadores["codigo_cvm"] = cvm_rec.codigo_cvm
        if cvm_rec.isin:
            identificadores["isin"] = cvm_rec.isin
        if cvm_rec.classe_anbima:
            identificadores["classe_anbima"] = cvm_rec.classe_anbima

    return {
        "ticker": entry.ticker,
        "nome": (cvm_rec.nome if cvm_rec and cvm_rec.nome else None)
        or entry.nome
        or (existing or {}).get("nome"),
        "cnpj": cnpj or (existing or {}).get("cnpj"),
        "identificadores_regulatorios": identificadores,
        "administrador": (cvm_rec.administrador if cvm_rec and cvm_rec.administrador else None)
        or (existing or {}).get("administrador"),
        "gestor": (existing or {}).get("gestor"),
        "segmento": (cvm_rec.segmento if cvm_rec and cvm_rec.segmento else None)
        or (existing or {}).get("segmento"),
        "situacao": (cvm_rec.situacao if cvm_rec and cvm_rec.situacao else None)
        or (existing or {}).get("situacao"),
        "categoria": categoria,
        "categoria_origem": categoria_origem,
        "categoria_override_manual": existing_override,
        "fontes_cadastro": sorted(set(fontes)),
        "urls_oficiais": urls_oficiais,
        "ultima_competencia": latest_comp,
        "ultimo_relatorio_id": ultimo_relatorio_id or (existing or {}).get("ultimo_relatorio_id"),
        "ultima_verificacao_em": now_iso,
        "atualizado_em": now_iso,
    }


def _record_source_status(
    fontes_status: dict[str, dict[str, object]],
    source: str,
    *,
    ok: bool = False,
    falha: bool = False,
    indisponivel: bool = False,
    motivo: str | None = None,
) -> None:
    entry = fontes_status.setdefault(
        source,
        {"ok": 0, "falhas": 0, "indisponivel": False, "motivo_sanitizado": None},
    )
    if ok:
        entry["ok"] = int(entry["ok"]) + 1  # type: ignore[arg-type]
    if falha:
        entry["falhas"] = int(entry["falhas"]) + 1  # type: ignore[arg-type]
    if indisponivel:
        entry["indisponivel"] = True
    if motivo and not entry["motivo_sanitizado"]:
        entry["motivo_sanitizado"] = motivo


def _compute_run_status(
    *,
    total_processados: int,
    has_failures: bool,
    has_unavailable_source: bool,
) -> RunStatus:
    if not has_failures and not has_unavailable_source:
        return "concluido"
    if total_processados > 0:
        return "concluido_parcial"
    return "falha"


def run(
    *,
    modo: RunMode = "incremental",
    escopo: RunScope = "piloto",
    tickers: tuple[str, ...] | None = None,
    settings: FiiSettings | None = None,
    client=None,
    http_client: SafeHttpClient | None = None,
    market_providers: Sequence[MarketProvider] | None = None,
    dry_run: bool = False,
    run_id: str | None = None,
    origem: str = "cli",
    progress_callback: Callable[[dict[str, object]], None] | None = None,
) -> FiiRunSummary:
    """Executa uma rodada do pipeline de FIIs com isolamento de falhas e ``dry_run`` hermético."""
    started_perf = time.perf_counter()
    started_iso = _utc_now_iso()
    effective_run_id = run_id or _generate_run_id()

    effective_settings = settings or load_fii_settings(resolve_adc_project=not dry_run)
    official_configs = load_official_configs(effective_settings.official_urls_file)
    universe = resolve_universe(
        effective_settings,
        escopo=escopo,
        explicit_tickers=tickers,
        official_configs=official_configs,
    )

    repo = None if dry_run else FiiRepository(effective_settings, client=client)
    owns_http = http_client is None
    safe_http = http_client or SafeHttpClient(
        timeout=effective_settings.http_timeout_seconds,
        rate_limit_rps=effective_settings.rate_limit_rps,
        max_retries=effective_settings.max_retries,
        retry_backoff=effective_settings.retry_backoff,
        max_retry_after_seconds=effective_settings.max_retry_after_seconds,
    )

    active_providers = (
        tuple(market_providers)
        if market_providers is not None
        else build_market_providers(effective_settings)
    )
    official_discoverer = OfficialUrlsDiscoverer()
    contadores = {
        "encontrados": len(universe),
        "novos": 0,
        "processados_docs": 0,
        "ignorados_duplicados": 0,
        "falhos": 0,
        "revisao_necessaria": 0,
        "conflitos": 0,
        "downloads": 0,
    }
    downloads_remaining = effective_settings.max_downloads_per_run
    max_pdf_bytes = effective_settings.max_pdf_mb * 1024 * 1024
    fontes_status: dict[str, dict[str, object]] = {}
    resultados: list[TickerRunResult] = []
    history_months = effective_settings.history_months if modo == "completa" else min(3, effective_settings.history_months)

    def _emit_progress(etapa: str, ticker_atual: str | None) -> None:
        now_iso = _utc_now_iso()
        payload: dict[str, object] = {
            "run_id": effective_run_id,
            "status": "executando",
            "modo": modo,
            "escopo": escopo,
            "origem": origem,
            "iniciado_em": started_iso,
            "atualizado_em": now_iso,
            "finalizado_em": None,
            "duracao_ms": int((time.perf_counter() - started_perf) * 1000),
            "etapa_atual": etapa,
            "ticker_atual": ticker_atual,
            "total_tickers": len(universe),
            "processados": len(resultados),
            "contadores": dict(contadores),
            "fontes_status": {k: dict(v) for k, v in fontes_status.items()},
            "resultados_por_ticker": [r.to_dict() for r in resultados],
            "erro_resumo": None,
        }
        if repo is not None:
            repo.save_execution(effective_run_id, payload)
        if progress_callback is not None:
            progress_callback(payload)

    try:
        _emit_progress("cadastro", None)
        cvm_bundle = load_cvm_bundle(
            cadastro_url=effective_settings.cvm_cadastro_url,
            inf_mensal_url=effective_settings.cvm_inf_mensal_url,
            client=safe_http,
            history_months=history_months,
            coletado_em=started_iso,
        )
        if "fonte_nao_configurada" in cvm_bundle.avisos:
            _record_source_status(
                fontes_status,
                SOURCE_INF_MENSAL,
                indisponivel=True,
                motivo="fonte_nao_configurada",
            )
        elif cvm_bundle.erros:
            _record_source_status(
                fontes_status,
                SOURCE_INF_MENSAL,
                falha=True,
                motivo=cvm_bundle.erros[0],
            )
        else:
            _record_source_status(fontes_status, SOURCE_INF_MENSAL, ok=True)

        # Sinaliza provedores configurados via env sem adaptador carregado nesta fase.
        loaded_names = {p.name for p in active_providers}
        for configured_name in effective_settings.market_providers:
            if configured_name not in loaded_names:
                _record_source_status(
                    fontes_status,
                    configured_name,
                    indisponivel=True,
                    motivo=unavailable_provider_reason(
                        configured_name, effective_settings
                    ),
                )

        # Em memória por execução para projetar snapshots sem releitura extra em dry_run.
        for entry in universe:
            elapsed = time.perf_counter() - started_perf
            if elapsed >= effective_settings.run_timeout_seconds:
                logger.warning(
                    "fii_run_timeout_atingido",
                    extra={"run_id": effective_run_id, "ticker": entry.ticker},
                )
                contadores["falhos"] += 1
                resultados.append(
                    TickerRunResult(
                        ticker=entry.ticker,
                        status="falha",
                        erros=("run_timeout_excedido",),
                    )
                )
                continue

            t_start = time.perf_counter()
            now_iso = _utc_now_iso()
            ticker_erros: list[str] = []
            ticker_avisos: list[str] = []
            touched_comps: set[str] = set()
            ticker_campos = 0
            ticker_revisao = 0
            ticker_conflitos = 0
            ticker_relatorios_novos = 0
            ultimo_relatorio_id: str | None = None
            monthly_docs_for_projection: dict[str, list[dict[str, object]]] = {}
            writes: list[tuple[str, str, dict[str, object]]] = []

            try:
                existing_fii = repo.get_fii(entry.ticker) if repo is not None else None
                cnpj, cnpj_warning = resolve_cnpj_for_ticker(
                    entry.ticker,
                    configured_cnpj=entry.cnpj,
                    bundle=cvm_bundle,
                )
                if cnpj_warning:
                    ticker_avisos.append(cnpj_warning)

                # 1. Indicadores CVM por competência
                if cnpj and cnpj in cvm_bundle.indicadores_by_cnpj:
                    for comp, campos in sorted(cvm_bundle.indicadores_by_cnpj[cnpj].items()):
                        doc_id = make_indicator_doc_id(entry.ticker, comp, SOURCE_INF_MENSAL)
                        existing_ind = repo.get_indicator(doc_id) if repo is not None else None
                        merged_campos, conflitos, new_conf = merge_monthly_fields(
                            existing_ind,
                            campos,
                            fonte=SOURCE_INF_MENSAL,
                            detectado_em=now_iso,
                        )
                        ticker_conflitos += new_conf
                        ticker_campos += sum(
                            1 for obs in merged_campos.values() if obs.get("valor") is not None
                        )
                        ticker_revisao += sum(
                            1
                            for obs in merged_campos.values()
                            if obs.get("estado_validacao") == "revisao_necessaria"
                        )
                        payload: dict[str, object] = {
                            "doc_id": doc_id,
                            "ticker": entry.ticker,
                            "competencia": comp,
                            "fonte": SOURCE_INF_MENSAL,
                            "tipo_fonte": "regulatorio",
                            "coletado_em": now_iso,
                            "documento_id": None,
                            "campos": merged_campos,
                            "conflitos": conflitos,
                            "avisos": [
                                a for a in cvm_bundle.avisos if cnpj in a and comp in a
                            ],
                        }
                        writes.append(("fii_indicadores_mensais", doc_id, payload))
                        monthly_docs_for_projection.setdefault(comp, []).append(payload)
                        touched_comps.add(comp)
                        if existing_ind is None:
                            contadores["novos"] += 1

                # 2. Descoberta, download, deduplicação e extração de relatórios gerenciais PDF (F2)
                effective_urls = tuple(
                    dict.fromkeys(
                        list(entry.urls_oficiais)
                        + list((existing_fii or {}).get("urls_oficiais") or [])
                    )
                )
                discovered: list[DiscoveredReport] = []
                if effective_settings.fundosnet_url:
                    fnet_reports, fnet_issue = discover_fundosnet_reports(
                        entry.ticker,
                        cnpj=cnpj or (existing_fii or {}).get("cnpj"),
                        fundosnet_url=effective_settings.fundosnet_url,
                        max_items=effective_settings.max_reports_per_ticker,
                        client=safe_http,
                    )
                    discovered.extend(fnet_reports)
                    if fnet_issue == "fonte_bloqueada_sem_contorno":
                        _record_source_status(
                            fontes_status,
                            "fundosnet",
                            indisponivel=True,
                            motivo=fnet_issue,
                        )
                        ticker_avisos.append(fnet_issue)
                    elif fnet_issue and fnet_issue not in (
                        "fundosnet_nao_configurado",
                        "cnpj_ausente_para_fundosnet",
                    ):
                        _record_source_status(
                            fontes_status, "fundosnet", falha=True, motivo=fnet_issue
                        )
                        ticker_erros.append(fnet_issue)
                    elif fnet_reports:
                        _record_source_status(fontes_status, "fundosnet", ok=True)
                if effective_urls and len(discovered) < effective_settings.max_reports_per_ticker:
                    remaining_for_ticker = effective_settings.max_reports_per_ticker - len(discovered)
                    seen_urls = {r.url_oficial for r in discovered}
                    for item in official_discoverer.discover(
                        entry.ticker,
                        official_urls=effective_urls,
                        max_items=remaining_for_ticker,
                        client=safe_http,
                    ):
                        if item.url_oficial not in seen_urls:
                            discovered.append(item)
                            seen_urls.add(item.url_oficial)

                existing_override = bool((existing_fii or {}).get("categoria_override_manual"))
                configured_cat: CategoriaFii = (
                    (existing_fii or {}).get("categoria")
                    if existing_override
                    else (
                        entry.categoria
                        if entry.categoria != "desconhecido"
                        else ((existing_fii or {}).get("categoria") or "desconhecido")
                    )
                )  # type: ignore[assignment]

                for report in discovered[: effective_settings.max_reports_per_ticker]:
                    if modo == "incremental" and repo is not None:
                        already = repo.find_processed_report_by_url(entry.ticker, report.url_oficial)
                        if already is not None:
                            contadores["ignorados_duplicados"] += 1
                            continue

                    if downloads_remaining <= 0:
                        ticker_avisos.append("limite_downloads_atingido")
                        break

                    downloads_remaining -= 1
                    contadores["downloads"] += 1
                    pdf_bytes: bytes | None = None
                    try:
                        # Nunca faz HEAD prévio (achado F0: Fundos.NET WAF retorna 520 em HEAD).
                        pdf_bytes, _ = safe_http.get_bytes(
                            report.url_oficial,
                            max_bytes=max_pdf_bytes,
                        )
                    except HttpClientError as exc:
                        fail_id = make_report_id_by_url(entry.ticker, report.url_oficial)
                        writes.append(
                            (
                                "fii_relatorios_gerenciais",
                                fail_id,
                                {
                                    "relatorio_id": fail_id,
                                    "ticker": entry.ticker,
                                    "competencia": report.competencia_sugerida,
                                    "data_publicacao": report.data_publicacao,
                                    "tipo_documento": "relatorio_gerencial",
                                    "fonte_descoberta": report.fonte_descoberta,
                                    "url_oficial": report.url_oficial,
                                    "nome_arquivo": report.nome_arquivo,
                                    "formato": "pdf",
                                    "tamanho_bytes": None,
                                    "sha256": None,
                                    "categoria_aplicada": configured_cat,
                                    "descoberto_em": now_iso,
                                    "baixado_em": None,
                                    "processado_em": None,
                                    "status": "falha_download",
                                    "paginas_total": None,
                                    "texto_extraivel": None,
                                    "resumo_informativo": None,
                                    "extracao": {},
                                    "erro_codigo": exc.code,
                                    "erro_mensagem": str(exc)[:240],
                                },
                            )
                        )
                        contadores["falhos"] += 1
                        ticker_erros.append(f"pdf_download:{exc.code}")
                        continue

                    try:
                        read_result = read_pdf_bytes(pdf_bytes, max_bytes=max_pdf_bytes)
                    finally:
                        # D7: descartar bytes do PDF imediatamente após leitura.
                        pdf_bytes = None

                    relatorio_id = make_report_id_by_sha256(entry.ticker, read_result.sha256)
                    if repo is not None:
                        existing_rep = repo.get_report(relatorio_id)
                        if existing_rep and existing_rep.get("status") == "processado":
                            contadores["ignorados_duplicados"] += 1
                            continue

                    pdf_source = (
                        "fundosnet_pdf" if report.fonte_descoberta == "fundosnet" else "ri_pdf"
                    )
                    if read_result.status != "processado":
                        writes.append(
                            (
                                "fii_relatorios_gerenciais",
                                relatorio_id,
                                {
                                    "relatorio_id": relatorio_id,
                                    "ticker": entry.ticker,
                                    "competencia": report.competencia_sugerida,
                                    "data_publicacao": report.data_publicacao,
                                    "tipo_documento": "relatorio_gerencial",
                                    "fonte_descoberta": report.fonte_descoberta,
                                    "url_oficial": report.url_oficial,
                                    "nome_arquivo": report.nome_arquivo,
                                    "formato": "pdf",
                                    "tamanho_bytes": read_result.tamanho_bytes,
                                    "sha256": read_result.sha256,
                                    "categoria_aplicada": configured_cat,
                                    "descoberto_em": now_iso,
                                    "baixado_em": now_iso,
                                    "processado_em": now_iso,
                                    "status": read_result.status,
                                    "paginas_total": read_result.paginas_total,
                                    "texto_extraivel": read_result.texto_extraivel,
                                    "resumo_informativo": None,
                                    "extracao": {},
                                    "erro_codigo": read_result.erro_codigo,
                                    "erro_mensagem": read_result.erro_mensagem,
                                },
                            )
                        )
                        if read_result.status == "revisao_necessaria":
                            contadores["revisao_necessaria"] += 1
                            ticker_revisao += 1
                            ticker_avisos.append(read_result.erro_codigo or "pdf_sem_texto")
                        else:
                            contadores["falhos"] += 1
                            ticker_erros.append(read_result.erro_codigo or "pdf_invalido")
                        continue

                    extraction = extract_pdf_report(
                        read_result.paginas,
                        expected_ticker=entry.ticker,
                        fonte=pdf_source,
                        coletado_em=now_iso,
                        configured_categoria=configured_cat,
                        categoria_override_manual=existing_override,
                        competencia_sugerida=report.competencia_sugerida,
                    )
                    comp = extraction.classification.competencia
                    writes.append(
                        (
                            "fii_relatorios_gerenciais",
                            relatorio_id,
                            {
                                "relatorio_id": relatorio_id,
                                "ticker": entry.ticker,
                                "competencia": comp,
                                "data_publicacao": report.data_publicacao,
                                "tipo_documento": "relatorio_gerencial",
                                "fonte_descoberta": report.fonte_descoberta,
                                "url_oficial": report.url_oficial,
                                "nome_arquivo": report.nome_arquivo,
                                "formato": "pdf",
                                "tamanho_bytes": read_result.tamanho_bytes,
                                "sha256": read_result.sha256,
                                "categoria_aplicada": extraction.classification.categoria_aplicada,
                                "descoberto_em": now_iso,
                                "baixado_em": now_iso,
                                "processado_em": now_iso,
                                "status": "processado",
                                "paginas_total": read_result.paginas_total,
                                "texto_extraivel": True,
                                "resumo_informativo": extraction.resumo_informativo,
                                "extracao": extraction.extracao,
                                "erro_codigo": None,
                                "erro_mensagem": None,
                            },
                        )
                    )
                    contadores["processados_docs"] += 1
                    ticker_relatorios_novos += 1
                    ultimo_relatorio_id = relatorio_id
                    ticker_avisos.extend(extraction.avisos)

                    if comp and extraction.extracao:
                        doc_id = make_indicator_doc_id(entry.ticker, comp, pdf_source)
                        existing_ind = repo.get_indicator(doc_id) if repo is not None else None
                        merged_campos, conflitos, new_conf = merge_monthly_fields(
                            existing_ind,
                            extraction.extracao,
                            fonte=pdf_source,
                            detectado_em=now_iso,
                        )
                        ticker_conflitos += new_conf
                        ticker_campos += sum(
                            1 for obs in merged_campos.values() if obs.get("valor") is not None
                        )
                        ticker_revisao += sum(
                            1
                            for obs in merged_campos.values()
                            if obs.get("estado_validacao") == "revisao_necessaria"
                        )
                        payload = {
                            "doc_id": doc_id,
                            "ticker": entry.ticker,
                            "competencia": comp,
                            "fonte": pdf_source,
                            "tipo_fonte": "relatorio_oficial",
                            "coletado_em": now_iso,
                            "documento_id": relatorio_id,
                            "campos": merged_campos,
                            "conflitos": conflitos,
                            "avisos": list(extraction.avisos),
                        }
                        writes.append(("fii_indicadores_mensais", doc_id, payload))
                        monthly_docs_for_projection.setdefault(comp, []).append(payload)
                        touched_comps.add(comp)
                        if existing_ind is None:
                            contadores["novos"] += 1

                # Mercado só complementa a competência oficial mais recente, nunca um mês diferente.
                market_comp = max(touched_comps) if touched_comps else None
                if market_comp:
                    for provider in active_providers:
                        supports_ticker = getattr(provider, "supports_ticker", None)
                        if callable(supports_ticker) and not supports_ticker(entry.ticker):
                            continue
                        try:
                            market_obs = provider.fetch_quotes_and_multiples(
                                entry.ticker, safe_http
                            )
                            if not market_obs:
                                _record_source_status(
                                    fontes_status,
                                    provider.name,
                                    indisponivel=True,
                                    motivo="sem_dados",
                                )
                                continue

                            observed_competencies = {
                                str(obs.get("competencia") or "")
                                for obs in market_obs.values()
                                if isinstance(obs, Mapping)
                            }
                            if observed_competencies != {market_comp}:
                                _record_source_status(
                                    fontes_status,
                                    provider.name,
                                    indisponivel=True,
                                    motivo="competencia_nao_correspondente",
                                )
                                ticker_avisos.append(
                                    "mercado_competencia_nao_correspondente"
                                )
                                continue

                            doc_id = make_indicator_doc_id(
                                entry.ticker, market_comp, provider.name
                            )
                            existing_ind = (
                                repo.get_indicator(doc_id) if repo is not None else None
                            )
                            merged_campos, conflitos, new_conf = merge_monthly_fields(
                                existing_ind,
                                market_obs,
                                fonte=provider.name,
                                detectado_em=now_iso,
                            )
                            ticker_conflitos += new_conf
                            ticker_campos += sum(
                                1
                                for obs in merged_campos.values()
                                if obs.get("valor") is not None
                            )
                            ticker_revisao += sum(
                                1
                                for obs in merged_campos.values()
                                if obs.get("estado_validacao") == "revisao_necessaria"
                            )
                            payload = {
                                "doc_id": doc_id,
                                "ticker": entry.ticker,
                                "competencia": market_comp,
                                "fonte": provider.name,
                                "tipo_fonte": "mercado",
                                "coletado_em": now_iso,
                                "documento_id": None,
                                "campos": merged_campos,
                                "conflitos": conflitos,
                                "avisos": [],
                            }
                            writes.append(
                                ("fii_indicadores_mensais", doc_id, payload)
                            )
                            monthly_docs_for_projection.setdefault(
                                market_comp, []
                            ).append(payload)
                            if existing_ind is None:
                                contadores["novos"] += 1
                            _record_source_status(
                                fontes_status, provider.name, ok=True
                            )
                            break
                        except (RuntimeError, ValueError) as exc:
                            _record_source_status(
                                fontes_status,
                                provider.name,
                                falha=True,
                                motivo=type(exc).__name__,
                            )
                            ticker_avisos.append(
                                f"provedor_mercado_indisponivel:{provider.name}"
                            )
                            logger.warning(
                                "fii_market_provider_falhou",
                                extra={
                                    "run_id": effective_run_id,
                                    "ticker": entry.ticker,
                                    "fonte": provider.name,
                                    "erro_tipo": type(exc).__name__,
                                },
                            )

                # 4. Cadastro mestre fiis/{ticker}
                latest_comp = max(touched_comps) if touched_comps else None
                cadastro_doc = _build_cadastro_doc(
                    entry,
                    existing=existing_fii,
                    cnpj=cnpj,
                    cvm_bundle=cvm_bundle,
                    ultima_competencia=latest_comp,
                    ultimo_relatorio_id=ultimo_relatorio_id,
                    now_iso=now_iso,
                )
                writes.append(("fiis", entry.ticker, cadastro_doc))

                # 4. Projeção fii_snapshots/{ticker}_{YYYY}_{MM} (exclusiva via projector)
                for comp in sorted(touched_comps):
                    docs_for_comp = list(monthly_docs_for_projection.get(comp, ()))
                    if repo is not None:
                        existing_comp_docs = repo.list_indicadores(
                            entry.ticker, competencia_inicio=comp, competencia_fim=comp
                        )
                        seen_sources = {str(d.get("fonte") or "") for d in docs_for_comp}
                        for doc in existing_comp_docs:
                            src = str(doc.get("fonte") or "")
                            if src and src not in seen_sources:
                                docs_for_comp.append(doc)
                    snap = build_snapshot(
                        entry.ticker,
                        comp,
                        docs_for_comp,
                        market_providers=effective_settings.market_providers,
                        gerado_em=now_iso,
                        categoria=cadastro_doc.get("categoria"),
                        segmento=cadastro_doc.get("segmento"),
                    )
                    writes.append(("fii_snapshots", make_snapshot_doc_id(entry.ticker, comp), snap))

                if repo is not None:
                    repo.write_documents(writes)
                    repo.heartbeat_lock(effective_run_id)

                contadores["conflitos"] += ticker_conflitos
                contadores["revisao_necessaria"] += ticker_revisao
                if ticker_erros:
                    ticker_status = "parcial"
                elif ticker_avisos:
                    ticker_status = "parcial"
                else:
                    ticker_status = "ok"
                resultados.append(
                    TickerRunResult(
                        ticker=entry.ticker,
                        status=ticker_status,  # type: ignore[arg-type]
                        competencias_atualizadas=tuple(sorted(touched_comps)),
                        relatorios_novos=ticker_relatorios_novos,
                        campos_extraidos=ticker_campos,
                        campos_revisao=ticker_revisao,
                        conflitos=ticker_conflitos,
                        erros=tuple(ticker_erros),
                        avisos=tuple(ticker_avisos),
                        duracao_ms=int((time.perf_counter() - t_start) * 1000),
                    )
                )
            except Exception as exc:
                contadores["falhos"] += 1
                resultados.append(
                    TickerRunResult(
                        ticker=entry.ticker,
                        status="falha",
                        erros=(type(exc).__name__,),
                        duracao_ms=int((time.perf_counter() - t_start) * 1000),
                    )
                )
                logger.warning(
                    "fii_ticker_falhou",
                    extra={
                        "run_id": effective_run_id,
                        "ticker": entry.ticker,
                        "erro_tipo": type(exc).__name__,
                    },
                )
            _emit_progress("persistencia", entry.ticker)

        has_failures = contadores["falhos"] > 0 or any(
            int(v.get("falhas", 0)) > 0 for v in fontes_status.values()
        )
        has_unavailable = any(
            bool(v.get("indisponivel"))
            for v in fontes_status.values()
        )
        final_status = _compute_run_status(
            total_processados=sum(1 for r in resultados if r.status != "falha"),
            has_failures=has_failures,
            has_unavailable_source=has_unavailable,
        )
        finished_iso = _utc_now_iso()
        duracao_ms = int((time.perf_counter() - started_perf) * 1000)

        summary = FiiRunSummary(
            run_id=effective_run_id,
            status=final_status,
            modo=modo,
            escopo=escopo,
            origem=origem,
            iniciado_em=started_iso,
            atualizado_em=finished_iso,
            finalizado_em=finished_iso,
            duracao_ms=duracao_ms,
            etapa_atual="finalizado",
            ticker_atual=resultados[-1].ticker if resultados else None,
            total_tickers=len(universe),
            processados=len(resultados),
            contadores=contadores,
            fontes_status=fontes_status,
            resultados_por_ticker=tuple(resultados),
            erro_resumo=None,
            dry_run=dry_run,
        )
        if repo is not None:
            repo.save_execution(effective_run_id, summary.to_dict(), update_latest=True)
        if progress_callback is not None:
            progress_callback(summary.to_dict())
        logger.info(
            "fii_execucao_concluida",
            extra={
                "run_id": effective_run_id,
                "status": final_status,
                "modo": modo,
                "escopo": escopo,
                "dry_run": dry_run,
                "total_tickers": len(universe),
                "falhos": contadores["falhos"],
                "conflitos": contadores["conflitos"],
                "duracao_ms": duracao_ms,
            },
        )
        return summary
    except FiiConfigurationError:
        raise
    finally:
        if repo is not None:
            repo.release_lock(effective_run_id)
        if owns_http:
            safe_http.close()
