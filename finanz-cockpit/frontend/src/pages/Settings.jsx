import { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { api } from "../api.js";
import { Badge, Card, Field, Loading, Page, Select, useLoad } from "../components/ui.jsx";

const YESNO = [["", "–"], ["true", "Yes"], ["false", "No"]];
const toBool = (v) => (v === "true" ? true : v === "false" ? false : "");

function Facts({ me, reloadMe }) {
  const [f, setF] = useState(me.facts);
  const [saved, setSaved] = useState(null);
  const profiles = useLoad(() => api.get("/profiles"));
  useEffect(() => setF(me.facts), [me.facts]);
  const set = (k) => (v) => { setF((s) => ({ ...s, [k]: v })); setSaved(null); };
  const children = f.children || [];
  const setChild = (i, k, v) => set("children")(children.map((c, n) => (n === i ? { ...c, [k]: v } : c)));

  const save = async (e) => {
    e.preventDefault();
    const body = { ...f };
    ["partner_id", "household_share", "children"].forEach((k) => (body[k] = body[k] ?? ""));
    try { await api.put("/me/facts", body); await reloadMe(); setSaved("Saved."); }
    catch (err) { setSaved(err.message); }
  };
  const text = (key, label, hint) => (
    <Field label={label} hint={hint}><input value={f[key] ?? ""} onChange={(e) => set(key)(e.target.value)} /></Field>
  );
  const select = (key, label, options, hint) => (
    <Field label={label} hint={hint}><Select value={f[key] ?? ""} onChange={set(key)} options={options} /></Field>
  );
  const bool = (key, label, hint) => (
    <Field label={label} hint={hint}><Select value={f[key] === undefined || f[key] === "" ? "" : String(f[key])} onChange={(v) => set(key)(toBool(v))} options={YESNO} /></Field>
  );
  const others = (profiles.data || []).filter((p) => p.id !== me.id);

  return (
    <form onSubmit={save} className="stack">
      <Card title="About you" hint="These details drive the tax, pension and insurance results">
        <div className="form-grid">
          {text("birth_year", "Year of birth")}
          {select("civil_status", "Civil status", [["", "–"], ["single", "Single"], ["konkubinat", "Living together, unmarried"], ["married", "Married / registered partnership"], ["divorced", "Divorced / separated"], ["widowed", "Widowed"]])}
          {select("religion", "Church tax", [["none", "No church membership"], ["reformed", "Reformed"], ["catholic", "Roman Catholic"]])}
          {select("employment", "Work", [["employed", "Employed"], ["self", "Self-employed"], ["none", "Not working"]])}
          {text("workload", "Workload %")}
          {text("hours_per_week", "Hours per week (main employer)")}
          {bool("has_pension_fund", "In a pension fund?")}
          {text("commute_cost", "Commuting cost per year")}
          {select("meals", "Lunch at work", [["full", "Eat out, no subsidy"], ["subsidised", "Canteen or subsidy"], ["none", "Eat at home"]])}
          {bool("owns_home", "Own your home?")}
        </div>
      </Card>
      <Card title="Children" actions={<button type="button" onClick={() => set("children")([...children, { name: "", birth_year: new Date().getFullYear(), share: 1, childcare_cost: 0 }])}><Plus size={15} /> Add child</button>}>
        {children.length === 0 && <p className="muted small">None recorded.</p>}
        {children.map((c, i) => (
          <div key={i} className="review-row">
            <Field label="Name"><input value={c.name ?? ""} onChange={(e) => setChild(i, "name", e.target.value)} /></Field>
            <Field label="Year of birth"><input value={c.birth_year ?? ""} onChange={(e) => setChild(i, "birth_year", e.target.value)} /></Field>
            <Field label="Your share of deduction"><Select value={String(c.share ?? 1)} onChange={(v) => setChild(i, "share", Number(v))} options={[["1", "Full"], ["0.5", "Half (unmarried, joint custody)"]]} /></Field>
            <Field label="Childcare cost per year"><input value={c.childcare_cost ?? ""} onChange={(e) => setChild(i, "childcare_cost", e.target.value)} /></Field>
            <Field label="In education (18+)"><Select value={String(!!c.in_education)} onChange={(v) => setChild(i, "in_education", v === "true")} options={[["false", "No"], ["true", "Yes"]]} /></Field>
            <button type="button" className="icon" onClick={() => set("children")(children.filter((_, n) => n !== i))} aria-label="Remove child"><Trash2 size={15} /></button>
          </div>
        ))}
      </Card>
      <Card title="Goals and investing">
        <div className="form-grid">
          {select("risk_profile", "Risk tolerance", [["", "–"], ["cautious", "Cautious"], ["balanced", "Balanced"], ["growth", "Growth"]])}
          {text("horizon_years", "Investment horizon (years)")}
          {text("retirement_age", "Planned retirement age")}
          {text("replacement_target", "Retirement income target", "0.7 = 70% of today's salary")}
          {text("conversion_rate", "PK conversion rate", "e.g. 0.054")}
          {text("pk_interest", "PK interest", "e.g. 0.0175")}
          {text("ahv_years", "Expected AHV contribution years", "44 = no gaps")}
          {text("p3a_gap", "3a gaps since 2025 (CHF)", "For retroactive purchases")}
          {text("health_premium_month", "Health premium per month")}
          {select("health_franchise", "Franchise", [["", "–"], ...[300, 500, 1000, 1500, 2000, 2500].map((v) => [v, v])])}
          {text("expected_health_costs", "Expected medical costs per year")}
        </div>
        <Field label="Your goals (free text, read by the advisor)"><textarea rows={3} value={f.goals ?? ""} onChange={(e) => set("goals")(e.target.value)} /></Field>
        <Field label="Anything else the advisor should know"><textarea rows={3} value={f.notes ?? ""} onChange={(e) => set("notes")(e.target.value)} /></Field>
      </Card>
      <Card title="Household" hint="Data is shared only if you both choose each other and both allow it. Married couples are then taxed jointly.">
        <div className="form-grid">
          <Field label="Partner's profile"><Select value={f.partner_id ?? ""} onChange={(v) => set("partner_id")(v ? Number(v) : "")} options={[["", "None"], ...others.map((p) => [p.id, p.name])]} /></Field>
          {bool("household_share", "Share my figures with my partner?")}
        </div>
        <p className="small">{me.household_partner ? <Badge tone="good">Household linked</Badge> : <Badge>Not linked</Badge>}</p>
      </Card>
      <div className="row end sticky"><span className="muted">{saved}</span><button className="primary">Save details</button></div>
    </form>
  );
}

function Model({ me, reloadMe }) {
  const models = useLoad(() => api.get("/models"), [me.facts.model]);
  const m = models.data;
  if (!m) return <Card title="AI model"><Loading error={models.error} /></Card>;
  const save = async (body) => { await api.put("/me/facts", body); await reloadMe(); models.reload(); };
  return (
    <Card title="AI model (Ollama)" hint={`Server: ${m.url}`} actions={<button onClick={models.reload}>Check again</button>}>
      {m.error && <p className="note warning">{m.error}. Make sure Ollama is running and reachable from Docker (see README).</p>}
      <div className="form-grid">
        <Field label="Model"><Select value={m.selected} onChange={(v) => save({ model: v })} options={m.models.length ? m.models.map((x) => [x.name, `${x.name} (${(x.size / 1e9).toFixed(1)} GB)`]) : [["", "No local model installed"]]} /></Field>
        <Field label="Show reasoning" hint="Slower, often more careful"><Select value={String(!!me.facts.think)} onChange={(v) => save({ think: v === "true" })} options={[["false", "Off"], ["true", "On"]]} /></Field>
      </div>
      <p className="small muted">Context window {m.num_ctx} tokens · capabilities: {m.capabilities.join(", ") || "–"}. Cloud models are blocked.</p>
      <p className="small">{m.embed_ready ? <Badge tone="good">Document search: {m.embed_model}</Badge> : <Badge tone="warning">Optional: run “ollama pull {m.embed_model}” for better document search</Badge>}</p>
    </Card>
  );
}

function Privacy({ me, reloadMe }) {
  const log = useLoad(() => api.get("/netlog"));
  const ml = useLoad(() => api.get("/ml-info"));
  const search = useLoad(() => api.get("/websearch"));
  const [pw, setPw] = useState({ current: "", new: "" });
  const [message, setMessage] = useState(null);
  const change = async (e) => {
    e.preventDefault();
    try { await api.post("/me/password", pw); window.location.reload(); }
    catch (err) { setMessage(err.message); }
  };
  const wipe = async () => {
    const password = window.prompt(`Delete profile “${me.name}” with all data and documents? Type your password to confirm.`);
    if (!password) return;
    try { await api.post("/me/delete", { password }); window.location.reload(); }
    catch (err) { setMessage(err.message); }
  };
  return (
    <>
      <Card title="Web research (your SearXNG)" hint={search.data?.url}>
        <p className="small">
          {!search.data ? "Checking…" : !search.data.enabled ? <Badge>Switched off</Badge> : search.data.reachable ? <Badge tone="good">Reachable</Badge>
            : <Badge tone="warning">Not reachable: check SEARXNG_URL (the port) in your .env file</Badge>}
        </p>
        <p className="muted small">SearXNG runs on your computer but passes each search on to public search engines. Searches contain only company names and tickers.</p>
      </Card>
      <Card title="Privacy: every internet request this app made" hint={log.data?.offline ? "Offline mode: nothing is sent." : "Market-data hosts, plus searches passed to your SearXNG."}>
        {!log.data?.entries.length ? <p className="muted small">No requests so far.</p> : (
          <div className="table-wrap log"><table>
            <thead><tr><th>Time (UTC)</th><th>Request</th><th>Result</th></tr></thead>
            <tbody>{log.data.entries.map((e) => <tr key={e.id}><td className="nowrap">{e.at.slice(0, 19).replace("T", " ")}</td><td className="url">{e.url}</td><td>{e.status}</td></tr>)}</tbody>
          </table></div>
        )}
      </Card>
      <Card title="Computing">
        <p className="small">{ml.data?.gpu ? <Badge tone="good">GPU: {ml.data.gpu} ({ml.data.vram_gb} GB)</Badge> : <Badge tone="warning">{ml.data?.note || "CPU"}</Badge>}</p>
      </Card>
      <Card title="Your data and account">
        <div className="row wrap">
          <a className="button" href="/api/me/export">Export my data (JSON)</a>
          <button onClick={async () => { await api.post("/demo"); window.location.hash = "overview"; }}>Load sample data</button>
          <button onClick={async () => { await api.del("/demo"); setMessage("Sample data removed."); reloadMe(); }}>Remove sample data</button>
          <button className="danger" onClick={wipe}>Delete my profile</button>
        </div>
        <form onSubmit={change} className="form-grid">
          <Field label="Current password"><input type="password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} /></Field>
          <Field label="New password"><input type="password" value={pw.new} onChange={(e) => setPw({ ...pw, new: e.target.value })} /></Field>
          <div className="field end"><button>Change password</button></div>
        </form>
        {message && <p className="note">{message}</p>}
      </Card>
    </>
  );
}

export default function Settings({ me, reloadMe }) {
  return (
    <Page title="Settings" subtitle="Your details, the AI model and privacy">
      <Facts me={me} reloadMe={reloadMe} />
      <Model me={me} reloadMe={reloadMe} />
      <Privacy me={me} reloadMe={reloadMe} />
    </Page>
  );
}
