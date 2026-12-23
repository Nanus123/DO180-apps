import { useState } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { api } from "../api.js";
import { Badge, Card, Empty, Field, Loading, Modal, Select, useLoad } from "./ui.jsx";
import { day, num } from "../format.js";

/** Field spec: [key, label, kind, options]  kind: text | money | number | int | date | select */
export function RecordForm({ fields, initial, onSubmit, submitLabel = "Save" }) {
  const [values, setValues] = useState(initial);
  const [error, setError] = useState(null);
  const set = (k) => (v) => setValues((s) => ({ ...s, [k]: v }));
  const submit = async (e) => {
    e.preventDefault();
    try {
      await onSubmit(Object.fromEntries(fields.map(([k]) => [k, values[k] ?? ""])));
    } catch (err) {
      setError(err.message);
    }
  };
  return (
    <form onSubmit={submit}>
      <div className="form-grid">
        {fields.map(([key, label, kind, options]) => (
          <Field key={key} label={label}>
            {kind === "select" ? (
              <Select value={values[key]} onChange={set(key)} options={options} />
            ) : (
              <input type={kind === "date" ? "date" : "text"} inputMode={["money", "number", "int"].includes(kind) ? "decimal" : undefined}
                     value={values[key] ?? ""} onChange={(e) => set(key)(e.target.value)} />
            )}
          </Field>
        ))}
      </div>
      {error && <p className="error">{error}</p>}
      <div className="row end"><button className="primary">{submitLabel}</button></div>
    </form>
  );
}

function show(value, kind, options) {
  if (value === null || value === undefined || value === "") return "–";
  if (kind === "money") return `CHF ${num(value)}`;
  if (kind === "number") return num(value);
  if (kind === "date") return day(value);
  if (kind === "select") return options.find(([v]) => v === value)?.[1] ?? value;
  return value;
}

export default function RecordManager({ table, title, hint, fields, defaults = {}, onChanged }) {
  const { data, error, reload } = useLoad(() => api.get(`/records/${table}`), [table]);
  const [editing, setEditing] = useState(null);
  const [limit, setLimit] = useState(50);
  if (!data) return <Loading error={error} />;

  const done = async () => { setEditing(null); await reload(); onChanged?.(); };
  const save = async (values) => {
    if (editing.id) await api.put(`/records/${table}/${editing.id}`, values);
    else await api.post(`/records/${table}`, values);
    await done();
  };
  const remove = async (row) => {
    if (!window.confirm("Delete this entry?")) return;
    await api.del(`/records/${table}/${row.id}`);
    await done();
  };

  return (
    <Card title={title} hint={hint}
          actions={<button className="primary" onClick={() => setEditing({ ...defaults })}><Plus size={16} /> Add</button>}>
      {data.length === 0 ? (
        <Empty title="Nothing here yet">Add it by hand or upload a document.</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>{fields.map(([k, l, kind]) => <th key={k} className={["money", "number"].includes(kind) ? "right" : ""}>{l}</th>)}<th>Source</th><th /></tr>
            </thead>
            <tbody>
              {data.slice(0, limit).map((row) => (
                <tr key={row.id}>
                  {fields.map(([k, , kind, options]) => (
                    <td key={k} className={["money", "number"].includes(kind) ? "right num" : ""}>{show(row[k], kind, options)}</td>
                  ))}
                  <td><Badge tone={row.source === "demo" ? "warning" : "neutral"}>{row.source}</Badge></td>
                  <td className="right nowrap">
                    <button className="icon" onClick={() => setEditing(row)} aria-label="Edit"><Pencil size={15} /></button>
                    <button className="icon" onClick={() => remove(row)} aria-label="Delete"><Trash2 size={15} /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.length > limit && <button onClick={() => setLimit(limit + 200)}>Show more ({data.length - limit})</button>}
        </div>
      )}
      {editing && (
        <Modal title={editing.id ? `Edit: ${title}` : `Add: ${title}`} onClose={() => setEditing(null)}>
          <RecordForm fields={fields} initial={editing} onSubmit={save} />
        </Modal>
      )}
    </Card>
  );
}
