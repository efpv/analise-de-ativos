import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import date, datetime
from math import isfinite

import httpx

from app.core.config import settings
from app.models.bank_screening import AnnualProfit, BankStatements
from app.models.company_screening import AnnualFinancials, CompanyStatements
from app.models.valuation import AssetData, DividendPayment, Fundamentals

logger = logging.getLogger(__name__)

try:
    from yfinance.exceptions import YFException
except ImportError:
    YAHOO_EXCEPTIONS: tuple[type[BaseException], ...] = ()
else:
    YAHOO_EXCEPTIONS = (YFException,)


class ApiClient:
    def __init__(self) -> None:
        self.timeout = settings.request_timeout

    def get_asset(self, ticker: str) -> AssetData | None:
        try:
            asset = asyncio.run(self._from_brapi(ticker))
            if asset and any(asset.dividendos_historicos.values()):
                return asset
            if asset:
                logger.warning(
                    "BRAPI sem histórico de dividendos: ticker=%s; consultando Yahoo Finance",
                    ticker,
                    extra={"ticker": ticker, "provider": "brapi"},
                )
        except httpx.HTTPStatusError as exc:
            logger.warning(
                "Falha na consulta à BRAPI: ticker=%s status_http=%s tipo=%s",
                ticker, exc.response.status_code, type(exc).__name__,
                extra={"ticker": ticker, "provider": "brapi", "status_http": exc.response.status_code},
            )
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
            logger.warning(
                "Falha na consulta à BRAPI: ticker=%s tipo=%s",
                ticker, type(exc).__name__,
                extra={"ticker": ticker, "provider": "brapi", "error_type": type(exc).__name__},
            )

        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(self._from_yahoo, ticker)
                asset = future.result(timeout=8.0)
                if asset is None:
                    logger.warning(
                        "Yahoo Finance não retornou dados válidos: ticker=%s",
                        ticker,
                        extra={"ticker": ticker, "provider": "yahoo"},
                    )
                return asset
        except TimeoutError:
            logger.warning(
                "Timeout no fallback Yahoo Finance: ticker=%s",
                ticker,
                extra={"ticker": ticker, "provider": "yahoo"},
            )
        except YAHOO_EXCEPTIONS + (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            RuntimeError,
        ) as exc:
            logger.warning(
                "Falha no fallback Yahoo Finance: ticker=%s tipo=%s",
                ticker, type(exc).__name__,
                extra={"ticker": ticker, "provider": "yahoo", "error_type": type(exc).__name__},
            )
        return None

    def get_fundamentals(self, ticker: str) -> Fundamentals | None:
        """Indicadores de balanço do Yahoo Finance; None quando a consulta falha (nova tentativa depois)."""
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                return executor.submit(self._fundamentals_from_yahoo, ticker).result(timeout=8.0)
        except TimeoutError:
            logger.warning("Timeout na consulta de indicadores ao Yahoo Finance: ticker=%s", ticker)
        except YAHOO_EXCEPTIONS + (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
            logger.warning("Falha na consulta de indicadores: ticker=%s tipo=%s", ticker, type(exc).__name__)
        return None

    def _fundamentals_from_yahoo(self, ticker: str) -> Fundamentals | None:
        try:
            import yfinance as yf
        except ImportError:
            return None
        info = yf.Ticker(f"{ticker}.SA").info or {}

        def number(*keys: str) -> float | None:
            for key in keys:
                try:
                    value = float(info[key])
                except (KeyError, TypeError, ValueError):
                    continue
                if isfinite(value):
                    return value
            return None

        debt, cash = number("totalDebt"), number("totalCash")
        volume, price = number("averageVolume", "averageDailyVolume3Month"), number(
            "currentPrice", "regularMarketPrice", "previousClose"
        )
        roe = number("returnOnEquity")
        margem_liquida = number("profitMargins")
        margem_ebitda = number("ebitdaMargins")
        return Fundamentals(
            divida_liquida=debt - cash if debt is not None and cash is not None else None,
            ebitda=number("ebitda"),
            liquidez_corrente=number("currentRatio"),
            p_vp=number("priceToBook"),
            roe=roe * 100 if roe is not None else None,
            volume_financeiro=volume * price if volume is not None and price is not None else None,
            fluxo_caixa_operacional=number("operatingCashflow"),
            fluxo_caixa_livre=number("freeCashflow"),
            payout=payout * 100 if (payout := number("payoutRatio")) is not None else None,
            setor=str(info["sector"]) if info.get("sector") else None,
            industria=str(info["industry"]) if info.get("industry") else None,
            lpa=number("trailingEps"),
            p_l=number("trailingPE"),
            valor_mercado=number("marketCap"),
            margem_liquida=margem_liquida * 100 if margem_liquida is not None else None,
            margem_ebitda=margem_ebitda * 100 if margem_ebitda is not None else None,
            ev_ebitda=number("enterpriseToEbitda"),
            receita=number("totalRevenue"),
            lucro_liquido=number("netIncomeToCommon"),
            acoes_emitidas=number("sharesOutstanding"),
        )

    def get_bank_statements(self, ticker: str) -> BankStatements | None:
        """Demonstrativos anuais do Yahoo para o screening bancário; None em falha."""
        timeout = settings.bank_statements_timeout if settings.bank_statements_timeout > 0 else 15.0
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                return executor.submit(self._bank_statements_from_yahoo, ticker).result(timeout=timeout)
        except TimeoutError:
            logger.warning(
                "Timeout na consulta de demonstrativos bancários ao Yahoo Finance: ticker=%s",
                ticker,
                extra={"ticker": ticker, "provider": "yahoo"},
            )
        except YAHOO_EXCEPTIONS + (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            RuntimeError,
        ) as exc:
            logger.warning(
                "Falha na consulta de demonstrativos bancários: ticker=%s tipo=%s",
                ticker,
                type(exc).__name__,
                extra={"ticker": ticker, "provider": "yahoo", "error_type": type(exc).__name__},
            )
        return None

    def _bank_statements_from_yahoo(self, ticker: str) -> BankStatements | None:
        try:
            import yfinance as yf
        except ImportError:
            return None

        stock = yf.Ticker(f"{ticker}.SA")
        income_stmt = getattr(stock, "income_stmt", None)
        balance_sheet = getattr(stock, "balance_sheet", None)
        quarterly_balance = getattr(stock, "quarterly_balance_sheet", None)
        ttm_income = getattr(stock, "ttm_income_stmt", None)
        quarterly_income = getattr(stock, "quarterly_income_stmt", None)

        profits_by_year: dict[int, float] = {}
        net_income_row = self._extract_statement_row(income_stmt, ("Net Income", "NetIncome"))
        if net_income_row is not None:
            for col, value in net_income_row:
                year = self._extract_year(col)
                amount = self._finite_float(value)
                if year is not None and amount is not None:
                    profits_by_year[year] = amount

        equity = self._extract_latest_metric(
            balance_sheet, ("Stockholders Equity", "Common Stock Equity")
        )
        shares = self._extract_latest_metric(
            balance_sheet, ("Ordinary Shares Number", "Share Issued")
        )
        equity_recent, data_base = self._extract_latest_metric_with_date(
            quarterly_balance,
            ("Total Equity Gross Minority Interest", "Stockholders Equity", "Common Stock Equity"),
        )
        profit_ttm = self._ttm_profit(ttm_income, quarterly_income)

        profits = tuple(
            AnnualProfit(ano=year, lucro_liquido=profits_by_year[year])
            for year in sorted(profits_by_year)
        )
        return BankStatements(
            lucros=profits,
            patrimonio_liquido=equity,
            acoes_emitidas=shares,
            fonte="Yahoo Finance",
            lucro_ttm=profit_ttm,
            patrimonio_recente=equity_recent,
            data_base=data_base,
        )

    def get_company_statements(self, ticker: str) -> CompanyStatements | None:
        """Demonstrativos anuais do Yahoo para o screening universal; None em falha."""
        timeout = settings.company_statements_timeout if settings.company_statements_timeout > 0 else 20.0
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                return executor.submit(self._company_statements_from_yahoo, ticker).result(timeout=timeout)
        except TimeoutError:
            logger.warning(
                "Timeout na consulta de demonstrativos empresariais ao Yahoo Finance: ticker=%s",
                ticker,
                extra={"ticker": ticker, "provider": "yahoo"},
            )
        except YAHOO_EXCEPTIONS + (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            RuntimeError,
        ) as exc:
            logger.warning(
                "Falha na consulta de demonstrativos empresariais: ticker=%s tipo=%s",
                ticker,
                type(exc).__name__,
                extra={"ticker": ticker, "provider": "yahoo", "error_type": type(exc).__name__},
            )
        return None

    def _company_statements_from_yahoo(self, ticker: str) -> CompanyStatements | None:
        try:
            import yfinance as yf
        except ImportError:
            return None

        stock = yf.Ticker(f"{ticker}.SA")
        income_stmt = getattr(stock, "income_stmt", None)
        balance_sheet = getattr(stock, "balance_sheet", None)
        cashflow = getattr(stock, "cashflow", None)
        quarterly_balance = getattr(stock, "quarterly_balance_sheet", None)
        ttm_income = getattr(stock, "ttm_income_stmt", None)
        quarterly_income = getattr(stock, "quarterly_income_stmt", None)

        series_by_field: dict[str, dict[int, float]] = {
            "receita": self._extract_year_map(income_stmt, ("Total Revenue", "Operating Revenue")),
            "lucro_liquido": self._extract_year_map(income_stmt, ("Net Income", "NetIncome")),
            "ebit": self._extract_year_map(income_stmt, ("EBIT", "Operating Income")),
            "ebitda": self._extract_year_map(income_stmt, ("EBITDA", "Normalized EBITDA")),
            "lucro_antes_imposto": self._extract_year_map(income_stmt, ("Pretax Income", "Income Before Tax")),
            "imposto": self._extract_year_map(income_stmt, ("Tax Provision",)),
            "divida_total": self._extract_year_map(balance_sheet, ("Total Debt",)),
            "caixa": self._extract_year_map(
                balance_sheet,
                ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"),
            ),
            "patrimonio_liquido": self._extract_year_map(
                balance_sheet, ("Stockholders Equity", "Common Stock Equity")
            ),
            "acoes_emitidas": self._extract_year_map(
                balance_sheet, ("Ordinary Shares Number", "Share Issued")
            ),
            "capital_investido": self._extract_year_map(balance_sheet, ("Invested Capital",)),
            "depreciacao_amortizacao": self._extract_year_map(
                cashflow,
                ("Depreciation And Amortization", "Depreciation Amortization Depletion"),
            ),
        }

        years = sorted({year for mapping in series_by_field.values() for year in mapping})
        annuals: list[AnnualFinancials] = []
        for year in years:
            values = {field: mapping.get(year) for field, mapping in series_by_field.items()}
            if any(value is not None for value in values.values()):
                annuals.append(AnnualFinancials(ano=year, **values))

        equity_recent, data_base = self._extract_latest_metric_with_date(
            quarterly_balance,
            ("Total Equity Gross Minority Interest", "Stockholders Equity", "Common Stock Equity"),
        )
        profit_ttm = self._ttm_profit(ttm_income, quarterly_income)

        return CompanyStatements(
            anos=tuple(annuals),
            fonte="Yahoo Finance",
            lucro_ttm=profit_ttm,
            patrimonio_recente=equity_recent,
            data_base=data_base,
        )

    @classmethod
    def _extract_year_map(cls, frame, labels: tuple[str, ...]) -> dict[int, float]:
        row = cls._extract_statement_row(frame, labels)
        if row is None:
            return {}
        result: dict[int, float] = {}
        for col, value in row:
            year = cls._extract_year(col)
            amount = cls._finite_float(value)
            if year is not None and amount is not None:
                result[year] = amount
        return result

    @staticmethod
    def _extract_statement_row(frame, labels: tuple[str, ...]) -> list[tuple[object, object]] | None:
        if frame is None:
            return None
        if hasattr(frame, "empty") and frame.empty:
            return None
        if hasattr(frame, "index") and hasattr(frame, "loc"):
            for label in labels:
                if label in frame.index:
                    row = frame.loc[label]
                    if hasattr(row, "items"):
                        return list(row.items())
        if isinstance(frame, dict):
            for label in labels:
                if label in frame and isinstance(frame[label], dict):
                    return list(frame[label].items())
        return None

    @classmethod
    def _extract_latest_metric(cls, frame, labels: tuple[str, ...]) -> float | None:
        row = cls._extract_statement_row(frame, labels)
        if not row:
            return None
        sortable = []
        for col, value in row:
            amount = cls._finite_float(value)
            if amount is None:
                continue
            year = cls._extract_year(col)
            sortable.append((year if year is not None else -1, str(col), amount))
        if not sortable:
            return None
        sortable.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return sortable[0][2]

    @classmethod
    def _extract_latest_metric_with_date(
        cls, frame, labels: tuple[str, ...]
    ) -> tuple[float | None, str | None]:
        """Valor mais recente de uma linha e a data da coluna correspondente."""
        row = cls._extract_statement_row(frame, labels)
        if not row:
            return None, None
        candidates: list[tuple[str, float, str | None]] = []
        for col, value in row:
            amount = cls._finite_float(value)
            if amount is None:
                continue
            candidates.append((cls._column_sort_key(col), amount, cls._column_date_iso(col)))
        if not candidates:
            return None, None
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1], candidates[0][2]

    @classmethod
    def _ttm_profit(cls, ttm_frame, quarterly_frame) -> float | None:
        """Lucro dos últimos 12 meses, atribuível aos acionistas.

        Prefere o demonstrativo TTM do provedor e, na ausência dele, soma os
        quatro trimestres mais recentes disponíveis. Nunca mistura lucro total
        com patrimônio de outra base.
        """
        if ttm_frame is not None:
            value = cls._extract_latest_metric(
                ttm_frame, ("Net Income Common Stockholders", "Net Income", "NetIncome")
            )
            if value is not None:
                return value
        row = cls._extract_statement_row(
            quarterly_frame, ("Net Income Common Stockholders", "Net Income", "NetIncome")
        )
        if not row:
            return None
        entries: list[tuple[str, float]] = []
        for col, value in row:
            amount = cls._finite_float(value)
            if amount is not None:
                entries.append((cls._column_sort_key(col), amount))
        if len(entries) < 4:
            return None
        entries.sort(key=lambda item: item[0], reverse=True)
        return sum(amount for _, amount in entries[:4])

    @staticmethod
    def _column_sort_key(col: object) -> str:
        return str(col).strip()

    @staticmethod
    def _column_date_iso(col: object) -> str | None:
        if hasattr(col, "date"):
            try:
                return col.date().isoformat()
            except (AttributeError, TypeError, ValueError):
                pass
        text = str(col).strip()
        if len(text) >= 10:
            try:
                return date.fromisoformat(text[:10]).isoformat()
            except ValueError:
                return None
        return None

    @staticmethod
    def _extract_year(col: object) -> int | None:
        if hasattr(col, "year"):
            try:
                return int(col.year)
            except (TypeError, ValueError):
                return None
        text = str(col).strip()
        if len(text) >= 4 and text[:4].isdigit():
            return int(text[:4])
        return None

    @staticmethod
    def _finite_float(value: object) -> float | None:
        if value is None:
            return None
        try:
            amount = float(value)
        except (TypeError, ValueError):
            return None
        return amount if isfinite(amount) else None

    def get_price(self, ticker: str) -> float | None:
        """Consulta apenas o preço atual, sem o histórico de dividendos."""
        try:
            price = asyncio.run(self._price_from_brapi(ticker))
            if price:
                return price
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
            logger.warning("Falha na consulta de preço à BRAPI: ticker=%s tipo=%s", ticker, type(exc).__name__)
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                return executor.submit(self._price_from_yahoo, ticker).result(timeout=8.0)
        except TimeoutError:
            logger.warning("Timeout na consulta de preço ao Yahoo Finance: ticker=%s", ticker)
        except YAHOO_EXCEPTIONS + (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
            logger.warning("Falha na consulta de preço ao Yahoo Finance: ticker=%s tipo=%s", ticker, type(exc).__name__)
        return None

    async def _price_from_brapi(self, ticker: str) -> float | None:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            headers = {"Authorization": f"Bearer {settings.brapi_api_key}"} if settings.brapi_api_key else {}
            response = await client.get(f"https://brapi.dev/api/quote/{ticker}", headers=headers)
            if response.status_code == 404:
                return None
            response.raise_for_status()
        results = response.json().get("results") or []
        price = results[0].get("regularMarketPrice") if results else None
        return float(price) if price else None

    def _price_from_yahoo(self, ticker: str) -> float | None:
        try:
            import yfinance as yf
        except ImportError:
            return None
        fast_info = yf.Ticker(f"{ticker}.SA").fast_info
        price = fast_info.get("last_price") or fast_info.get("regular_market_price")
        return float(price) if price else None

    async def _from_brapi(self, ticker: str) -> AssetData | None:
        url = f"https://brapi.dev/api/quote/{ticker}"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            headers = {"Authorization": f"Bearer {settings.brapi_api_key}"} if settings.brapi_api_key else {}
            response = await client.get(
                url, params={"dividends": "true", "fundamental": "true"}, headers=headers
            )
            if response.status_code == 404:
                logger.warning(
                    "BRAPI não retornou o ativo: ticker=%s status_http=404",
                    ticker,
                    extra={"ticker": ticker, "provider": "brapi", "status_http": 404},
                )
                return None
            response.raise_for_status()

        results = response.json().get("results") or []
        if not results:
            logger.warning(
                "BRAPI retornou resultado vazio: ticker=%s",
                ticker,
                extra={"ticker": ticker, "provider": "brapi"},
            )
            return None
        item = results[0]
        price = item.get("regularMarketPrice") or item.get("regularMarketPreviousClose")
        if not price:
            logger.warning(
                "BRAPI não retornou preço: ticker=%s",
                ticker,
                extra={"ticker": ticker, "provider": "brapi"},
            )
            return None

        raw_history = item.get("dividends") or item.get("dividendsData") or item.get("dividendData") or []
        history, warnings, payments, event_count = self._parse_dividends(raw_history)
        # Série datada por data ex: base comparável ao conceito de LTM usado pelos
        # provedores de mercado (Status Invest/Investidor10). Sem ela, o DY da BRAPI
        # usaria a data de pagamento e poderia capturar um provento cuja data ex está
        # fora da janela de 12 meses.
        eventos = self._dated_dividend_events(raw_history)
        raw_yield = item.get("dividendYield")
        normalized_yield = self._normalize_yield(raw_yield)
        if raw_yield is not None and normalized_yield is None:
            warnings.append("O Dividend Yield retornado pela BRAPI foi ignorado por conter valor inválido.")
        return AssetData(
            ticker=ticker,
            empresa=self._normalize_text(
                item.get("longName") or item.get("shortName"),
                ticker,
            ),
            preco_atual=float(price),
            dividend_yield=normalized_yield,
            dividendos_historicos=history,
            fonte="BRAPI",
            avisos=tuple(warnings),
            pagamentos=payments,
            eventos_encontrados=event_count,
            eventos_dividendos=eventos,
        )

    def _from_yahoo(self, ticker: str) -> AssetData | None:
        try:
            import yfinance as yf
        except ImportError:
            logger.warning("Biblioteca yfinance não está instalada.")
            return None

        stock = yf.Ticker(f"{ticker}.SA")
        fast_info = stock.fast_info
        price = fast_info.get("last_price") or fast_info.get("regular_market_price")
        if not price:
            info = stock.info
            price = info.get("currentPrice") or info.get("regularMarketPrice")
        if not price:
            return None

        info = stock.info
        dividends = stock.dividends
        history: dict[int, float] = {}
        events: list[DividendPayment] = []
        warnings: list[str] = []
        event_count = 0
        if dividends is not None:
            for timestamp, value in dividends.items():
                if isinstance(timestamp, datetime):
                    event_date = timestamp.date()
                elif isinstance(timestamp, (int, float)):
                    event_date = datetime.fromtimestamp(timestamp / 1000).date()
                else:
                    warnings.append("Um registro de dividendos do Yahoo Finance tinha uma data inválida.")
                    continue
                try:
                    amount = float(value)
                except (TypeError, ValueError):
                    warnings.append("Um registro de dividendos do Yahoo Finance tinha um valor inválido.")
                    continue
                if not isfinite(amount) or amount < 0:
                    warnings.append("Um registro de dividendos do Yahoo Finance tinha um valor inválido.")
                    continue
                event_count += 1
                if event_date <= date.today():
                    history[event_date.year] = history.get(event_date.year, 0.0) + amount
                    events.append(DividendPayment(event_date, amount))

        warnings.append(
            "O Yahoo Finance fornece datas ex-dividendo, não datas de pagamento; "
            "o Dividend Yield do screening usa essas datas como aproximação do LTM "
            "e pode omitir JCP ou proventos não registrados na fonte."
        )
        raw_yield = info.get("dividendYield")
        yield_value = self._normalize_yield(raw_yield)
        if raw_yield is not None and yield_value is None:
            warnings.append(
                "O Dividend Yield retornado pelo Yahoo Finance foi ignorado por conter valor inválido."
            )

        return AssetData(
            ticker=ticker,
            empresa=self._normalize_text(
                info.get("longName") or info.get("shortName"),
                ticker,
            ),
            preco_atual=float(price),
            dividend_yield=yield_value,
            dividendos_historicos=history,
            fonte="Yahoo Finance",
            avisos=tuple(warnings),
            eventos_encontrados=event_count,
            eventos_dividendos=tuple(events) if events else None,
        )

    def _aggregate_dividends(self, raw_history) -> dict[int, float]:
        history, _, _, _ = self._parse_dividends(raw_history)
        return history

    def _parse_dividends(
        self, raw_history
    ) -> tuple[dict[int, float], list[str], tuple[DividendPayment, ...] | None, int]:
        aggregated: dict[int, float] = {}
        warnings: list[str] = []
        payments: list[DividendPayment] = []
        event_count = 0
        payment_dates_complete = True
        if isinstance(raw_history, dict):
            raw_history = raw_history.get("cashDividends") or []
        if not isinstance(raw_history, list):
            return {}, ["O histórico de dividendos da BRAPI está malformado."], None, 0
        for item in raw_history:
            if not isinstance(item, dict):
                warnings.append("Um registro de dividendos da BRAPI foi ignorado por estar malformado.")
                payment_dates_complete = False
                continue
            value = next(
                (item[key] for key in ("value", "amount", "cashAmount", "rate") if item.get(key) is not None),
                None,
            )
            date_value = (
                item.get("paymentDate") or item.get("date") or item.get("exDate")
                or item.get("lastDatePrior") or item.get("label")
            )
            if value is None or date_value is None:
                warnings.append("Um registro de dividendos da BRAPI não continha valor ou data.")
                payment_dates_complete = False
                continue
            try:
                event_date = date.fromisoformat(str(date_value)[:10])
                amount = float(value)
                if not isfinite(amount) or amount < 0:
                    warnings.append("Um registro de dividendos da BRAPI continha valor ou data inválidos.")
                    payment_dates_complete = False
                    continue
                event_count += 1
                if event_date <= date.today():
                    aggregated[event_date.year] = aggregated.get(event_date.year, 0.0) + amount
                if item.get("paymentDate") and not item.get("paymentDateIsDeadline"):
                    payments.append(DividendPayment(event_date, amount))
                else:
                    payment_dates_complete = False
                    warnings.append(
                        "Alguns registros anuais usam data ex ou prazo de pagamento em vez de uma data de pagamento confirmada."
                    )
            except (TypeError, ValueError):
                warnings.append("Um registro de dividendos da BRAPI continha valor ou data inválidos.")
                payment_dates_complete = False
                continue
        if not payment_dates_complete:
            warnings.append(
                "O LTM inclui apenas pagamentos com data informada; registros sem data válida "
                "foram omitidos e o valor pode estar incompleto."
            )
        return aggregated, list(dict.fromkeys(warnings)), tuple(payments) if payments else None, event_count

    @staticmethod
    def _dated_dividend_events(
        raw_history,
    ) -> tuple[DividendPayment, ...] | None:
        """Série datada de proventos por data ex (fallback: pagamento/data).

        A data ex é a referência usada pelos provedores de mercado para o
        Dividend Yield de 12 meses. Quando ela não existe, usa-se a data de
        pagamento para não perder o evento. Eventos futuros são descartados.
        """
        if isinstance(raw_history, dict):
            raw_history = raw_history.get("cashDividends") or []
        if not isinstance(raw_history, list):
            return None
        events: list[DividendPayment] = []
        today = date.today()
        for item in raw_history:
            if not isinstance(item, dict):
                continue
            value = next(
                (item[key] for key in ("value", "amount", "cashAmount", "rate") if item.get(key) is not None),
                None,
            )
            date_value = (
                item.get("exDate")
                or item.get("paymentDate")
                or item.get("date")
                or item.get("lastDatePrior")
                or item.get("label")
            )
            if value is None or date_value is None:
                continue
            try:
                event_date = date.fromisoformat(str(date_value)[:10])
                amount = float(value)
            except (TypeError, ValueError):
                continue
            if not isfinite(amount) or amount < 0 or event_date > today:
                continue
            events.append(DividendPayment(event_date, amount))
        return tuple(events) if events else None

    @staticmethod
    def _normalize_yield(value) -> float | None:
        if value is None:
            return None
        try:
            result = float(value)
        except (TypeError, ValueError):
            return None
        if not isfinite(result) or result < 0:
            return None
        return result * 100 if result <= 1 else result

    @staticmethod
    def _normalize_text(value: str | None, fallback: str) -> str:
        text = (value or fallback).strip()
        if "Ã" in text:
            try:
                text = text.encode("latin-1").decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
        return text
