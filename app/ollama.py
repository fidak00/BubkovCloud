"""Lokálna AI cez Ollama (https://ollama.com) – zadarmo, offline, bez API kľúča."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterator

import httpx

OLLAMA_URL = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
if not OLLAMA_URL.startswith("http"):
    OLLAMA_URL = "http://" + OLLAMA_URL

# Lokálne modely majú menší kontext → kratší text (≈ 8k tokenov)
MAX_LOCAL_CHARS = 30_000

RECOMMENDED = [
    {"name": "qwen3.5:4b", "size": "3,4 GB", "ram": "8 GB",
     "note": "Odporúčaný – dobrý pomer kvality a rýchlosti, 100+ jazykov"},
    {"name": "qwen3.5:2b", "size": "2,7 GB", "ram": "4–8 GB",
     "note": "Pre slabšie notebooky – rýchlejší, ale slabší"},
    {"name": "qwen3.5:9b", "size": "6,6 GB", "ram": "16 GB",
     "note": "Lepšia kvalita a slovenčina, pomalší"},
    {"name": "gemma4:12b", "size": "7,7 GB", "ram": "16 GB",
     "note": "Google Gemma 4 – veľmi dobrá v európskych jazykoch"},
]

MODEL_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._\-/]*(:[a-zA-Z0-9._\-]+)?$")


def _client(timeout: float = 5.0) -> httpx.Client:
    return httpx.Client(base_url=OLLAMA_URL, timeout=timeout, trust_env=False)


_cache: dict = {"at": 0.0, "value": None}
CACHE_SECONDS = 5.0


def status(fresh: bool = False) -> dict:
    """Beží Ollama? Aké modely sú stiahnuté?

    Výsledok sa na pár sekúnd cachuje – na Windows trvá zistenie, že
    Ollama nebeží (zatvorený port), aj ~1–2 s a nechceme to pri každej požiadavke.
    """
    now = time.monotonic()
    if not fresh and _cache["value"] is not None and now - _cache["at"] < CACHE_SECONDS:
        return _cache["value"]
    try:
        with _client(httpx.Timeout(3.0, connect=0.5)) as c:
            r = c.get("/api/tags")
            r.raise_for_status()
            models = [
                {"name": m["name"], "size": m.get("size", 0)}
                for m in r.json().get("models", [])
            ]
        value = {"running": True, "models": models}
    except (httpx.HTTPError, ValueError):
        value = {"running": False, "models": []}
    _cache.update(at=time.monotonic(), value=value)
    return value


def invalidate_cache() -> None:
    _cache["value"] = None


def has_model(name: str) -> bool:
    names = {m["name"] for m in status()["models"]}
    return name in names or f"{name}:latest" in names


def pull(name: str) -> Iterator[bytes]:
    """Stiahne model; priebeh streamuje ako NDJSON riadky z Ollamy."""
    if not MODEL_NAME_RE.match(name):
        yield (json.dumps({"error": "Neplatný názov modelu"}) + "\n").encode()
        return
    try:
        with _client(None) as c, c.stream(
            "POST", "/api/pull", json={"model": name, "stream": True}
        ) as r:
            for line in r.iter_lines():
                if line.strip():
                    yield (line + "\n").encode()
        invalidate_cache()  # nový model → obnov zoznam
    except httpx.HTTPError as exc:
        yield (json.dumps({"error": f"Ollama nie je dostupná: {exc}"}) + "\n").encode()


def chat(model: str, system: str, user: str, schema: dict) -> str:
    """Zavolá lokálny model a vynúti výstup podľa JSON schémy."""
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": False,
        "format": schema,  # štruktúrovaný výstup – vždy platný JSON
        "think": False,    # bez „premýšľania“ – rýchlejšie
        "options": {"temperature": 0.2, "num_ctx": 16384},
        "keep_alive": "15m",
    }
    try:
        with _client(600.0) as c:
            r = c.post("/api/chat", json=payload)
            if r.status_code == 400 and "think" in r.text:
                # model nepodporuje parameter think → skús bez neho
                payload.pop("think")
                r = c.post("/api/chat", json=payload)
            if r.status_code == 404:
                raise ValueError(
                    f"Model {model} nie je stiahnutý. Stiahni ho v ⚙️ Nastaveniach."
                )
            r.raise_for_status()
            return r.json()["message"]["content"]
    except httpx.TimeoutException as exc:
        raise ValueError("Lokálna AI neodpovedala včas – skús menší model alebo kratší text.") from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"Chyba lokálnej AI (Ollama): {exc}") from exc
