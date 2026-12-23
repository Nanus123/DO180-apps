import { useState } from "react";
import { api } from "../api.js";
import Chart from "../components/Chart.jsx";
import RecordManager from "../components/RecordManager.jsx";
import { Card, Empty, Loading, Page, Stat, useLoad } from "../components/ui.jsx";
import { SCHEMAS } from "../schemas.js";
import { chf, compact, pct } from "../format.js";

export default function Cashflow() {
  const [version, setVersion] = useState(0);
  const flow = useLoad(() => api.get("/cashflow"), [version]);
  const meta = useLoad(() => api.get("/meta"));
  if (!flow.data || !meta.data) return <Loading error={flow.error} />;
  const d = flow.data;
  const categories = Object.entries(d.categories);
  const fields = SCHEMAS.transactions.fields.map((f) =>
    f[0] === "category" ? ["category", "Category", "select", [["", "Automatic"], ...meta.data.categories.map((c) => [c, c])]] : f);

  return (
    <Page title="Cash flow" subtitle="The last 12 months from your bank and card exports">
      <div className="grid three">
        <Stat label="Average income" value={d.months.length ? chf(d.average_income) : "–"}
              sub={d.income_from_salary ? "per month, from your salary certificate" : "per month"} />
        <Stat label="Average spending" value={d.months.length ? chf(d.average_expenses) : "–"} sub="per month" />
        <Stat accent label="Savings rate" value={pct(d.savings_rate, 0)} 
              sub={d.income_incomplete ? "Spending is over twice your income: set moves between your own accounts to Transfer, or add your salary"
                : d.income_from_salary ? "of your certified salary not spent from these accounts" : "of income not spent"} />
      </div>
      <Card title="Spending by category" hint="Total over the period">
        {categories.length ? (
          <Chart height={Math.max(220, categories.length * 30)} option={{
            tooltip: { valueFormatter: chf }, grid: { left: 140, right: 70, top: 8, bottom: 24 },
            xAxis: { type: "value", axisLabel: { formatter: compact } },
            yAxis: { type: "category", inverse: true, data: categories.map(([k]) => k) },
            series: [{ type: "bar", barMaxWidth: 18, itemStyle: { borderRadius: [0, 4, 4, 0] },
              label: { show: true, position: "right", formatter: (p) => compact(p.value) }, data: categories.map(([, v]) => v) }],
          }} />
        ) : <Empty title="No spending recorded">Upload a bank export under Upload.</Empty>}
      </Card>
      <RecordManager table="transactions" {...SCHEMAS.transactions} fields={fields} onChanged={() => setVersion((v) => v + 1)} />
    </Page>
  );
}
