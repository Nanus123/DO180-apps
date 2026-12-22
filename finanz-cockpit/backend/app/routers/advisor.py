"""Chat with the local model, model selection and the network log."""
import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import auth, chat_context, config, db, models, ollama, research, websearch
from ..ml import device

router = APIRouter(prefix="/api")


@router.get("/models")
def list_models(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        facts = db.facts(conn, pid)
    out = {"url": config.OLLAMA_URL, "embed_model": config.EMBED_MODEL, "num_ctx": config.NUM_CTX,
           "models": [], "selected": "", "capabilities": [], "error": None}
    try:
        everything = ollama.list_models()
        out["models"] = models.installed()
        out["embed_ready"] = any(m["name"].split(":")[0] == config.EMBED_MODEL.split(":")[0] for m in everything)
        out["selected"] = models.resolve(facts)
        if out["selected"]:
            out["capabilities"] = ollama.show(out["selected"]).get("capabilities", [])
    except ollama.OllamaError as exc:
        out["error"] = str(exc)
    return out


@router.get("/chat")
def history(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, role, content, created_at FROM chat_messages WHERE profile_id = ? ORDER BY id", (pid,))]


@router.delete("/chat")
def clear(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        conn.execute("DELETE FROM chat_messages WHERE profile_id = ?", (pid,))
    return {"ok": True}


@router.get("/chat/context")
def context(q: str = "", pid: int = Depends(auth.current_profile)):
    """Show the user exactly what the model is told about them."""
    with db.session() as conn:
        return {"context": chat_context.build(conn, pid, q)}


class Message(BaseModel):
    message: str = Field(min_length=1, max_length=8000)


MAX_TOOL_ROUNDS = 4


def _guard_terms(conn, pid: int, question: str) -> tuple[set[str], set[str]]:
    """(private words that may never be searched, words the user themselves introduced)."""
    names = [r["name"] for r in conn.execute("SELECT name FROM profiles")]
    for facts_row in conn.execute("SELECT id FROM profiles"):
        names += [c.get("name", "") for c in db.facts(conn, facts_row["id"]).get("children") or []]
    private = research._words(" ".join(names))
    own = [question]
    for holding in db.rows(conn, "holdings", pid) + db.rows(conn, "watchlist", pid):
        own += [holding.get("name") or "", holding.get("symbol") or "", holding.get("isin") or ""]
    return private, research._words(" ".join(own))


@router.post("/chat")
def chat(body: Message, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        facts = db.facts(conn, pid)
        past = [dict(r) for r in conn.execute(
            "SELECT role, content FROM chat_messages WHERE profile_id = ? ORDER BY id DESC LIMIT 12", (pid,))]
        briefing = chat_context.build(conn, pid, body.message)
        private, own_words = _guard_terms(conn, pid, body.message)
    model = models.resolve(facts)
    tools = [research.TOOL] if websearch.enabled() or not config.OFFLINE_MODE else None
    system = chat_context.SYSTEM_PROMPT + (chat_context.TOOL_PROMPT if tools else "")
    messages = [{"role": "system", "content": f"{system}\n\n{briefing}"},
                *reversed(past), {"role": "user", "content": body.message}]

    def event(kind, **data):
        return json.dumps({"type": kind, **data}) + "\n"

    def stream():
        answer: list[str] = []
        sources: dict[str, str] = {}
        looked_up = False
        try:
            if not model:
                raise ollama.OllamaError("Ollama is not reachable or has no local model. See Settings → AI model.")
            yield event("model", text=model)
            for round_number in range(MAX_TOOL_ROUNDS + 1):
                calls, said = [], []
                offered = tools if round_number < MAX_TOOL_ROUNDS else None
                for kind, value in ollama.chat_stream(model, messages, bool(facts.get("think")), offered):
                    if kind == "tool_calls":
                        calls += value
                        continue
                    if kind == "content":
                        said.append(value)
                    yield event(kind, text=value)
                answer += said
                if not calls:
                    break
                messages.append({"role": "assistant", "content": "".join(said), "tool_calls": calls})
                for call in calls[:3]:
                    function = call.get("function") or {}
                    arguments = function.get("arguments") or {}
                    try:
                        if function.get("name") != "research_security":
                            raise ValueError("Unknown tool.")
                        term = research.check_term(arguments.get("name_or_ticker"), private,
                                                   own_words if looked_up else None)
                        yield event("tool", text=f"Looking up {term}…")
                        result = research.research(term)
                        looked_up = True
                        for item in result["news"] + result["analysis_links"]:
                            sources[item["url"]] = item["title"]
                        output = research.as_text(result)
                    except ValueError as exc:
                        output = f"Lookup refused: {exc}"
                        yield event("tool", text=output)
                    messages.append({"role": "tool", "tool_name": function.get("name", ""), "content": output})
            if sources:
                # Links come from the search engine, never from text the model wrote.
                yield event("sources", items=[{"url": u, "title": t} for u, t in list(sources.items())[:10]])
        except ollama.OllamaError as exc:
            yield event("error", text=str(exc))
        finally:
            # Keep the exchange even if the browser stopped the stream half-way.
            if answer:
                with db.session() as conn:
                    conn.executemany(
                        "INSERT INTO chat_messages (profile_id, role, content, created_at) VALUES (?,?,?,?)",
                        [(pid, "user", body.message, db.now()), (pid, "assistant", "".join(answer), db.now())])

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@router.get("/netlog")
def netlog(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        entries = [dict(r) for r in conn.execute("SELECT * FROM net_log ORDER BY id DESC LIMIT 200")]
    return {"offline": config.OFFLINE_MODE, "entries": entries}


@router.get("/status")
def status():
    return {"offline": config.OFFLINE_MODE, "ml": device.info()["backend"]}


@router.get("/websearch")
def websearch_status(pid: int = Depends(auth.current_profile)):
    return websearch.status()
