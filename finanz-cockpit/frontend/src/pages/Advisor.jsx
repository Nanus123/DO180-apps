import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Bot, Eye, Search, Send, Square, Trash2 } from "lucide-react";
import { api, streamChat } from "../api.js";
import { Modal, Page, useLoad } from "../components/ui.jsx";

const STARTERS = [
  "How can I lower my taxes this year?",
  "Review my portfolio: risks, concentration and technical picture.",
  "Which insurances am I missing and which can I drop?",
  "Am I on track for retirement? What should I do first?",
  "Look up Nestlé: technical picture, news, and does it fit my portfolio?",
  "Wie soll ich für unsere Kinder sparen?",
];

// Model output is rendered without links or images: a document could try to smuggle data out through them.
const SAFE = {
  a: ({ children }) => <span>{children}</span>,
  img: () => null,
};

const Answer = ({ text }) => <Markdown remarkPlugins={[remarkGfm]} components={SAFE}>{text}</Markdown>;

export default function Advisor() {
  const history = useLoad(() => api.get("/chat"));
  const models = useLoad(() => api.get("/models"));
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [context, setContext] = useState(null);
  const abort = useRef(null);
  const end = useRef(null);

  useEffect(() => { if (history.data) setMessages(history.data); }, [history.data]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages]);
  useEffect(() => () => abort.current?.abort(), []);

  const send = async (text) => {
    if (!text.trim() || busy) return;
    setInput("");
    setBusy(true);
    setMessages((m) => [...m, { role: "user", content: text }, { role: "assistant", content: "", thinking: "" }]);
    const patch = (fn) => setMessages((m) => [...m.slice(0, -1), fn(m.at(-1))]);
    abort.current = new AbortController();
    try {
      await streamChat(text, (e) => {
        if (e.type === "content") patch((x) => ({ ...x, content: x.content + e.text }));
        else if (e.type === "thinking") patch((x) => ({ ...x, thinking: x.thinking + e.text }));
        else if (e.type === "tool") patch((x) => ({ ...x, steps: [...(x.steps || []), e.text] }));
        else if (e.type === "sources") patch((x) => ({ ...x, sources: e.items }));
        else if (e.type === "error") patch((x) => ({ ...x, error: e.text }));
      }, abort.current.signal);
    } catch (err) {
      if (err.name !== "AbortError") patch((x) => ({ ...x, error: err.message }));
    }
    setBusy(false);
  };

  const clear = async () => {
    if (window.confirm("Delete the conversation?")) { await api.del("/chat"); setMessages([]); }
  };
  const inspect = async () => setContext((await api.get(`/chat/context?q=${encodeURIComponent(input)}`)).context);

  return (
    <Page title="Advisor" subtitle={models.data?.selected ? `Local model: ${models.data.selected}` : "No local model reachable – see Settings"}
          actions={<>
            <button onClick={inspect}><Eye size={15} /> What the model sees</button>
            <button onClick={clear}><Trash2 size={15} /> Clear</button>
          </>}>
      <div className="card chat">
        <div className="messages">
          {messages.length === 0 && (
            <div className="starters">
              <Bot size={40} />
              <p className="muted">Ask anything about your money. The model receives your figures, tax calculation, holdings and indicators.</p>
              {STARTERS.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}
            </div>
          )}
          {messages.map((m, i) => (
            <div key={m.id ?? `n${i}`} className={`msg ${m.role}`}>
              {m.thinking && <details><summary>Reasoning</summary><pre>{m.thinking}</pre></details>}
              {m.steps?.map((s, n) => (
                <div key={n} className="step small muted"><Search size={13} /> {m.content || !busy ? s.replace(/^Looking up/, "Looked up").replace(/…$/, "") : s}</div>
              ))}
              {m.role === "assistant" ? <Answer text={m.content} /> : m.content}
              {m.sources && (
                <details><summary>Web sources ({m.sources.length})</summary>
                  <ul className="list small">{m.sources.map((s) => <li key={s.url}><a href={s.url} target="_blank" rel="noopener noreferrer">{s.title}</a></li>)}</ul>
                </details>
              )}
              {m.role === "assistant" && !m.content && !m.error && <span className="typing">Thinking…</span>}
              {m.error && <p className="error">{m.error}</p>}
            </div>
          ))}
          <div ref={end} />
        </div>
        <form className="composer" onSubmit={(e) => { e.preventDefault(); send(input); }}>
          <textarea rows={2} value={input} placeholder="Ask your advisor… (Enter to send)" onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); } }} />
          {busy
            ? <button type="button" onClick={() => abort.current.abort()}><Square size={16} /> Stop</button>
            : <button className="primary" disabled={!input.trim()}><Send size={16} /> Send</button>}
        </form>
      </div>
      <p className="muted small">The model can be wrong. Check important decisions with a qualified adviser.</p>
      {context !== null && <Modal title="Briefing sent with your question" onClose={() => setContext(null)} wide><pre>{context}</pre></Modal>}
    </Page>
  );
}
