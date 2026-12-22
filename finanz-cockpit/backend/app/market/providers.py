"""Public market data. None of these sites offers an official free API, so each adapter
can fail independently and the app falls back to cached prices."""
import csv
import io
import json
import logging
import re
from datetime import datetime, timedelta, timezone

from .. import config, db, net
from ..ingest.numbers import parse_amount, parse_date

log = logging.getLogger("market")

_SYMBOL = re.compile(r"^[A-Za-z0-9.\-=^]{1,20}$")


def valid_symbol(symbol: str) -> bool:
    return bool(_SYMBOL.match(symbol or ""))


# --- Yahoo Finance: history and quotes (SIX tickers end in .SW) ----------------

def yahoo_history(symbol: str, span: str = "2y") -> tuple[list[tuple], str]:
    response = net.request("GET", f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                           params={"range": span, "interval": "1d", "events": "div,splits"})
    return parse_yahoo_chart(response.json())


def parse_yahoo_chart(payload: dict) -> tuple[list[tuple], str]:
    result = (payload.get("chart") or {}).get("result")
    if not result:
        raise ValueError("Yahoo returned no data for this symbol.")
    result = result[0]
    quote = result["indicators"]["quote"][0]
    offset = result.get("meta", {}).get("gmtoffset", 0)
    rows = []
    for i, stamp in enumerate(result.get("timestamp") or []):
        close = quote["close"][i]
        if close is None:
            continue
        day = datetime.fromtimestamp(stamp + offset, tz=timezone.utc).date().isoformat()
        rows.append((day, quote["open"][i] or close, quote["high"][i] or close,
                     quote["low"][i] or close, close, quote["volume"][i] or 0))
    return rows, result.get("meta", {}).get("currency") or "CHF"


def yahoo_lookup(query: str) -> list[dict]:
    """Resolve an ISIN or name to tickers, SIX listings first."""
    response = net.request("GET", "https://query1.finance.yahoo.com/v1/finance/search",
                           params={"q": query, "quotesCount": 10, "newsCount": 0})
    found = [{"symbol": q["symbol"], "name": q.get("longname") or q.get("shortname") or q["symbol"],
              "exchange": q.get("exchDisp") or q.get("exchange", "")}
             for q in response.json().get("quotes", []) if q.get("symbol")]
    return sorted(found, key=lambda q: not q["symbol"].endswith(".SW"))


# --- TradingView scanner: ready-made technical ratings --------------------------

_TV_SUFFIX = {".SW": "SIX", ".DE": "XETR", ".L": "LSE", ".PA": "EURONEXT", ".AS": "EURONEXT", ".MI": "MIL"}
_TV_MARKET = {"SIX": "switzerland", "XETR": "germany", "LSE": "uk", "EURONEXT": "france", "MIL": "italy",
              "NASDAQ": "america", "NYSE": "america", "AMEX": "america"}
TV_COLUMNS = ["close", "currency", "change", "Recommend.All", "Recommend.MA", "Recommend.Other", "RSI",
              "MACD.macd", "MACD.signal", "SMA50", "SMA200", "Volatility.M", "Perf.Y",
              "price_earnings_ttm", "dividends_yield_current", "market_cap_basic"]


def tradingview_ticker(symbol: str, tv_symbol: str | None = None) -> str | None:
    if tv_symbol and ":" in tv_symbol:
        return tv_symbol.upper()
    for suffix, exchange in _TV_SUFFIX.items():
        if symbol.upper().endswith(suffix):
            return f"{exchange}:{symbol[:-len(suffix)].upper()}"
    return None


def tradingview_snapshot(tickers: list[str]) -> dict[str, dict]:
    by_market: dict[str, list[str]] = {}
    for ticker in tickers:
        by_market.setdefault(_TV_MARKET.get(ticker.split(":")[0], "global"), []).append(ticker)
    out = {}
    for market, group in by_market.items():
        response = net.request("POST", f"https://scanner.tradingview.com/{market}/scan",
                               json={"symbols": {"tickers": group, "query": {"types": []}}, "columns": TV_COLUMNS})
        out.update(parse_tradingview(response.json()))
    return out


def parse_tradingview(payload: dict) -> dict[str, dict]:
    out = {}
    for row in payload.get("data") or []:
        values = dict(zip(TV_COLUMNS, row["d"]))
        score = values.get("Recommend.All")
        values["rating"] = None if score is None else (
            "Strong buy" if score > 0.5 else "Buy" if score > 0.1 else
            "Strong sell" if score < -0.5 else "Sell" if score < -0.1 else "Neutral")
        out[row["s"]] = values
    return out


# --- SIX Swiss Exchange: official closing data for Swiss listings ----------------

_SIX_FIELDS = "ISIN,ShortName,ClosingPrice,ClosingPerformance,TradingBaseCurrency,OnMarketVolume,LatestTradeDate"


def six_snapshot(isins: list[str]) -> dict[str, dict]:
    out = {}
    for isin in isins:
        if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin):
            continue
        response = net.request("GET", "https://www.six-group.com/fqs/ref.json",
                               params={"select": _SIX_FIELDS, "where": f"ISIN={isin}", "pageSize": 5})
        out.update(parse_six(response.json()))
    return out


def six_by_valor(valor: str) -> dict | None:
    """ISIN and SIX ticker of a Valor number, if the security is listed there."""
    if not re.fullmatch(r"\d{5,10}", valor):
        return None
    response = net.request("GET", "https://www.six-group.com/fqs/ref.json",
                           params={"select": "ISIN,ValorSymbol,TradingBaseCurrency",
                                   "where": f"ValorNumber={valor}", "pageSize": 5})
    return next(iter(parse_six(response.json()).values()), None)


def parse_six(payload: dict) -> dict[str, dict]:
    names = payload.get("colNames") or []
    out = {}
    for row in payload.get("rowData") or []:
        values = dict(zip(names, row))
        isin = values.get("ISIN")
        # An ISIN can trade in several currencies; prefer the CHF line.
        if isin and (isin not in out or values.get("TradingBaseCurrency") == "CHF"):
            out[isin] = values
    return out


# --- refresh and cache ------------------------------------------------------------

def store_history(conn, symbol: str, rows: list[tuple], source: str) -> None:
    conn.execute("DELETE FROM prices WHERE symbol = ? AND source != ?", (symbol, source))
    conn.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?,?)",
                     [(symbol, *row, source) for row in rows])


def store_quote(conn, symbol: str, price: float, currency: str, source: str, extra: dict | None = None) -> None:
    conn.execute("INSERT INTO quotes VALUES (?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET price=excluded.price, "
                 "currency=excluded.currency, source=excluded.source, fetched_at=excluded.fetched_at, "
                 "extra=excluded.extra", (symbol, price, currency, source, db.now(), json.dumps(extra or {})))


def history(conn, symbol: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT date, open, high, low, close, volume, source FROM prices WHERE symbol = ? ORDER BY date", (symbol,))]


def import_csv(symbol: str, text: str, currency: str) -> int:
    """Manual price import: columns date, close (optional open, high, low, volume)."""
    delimiter = ";" if text.splitlines()[0].count(";") else ","
    rows = []
    for record in csv.DictReader(io.StringIO(text), delimiter=delimiter):
        record = {(k or "").strip().lower(): v for k, v in record.items()}
        day = parse_date(record.get("date") or record.get("datum"))
        close = parse_amount(record.get("close") or record.get("schluss") or record.get("price"))
        if day and close:
            rows.append((day, *[parse_amount(record.get(k)) or close for k in ("open", "high", "low")], close,
                         parse_amount(record.get("volume")) or 0))
    if rows:
        rows.sort()
        with db.session() as conn:
            store_history(conn, symbol, rows, "csv")
            store_quote(conn, symbol, rows[-1][4], currency, "csv")
    return len(rows)


def refresh(symbols: list[dict], max_age_hours: float = 6) -> dict:
    """Refresh history, quotes, FX and TradingView/SIX data for holdings.

    symbols: [{symbol, tv_symbol, isin}]. Returns {updated, errors}."""
    if config.OFFLINE_MODE:
        return {"updated": [], "errors": ["Offline mode is on. Import prices from CSV instead."]}
    updated, errors, currencies = [], [], set()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=max_age_hours)).isoformat(timespec="seconds")

    def fresh(symbol):
        with db.session() as conn:
            row = conn.execute("SELECT fetched_at, currency FROM quotes WHERE symbol = ?", (symbol,)).fetchone()
        return row if row and row["fetched_at"] > cutoff else None

    def pull(symbol):
        rows, currency = yahoo_history(symbol)
        if rows:
            with db.session() as conn:
                store_history(conn, symbol, rows, "yahoo")
                store_quote(conn, symbol, rows[-1][4], currency, "yahoo")
            updated.append(symbol)
        return currency

    for item in symbols:
        symbol = item["symbol"]
        if not valid_symbol(symbol):
            continue
        try:
            cached = fresh(symbol)
            currencies.add(cached["currency"] if cached else pull(symbol))
        except Exception as exc:                                    # one bad ticker must not stop the rest
            errors.append(f"{symbol}: {exc}")

    currencies |= {item.get("currency") for item in symbols}     # purchase prices need converting too
    for currency in {("GBP" if c == "GBp" else c).upper() for c in currencies if c} - {"CHF"}:
        try:
            if not fresh(f"{currency}CHF=X"):
                pull(f"{currency}CHF=X")
        except Exception as exc:
            errors.append(f"FX {currency}: {exc}")

    tickers = {t: item["symbol"] for item in symbols
               if (t := tradingview_ticker(item["symbol"] or "", item.get("tv_symbol")))}
    if tickers:
        try:
            for ticker, values in tradingview_snapshot(sorted(tickers)).items():
                _store_extra(tickers.get(ticker), "tradingview", values)
        except Exception as exc:
            errors.append(f"TradingView: {exc}")

    isins = {item["isin"]: item["symbol"] for item in symbols if item.get("isin") and item.get("symbol")}
    if isins:
        try:
            for isin, values in six_snapshot(sorted(isins)).items():
                _store_extra(isins.get(isin), "six", values)
        except Exception as exc:
            errors.append(f"SIX: {exc}")
    return {"updated": updated, "errors": errors}


def _store_extra(symbol: str | None, key: str, values: dict) -> None:
    if not symbol:
        return
    with db.session() as conn:
        row = conn.execute("SELECT extra FROM quotes WHERE symbol = ?", (symbol,)).fetchone()
        if row:
            extra = json.loads(row["extra"] or "{}")
            extra[key] = {**values, "fetched_at": db.now()}
            conn.execute("UPDATE quotes SET extra = ? WHERE symbol = ?", (json.dumps(extra), symbol))
