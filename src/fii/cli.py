"""CLI manual do pipeline de FIIs (local e Cloud Run Job)."""

from __future__ import annotations

import argparse
import logging
import os

from src.fii.config import FiiConfigurationError, load_fii_settings
from src.fii.pipeline import run
from src.transformers.ticker import normalize_ticker
from src.utils.logging import configure_logging

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.fii.cli",
        description="Ingestão de dados públicos de FIIs no Firestore.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--incremental", action="store_true", help="Carga incremental (padrão).")
    mode.add_argument("--completa", action="store_true", help="Carga completa da janela histórica.")
    parser.add_argument(
        "--escopo",
        choices=("piloto", "universo"),
        default="piloto",
        help="Escopo de execução.",
    )
    parser.add_argument("--tickers", help="Lista CSV de tickers (sobrescreve o escopo).")
    parser.add_argument("--tickers-file", help="Arquivo .json ou .txt de tickers.")
    parser.add_argument("--official-urls-file", help="Arquivo JSON de CNPJ/categoria/URLs oficiais.")
    parser.add_argument("--max-reports", type=int, help="Limite de relatórios por ticker.")
    parser.add_argument("--run-id", help="Identificador da execução.")
    parser.add_argument("--dry-run", action="store_true", help="Não exige ADC nem escreve no Firestore.")
    parser.add_argument("--log-level", default="INFO", help="Nível do log JSON.")
    return parser


def _apply_overrides(env: dict[str, str], args: argparse.Namespace) -> tuple[str, ...] | None:
    if args.tickers_file:
        env["FII_TICKERS_FILE"] = args.tickers_file
        env["FII_UNIVERSE_SOURCE"] = "arquivo"
    if args.official_urls_file:
        env["FII_OFFICIAL_URLS_FILE"] = args.official_urls_file
    if args.max_reports is not None:
        env["FII_MAX_REPORTS_PER_TICKER"] = str(args.max_reports)

    if args.tickers:
        tickers: list[str] = []
        seen: set[str] = set()
        for item in str(args.tickers).split(","):
            text = item.strip()
            if not text:
                continue
            try:
                norm = normalize_ticker(text)
            except ValueError as exc:
                raise FiiConfigurationError(str(exc)) from exc
            if norm not in seen:
                seen.add(norm)
                tickers.append(norm)
        if not tickers:
            raise FiiConfigurationError("Lista --tickers vazia.")
        return tuple(tickers)
    return None


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(args.log_level)
    modo = "completa" if args.completa else "incremental"
    env = dict(os.environ)

    try:
        explicit_tickers = _apply_overrides(env, args)
        settings = load_fii_settings(env=env, resolve_adc_project=not args.dry_run)
        summary = run(
            modo=modo,  # type: ignore[arg-type]
            escopo=args.escopo,
            tickers=explicit_tickers,
            settings=settings,
            dry_run=args.dry_run,
            run_id=args.run_id,
            origem="cli",
        )
    except FiiConfigurationError as exc:
        logger.error("fii_configuracao_invalida", extra={"erro": str(exc)})
        return 2
    except KeyboardInterrupt:
        logger.error("fii_execucao_interrompida")
        return 1

    return 0 if summary.status == "concluido" else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
