"""Client for the local Ollama server. Refuses anything that would leave this machine."""
import base64
import json

import httpx

from . import config, net


class OllamaError(RuntimeError):
    pass

def is_cloud(name: str, show: dict | None = None) -> bool:
    """Ollama 'cloud' models run on Ollama's servers, so they must never receive data."""
    tag = name.rsplit(":", 1)[-1]
    if tag == "cloud" or tag.endswith("-cloud"):
        return True
    return bool(show and (show.get("remote_host") or show.get("remote_model")))


def _assert_local_url(url: str) -> None:
    if not net.is_local_url(url):
        raise OllamaError(f"Refusing to send data to non-local Ollama address {url!r}.")


def _call(method: str, path: str, timeout: float = 30, **kwargs):
    _assert_local_url(config.OLLAMA_URL)
    try:
        response = httpx.request(method, config.OLLAMA_URL + path, timeout=timeout, trust_env=False, **kwargs)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        raise OllamaError(f"Ollama returned {exc.response.status_code}: {exc.response.text[:200]}") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise OllamaError(f"Cannot reach Ollama at {config.OLLAMA_URL}: {type(exc).__name__}") from exc


def list_models() -> list[dict]:
    models = _call("GET", "/api/tags", timeout=5).get("models", [])
    return [{"name": m["name"], "size": m.get("size", 0),
             "cloud": is_cloud(m["name"], m)} for m in models]


def show(model: str) -> dict:
    return _call("POST", "/api/show", json={"model": model}, timeout=10)


def checked_model(model: str) -> dict:
    """Return the model's metadata, raising if it is missing or remote."""
    if not model:
        raise OllamaError("No model selected. Pick one under Settings.")
    info = show(model)
    if is_cloud(model, info):
        raise OllamaError(f"{model} is a cloud model and would send your data off this computer.")
    return info


def has_vision(info: dict) -> bool:
    return "vision" in (info.get("capabilities") or [])


def extract_json(model: str, prompt: str, schema: dict, images: list[bytes] | None = None) -> dict:
    info = checked_model(model)
    message = {"role": "user", "content": prompt}
    if images and has_vision(info):
        message["images"] = [base64.b64encode(i).decode() for i in images[:4]]
    payload = {"model": model, "messages": [message], "stream": False, "format": schema,
               "options": {"temperature": 0, "num_ctx": config.NUM_CTX}}
    if "thinking" in (info.get("capabilities") or []):
        payload["think"] = False
    reply = _call("POST", "/api/chat", json=payload, timeout=900)
    try:
        return json.loads(reply["message"]["content"])
    except (KeyError, json.JSONDecodeError) as exc:
        raise OllamaError("The model did not return valid JSON.") from exc


def chat_stream(model: str, messages: list[dict], think: bool = False, tools: list[dict] | None = None):
    """Yield (kind, value) pairs: 'thinking' or 'content' text, or 'tool_calls' (a list)."""
    info = checked_model(model)
    payload = {"model": model, "messages": messages, "stream": True,
               "options": {"temperature": 0.3, "num_ctx": config.NUM_CTX}}
    if "thinking" in (info.get("capabilities") or []):
        payload["think"] = think
    if tools and "tools" in (info.get("capabilities") or []):
        payload["tools"] = tools
    _assert_local_url(config.OLLAMA_URL)
    try:
        with httpx.stream("POST", config.OLLAMA_URL + "/api/chat", json=payload, trust_env=False,
                          timeout=httpx.Timeout(900, connect=5)) as response:
            if response.status_code >= 400:
                response.read()
                raise OllamaError(f"Ollama returned {response.status_code}: {response.text[:200]}")
            for line in response.iter_lines():
                if not line:
                    continue
                part = json.loads(line)
                if part.get("error"):
                    raise OllamaError(part["error"])
                message = part.get("message") or {}
                if message.get("thinking"):
                    yield "thinking", message["thinking"]
                if message.get("content"):
                    yield "content", message["content"]
                if message.get("tool_calls"):
                    yield "tool_calls", message["tool_calls"]
    except httpx.HTTPError as exc:
        raise OllamaError(f"Connection to Ollama failed: {type(exc).__name__}") from exc


def embed(texts: list[str]) -> list[list[float]] | None:
    """Embeddings from a local model; None if the embedding model is not installed."""
    try:
        return _call("POST", "/api/embed", json={"model": config.EMBED_MODEL, "input": texts}, timeout=300)["embeddings"]
    except (OllamaError, KeyError):
        return None
