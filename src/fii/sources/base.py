"""Protocolos base para adaptadores de fonte do pipeline de FIIs."""

from __future__ import annotations

from typing import Protocol

from src.fii.http_client import SafeHttpClient
from src.fii.models import DiscoveredReport, FieldObservation


class MarketProvider(Protocol):
    name: str

    def fetch_quotes_and_multiples(
        self, ticker: str, client: SafeHttpClient
    ) -> dict[str, FieldObservation]: ...


class ReportDiscoverer(Protocol):
    name: str

    def discover(
        self,
        ticker: str,
        *,
        official_urls: tuple[str, ...],
        max_items: int,
        client: SafeHttpClient,
    ) -> list[DiscoveredReport]: ...
