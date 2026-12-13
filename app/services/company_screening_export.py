import csv
from datetime import datetime, timezone
import io

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.models.company_screening import CompanyScreeningItem
from app.schemas.company_screening import CompanyFilters

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

SCORE_LABELS = {
    "excelente": "Excelente",
    "muito_boa": "Muito Boa",
    "boa": "Boa",
    "regular": "Regular",
    "fraca": "Fraca",
    "indisponivel": "Indisponível",
}


def sanitize_cell_text(value: str | None) -> str:
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in FORMULA_PREFIXES:
        return f"'{text}"
    return text


def _fmt_pt(value: float | None, decimals: int = 1, suffix: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:.{decimals}f}".replace(".", ",") + suffix


def _fmt_market_cap(value: float | None) -> str:
    if value is None:
        return "—"
    if abs(value) >= 1_000_000_000:
        return f"R$ {value / 1_000_000_000:.1f}".replace(".", ",") + " bi"
    if abs(value) >= 1_000_000:
        return f"R$ {value / 1_000_000:.1f}".replace(".", ",") + " mi"
    return f"R$ {value:,.0f}".replace(",", ".")


def _window_label(start: int | None, end: int | None, years: int | None) -> str:
    if start is not None and end is not None and years is not None:
        return f"{start}-{end} ({years}a)"
    return "—"


def _active_filters_summary(filtros: CompanyFilters) -> str:
    parts: list[str] = []
    if filtros.setor:
        parts.append(f"Setor={filtros.setor}")
    if filtros.segmento:
        parts.append(f"Segmento={filtros.segmento}")
    if filtros.score_min is not None:
        parts.append(f"Score>={_fmt_pt(filtros.score_min)}")
    if filtros.roe_min is not None:
        parts.append(f"ROE>={_fmt_pt(filtros.roe_min)}%")
    if filtros.roic_min is not None:
        parts.append(f"ROIC>={_fmt_pt(filtros.roic_min)}%")
    if filtros.pl_max is not None:
        parts.append(f"P/L<={_fmt_pt(filtros.pl_max, 2)}")
    if filtros.p_vp_max is not None:
        parts.append(f"P/VP<={_fmt_pt(filtros.p_vp_max, 2)}")
    if filtros.margem_liquida_min is not None:
        parts.append(f"Margem>={_fmt_pt(filtros.margem_liquida_min)}%")
    if filtros.divida_liquida_ebitda_max is not None:
        parts.append(f"Dív/EBITDA<={_fmt_pt(filtros.divida_liquida_ebitda_max, 2)}")
    if filtros.dy_min is not None:
        parts.append(f"DY>={_fmt_pt(filtros.dy_min)}%")
    if filtros.cagr_min is not None:
        parts.append(f"CAGR>={_fmt_pt(filtros.cagr_min)}%")
    if filtros.cash_yield_min is not None:
        parts.append(f"CashYield>={_fmt_pt(filtros.cash_yield_min)}%")
    if filtros.somente_aprovadas:
        parts.append("Somente aprovadas")
    if filtros.incluir_reprovadas:
        parts.append("Inclui reprovadas")
    return "; ".join(parts) if parts else "Sem filtros adicionais (empresas elegíveis)"


def export_csv(rows: list[tuple[int, CompanyScreeningItem]], filtros: CompanyFilters) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\n")
    writer.writerow([
        "Ranking",
        "Ticker",
        "Empresa",
        "Setor",
        "Segmento",
        "Score",
        "Classificação",
        "Aprovado",
        "ROE (%)",
        "ROIC (%)",
        "CAGR Lucros (%)",
        "Janela CAGR Lucros",
        "CAGR Receita (%)",
        "Janela CAGR Receita",
        "Margem Líquida (%)",
        "Dívida Líq./EBITDA",
        "P/L",
        "P/VP",
        "DY (%)",
        "Valor de Mercado (R$)",
        "Margem EBITDA (%)",
        "EV/EBITDA",
    ])
    for position, item in rows:
        ind = item.indicadores
        writer.writerow([
            position,
            sanitize_cell_text(item.ticker),
            sanitize_cell_text(item.empresa),
            sanitize_cell_text(item.setor),
            sanitize_cell_text(item.segmento),
            _fmt_pt(item.score, 1),
            sanitize_cell_text(SCORE_LABELS.get(item.classificacao, item.classificacao)),
            "Sim" if item.aprovado else "Não",
            _fmt_pt(ind.roe, 1),
            _fmt_pt(ind.roic, 1),
            _fmt_pt(ind.cagr_lucros, 1),
            sanitize_cell_text(
                _window_label(ind.cagr_lucros_ano_inicial, ind.cagr_lucros_ano_final, ind.cagr_lucros_janela_anos)
            ),
            _fmt_pt(ind.cagr_receita, 1),
            sanitize_cell_text(
                _window_label(ind.cagr_receita_ano_inicial, ind.cagr_receita_ano_final, ind.cagr_receita_janela_anos)
            ),
            _fmt_pt(ind.margem_liquida, 1),
            _fmt_pt(ind.divida_liquida_ebitda, 2),
            _fmt_pt(ind.p_l, 2),
            _fmt_pt(ind.p_vp, 2),
            _fmt_pt(ind.dy, 1),
            _fmt_pt(ind.valor_mercado, 2),
            _fmt_pt(ind.margem_ebitda, 1),
            _fmt_pt(ind.ev_ebitda, 2),
        ])
    return buffer.getvalue().encode("utf-8-sig")


def export_xlsx(rows: list[tuple[int, CompanyScreeningItem]], filtros: CompanyFilters) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ranking"

    headers = [
        "Ranking",
        "Ticker",
        "Empresa",
        "Setor",
        "Segmento",
        "Score",
        "Classificação",
        "Aprovado",
        "ROE",
        "ROIC",
        "CAGR Lucros",
        "CAGR Receita",
        "Margem Líquida",
        "Dívida/EBITDA",
        "P/L",
        "P/VP",
        "DY",
        "Valor de Mercado",
        "Margem EBITDA",
        "EV/EBITDA",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="102A43", end_color="102A43", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    for row_idx, (position, item) in enumerate(rows, start=2):
        ind = item.indicadores
        values = [
            position,
            sanitize_cell_text(item.ticker),
            sanitize_cell_text(item.empresa),
            sanitize_cell_text(item.setor),
            sanitize_cell_text(item.segmento),
            round(item.score, 1) if item.score is not None else None,
            sanitize_cell_text(SCORE_LABELS.get(item.classificacao, item.classificacao)),
            "Sim" if item.aprovado else "Não",
            ind.roe / 100.0 if ind.roe is not None else None,
            ind.roic / 100.0 if ind.roic is not None else None,
            ind.cagr_lucros / 100.0 if ind.cagr_lucros is not None else None,
            ind.cagr_receita / 100.0 if ind.cagr_receita is not None else None,
            ind.margem_liquida / 100.0 if ind.margem_liquida is not None else None,
            round(ind.divida_liquida_ebitda, 2) if ind.divida_liquida_ebitda is not None else None,
            round(ind.p_l, 2) if ind.p_l is not None else None,
            round(ind.p_vp, 2) if ind.p_vp is not None else None,
            ind.dy / 100.0 if ind.dy is not None else None,
            round(ind.valor_mercado, 0) if ind.valor_mercado is not None else None,
            ind.margem_ebitda / 100.0 if ind.margem_ebitda is not None else None,
            round(ind.ev_ebitda, 2) if ind.ev_ebitda is not None else None,
        ]
        ws.append(values)
        ws.cell(row=row_idx, column=6).number_format = "0.0"
        for pct_col in (9, 10, 11, 12, 13, 17, 19):
            ws.cell(row=row_idx, column=pct_col).number_format = "0.0%"
        for mult_col in (14, 15, 16, 20):
            ws.cell(row=row_idx, column=mult_col).number_format = "0.00"
        ws.cell(row=row_idx, column=18).number_format = "R$ #,##0"

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, len(rows) + 1)}"

    widths = [9, 10, 30, 18, 26, 9, 14, 10, 10, 10, 13, 13, 15, 14, 9, 9, 10, 18, 14, 11]
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    summary = wb.create_sheet("Resumo")
    summary.append(["Relatório", "Empresas de Qualidade — Screening Fundamentalista"])
    summary.append(["Gerado em (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")])
    summary.append(["Filtros aplicados", sanitize_cell_text(_active_filters_summary(filtros))])
    summary.append(["Empresas exportadas", len(rows)])
    summary.append(["Aviso", "Dados educacionais; não é recomendação de investimento."])
    summary.column_dimensions["A"].width = 22
    summary.column_dimensions["B"].width = 65

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_pdf(rows: list[tuple[int, CompanyScreeningItem]], filtros: CompanyFilters) -> bytes:
    out = io.BytesIO()
    doc = SimpleDocTemplate(
        out,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title="Empresas de Qualidade",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "TitleCustom",
        parent=styles["Heading2"],
        fontSize=13,
        textColor=colors.HexColor("#102A43"),
        spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        "MetaCustom",
        parent=styles["Normal"],
        fontSize=8,
        textColor=colors.HexColor("#486581"),
        spaceAfter=8,
    )
    cell_style = ParagraphStyle(
        "CellCustom",
        parent=styles["Normal"],
        fontSize=7,
        leading=9,
    )

    elements = [
        Paragraph("Empresas de Qualidade — Screening Fundamentalista", title_style),
        Paragraph(
            f"Gerado em {datetime.now(timezone.utc).strftime('%d/%m/%Y %H:%M UTC')} | "
            f"Total: {len(rows)} | Filtros: {_active_filters_summary(filtros)}",
            meta_style,
        ),
    ]

    table_data: list[list[object]] = [[
        "#",
        "Ticker",
        "Empresa",
        "Setor",
        "Score",
        "ROE",
        "ROIC",
        "CAGR",
        "Margem",
        "Dív/EBITDA",
        "P/L",
        "P/VP",
        "DY",
        "Val. Merc.",
    ]]

    if rows:
        for position, item in rows:
            ind = item.indicadores
            table_data.append([
                str(position),
                item.ticker,
                Paragraph(item.empresa, cell_style),
                Paragraph(item.setor, cell_style),
                _fmt_pt(item.score, 1),
                _fmt_pt(ind.roe, 1, "%"),
                _fmt_pt(ind.roic, 1, "%"),
                _fmt_pt(ind.cagr_lucros, 1, "%"),
                _fmt_pt(ind.margem_liquida, 1, "%"),
                _fmt_pt(ind.divida_liquida_ebitda, 2),
                _fmt_pt(ind.p_l, 2),
                _fmt_pt(ind.p_vp, 2),
                _fmt_pt(ind.dy, 1, "%"),
                _fmt_market_cap(ind.valor_mercado),
            ])
    else:
        table_data.append(["—", "—", "Nenhuma empresa atendeu aos filtros.", "", "", "", "", "", "", "", "", "", "", ""])

    col_widths = [
        9 * mm, 16 * mm, 52 * mm, 30 * mm, 14 * mm, 15 * mm, 15 * mm,
        15 * mm, 16 * mm, 19 * mm, 14 * mm, 14 * mm, 14 * mm, 24 * mm,
    ]
    table = Table(table_data, colWidths=col_widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102A43")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (4, 1), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D9E2EC")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(table)
    elements.append(Spacer(1, 6 * mm))
    elements.append(Paragraph("Dados educacionais; não é recomendação de investimento.", meta_style))

    def _draw_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#627D98"))
        canvas.drawString(12 * mm, 8 * mm, "Dados educacionais; não é recomendação de investimento.")
        canvas.drawRightString(landscape(A4)[0] - 12 * mm, 8 * mm, f"Página {doc_obj.page}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return out.getvalue()
