"""Testes do leitor de PDF digital (válido, escaneado/sem texto, inválido, tamanho)."""

from __future__ import annotations

import io

from reportlab.pdfgen import canvas

from src.fii.pdf.reader import read_pdf_bytes


def _pdf_with_text(text: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    if text:
        c.drawString(40, 780, text)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_pdf_digital_valido():
    raw = _pdf_with_text(
        "Relatorio Gerencial HGLG11 Novembro/2026 - Vacancia fisica: 4,2% e Patrimonio Liquido R$ 7,8 bilhoes."
    )
    res = read_pdf_bytes(raw, max_bytes=1024 * 1024)
    assert res.status == "processado"
    assert res.texto_extraivel is True
    assert res.paginas_total == 1
    assert len(res.sha256) == 64
    assert "HGLG11" in res.paginas[0].texto


def test_pdf_sem_texto_vai_para_revisao():
    raw = _pdf_with_text("")
    res = read_pdf_bytes(raw, max_bytes=1024 * 1024)
    assert res.status == "revisao_necessaria"
    assert res.texto_extraivel is False
    assert res.erro_codigo == "pdf_sem_texto"


def test_pdf_invalido_e_tamanho_excedido():
    bad = read_pdf_bytes(b"<html>not a pdf</html>", max_bytes=1024)
    assert bad.status == "falha_parse"
    assert bad.erro_codigo == "pdf_invalido"

    corrupt = read_pdf_bytes(b"%PDF-1.7 corrupted bytes", max_bytes=1024)
    assert corrupt.status == "falha_parse"
    assert corrupt.erro_codigo == "pdf_invalido"

    too_big = read_pdf_bytes(b"%PDF-1.7" + b"0" * 100, max_bytes=20)
    assert too_big.status == "falha_download"
    assert too_big.erro_codigo == "tamanho_excedido"
