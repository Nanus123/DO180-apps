"""Which local model to use."""
from . import config, ollama


def installed() -> list[dict]:
    return [m for m in ollama.list_models() if not m["cloud"] and "embed" not in m["name"] and "bge" not in m["name"]]


def resolve(facts: dict) -> str:
    """The profile's choice, else the configured default, else the largest local model. '' if none."""
    chosen = facts.get("model") or config.DEFAULT_MODEL
    try:
        local = installed()
    except ollama.OllamaError:
        return ""
    names = [m["name"] for m in local]
    if chosen in names:
        return chosen
    if chosen and f"{chosen}:latest" in names:
        return f"{chosen}:latest"
    return max(local, key=lambda m: m["size"])["name"] if local else ""
