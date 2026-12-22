import { useEffect, useState } from "react";
import { CheckCircle2, Circle } from "lucide-react";
import { api } from "../api.js";
import Chart from "../components/Chart.jsx";
import RecordManager from "../components/RecordManager.jsx";
import { Badge, Card, Field, Loading, Page, Select, useLoad } from "../components/ui.jsx";
import { SCHEMAS } from "../schemas.js";
import { chf, compact } from "../format.js";

const PRIORITY = { mandatory: "critical", essential: "warning", recommended: "info", optional: "neutral" };

function Franchise({ initial }) {
  const [f, setF] = useState({
    premium_month: initial ? Math.round(initial.rows.find((r) => r.franchise === initial.current)?.premium_year / 12) || 420 : 420,
    franchise: initial?.current ?? 300, expected_costs: initial?.expected_costs ?? 500, child: false,
  });
  const [out, setOut] = useState(null);
  useEffect(() => {
    const timer = setTimeout(() => api.post("/insurance/franchise", { ...f, premium_month: f.premium_month || 1 }).then(setOut).catch(() => setOut(null)), 250);
    return () => clearTimeout(timer);
  }, [f]);
  const options = f.child ? [0, 100, 200, 300, 400, 500, 600] : [300, 500, 1000, 1500, 2000, 2500];
  const number = (key) => (e) => setF({ ...f, [key]: Number(e.target.value.replace(/[^\d.]/g, "")) });
  return (
    <Card title="Which franchise is cheapest?" hint="Premium plus what you pay yourself, by yearly medical costs">
      <div className="form-grid">
        <Field label="Your premium per month"><input value={f.premium_month} onChange={number("premium_month")} /></Field>
        <Field label="Your franchise"><Select value={f.franchise} onChange={(v) => setF({ ...f, franchise: Number(v) })} options={options.map((o) => [o, chf(o)])} /></Field>
        <Field label="Expected medical costs per year"><input value={f.expected_costs} onChange={number("expected_costs")} /></Field>
        <Field label="Person"><Select value={f.child ? "child" : "adult"} onChange={(v) => setF({ ...f, child: v === "child", franchise: v === "child" ? 0 : 300 })} options={[["adult", "Adult"], ["child", "Child"]]} /></Field>
      </div>
      {out && (
        <>
          <p className="note">At {chf(out.expected_costs)} of costs, franchise <strong>{chf(out.best)}</strong> is cheapest
            {out.saving_vs_current > 0 ? <> and saves <strong>{chf(out.saving_vs_current)}</strong> a year.</> : <>, which you already have.</>}
            {out.break_even_costs != null && ` The lowest franchise wins once costs exceed about ${chf(out.break_even_costs)}.`}</p>
          <Chart height={300} option={{
            legend: { top: 0 }, tooltip: { trigger: "axis", valueFormatter: chf }, grid: { left: 56, right: 16, top: 36, bottom: 40 },
            xAxis: { type: "category", data: out.costs.map(compact), name: "Medical costs (CHF)", nameLocation: "middle", nameGap: 28 },
            yAxis: { type: "value", scale: true, axisLabel: { formatter: compact } },
            series: out.rows.filter((r) => [out.rows[0].franchise, out.best, out.current, out.rows.at(-1).franchise].includes(r.franchise))
              .map((r) => ({ name: `Franchise ${r.franchise}`, type: "line", showSymbol: false, data: r.curve })),
          }} />
          <p className="muted small">{out.estimated && "Premiums for other franchises are estimated with the legal maximum discount; check priminfo.admin.ch for your insurer. "}{out.note}</p>
        </>
      )}
    </Card>
  );
}

export default function Insurance() {
  const { data, error, reload } = useLoad(() => api.get("/insurance"));
  if (!data) return <Loading error={error} />;
  return (
    <Page title="Insurance" subtitle={`Recorded premiums: ${chf(data.yearly_premiums)} a year`}>
      <Card title="Coverage check" hint="For a household in Canton Zurich">
        {data.checklist.map((c) => (
          <div key={c.kind} className="action static top">
            {c.covered ? <CheckCircle2 size={20} className="pos" /> : <Circle size={20} className="muted" />}
            <div className="grow"><strong>{c.title}</strong><div className="small">{c.why}</div>{c.tip && <div className="small muted">{c.tip}</div>}</div>
            <Badge tone={c.covered ? "good" : PRIORITY[c.priority]}>{c.covered ? "recorded" : c.priority}</Badge>
          </div>
        ))}
      </Card>
      <Franchise initial={data.franchise} />
      <RecordManager table="insurances" {...SCHEMAS.insurances} onChanged={reload} />
    </Page>
  );
}
