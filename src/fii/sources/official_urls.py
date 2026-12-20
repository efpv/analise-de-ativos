"""Descoberta de relatórios via lista de URLs oficiais configuradas (PRD §6.3)."""

from __future__ import annotations

from pathlib import PurePosixPath
from urllib.parse import urlparse

from src.fii.http_client import SafeHttpClient
from src.fii.models import DiscoveredReport


def _filename_from_url(url: str, ticker: str) -> str:
    parsed = urlparse(url)
    name = PurePosixPath(parsed.path).name
    if name and name.lower().endswith(".pdf"):
        return name[:120]
    return f"{ticker.upper()}_relatorio.pdf"


class OfficialUrlsDiscoverer:
    """Fallback determinístico usando URLs públicas oficiais configuradas pelo operador."""

    name = "official_urls"

    def discover(
        self,
        ticker: str,
        *,
        official_urls: tuple[str, ...],
        max_items: int,
        client: SafeHttpClient | None = None,
    ) -> list[DiscoveredReport]:
        del client  # URLs já são diretas; evita requisições extras na descoberta.
        if max_items < 1 or not official_urls:
            return []
        reports: list[DiscoveredReport] = []
        seen: set[str] = set()
        for raw_url in official_urls:
            url = str(raw_url or "").strip()
            if not url or url in seen:
                continue
            parsed = urlparse(url)
            if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
                continue
            seen.add(url)
            reports.append(
                DiscoveredReport(
                    ticker=ticker.upper(),
                    url_oficial=url,
                    fonte_descoberta="url_configurada",
                    nome_arquivo=_filename_from_url(url, ticker),
                )
            )
            if len(reports) >= max_items:
                break
        return reports
