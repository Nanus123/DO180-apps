import { useEffect, useRef, useState } from "react";
import { BookmarkPlus, Cpu, Newspaper, RefreshCw, Search, Upload } from "lucide-react";
import { api } from "../api.js";
import Chart, { donut, useTheme, PALETTE } from "../components/Chart.jsx";
import RecordManager from "../components/RecordManager.jsx";
import { Badge, Card, Empty, Loading, Page, Stat, useLoad } from "../components/ui.jsx";
import { SCHEMAS } from "../schemas.js";
import { chf, day, num, pct, signed } from "../format.js";

const TONE = { positive: "good", negative: "critical", warning: "warning", neutral: "neutral" };
const tvTone = (rating) => (rating?.includes("uy") ? "good" : rating?.includes("ell") ? "critical" : "neutral");

/** Price, RSI and MACD as separate aligned panels, one y-axis each. */
function TechnicalChart({ series }) {
  const theme = useTheme();
  const colors = PALETTE[theme];
  const up = theme === "dark" ? "#0aac23" : "#008a17";
  const down = theme === "dark" ? "#eb6263" : "#dc3c3d";
  const x = series.date;
  const line = (name, data, color, grid = 0, extra = {}) => ({
    name, type: "line", data, showSymbol: false, xAxisIndex: grid, yAxisIndex: grid,
    lineStyle: { width: 2, color }, itemStyle: { color }, ...extra,
  });
  const axis = (i, last) => ({ type: "category", gridIndex: i, data: x, axisLabel: { show: last } });
  return (
    <Chart height={660} option={{
      legend: { top: 0, data: ["Price", "SMA 20", "SMA 50", "SMA 200", "Bollinger"] },
      tooltip: { trigger: "axis", axisPointer: { type: "cross" } },
      axisPointer: { link: [{ xAxisIndex: "all" }] },
      grid: [{ left: 56, right: 16, top: 36, height: 290 }, { left: 56, right: 16, top: 374, height: 70 }, { left: 56, right: 16, top: 492, height: 80 }],
      xAxis: [axis(0, false), axis(1, false), axis(2, true)],
      yAxis: [
        { type: "value", scale: true, gridIndex: 0 },
        { type: "value", gridIndex: 1, min: 0, max: 100, interval: 50, name: "RSI" },
        { type: "value", gridIndex: 2, scale: true, name: "MACD", splitNumber: 2 },
      ],
      dataZoom: [{ type: "inside", xAxisIndex: [0, 1, 2], start: 50, end: 100 }, { type: "slider", xAxisIndex: [0, 1, 2], bottom: 8, height: 20, start: 50, end: 100 }],
      series: [
        { name: "Price", type: "candlestick", data: x.map((_, i) => [series.open[i], series.close[i], series.low[i], series.high[i]]),
          itemStyle: { color: up, color0: down, borderColor: up, borderColor0: down } },
        line("SMA 20", series.sma20, colors[0]),
        line("SMA 50", series.sma50, colors[1]),
        line("SMA 200", series.sma200, colors[6]),
        line("Bollinger", series.bb_high, colors[2], 0, { lineStyle: { width: 1, type: "dashed", color: colors[2] } }),
        line("Bollinger", series.bb_low, colors[2], 0, { lineStyle: { width: 1, type: "dashed", color: colors[2] } }),
        line("RSI", series.rsi, colors[6], 1, { markLine: { silent: true, symbol: "none", label: { show: false }, data: [{ yAxis: 70 }, { yAxis: 30 }] } }),
        { name: "Histogram", type: "bar", xAxisIndex: 2, yAxisIndex: 2, data: series.macd_hist.map((v) => ({ value: v, itemStyle: { color: v >= 0 ? up : down, opacity: 0.6 } })) },
        line("MACD", series.macd, colors[0], 2),
        line("Signal", series.macd_signal, colors[1], 2),
      ],
    }} />
  );
}

function Detail({ holding, onPrices }) {
  const chart = useLoad(() => api.get(`/portfolio/${holding.id}/chart`), [holding.id, holding.fetched_at]);
  const [forecast, setForecast] = useState(null);
  const [busy, setBusy] = useState(false);
  const file = useRef(null);
  const [error, setError] = useState(null);
  useEffect(() => setForecast(null), [holding.id]);

  const run = async () => {
    setBusy(true);
    try { setForecast(await api.get(`/portfolio/${holding.id}/forecast`)); }
    catch (e) { setError(e.message); }
    setBusy(false);
  };
  const importCsv = async (f) => {
    const form = new FormData();
    form.append("file", f);
    try { await api.post(`/portfolio/${holding.id}/prices`, form); setError(null); await onPrices(); chart.reload(); }
    catch (e) { setError(e.message); }
  };

  const a = chart.data;
  const tv = holding.external?.tradingview;
  const six = holding.external?.six;
  return (
    <Card title={`${holding.name || holding.symbol || holding.isin}`} hint={[holding.symbol, holding.isin, holding.quote_source && `prices: ${holding.quote_source}`].filter(Boolean).join(" · ")}
          actions={<>
            <button onClick={() => file.current.click()} title="CSV with date, close"><Upload size={15} /> Import prices</button>
            <button onClick={run} disabled={busy || !a?.available}><Cpu size={15} /> {busy ? "Training…" : "Forecast risk"}</button>
            <input ref={file} type="file" accept=".csv" hidden onChange={(e) => e.target.files[0] && importCsv(e.target.files[0])} />
          </>}>
      {error && <p className="error">{error}</p>}
      {!a ? <Loading error={chart.error} /> : !a.available ? (
        <Empty title="No price history yet">Use “Refresh prices”, or import a CSV.</Empty>
      ) : (
        <>
          <div className="metrics">
            {[["Close", `${num(a.close)} ${holding.quote_currency}`], ["1 day", signed(a.change_1d)], ["1 month", signed(a.return_1m)], ["1 year", signed(a.return_1y)],
              ["RSI 14", a.rsi14?.toFixed(0) ?? "–"], ["Volatility 1y", pct(a.volatility_1y)], ["Max drawdown", pct(a.max_drawdown)], ["52w range", `${num(a.low_52w)} – ${num(a.high_52w)}`],
              ["SMA 50", num(a.sma50)], ["SMA 200", num(a.sma200)], ["ATR 14", num(a.atr14)], ["As of", day(a.last_date)]].map(([k, v]) => (
              <div key={k}><span className="muted small">{k}</span><strong>{v}</strong></div>
            ))}
          </div>
          <div className="row wrap">{a.signals.map((s) => <Badge key={s.name} tone={TONE[s.tone]}>{s.text}</Badge>)}</div>
          {tv && <p className="small">TradingView: <Badge tone={tvTone(tv.rating)}>{tv.rating || "no rating"}</Badge> P/E {num(tv.price_earnings_ttm)} · dividend yield {tv.dividends_yield_current != null ? `${num(tv.dividends_yield_current)}%` : "–"}</p>}
          {six && <p className="small">SIX closing price: <strong>{num(six.ClosingPrice)} {six.TradingBaseCurrency}</strong></p>}
          {forecast && (forecast.available ? (
            <p className="note">Expected move over the next month: about <strong>±{pct(forecast.expected_monthly_move)}</strong> (annualised volatility {pct(forecast.forecast_annual_volatility)}).
              Model “{forecast.model}” had the lowest error on {forecast.test_points} unseen days, {pct(forecast.improvement_over_naive, 0)} better than assuming last month repeats. This forecasts risk, not direction.</p>
          ) : <p className="note warning">{forecast.reason}</p>)}
          <TechnicalChart series={a.series} />
        </>
      )}
    </Card>
  );
}

function News({ title, items }) {
  if (!items.length) return null;
  return (
    <>
      <h3>{title}</h3>
      <ul className="list">
        {items.map((n) => (
          <li key={n.url}>
            <a href={n.url} target="_blank" rel="noopener noreferrer">{n.title}</a> <span className="muted small">{day(n.date) !== "–" && day(n.date)}</span>
            <div className="small muted">{n.snippet}</div>
          </li>
        ))}
      </ul>
    </>
  );
}

/** Technical data and news for a security you do not own yet. */
function Research({ onSaved }) {
  const [query, setQuery] = useState("");
  const [out, setOut] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const run = async (e) => {
    e.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    setMessage(null);
    try { setOut(await api.get(`/research?q=${encodeURIComponent(query.trim())}`)); }
    catch (err) { setMessage(err.message); }
    setBusy(false);
  };
  const watch = async () => {
    await api.post("/records/watchlist", { symbol: out.symbol, name: out.name });
    setMessage(`${out.name} added to your watchlist.`);
    onSaved();
  };
  const a = out?.analysis;
  return (
    <Card title="Research a security" hint="Company name, ticker or ISIN. Only that term is sent to market-data sites and, through your SearXNG, to search engines.">
      <form className="row" onSubmit={run}>
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. Nestlé, ROG.SW, CH0038863350" />
        <button className="primary" disabled={busy}><Search size={15} /> {busy ? "Searching…" : "Research"}</button>
      </form>
      {message && <p className="note">{message}</p>}
      {out && (
        <>
          <div className="row between wrap">
            <h3>{out.name} <span className="muted">{out.symbol}</span></h3>
            <button onClick={watch}><BookmarkPlus size={15} /> Add to watchlist</button>
          </div>
          {out.errors.map((m) => <p key={m} className="note warning">{m}</p>)}
          {a.available ? (
            <>
              <div className="metrics">
                {[["Close", `${num(a.close)} ${out.currency}`], ["1 month", signed(a.return_1m)], ["1 year", signed(a.return_1y)], ["RSI 14", a.rsi14?.toFixed(0) ?? "–"],
                  ["SMA 200", num(a.sma200)], ["Volatility 1y", pct(a.volatility_1y)]].map(([k, v]) => (
                  <div key={k}><span className="muted small">{k}</span><strong>{v}</strong></div>
                ))}
              </div>
              <div className="row wrap">{a.signals.map((s) => <Badge key={s.name} tone={TONE[s.tone]}>{s.text}</Badge>)}</div>
              {out.tradingview && <p className="small">TradingView: <Badge tone={tvTone(out.tradingview.rating)}>{out.tradingview.rating || "no rating"}</Badge></p>}
              <TechnicalChart series={a.series} />
            </>
          ) : <p className="note warning">No price history found. Check the ticker (SIX listings end in .SW).</p>}
          <h3 className="row"><Newspaper size={16} /> Web results</h3>
          {!out.news.length && !out.analysis_links.length && <p className="muted small">None.</p>}
          <News title="News" items={out.news} />
          <News title="Analysis" items={out.analysis_links} />
        </>
      )}
    </Card>
  );
}

function Risk({ version }) {
  const { data } = useLoad(() => api.get("/portfolio-risk"), [version]);
  if (!data?.available) return null;
  const rp = data.risk_parity?.weights;
  return (
    <Card title="Portfolio risk" hint={`Based on daily returns ${day(data.from)} to ${day(data.to)} (shrunk covariance)`}>
      <div className="metrics">
        <div><span className="muted small">Volatility per year</span><strong>{pct(data.volatility)}</strong></div>
        <div><span className="muted small">Bad day (1 in 20)</span><strong>−{chf(data.var95_daily_chf)}</strong></div>
        <div><span className="muted small">Diversification ratio</span><strong>{num(data.diversification_ratio)}</strong></div>
      </div>
      <Chart height={260} option={{
        legend: { top: 0 }, tooltip: { trigger: "axis", valueFormatter: (v) => `${v}%` }, grid: { left: 40, right: 8, top: 32, bottom: 24 },
        xAxis: { type: "category", data: data.positions.map((p) => p.symbol) }, yAxis: { type: "value", axisLabel: { formatter: "{value}%" } },
        series: [["Share of money", data.positions.map((p) => p.weight)], ["Share of risk", data.positions.map((p) => p.risk_share)],
          ...(rp ? [["Risk-balanced mix", data.positions.map((p) => rp[p.symbol])]] : [])]
          .map(([name, values]) => ({ name, type: "bar", itemStyle: { borderRadius: [4, 4, 0, 0] }, data: values.map((v) => +(v * 100).toFixed(1)) })),
      }} />
      <p className="muted small">A risk-balanced mix gives each position the same share of total risk. It is a reference point, not a trade instruction: check taxes, fees and your goals first.</p>
    </Card>
  );
}

export default function Portfolio() {
  const { data, error, reload } = useLoad(() => api.get("/portfolio"));
  const [selected, setSelected] = useState(null);
  const [busy, setBusy] = useState(false);
  const [messages, setMessages] = useState([]);
  const [version, setVersion] = useState(0);
  const [watched, setWatched] = useState(0);
  if (!data) return <Loading error={error} />;

  const changed = async () => { await reload(); setVersion((v) => v + 1); };
  const refresh = async () => {
    setBusy(true);
    try {
      const result = await api.post("/portfolio/refresh?force=true");
      setMessages(result.errors);
    } catch (e) { setMessages([e.message]); }
    await changed();
    setBusy(false);
  };
  const active = data.holdings.find((h) => h.id === selected) || data.holdings[0];
  const slices = data.holdings.filter((h) => h.value_chf > 0).map((h) => ({ name: h.symbol || h.name || h.isin, value: h.value_chf }))
    .sort((a, b) => b.value - a.value);
  const top = slices.length > 8 ? [...slices.slice(0, 7), { name: "Other", value: slices.slice(7).reduce((s, x) => s + x.value, 0) }] : slices;

  return (
    <Page title="Portfolio" subtitle="Your securities with technical data"
          actions={<button className="primary" onClick={refresh} disabled={busy || data.offline}><RefreshCw size={15} className={busy ? "spin" : ""} /> {data.offline ? "Offline mode" : "Refresh prices"}</button>}>
      <p className="muted small">Refreshing sends only ticker symbols, ISINs and Valor numbers to Yahoo Finance, TradingView and SIX. Amounts and names never leave this computer.</p>
      {messages.map((m) => <p key={m} className="note warning">{m}</p>)}
      {data.holdings.length > 0 && (
        <>
          <div className="grid two">
            <div className="stack">
              <Stat accent label="Securities value" value={chf(data.total_chf)} sub={`${data.holdings.length} positions`} />
              <Stat label="Unrealised gain / loss" value={chf(data.pl_chf)} sub="where a purchase price is recorded (today's FX rate)" />
            </div>
            <Card title="Allocation"><Chart option={donut(top, chf)} height={200} /></Card>
          </div>
          <Card title="Positions" hint="Click a row for the chart">
            <div className="table-wrap">
              <table className="clickable">
                <thead><tr><th>Security</th><th className="right">Quantity</th><th className="right">Price</th><th className="right">Value</th><th className="right">P/L</th><th className="right">1m</th><th className="right">1y</th><th className="right">RSI</th><th>Trend</th></tr></thead>
                <tbody>
                  {data.holdings.map((h) => {
                    const a = h.analysis;
                    const trend = a.signals?.find((s) => s.name === "Long trend");
                    return (
                      <tr key={h.id} className={active?.id === h.id ? "selected" : ""} onClick={() => setSelected(h.id)}>
                        <td><strong>{h.name || h.symbol}</strong><div className="muted small">{h.symbol || h.isin || (h.valor && `Valor ${h.valor}`)}{h.priced_at_cost && " · valued at cost"}{h.priced_at_statement && ` · bank value of ${day(h.as_of)}`}{h.fx_missing && " · FX rate missing"}{h.quote_rejected && " · market price ignored, it does not fit"}</div></td>
                        <td className="right num">{h.quantity ?? "–"}</td>
                        <td className="right num">{num(h.price)}</td>
                        <td className="right num">{chf(h.value_chf)}</td>
                        <td className={`right num ${h.pl_pct >= 0 ? "pos" : "neg"}`}>{signed(h.pl_pct)}</td>
                        <td className="right num">{signed(a.return_1m)}</td>
                        <td className="right num">{signed(a.return_1y)}</td>
                        <td className="right num">{a.rsi14?.toFixed(0) ?? "–"}</td>
                        <td>{trend ? <Badge tone={TONE[trend.tone]}>{trend.tone === "positive" ? "▲ up" : "▼ down"}</Badge> : "–"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Card>
          {active && <Detail key={active.id} holding={active} onPrices={changed} />}
          <Risk version={version} />
        </>
      )}
      <RecordManager key={version} table="holdings" {...SCHEMAS.holdings} onChanged={reload} />
      <Research onSaved={() => setWatched((v) => v + 1)} />
      <RecordManager key={`w${watched}`} table="watchlist" {...SCHEMAS.watchlist} />
    </Page>
  );
}
