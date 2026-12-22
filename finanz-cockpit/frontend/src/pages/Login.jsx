import { useEffect, useState } from "react";
import { Lock, Plus, TrendingUp } from "lucide-react";
import { api } from "../api.js";
import { Field } from "../components/ui.jsx";

export default function Login({ onDone }) {
  const [profiles, setProfiles] = useState(null);
  const [selected, setSelected] = useState(null);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);

  useEffect(() => {
    api.get("/profiles").then((list) => {
      setProfiles(list);
      setCreating(list.length === 0);
      setSelected(list[0]?.id ?? null);
    }).catch((e) => setError(e.message));
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setError(null);
    try {
      if (creating) await api.post("/profiles", { name, password });
      else await api.post("/login", { profile_id: selected, password });
      await onDone();
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="login">
      <form className="card login-card" onSubmit={submit}>
        <div className="logo big"><TrendingUp size={28} /></div>
        <h1>Finanz Cockpit</h1>
        <p className="muted">Your finances, taxes and investments. Stored only on this computer.</p>
        {!creating && profiles && (
          <div className="profile-grid">
            {profiles.map((p) => (
              <button type="button" key={p.id} className={`profile-tile ${selected === p.id ? "active" : ""}`} onClick={() => setSelected(p.id)}>
                <div className="avatar">{p.name.slice(0, 1).toUpperCase()}</div>{p.name}
              </button>
            ))}
            <button type="button" className="profile-tile" onClick={() => { setCreating(true); setPassword(""); }}>
              <div className="avatar ghost"><Plus size={16} /></div>New profile
            </button>
          </div>
        )}
        {creating && <Field label="Profile name"><input value={name} onChange={(e) => setName(e.target.value)} autoFocus /></Field>}
        <Field label="Password" hint={creating ? "At least 6 characters. It cannot be recovered." : null}>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        {error && <p className="error">{error}</p>}
        <button className="primary wide-btn"><Lock size={15} /> {creating ? "Create profile" : "Unlock"}</button>
        {creating && profiles?.length > 0 && <button type="button" className="link" onClick={() => setCreating(false)}>Back to sign in</button>}
      </form>
    </div>
  );
}
