from dataclasses import replace
from datetime import date, datetime, timezone
import threading

from app.models.fii_analysis import (
    FiiAnalysisItem,
    FiiAnalysisSnapshot,
    FiiSourceHealth,
    MetricSnapshot,
    PaperMetrics,
)
from app.repositories.fii_snapshot_repository import FiiSnapshotRepository
from app.services.fii_analysis_service import (
    PRESET_TIJOLO_DESCONTO,
    FiiAnalysisService,
    evaluate_item,
    evaluate_items,
    has_active_filters,
    presets,
    target_segments,
)
from app.services.fii_data_provider import FiiDataProvider

TODAY = date(2026, 12, 18)


def metric(value, note=None, as_of_date=TODAY):
    if value is None and note is None:
        note = f"N/D — métrica não disponível no snapshot de {TODAY.isoformat()}"
    return MetricSnapshot(
        value=value,
        as_of_date=as_of_date,
        source="Teste",
        quality="indisponivel" if value is None else "disponivel",
        note=note,
    )


def item(
    ticker="AAAA11",
    segment="galpoes",
    p_vp=0.85,
    equity=2_000_000_000.0,
    volume=1_000_000.0,
    vacancy=4.0,
    tenants=20,
    leverage=10.0,
    coverage=1.2,
    paper=None,
    p_vp_date=TODAY,
):
    metrics = {
        "p_vp": metric(p_vp, as_of_date=p_vp_date),
        "equity_brl": metric(equity),
        "avg_daily_volume_brl": metric(volume),
        "vacancy_pct": metric(vacancy),
        "tenants_count": metric(tenants),
        "leverage_pct": metric(leverage),
        "dividend_coverage_ratio": metric(coverage),
    }
    if paper is not None:
        metrics.update({
            "paper.high_grade_pct": metric(paper.high_grade_pct),
            "paper.max_cri_exposure_pct": metric(paper.max_cri_exposure_pct),
            "paper.legacy_cri_cutoff_flag": metric(
                None if paper.legacy_cri_cutoff_flag == "indisponivel" else 1
            ),
        })
    return FiiAnalysisItem(
        ticker=ticker,
        empresa=f"Fundo {ticker}",
        segment=segment,
        p_vp=p_vp,
        equity_brl=equity,
        avg_daily_volume_brl=volume,
        vacancy_pct=vacancy,
        tenants_count=tenants,
        leverage_pct=leverage,
        dividend_coverage_ratio=coverage,
        paper_metrics=paper,
        as_of_date=TODAY,
        metrics=metrics,
    )


def paper(high_grade=80.0, max_cri=10.0, flag="ate_2026"):
    return PaperMetrics(high_grade, max_cri, flag)


def snapshot(*itens):
    return FiiAnalysisSnapshot(
        atualizado_em=datetime.now(timezone.utc),
        total_processados=len(itens),
        total=len(itens),
        itens=tuple(itens),
        source_health=(FiiSourceHealth("Teste", "disponivel", TODAY, "origem de teste"),),
    )


def test_segmentos_e_tijolo():
    itens = (
        item("GALP11", "galpoes"),
        item("SHOP11", "shoppings"),
        item("LAJE11", "lajes"),
        item("HIBR11", "hibrido"),
        item("PAPE11", "papel", paper=paper()),
    )
    for segment in ("galpoes", "shoppings", "lajes", "hibrido", "papel"):
        result = evaluate_items(itens, {"segment": [segment]})
        assert [entry["item"].ticker for entry in result] == [
            next(i.ticker for i in itens if i.segment == segment)
        ]
    bricks = [entry["item"].ticker for entry in evaluate_items(itens, {"segment": ["tijolo"]})]
    assert bricks == ["GALP11", "SHOP11", "LAJE11"]
    assert target_segments(["tijolo", "papel"]) == ("galpoes", "shoppings", "lajes", "papel")


def test_pvp_abaixo_de_um_e_flag_aplicaveis():
    cheap = item("BARATO11", p_vp=0.80)
    expensive = item("CARO11", p_vp=1.20)
    result = evaluate_items((cheap, expensive), {"under_nav_only": True})
    assert [entry["item"].ticker for entry in result] == ["BARATO11"]
    assert result[0]["eligible"] is True
    assert result[0]["eligibility_flag"] == "1/1"


def test_sem_filtros_flag_neutra_e_metrica_ausente_permanece():
    missing = item("NODATA11", coverage=None)
    result = evaluate_items((missing,), {})
    assert result[0]["eligible"] is None
    assert result[0]["eligibility_flag"] == "N/A"
    assert "Cobertura de renda" in result[0]["missing_metrics"]
    assert "Valor da cota" in result[0]["missing_metrics"]
    assert "Dividend Yield (12m)" in result[0]["missing_metrics"]
    assert "Variação (12m)" in result[0]["missing_metrics"]
    assert "N/D" in missing.metrics["dividend_coverage_ratio"].note


def test_metrica_ausente_nao_passa_filtro_mas_nao_e_removida():
    missing = item("SEMDAD11", vacancy=None)
    result = evaluate_items((missing,), {"max_vacancy_pct": 10})
    assert len(result) == 1
    assert result[0]["eligible"] is False
    assert result[0]["eligibility_details"]["vacancy_diversification"] == "failed_missing"
    assert result[0]["eligibility_flag"] == "0/1"


def test_filtro_nao_aplicavel_nao_reprova():
    brick = item("TIJOLO11")
    result = evaluate_items((brick,), {"min_high_grade_pct": 70})
    assert len(result) == 1
    assert result[0]["eligible"] is None or result[0]["eligible"] is True
    assert result[0]["eligibility_details"]["paper_metrics"] == "not_applicable"


def test_papel_high_grade_concentracao_e_safra():
    good = item("BOM11", "papel", paper=paper(80, 10, "ate_2026"))
    bad_grade = item("GRADE11", "papel", paper=paper(40, 10, "ate_2026"))
    bad_concentration = item("CONC11", "papel", paper=paper(80, 30, "ate_2026"))
    recent = item("REC11", "papel", paper=paper(80, 10, "recentes"))
    filters = {"min_high_grade_pct": 70, "max_cri_exposure_pct": 20, "legacy_cri": "ate_2026"}
    result = {entry["item"].ticker: entry for entry in evaluate_items(
        (good, bad_grade, bad_concentration, recent), filters
    )}
    assert "BOM11" in result
    assert "GRADE11" not in result
    assert "CONC11" not in result
    assert "REC11" not in result
    rejected = evaluate_item(recent, filters)
    assert rejected["eligibility_details"]["paper_metrics"] == "failed"
    assert rejected["eligible"] is False
    assert "ate_2026" in rejected["eligibility_reasons"]["paper_metrics"]


def test_divergencia_de_data_base_e_sinalizada():
    divergent = item("DIVER11", p_vp_date=date(2026, 11, 30))
    result = evaluate_item(divergent, {"under_nav_only": True})
    assert result["date_base_divergent"] is True


def test_preset_ilustrativo_preserva_quatro_referencias():
    definition = next(p for p in presets() if p["id"] == PRESET_TIJOLO_DESCONTO)
    itens = (
        item("BTLG11", "galpoes", p_vp=0.88, coverage=1.35),
        item("HGLG11", "galpoes", p_vp=0.94, coverage=1.22),
        item("XPML11", "shoppings", p_vp=1.06, coverage=0.95),
        item("KNRI11", "hibrido", p_vp=0.91, coverage=1.08),
    )
    result = evaluate_items(itens, definition["filtros"], preset=definition)
    assert [entry["item"].ticker for entry in result] == definition["tickers"]
    assert all(entry["preset_reference"] for entry in result)
    assert "não constitui recomendação de compra" in definition["aviso"]


def test_preferencias_e_limite():
    service = FiiAnalysisService(repository=FiiSnapshotRepository("memoria://nao-usado"))
    saved = service.save_preferences(" Padrão ", {"under_nav_only": True})
    assert saved["name"] == "Padrão"
    assert saved["limite"] == 5
    try:
        service.save_preferences("x" * 81, {})
    except ValueError as exc:
        assert "80" in str(exc)
    else:
        raise AssertionError("nome longo deveria ser rejeitado")


def test_servico_estados_snapshot_e_historico(tmp_path):
    repo = FiiSnapshotRepository(tmp_path / "snapshot.json", tmp_path / "historico")
    service = FiiAnalysisService(repository=repo)
    assert service.status()[3] is None
    assert service.start(wait=True) is True
    running, processed, total, snap = service.status()
    assert not running and processed == total == 12 and snap is not None

    service.start(wait=True)
    assert (tmp_path / "historico").exists()
    assert list((tmp_path / "historico").glob("fiis-*.json"))
    reloaded = FiiSnapshotRepository(tmp_path / "snapshot.json", tmp_path / "historico").load()
    assert reloaded is not None
    assert reloaded.itens == snap.itens
    assert reloaded.source_health == snap.source_health


def test_snapshot_round_trip_persists_quote_and_return_metrics(tmp_path):
    source = FiiDataProvider().load().itens[0]
    item = replace(
        source,
        share_price_brl=94.5,
        dividend_yield_12m_pct=10.24,
        variation_12m_pct=2.37,
    )
    snapshot = FiiAnalysisSnapshot(
        atualizado_em=datetime.now(timezone.utc),
        total_processados=1,
        total=1,
        itens=(item,),
    )
    repo = FiiSnapshotRepository(tmp_path / "snapshot.json", tmp_path / "historico")
    repo.save(snapshot)

    loaded = repo.load()

    assert loaded is not None
    assert loaded.itens[0].share_price_brl == 94.5
    assert loaded.itens[0].dividend_yield_12m_pct == 10.24
    assert loaded.itens[0].variation_12m_pct == 2.37


def test_cache_corrompido_nao_gera_erro(tmp_path):
    path = tmp_path / "snapshot.json"
    path.write_text("{invalido", encoding="utf-8")
    repo = FiiSnapshotRepository(path, tmp_path / "historico")
    assert repo.load() is None
    assert any("inválido" in warning for warning in repo.warnings)


def test_refresh_concorrente_nao_inicia_dupla_varredura(tmp_path):
    repo = FiiSnapshotRepository(tmp_path / "snapshot.json", tmp_path / "historico")
    service = FiiAnalysisService(repository=repo)
    started = threading.Event()
    release = threading.Event()

    original = service.provider.load

    def blocked_load():
        started.set()
        release.wait(timeout=2)
        return original()

    service.provider.load = blocked_load
    thread = threading.Thread(target=lambda: service.start(wait=True), daemon=True)
    thread.start()
    assert started.wait(timeout=2)
    assert service.start() is False
    release.set()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert service.status()[3] is not None


def test_has_active_filters():
    assert not has_active_filters({})
    assert not has_active_filters({"leverage": "todos", "legacy_cri": "todos"})
    assert has_active_filters({"under_nav_only": True})
    assert has_active_filters({"min_tenants_count": 0})
