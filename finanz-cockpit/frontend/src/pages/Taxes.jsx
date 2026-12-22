import { useEffect, useState } from "react";
import { api } from "../api.js";
import Chart, { donut } from "../components/Chart.jsx";
import { Badge, Card, Empty, Field, Loading, Page, Select, Stat, useLoad } from "../components/ui.jsx";
import { chf, pct } from "../format.js";

function Slider({ label, value, onChange, min, max, step }) {
  return (
    <Field label={<>{label}<strong className="right-label">{chf(value)}</strong></>}>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} />
    </Field>
  );
}

function Simulator({ year, baseP3a }) {
  const [s, setS] = useState({ pillar3a: baseP3a, bvg_buyin: 0, extra_income: 0 });
  const [out, setOut] = useState(null);
  useEffect(() => {
    const timer = setTimeout(() => api.post("/tax/simulate", { year, ...s }).then(setOut).catch(() => setOut(null)), 150);
    return () => clearTimeout(timer);
  }, [year, s]);
  const set = (k) => (v) => setS((x) => ({ ...x, [k]: v }));
  return (
    <Card title="What if…" hint="Move the sliders to see the tax effect">
      <Slider label="Pillar 3a paid this year" value={s.pillar3a} onChange={set("pillar3a")} min={0} max={Math.max(out?.p3a_cap || 7258, baseP3a)} step={100} />
      <Slider label="Pension fund buy-in" value={s.bvg_buyin} onChange={set("bvg_buyin")} min={0} max={80000} step={1000} />
      <Slider label="Change in net salary" value={s.extra_income} onChange={set("extra_income")} min={-60000} max={60000} step={1000} />
      {out && (
        <div className="result">
          <div><span className="muted">Tax in this scenario</span><strong>{chf(out.scenario)}</strong></div>
          <div><span className="muted">Difference</span><strong className={out.difference <= 0 ? "pos" : "neg"}>{out.difference > 0 ? "+" : ""}{chf(out.difference)}</strong></div>
        </div>
      )}
    </Card>
  );
}

function Withdrawal({ year }) {
  const [amount, setAmount] = useState(200000);
  const [plan, setPlan] = useState(null);
  useEffect(() => {
    const timer = setTimeout(() => api.post("/tax/withdrawal", { amount: amount || 0, parts: 5, year }).then((r) => setPlan(r.plan)).catch(() => {}), 200);
    return () => clearTimeout(timer);
  }, [amount, year]);
  return (
    <Card title="Capital withdrawal planner" hint="Tax when 3a or pension capital is paid out, split over several years">
      <Field label="Total capital (CHF)"><input inputMode="numeric" value={amount} onChange={(e) => setAmount(Number(e.target.value.replace(/\D/g, "")))} /></Field>
      {plan && <Chart height={220} option={{
        tooltip: { valueFormatter: chf }, grid: { left: 56, right: 8, top: 24, bottom: 24 },
        xAxis: { type: "category", data: plan.map((p) => `${p.parts} year${p.parts > 1 ? "s" : ""}`) }, yAxis: { type: "value" },
        series: [{ type: "bar", barMaxWidth: 40, itemStyle: { borderRadius: [4, 4, 0, 0] }, label: { show: true, position: "top", formatter: (p) => chf(p.value) }, data: plan.map((p) => p.tax) }],
      }} />}
    </Card>
  );
}

export default function Taxes({ go }) {
  const [year, setYear] = useState(null);
  const { data, error } = useLoad(() => api.get(`/tax${year ? `?year=${year}` : ""}`), [year]);
  if (!data) return <Loading error={error} />;
  const r = data.result;
  const parts = Object.entries(r.breakdown).filter(([, v]) => v > 0).map(([name, value]) => ({ name, value }));
  const rows = (side) => Object.entries(r[side].deductions);
  const labels = [...new Set([...rows("cantonal"), ...rows("federal")].map(([k]) => k))];
  const basePaid = r.cantonal.deductions["Pillar 3a"] || 0;

  return (
    <Page title="Taxes" subtitle="Thalwil, Canton of Zurich"
          actions={<Select value={data.year} onChange={(v) => setYear(Number(v))} options={data.meta.years_available.map((y) => [y, `Tax year ${y}`])} />}>
      {!data.has_income ? (
        <Card><Empty title={`No salary recorded for ${data.year}`}>Upload your Lohnausweis or <button className="link" onClick={() => go("data")}>enter your income</button>.</Empty></Card>
      ) : (
        <>
          <p className="muted small">{r.status}. An estimate, not an assessment.{data.meta.estimated_net && " Net salary was estimated from gross."}{data.joint && " Calculated jointly with your partner."}
            {data.meta.carried_income && ` Dividends and interest are taken from ${data.year - 1}.`}</p>
          {data.meta.params_year !== data.year && <p className="note warning">There are no tax tables for {data.year}: the {data.meta.params_year} rates are used, so treat this as a rough figure.</p>}
          {data.meta.single_filer_married && <p className="note warning">You are married: link your partner's profile under Settings, otherwise joint tax is understated.</p>}
          <div className="grid four">
            <Stat accent label="Estimated total" value={chf(r.total)} sub={`about ${chf(r.total / 12)} per month`} />
            <Stat label="Effective rate" value={pct(r.effective_rate)} />
            <Stat label="Marginal rate" value={pct(r.marginal_rate)} sub="tax on your next franc" />
            <Stat label="Taxable income" value={chf(r.cantonal.taxable)} sub={`federal ${chf(r.federal.taxable)}`} />
          </div>
          <h2 className="section">Ways to pay less</h2>
          <div className="grid three">
            {data.suggestions.map((s) => (
              <Card key={s.key + s.title} className="lever">
                <div className="row between">{s.category === "info" ? <Badge>costs ~{chf(s.saving)} a year</Badge>
                  : <Badge tone={s.saving > 0 ? "good" : "neutral"}>{s.saving > 0 ? `saves ~${chf(s.saving)}` : "tip"}</Badge>}<span className="muted small">{s.category}</span></div>
                <h3>{s.title}</h3>
                <p className="small">{s.detail}</p>
                <p className="small muted">{s.action}</p>
              </Card>
            ))}
          </div>
          <div className="grid two">
            <Card title="Where it goes"><Chart option={donut(parts, chf)} height={240} /></Card>
            <Card title="How taxable income is built">
              <div className="table-wrap">
                <table>
                  <thead><tr><th /><th className="right">Canton</th><th className="right">Federal</th></tr></thead>
                  <tbody>
                    <tr><td><strong>Income</strong></td><td className="right num">{chf(r.cantonal.income)}</td><td className="right num">{chf(r.federal.income)}</td></tr>
                    {labels.map((k) => (
                      <tr key={k}><td>− {k}</td><td className="right num">{chf(r.cantonal.deductions[k])}</td><td className="right num">{chf(r.federal.deductions[k])}</td></tr>
                    ))}
                    <tr className="total"><td>Taxable</td><td className="right num">{chf(r.cantonal.taxable)}</td><td className="right num">{chf(r.federal.taxable)}</td></tr>
                  </tbody>
                </table>
              </div>
              <p className="muted small">Taxable wealth {chf(r.wealth)}, wealth tax about {chf(r.wealth_tax)}.</p>
            </Card>
          </div>
          <div className="grid two">
            <Simulator key={data.year} year={data.year} baseP3a={basePaid} />
            <Withdrawal year={data.year} />
          </div>
          {data.comparison && (
            <Card title="Married or unmarried?" hint={data.comparison.note}>
              <div className="result">
                <div><span className="muted">Married, joint filing</span><strong>{chf(data.comparison.married)}</strong></div>
                <div><span className="muted">Unmarried, separate filing</span><strong>{chf(data.comparison.unmarried)}</strong></div>
              </div>
            </Card>
          )}
        </>
      )}
    </Page>
  );
}
