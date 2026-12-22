import { useEffect, useRef, useState } from "react";
import { Download, Eye, RotateCcw, Trash2, Undo2, UploadCloud } from "lucide-react";
import { api } from "../api.js";
import { Badge, Card, Empty, Field, Loading, Modal, Page, useLoad } from "../components/ui.jsx";
import { SCHEMAS } from "../schemas.js";
import { day } from "../format.js";

const TONES = { applied: "good", review: "warning", failed: "critical", processing: "info", queued: "info", stored: "neutral" };

function Review({ id, docTypes, onClose }) {
  const { data: doc, error } = useLoad(() => api.get(`/documents/${id}`), [id]);
  const [values, setValues] = useState(null);
  const [problem, setProblem] = useState(null);
  useEffect(() => { if (doc) setValues(structuredClone(doc.extracted)); }, [doc]);
  if (!doc || !values) return <Modal title="Document" onClose={onClose}><Loading error={error} /></Modal>;

  const change = (table, i, key, v) => setValues((s) => ({ ...s, [table]: s[table].map((r, n) => (n === i ? { ...r, [key]: v } : r)) }));
  const drop = (table, i) => setValues((s) => ({ ...s, [table]: s[table].filter((_, n) => n !== i) }));
  const add = (table) => setValues((s) => ({ ...s, [table]: [...(s[table] || []), { ...SCHEMAS[table].defaults }] }));
  const apply = async () => {
    try { await api.post(`/documents/${id}/apply`, values); onClose(); }
    catch (e) { setProblem(e.message); }
  };

  return (
    <Modal title={doc.filename} onClose={onClose} wide>
      <p className="muted small">{docTypes[doc.doc_type] || doc.doc_type} · read via {doc.method || "–"}</p>
      {doc.warnings.map((w) => <p key={w} className="note warning">{w}</p>)}
      {Object.entries(SCHEMAS).map(([table, schema]) => {
        const rows = values[table] || [];
        if (!rows.length) return null;
        return (
          <div key={table} className="review-block">
            <h3>{schema.title} <span className="muted">({rows.length})</span></h3>
            {rows.slice(0, 40).map((row, i) => (
              <div key={i} className="review-row">
                {schema.fields.map(([key, label]) => (
                  <Field key={key} label={label}>
                    <input value={row[key] ?? ""} onChange={(e) => change(table, i, key, e.target.value)} />
                  </Field>
                ))}
                <button className="icon" onClick={() => drop(table, i)} aria-label="Remove row"><Trash2 size={15} /></button>
              </div>
            ))}
            {rows.length > 40 && <p className="muted small">{rows.length - 40} more rows are imported as read.</p>}
          </div>
        );
      })}
      <div className="row wrap">
        <span className="muted small">Add a missing value:</span>
        {["income", "assets", "holdings", "insurances", "deductions"].map((t) => <button key={t} onClick={() => add(t)}>+ {SCHEMAS[t].title}</button>)}
      </div>
      <details><summary>Text read from the document</summary><pre>{doc.text || "(no text)"}</pre></details>
      {problem && <p className="error">{problem}</p>}
      <div className="row end"><button onClick={onClose}>Cancel</button><button className="primary" onClick={apply}>Confirm and add to dashboards</button></div>
    </Modal>
  );
}

export default function Documents() {
  const docs = useLoad(() => api.get("/documents"));
  const meta = useLoad(() => api.get("/meta"));
  const models = useLoad(() => api.get("/models"));
  const [drag, setDrag] = useState(false);
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState(false);
  const [review, setReview] = useState(null);
  const input = useRef(null);

  const running = docs.data?.some((d) => ["queued", "processing"].includes(d.status));
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(docs.reload, 2000);
    return () => clearInterval(timer);
  }, [running, docs.reload]);

  const upload = async (files) => {
    if (!files.length) return;
    setBusy(true);
    const form = new FormData();
    [...files].forEach((f) => form.append("files", f));
    try {
      const result = await api.post("/documents", form);
      setMessages(result.filter((r) => r.error).map((r) => `${r.filename}: ${r.error}`));
    } catch (e) {
      setMessages([e.message]);
    }
    setBusy(false);
    docs.reload();
  };

  if (!docs.data || !meta.data) return <Loading error={docs.error} />;
  const types = meta.data.doc_types;
  const act = async (fn) => { try { await fn(); } catch (e) { setMessages([e.message]); } docs.reload(); };

  return (
    <Page title="Upload" subtitle="Drop documents in. They are read on this computer and filed into your dashboards.">
      <div className={`dropzone ${drag ? "drag" : ""}`} onClick={() => input.current.click()}
           onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
           onDrop={(e) => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files); }}>
        <UploadCloud size={40} />
        <strong>{busy ? "Uploading…" : "Drag files here or click to choose"}</strong>
        <span className="muted">PDF, e-tax statements (e-Steuerauszug), screenshots, Word, Excel, TXT, CSV (bank or depot export), camt.053 XML, or a ZIP of these</span>
        <input ref={input} type="file" multiple hidden accept=".zip,.pdf,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff,.docx,.xlsx,.txt,.csv,.md,.xml,.json"
               onChange={(e) => { upload(e.target.files); e.target.value = ""; }} />
      </div>
      {models.data && !models.data.selected && (
        <p className="note warning">No local AI model is reachable, so documents are read with built-in rules only.
          Start Ollama and pick a model under Settings for much better results.</p>
      )}
      {models.data?.selected && <p className="muted small">Reading with <strong>{models.data.selected}</strong>
        {models.data.capabilities.includes("vision") ? " (can also look at screenshots)" : ""}.</p>}
      {messages.map((m) => <p key={m} className="note warning">{m}</p>)}
      <Card title="Your documents">
        {docs.data.length === 0 ? <Empty title="No documents yet">Start with your latest Lohnausweis.</Empty> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>File</th><th>Recognised as</th><th>Status</th><th>Uploaded</th><th /></tr></thead>
              <tbody>
                {docs.data.map((d) => (
                  <tr key={d.id}>
                    <td><strong>{d.filename}</strong><div className="muted small">{d.message}</div></td>
                    <td>{types[d.doc_type] || "–"}</td>
                    <td><Badge tone={TONES[d.status]}>{d.status}</Badge></td>
                    <td>{day(d.created_at)}</td>
                    <td className="right nowrap">
                      <button className={d.status === "review" ? "primary" : "icon"} onClick={() => setReview(d.id)} title="View and edit">
                        {d.status === "review" ? "Review" : <Eye size={15} />}
                      </button>
                      {d.status === "applied" && <button className="icon" title="Remove its values from dashboards" onClick={() => act(() => api.post(`/documents/${d.id}/undo`))}><Undo2 size={15} /></button>}
                      <button className="icon" title="Read again" onClick={() => act(() => api.post(`/documents/${d.id}/reprocess`))}><RotateCcw size={15} /></button>
                      <a className="icon" title="Download original" href={`/api/documents/${d.id}/file`}><Download size={15} /></a>
                      <button className="icon" title="Delete document and its values"
                              onClick={() => window.confirm(`Delete ${d.filename} and the values taken from it?`) && act(() => api.del(`/documents/${d.id}`))}>
                        <Trash2 size={15} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {review && <Review id={review} docTypes={types} onClose={() => { setReview(null); docs.reload(); }} />}
    </Page>
  );
}
