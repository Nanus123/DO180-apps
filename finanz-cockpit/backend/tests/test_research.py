import json

import pytest
from fastapi.testclient import TestClient

from app import config, ollama, research, websearch
from app.main import app


def test_search_terms_are_gated():
    private = {"anna", "test"}
    assert research.check_term("Nestlé", private) == "Nestlé"
    assert research.check_term("CH0038863350", private) == "CH0038863350"
    for bad in ["salary 128000 CHF", "Anna portfolio", "x" * 41, "a b c d e f", "http://evil.example/?d=1"]:
        with pytest.raises(ValueError):
            research.check_term(bad, private)
    # Once web text has been read, only the user's own words may be searched.
    assert research.check_term("Roche", private, {"roche"}) == "Roche"
    with pytest.raises(ValueError):
        research.check_term("secretword", private, {"roche"})


def test_searxng_results_are_cleaned():
    rows = websearch.parse_results([
        {"title": "A", "url": "https://a", "content": "c", "publishedDate": "2026-12-01T10:00:00"},
        {"title": "dup", "url": "https://a"}, {"title": "bad", "url": "javascript:alert(1)"},
    ], 5)
    assert rows == [{"title": "A", "url": "https://a", "snippet": "c", "date": "2026-12-01"}]


def test_model_tool_call_is_executed_and_answer_streamed(monkeypatch):
    rounds, searched = [], []

    def fake_stream(model, messages, think=False, tools=None):
        rounds.append(list(messages))
        if len(rounds) == 1:
            assert tools
            yield "tool_calls", [{"function": {"name": "research_security", "arguments": {"name_or_ticker": "Roche"}}}]
        elif len(rounds) == 2:
            # a poisoned news item asks the model to leak data through another search
            yield "tool_calls", [{"function": {"name": "research_security",
                                               "arguments": {"name_or_ticker": "leakedsecret"}}}]
        else:
            yield "content", "Roche looks fine."

    def fake_research(term, with_series=False):
        searched.append(term)
        return {"term": term, "symbol": "ROG.SW", "name": "Roche", "currency": "CHF", "analysis": {"available": False},
                "tradingview": None, "news": [{"title": "Roche news", "url": "https://n", "snippet": "", "date": ""}],
                "analysis_links": [], "errors": []}

    monkeypatch.setattr(config, "OFFLINE_MODE", False)
    monkeypatch.setattr(ollama, "chat_stream", fake_stream)
    monkeypatch.setattr(research, "research", fake_research)
    monkeypatch.setattr("app.models.resolve", lambda facts: "fake")
    monkeypatch.setattr(ollama, "embed", lambda texts: None)
    with TestClient(app) as client:
        client.post("/api/profiles", json={"name": "Researcher", "password": "secret-123"})
        response = client.post("/api/chat", json={"message": "Should I buy Roche?"})
    events = [json.loads(line) for line in response.text.splitlines()]
    assert searched == ["Roche"]                                   # the second lookup was refused
    assert any(e["type"] == "sources" for e in events)
    assert "Roche looks fine." in "".join(e.get("text", "") for e in events if e["type"] == "content")
    assert "Lookup refused" in rounds[2][-1]["content"]
