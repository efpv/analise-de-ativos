"""Descoberta pública de Relatórios Gerenciais no Fundos.NET (B3/CVM).

Regras verificadas na qualificação F0:
- Usa ``idCategoriaDocumento=7`` e ``idTipoDocumento=0`` (``cat=6,tipo=40`` é
  Informe Mensal Estruturado, não Relatório Gerencial).
- Filtra ``tipoDocumento`` normalizado == ``relatorio gerencial``.
- Nunca faz ``HEAD`` prévio em ``downloadDocumento`` (WAF retorna HTTP 520).
- Nunca contorna CAPTCHA, autenticação ou desafio anti-bot.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlparse

from src.fii.http_client import HttpClientError, SafeHttpClient
from src.fii.models import DiscoveredReport


def _strip_accents(value: str) -> str:
    norm = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def _is_relatorio_gerencial(tipo_documento: object) -> bool:
    text = _strip_accents(str(tipo_documento or "")).strip().lower()
    return text == "relatorio gerencial"


def _parse_br_date(value: object) -> str | None:
    text = str(value or "").strip()
    match = re.match(r"(\d{2})/(\d{2})/(\d{4})", text)
    if match:
        day, month, year = match.groups()
        return f"{year}-{month}-{day}"
    iso_match = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    if iso_match:
        return iso_match.group(0)
    return None


def _parse_competencia_ref(value: object) -> str | None:
    text = str(value or "").strip()
    m_dmy = re.match(r"\d{2}/(\d{2})/(\d{4})", text)
    if m_dmy:
        month, year = m_dmy.groups()
        return f"{year}-{month}"
    m_my = re.match(r"(\d{2})/(\d{4})", text)
    if m_my:
        month, year = m_my.groups()
        return f"{year}-{month}"
    m_iso = re.match(r"(\d{4})-(\d{2})", text)
    if m_iso:
        return f"{m_iso.group(1)}-{m_iso.group(2)}"
    return None


def _download_url_for(search_url: str, doc_id: object) -> str:
    parsed = urlparse(search_url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    return f"{base}/fnet/publico/downloadDocumento?id={doc_id}"


def discover_fundosnet_reports(
    ticker: str,
    *,
    cnpj: str | None,
    fundosnet_url: str,
    max_items: int,
    client: SafeHttpClient,
) -> tuple[list[DiscoveredReport], str | None]:
    """Consulta a busca pública do Fundos.NET para um fundo via CNPJ.

    Retorna ``(relatorios, aviso_ou_erro_codigo)``.
    """
    if not fundosnet_url:
        return [], "fundosnet_nao_configurado"
    cnpj_digits = re.sub(r"\D", "", str(cnpj or ""))
    if len(cnpj_digits) != 14:
        return [], "cnpj_ausente_para_fundosnet"
    if max_items < 1:
        return [], None

    params = {
        "d": "0",
        "s": "0",
        "l": str(max(20, max_items * 5)),
        "o[0][dataEntrega]": "desc",
        "cnpjFundo": cnpj_digits,
        "idCategoriaDocumento": "7",
        "idTipoDocumento": "0",
        "idEspecieDocumento": "0",
    }
    try:
        payload = client.get_json(fundosnet_url, params=params)
    except HttpClientError as exc:
        if exc.status_code in (401, 403) or exc.code == "json_invalido":
            return [], "fonte_bloqueada_sem_contorno"
        return [], f"fundosnet_{exc.code}"

    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        return [], "fundosnet_schema_inesperado"

    discovered: list[DiscoveredReport] = []
    seen_ids: set[str] = set()
    for item in payload["data"]:
        if not isinstance(item, dict):
            continue
        if not _is_relatorio_gerencial(item.get("tipoDocumento")):
            continue
        status = str(item.get("status") or "").strip().upper()
        if status and status not in ("AC", "AP"):
            continue
        doc_id = item.get("id")
        if doc_id is None:
            continue
        id_str = str(doc_id).strip()
        if not id_str or id_str in seen_ids:
            continue
        seen_ids.add(id_str)
        data_pub = _parse_br_date(item.get("dataEntrega"))
        comp = _parse_competencia_ref(item.get("dataReferencia"))
        discovered.append(
            DiscoveredReport(
                ticker=ticker.upper(),
                url_oficial=_download_url_for(fundosnet_url, id_str),
                fonte_descoberta="fundosnet",
                data_publicacao=data_pub,
                competencia_sugerida=comp,
                nome_arquivo=f"{ticker.upper()}_RG_{comp or id_str}.pdf",
            )
        )
        if len(discovered) >= max_items:
            break

    return discovered, None
