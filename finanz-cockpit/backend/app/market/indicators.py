"""Technical indicators computed locally from daily prices (NumPy only)."""
import numpy as np

TRADING_DAYS = 252


def sma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def ema(x: np.ndarray, n: int) -> np.ndarray:
    out = np.empty(len(x))
    if len(x) == 0:
        return out
    alpha = 2 / (n + 1)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = alpha * x[i] + (1 - alpha) * out[i - 1]
    return out


def rsi(close: np.ndarray, n: int = 14) -> np.ndarray:
    """Wilder's relative strength index."""
    out = np.full(len(close), np.nan)
    if len(close) <= n:
        return out
    delta = np.diff(close)
    gain, loss = np.maximum(delta, 0), np.maximum(-delta, 0)
    avg_gain, avg_loss = gain[:n].mean(), loss[:n].mean()
    for i in range(n, len(close)):
        if i > n:
            avg_gain = (avg_gain * (n - 1) + gain[i - 1]) / n
            avg_loss = (avg_loss * (n - 1) + loss[i - 1]) / n
        if avg_loss == 0:
            out[i] = 100.0 if avg_gain > 0 else 50.0
        else:
            out[i] = 100 - 100 / (1 + avg_gain / avg_loss)
    return out


def macd(close: np.ndarray):
    line = ema(close, 12) - ema(close, 26)
    signal = ema(line, 9)
    return line, signal, line - signal


def bollinger(close: np.ndarray, n: int = 20, k: float = 2.0):
    mid = sma(close, n)
    std = np.full(len(close), np.nan)
    if len(close) >= n:
        std[n - 1:] = np.lib.stride_tricks.sliding_window_view(close, n).std(axis=1)
    return mid - k * std, mid, mid + k * std


def atr(high, low, close, n: int = 14) -> np.ndarray:
    if len(close) == 0:
        return close
    prev = np.concatenate([[close[0]], close[:-1]])
    true_range = np.maximum(high - low, np.maximum(abs(high - prev), abs(low - prev)))
    return sma(true_range, n)


def max_drawdown(close: np.ndarray) -> float:
    if len(close) == 0:
        return 0.0
    peak = np.maximum.accumulate(close)
    return float((close / peak - 1).min())


def _last(x) -> float | None:
    return None if len(x) == 0 or np.isnan(x[-1]) else round(float(x[-1]), 4)


def _list(x) -> list:
    return [None if np.isnan(v) else round(float(v), 4) for v in x]


def analyse(history: list[dict], series: bool = False) -> dict:
    """Indicator summary (and optionally full series) for one instrument."""
    if len(history) < 2:
        return {"available": False}
    close = np.array([r["close"] for r in history], float)
    high = np.array([r["high"] or r["close"] for r in history], float)
    low = np.array([r["low"] or r["close"] for r in history], float)
    returns = np.diff(np.log(close))

    s20, s50, s200 = sma(close, 20), sma(close, 50), sma(close, 200)
    r = rsi(close)
    macd_line, macd_signal, macd_hist = macd(close)
    bb_low, _, bb_high = bollinger(close)

    def performance(days):
        return round(float(close[-1] / close[-days - 1] - 1), 4) if len(close) > days else None

    def volatility(days):
        window = returns[-days:]
        return round(float(window.std(ddof=1) * np.sqrt(TRADING_DAYS)), 4) if len(window) > 5 else None

    summary = {
        "available": True,
        "last_date": history[-1]["date"],
        "source": history[-1].get("source"),
        "close": round(float(close[-1]), 4),
        "change_1d": performance(1), "return_1m": performance(21), "return_3m": performance(63),
        "return_6m": performance(126), "return_1y": performance(252),
        "sma20": _last(s20), "sma50": _last(s50), "sma200": _last(s200),
        "rsi14": _last(r), "macd": _last(macd_line), "macd_signal": _last(macd_signal),
        "bollinger_low": _last(bb_low), "bollinger_high": _last(bb_high),
        "atr14": _last(atr(high, low, close)),
        "volatility_30d": volatility(30), "volatility_1y": volatility(252),
        "max_drawdown": round(max_drawdown(close[-TRADING_DAYS:]), 4),
        "high_52w": round(float(high[-TRADING_DAYS:].max()), 4),
        "low_52w": round(float(low[-TRADING_DAYS:].min()), 4),
    }
    summary["signals"] = signals(summary)
    if series:
        summary["series"] = {
            "date": [h["date"] for h in history], "open": [h["open"] for h in history],
            "high": _list(high), "low": _list(low), "close": _list(close),
            "volume": [h["volume"] for h in history], "sma20": _list(s20), "sma50": _list(s50),
            "sma200": _list(s200), "bb_low": _list(bb_low), "bb_high": _list(bb_high), "rsi": _list(r),
            "macd": _list(macd_line), "macd_signal": _list(macd_signal), "macd_hist": _list(macd_hist),
        }
    return summary


def signals(s: dict) -> list[dict]:
    """Plain-language readings. Descriptive only; they are not forecasts."""
    out = []

    def add(name, tone, text):
        out.append({"name": name, "tone": tone, "text": text})

    if s.get("sma200"):
        above = s["close"] > s["sma200"]
        add("Long trend", "positive" if above else "negative",
            f"Price is {'above' if above else 'below'} its 200-day average.")
    if s.get("sma50") and s.get("sma200"):
        golden = s["sma50"] > s["sma200"]
        add("50/200 cross", "positive" if golden else "negative",
            "50-day average is above the 200-day." if golden else "50-day average is below the 200-day.")
    if s.get("rsi14") is not None:
        value = s["rsi14"]
        if value >= 70:
            add("RSI", "warning", f"RSI {value:.0f}: overbought range.")
        elif value <= 30:
            add("RSI", "warning", f"RSI {value:.0f}: oversold range.")
        else:
            add("RSI", "neutral", f"RSI {value:.0f}: neutral range.")
    if s.get("macd") is not None and s.get("macd_signal") is not None:
        up = s["macd"] > s["macd_signal"]
        add("MACD", "positive" if up else "negative",
            "Momentum is improving (MACD above signal)." if up else "Momentum is fading (MACD below signal).")
    if s.get("bollinger_high") and s["close"] > s["bollinger_high"]:
        add("Bollinger", "warning", "Price is above the upper band.")
    elif s.get("bollinger_low") and s["close"] < s["bollinger_low"]:
        add("Bollinger", "warning", "Price is below the lower band.")
    return out
