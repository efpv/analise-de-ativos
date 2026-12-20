"""Leitura segura de PDF digital em memória (sem persistir o arquivo bruto)."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass

from src.fii.models import DocumentStatus

_PDF_MAGIC = b"%PDF-"
_MIN_EXTRACTABLE_CHARS = 50


@dataclass(frozen=True)
class PageText:
    pagina: int
    texto: str


@dataclass(frozen=True)
class PdfReadResult:
    status: DocumentStatus
    sha256: str
    tamanho_bytes: int
    paginas_total: int | None
    texto_extraivel: bool
    paginas: tuple[PageText, ...] = ()
    erro_codigo: str | None = None
    erro_mensagem: str | None = None


def _normalized_len(pages: tuple[PageText, ...]) -> int:
    return sum(len(re.sub(r"\s+", "", page.texto)) for page in pages)


def read_pdf_bytes(content: bytes, *, max_bytes: int) -> PdfReadResult:
    """Valida ``%PDF-``, limite de tamanho e extrai texto página a página via ``pdfplumber``."""
    size = len(content)
    digest = hashlib.sha256(content).hexdigest()

    if size > max_bytes:
        return PdfReadResult(
            status="falha_download",
            sha256=digest,
            tamanho_bytes=size,
            paginas_total=None,
            texto_extraivel=False,
            erro_codigo="tamanho_excedido",
            erro_mensagem=f"PDF excedeu limite de {max_bytes} bytes.",
        )

    if not content.startswith(_PDF_MAGIC):
        return PdfReadResult(
            status="falha_parse",
            sha256=digest,
            tamanho_bytes=size,
            paginas_total=None,
            texto_extraivel=False,
            erro_codigo="pdf_invalido",
            erro_mensagem="Conteúdo recebido não inicia com cabeçalho %PDF-.",
        )

    try:
        import pdfplumber
    except ImportError:
        return PdfReadResult(
            status="falha_parse",
            sha256=digest,
            tamanho_bytes=size,
            paginas_total=None,
            texto_extraivel=False,
            erro_codigo="dependencia_ausente",
            erro_mensagem="Biblioteca pdfplumber não está instalada.",
        )

    pages: list[PageText] = []
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            total_pages = len(pdf.pages)
            for idx, page in enumerate(pdf.pages, start=1):
                text = page.extract_text() or ""
                pages.append(PageText(pagina=idx, texto=text))
    except Exception as exc:
        err_name = type(exc).__name__.lower()
        err_text = str(exc).lower()
        if "password" in err_name or "password" in err_text or "encrypt" in err_text:
            return PdfReadResult(
                status="falha_parse",
                sha256=digest,
                tamanho_bytes=size,
                paginas_total=None,
                texto_extraivel=False,
                erro_codigo="pdf_criptografado",
                erro_mensagem="PDF criptografado não suportado na v1.",
            )
        return PdfReadResult(
            status="falha_parse",
            sha256=digest,
            tamanho_bytes=size,
            paginas_total=None,
            texto_extraivel=False,
            erro_codigo="pdf_invalido",
            erro_mensagem="Não foi possível interpretar o arquivo PDF.",
        )

    page_tuple = tuple(pages)
    if _normalized_len(page_tuple) < _MIN_EXTRACTABLE_CHARS:
        return PdfReadResult(
            status="revisao_necessaria",
            sha256=digest,
            tamanho_bytes=size,
            paginas_total=total_pages,
            texto_extraivel=False,
            paginas=page_tuple,
            erro_codigo="pdf_sem_texto",
            erro_mensagem="PDF sem texto extraível suficiente (OCR fora do escopo v1).",
        )

    return PdfReadResult(
        status="processado",
        sha256=digest,
        tamanho_bytes=size,
        paginas_total=total_pages,
        texto_extraivel=True,
        paginas=page_tuple,
    )
