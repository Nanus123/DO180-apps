import { ArrowRight, CalendarClock, Landmark, PiggyBank, Receipt, Sparkles, Wallet } from "lucide-react";
import { api } from "../api.js";
import Chart, { donut } from "../components/Chart.jsx";
import { Badge, Card, Empty, Loading, Page, Stat, useLoad } from "../components/ui.jsx";
import { chf, compact, day, pct } from "../format.js";

export default function Overview({ me, go }) {
  const { data, error, reload } = useLoad(() => api.get("/overview"));
  if (!data) return <Loading error={error} />;
  const { net_worth: worth, cashflow, tax, pension, actions, deadlines } = data;
  const empty = !worth.total && !cashflow.months.length && !tax.has_income && !data.documents;
  const demo = async () => { await api.post("/demo"); reload(); };
  const groups = Object.entries(worth.groups).filter(([, v]) => v > 0);

  return (
    <Page title={`Grüezi ${me.name}`} subtitle="Your financial picture at a glance">
      {empty && (
        <Card className="hero">
          <h2>Get started in three steps</h2>
          <ol>
            <li><button className="link" onClick={() => go("settings")}>Enter your personal details</button> (age, civil status, children).</li>
            <li><button className="link" onClick={() => go("documents")}>Drop in your documents</button>: Lohnausweis, bank export, PK and 3a statements, depot, policies.</li>
            <li><button className="link" onClick={() => go("advisor")}>Ask the advisor</button> what to do next.</li>
          </ol>
          <button onClick={demo}><Sparkles size={16} /> Explore with sample data first</button>
        </Card>
      )}
      <div className="grid four">
        <Stat accent icon={Landmark} label="Net worth" value={chf(worth.total)} sub={`${chf(worth.liquid)} liquid`} />
        <Stat icon={Wallet} label="Savings rate" value={pct(cashflow.savings_rate, 0)}
              sub={cashflow.income_incomplete ? "Your salary seems to be missing from the statements"
                : cashflow.months.length ? `${chf(cashflow.average_expenses)} spent per month` : "Upload a bank statement"} />
        <Stat icon={Receipt} label={`Taxes ${tax.year}`} value={tax.has_income ? chf(tax.total) : "–"}
              sub={tax.has_income ? `${pct(tax.effective_rate)} effective · ${pct(tax.marginal_rate, 0)} marginal` : "Add your salary"} />
        <Stat icon={PiggyBank} label="Retirement income" value={pension.has_income ? chf(pension.total_year) : "–"}
              sub={pension.has_income ? `per year · gap ${chf(pension.gap_year)}` : "Add salary and PK statement"} />
      </div>
      <div className="grid two">
        <Card title="Where your wealth sits">
          {groups.length ? <Chart option={donut(groups.map(([name, value]) => ({ name, value })), chf)} height={260} />
            : <Empty title="No assets yet">Add balances or upload statements.</Empty>}
        </Card>
        <Card title="Income and spending" hint="Per month, excluding transfers and investments">
          {cashflow.months.length ? (
            <Chart height={260} option={{
              tooltip: { trigger: "axis", valueFormatter: chf }, legend: { top: 0 },
              grid: { left: 48, right: 8, top: 32, bottom: 24 },
              xAxis: { type: "category", data: cashflow.months.map((m) => m.month.slice(5) + "/" + m.month.slice(2, 4)) },
              yAxis: { type: "value", axisLabel: { formatter: compact } },
              series: [["Income", "income"], ["Spending", "expenses"]].map(([name, key]) => ({
                name, type: "bar", barGap: "20%", itemStyle: { borderRadius: [4, 4, 0, 0] }, data: cashflow.months.map((m) => m[key]),
              })),
            }} />
          ) : <Empty title="No transactions yet">Export a CSV or camt.053 file from your e-banking and upload it.</Empty>}
        </Card>
      </div>
      {worth.items.length > 0 && (
        <Card title="What makes up your net worth" hint="Largest first. Correct or delete entries under My data.">
          {worth.items.slice(0, 15).map((item, i) => (
            <button key={i} className="action" onClick={() => go(item.group === "Securities" ? "portfolio" : "data")}>
              <Badge tone="neutral">{item.group}</Badge>
              <div className="grow"><strong>{item.name}</strong>
                <div className="muted small">{item.file ? `from ${item.file}` : item.group === "Securities" ? "" : "entered by hand"}</div></div>
              <span className="num nowrap">{chf(item.value)}</span>
            </button>
          ))}
        </Card>
      )}
      <div className="grid two">
        <Card title="What to do next">
          {actions.length ? actions.map((a, i) => (
            <button key={i} className="action" onClick={() => go(a.page)}>
              <Badge tone={a.tone}>{a.tone === "good" ? "Save" : a.tone === "critical" ? "Urgent" : "Check"}</Badge>
              <div className="grow"><strong>{a.title}</strong><div className="muted small">{a.detail}</div></div>
              <ArrowRight size={16} />
            </button>
          )) : <Empty title="All clear">Recommendations appear once data is recorded.</Empty>}
        </Card>
        <Card title="Swiss deadlines">
          {deadlines.map((d) => (
            <div key={d.date + d.title} className="action static">
              <CalendarClock size={18} />
              <div className="grow"><strong>{d.title}</strong><div className="muted small">{day(d.date)}</div></div>
              <Badge tone={d.days < 30 ? "critical" : "neutral"}>{d.days} days</Badge>
            </div>
          ))}
        </Card>
      </div>
    </Page>
  );
}
