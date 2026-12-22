import { useEffect, useState } from "react";
import { api } from "../api.js";
import Chart from "../components/Chart.jsx";
import { Card, Empty, Field, Loading, Page, Select, Stat, Tabs, useLoad } from "../components/ui.jsx";
import { chf, compact, pct } from "../format.js";

function Projection({ start, saving, years }) {
  const info = useLoad(() => api.get("/ml-info"));
  const [f, setF] = useState({ start, yearly_saving: saving, years, profile: "balanced", target: 0 });
  const [out, setOut] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    const timer = setTimeout(() => api.post("/montecarlo", f).then((r) => { setOut(r); setError(null); }).catch((e) => setError(e.message)), 300);
    return () => clearTimeout(timer);
  }, [f]);
  const num = (key, label) => (
    <Field label={label}><input inputMode="numeric" value={f[key]} onChange={(e) => setF({ ...f, [key]: Number(e.target.value.replace(/\D/g, "")) })} /></Field>
  );
  const stacked = (name, data, color) => ({ name, type: "line", stack: "band", showSymbol: false, lineStyle: { opacity: 0 }, itemStyle: { color }, areaStyle: { color }, data, tooltip: { show: false } });
  const WIDE = "rgba(37,125,224,0.18)", NARROW = "rgba(37,125,224,0.4)", MIDDLE = "#257de0", PAID = "#f47230";
  const diff = (a, b) => out.bands[a].map((v, i) => v - out.bands[b][i]);
  return (
    <Card title="Wealth simulation" hint="Thousands of possible market paths, in today's francs, before wealth tax and fees">
      <div className="form-grid">
        {num("start", "Invested today (CHF)")}
        {num("yearly_saving", "Added per year (CHF)")}
        {num("years", "Years")}
        {num("target", "Goal (CHF, optional)")}
        <Field label="Risk profile">
          <Select value={f.profile} onChange={(v) => setF({ ...f, profile: v })}
                  options={Object.entries(info.data?.profiles || {}).map(([k, v]) => [k, v.label])} />
        </Field>
      </div>
      {error && <p className="error">{error}</p>}
      {out && (
        <>
          <div className="metrics">
            <div><span className="muted small">Middle outcome</span><strong>{chf(out.bands.p50.at(-1))}</strong></div>
            <div><span className="muted small">Bad case (1 in 20)</span><strong>{chf(out.bands.p5.at(-1))}</strong></div>
            <div><span className="muted small">Good case (1 in 20)</span><strong>{chf(out.bands.p95.at(-1))}</strong></div>
            {out.success_probability != null && <div><span className="muted small">Chance of reaching goal</span><strong>{pct(out.success_probability, 0)}</strong></div>}
          </div>
          <Chart height={320} option={{
            legend: { top: 0, data: ["Middle", "Paid in", "Half of outcomes", "90% of outcomes"] },
            tooltip: { trigger: "axis", valueFormatter: chf }, grid: { left: 56, right: 16, top: 36, bottom: 28 },
            xAxis: { type: "category", data: out.years.map((y) => `${y}y`), boundaryGap: false },
            yAxis: { type: "value", axisLabel: { formatter: compact } },
            series: [
              stacked("base", out.bands.p5, "transparent"),
              stacked("90% of outcomes", diff("p25", "p5"), WIDE),
              stacked("Half of outcomes", diff("p75", "p25"), NARROW),
              stacked("90% of outcomes", diff("p95", "p75"), WIDE),
              { name: "Middle", type: "line", showSymbol: false, itemStyle: { color: MIDDLE }, lineStyle: { width: 2 }, data: out.bands.p50 },
              { name: "Paid in", type: "line", showSymbol: false, itemStyle: { color: PAID }, lineStyle: { width: 2, type: "dashed" }, data: out.paid_in },
            ],
          }} />
          <p className="muted small">{out.paths.toLocaleString("de-CH")} paths on {out.device === "torch-cuda" ? "your NVIDIA GPU" : "the CPU"}. Returns are assumptions, not promises.</p>
        </>
      )}
    </Card>
  );
}

function Retirement({ go }) {
  const { data: p, error } = useLoad(() => api.get("/pension"));
  if (!p) return <Loading error={error} />;
  if (!p.has_income) return <Card><Empty title="No salary recorded"><button className="link" onClick={() => go("data")}>Add your income</button> to project your retirement.</Empty></Card>;
  const pillars = Object.entries(p.pillars);
  return (
    <>
      <div className="grid four">
        <Stat accent label="Income at retirement" value={chf(p.total_year)} sub="per year" />
        <Stat label="Target" value={chf(p.target_year)} sub="70% of today unless changed" />
        <Stat label="Gap" value={chf(p.gap_year)} sub="per year" />
        <Stat label="To close it, save" value={chf(p.extra_saving_needed_year)} sub={`per year for ${p.years_to_go} years`} />
      </div>
      <Card title="Three pillars against your target" hint={p.assumptions.note}>
        <Chart height={170} option={{
          legend: { top: 0 }, tooltip: { valueFormatter: chf }, grid: { left: 80, right: 24, top: 40, bottom: 24 },
          xAxis: { type: "value", axisLabel: { formatter: compact }, max: (v) => Math.ceil(Math.max(v.max, p.target_year) / 10000) * 10000 },
          yAxis: { type: "category", data: ["Per year"] },
          series: pillars.map(([name, value], i) => ({
            name, type: "bar", stack: "all", barWidth: 34, itemStyle: { borderColor: "transparent", borderWidth: 1 }, data: [value],
            markLine: i ? undefined : { symbol: "none", data: [{ xAxis: p.target_year }], label: { formatter: "Target" } },
          })),
        }} />
        <p className="muted small">Assumed: pension fund interest {pct(p.assumptions.pension_fund_interest, 2)}, conversion rate {pct(p.assumptions.conversion_rate, 1)}, 3a return {pct(p.assumptions.return_3a, 1)}
          {p.assumptions.contribution_estimated && ", pension contributions estimated by age"}. Adjust under Settings.</p>
      </Card>
      <Projection start={p.capital_at_retirement.pillar3a > 0 ? Math.round(p.capital_at_retirement.pillar3a / 3) : 20000} saving={Math.max(7258, p.extra_saving_needed_year)} years={Math.max(1, p.years_to_go)} />
    </>
  );
}

function Kids({ go }) {
  const [goal, setGoal] = useState(30000);
  const { data, error } = useLoad(() => api.get(`/family?goal=${goal || 0}`), [goal]);
  if (!data) return <Loading error={error} />;
  return (
    <>
      <Card title="Savings plan per child" actions={<Field label="Goal at age 18 (CHF)"><input inputMode="numeric" value={goal} onChange={(e) => setGoal(Number(e.target.value.replace(/\D/g, "")))} /></Field>}>
        {data.children.length === 0 ? <Empty title="No children recorded"><button className="link" onClick={() => go("settings")}>Add children</button> in your personal details.</Empty> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Child</th><th className="right">Age</th><th className="right">Family allowance / month</th><th className="right">Save per month for goal</th><th className="right">Allowance invested until 18</th></tr></thead>
            <tbody>{data.children.map((c, i) => (
              <tr key={i}><td>{c.name}</td><td className="right">{c.age}</td><td className="right num">{chf(c.allowance_month)}</td><td className="right num">{chf(c.monthly_saving_for_goal)}</td><td className="right num">{chf(c.if_allowance_invested)}</td></tr>
            ))}</tbody>
          </table></div>
        )}
        <p className="muted small">Assumes 3% a year.</p>
      </Card>
      <Card title="Swiss family checklist"><ul className="list">{data.tips.map((t) => <li key={t}>{t}</li>)}</ul></Card>
    </>
  );
}

export default function Planning({ go }) {
  const [tab, setTab] = useState("retirement");
  return (
    <Page title="Retirement & kids" subtitle="Long-term planning">
      <Tabs tabs={[["retirement", "Retirement"], ["kids", "Children"]]} value={tab} onChange={setTab} />
      {tab === "retirement" ? <Retirement go={go} /> : <Kids go={go} />}
    </Page>
  );
}
