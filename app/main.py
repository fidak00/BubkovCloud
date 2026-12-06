"""AI študijný parťák – backend (FastAPI).

Nahráš PDF alebo text z prednášky a AI z neho vytvorí:
  * zhrnutie
  * kartičky na učenie (otázka / odpoveď)
  * test s možnosťami a vysvetlením
"""

from __future__ import annotations

import io
from pathlib import Path

try:  # načítaj .env (ANTHROPIC_API_KEY), ak je python-dotenv nainštalovaný
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pypdf import PdfReader

from app import __version__, cloud, config, ollama
from app.ai import LABELS, MAX_CHARS, active_provider, chain, generate

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="AI študijný parťák", version=__version__)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class GenerateRequest(BaseModel):
    text: str = Field(min_length=50, description="Text z prednášky / skrípt")
    mode: str = Field(pattern="^(summary|flashcards|quiz)$")
    count: int = Field(default=10, ge=3, le=30)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/ping")
def ping() -> dict:
    """Rýchla kontrola, že server beží (bez zisťovania stavu AI)."""
    return {"ok": True}


@app.get("/api/health")
def health() -> dict:
    provider, model = active_provider()
    return {"ok": True, "version": __version__, "demo_mode": provider == "demo",
            "provider": provider, "model": model}


class SettingsRequest(BaseModel):
    # None = nemeniť
    provider: str | None = Field(default=None, pattern="^(auto|gemini|groq|ollama|claude|demo)$")
    ollama_model: str | None = Field(default=None, max_length=100)
    claude_model: str | None = Field(default=None, max_length=100)
    keys: dict[str, str] | None = None  # {"gemini": "...", "groq": "", ...}; "" = odstrániť
    api_key: str | None = Field(default=None, max_length=300)  # staré API → Claude


@app.get("/api/settings")
def get_settings(fresh: bool = False) -> dict:
    if fresh:
        ollama.invalidate_cache()
    provider, model = active_provider()
    return {
        "provider": config.get("provider"),
        "active_provider": provider,
        "active_label": LABELS[provider],
        "active_model": model,
        "chain": chain(),
        "keys": {
            p: {"set": config.has_key(p), "masked": config.masked_key(p)}
            for p in config.KEY_PROVIDERS
        },
        "claude_model": config.get("claude_model"),
        "claude_models": cloud.CLAUDE_MODELS,
        "ollama": {
            **ollama.status(),
            "model": config.get("ollama_model"),
            "recommended": ollama.RECOMMENDED,
            "url": ollama.OLLAMA_URL,
        },
    }


@app.post("/api/settings")
def set_settings(req: SettingsRequest) -> dict:
    keys = dict(req.keys or {})
    if req.api_key is not None:
        keys["claude"] = req.api_key
    for name, key in keys.items():
        if name not in config.KEY_PROVIDERS:
            raise HTTPException(400, f"Neznámy poskytovateľ: {name}")
        key = (key or "").strip()
        if len(key) > 300 or any(ch.isspace() for ch in key):
            raise HTTPException(400, "Kľúč vyzerá zle – skopíruj ho znova celý, bez medzier.")
        if key and name == "claude" and not key.startswith("sk-"):
            raise HTTPException(400, "Toto nevyzerá ako Claude kľúč (začína na sk-ant-).")
        if key and name == "groq" and not key.startswith("gsk_"):
            raise HTTPException(400, "Toto nevyzerá ako Groq kľúč (začína na gsk_).")
        config.save_key(name, key)
    if req.provider is not None:
        config.set_value("provider", req.provider)
    if req.ollama_model is not None:
        name = req.ollama_model.strip()
        if not ollama.MODEL_NAME_RE.match(name):
            raise HTTPException(400, "Neplatný názov modelu.")
        config.set_value("ollama_model", name)
    if req.claude_model is not None:
        if req.claude_model not in {m["id"] for m in cloud.CLAUDE_MODELS}:
            raise HTTPException(400, "Neznámy Claude model.")
        config.set_value("claude_model", req.claude_model)
    return get_settings()


class PullRequest(BaseModel):
    model: str = Field(max_length=100)


@app.post("/api/ollama/pull")
def ollama_pull(req: PullRequest) -> StreamingResponse:
    """Stiahne lokálny model; priebeh posiela priebežne (NDJSON)."""
    return StreamingResponse(ollama.pull(req.model.strip()), media_type="application/x-ndjson")


@app.post("/api/extract")
async def extract(file: UploadFile = File(...)) -> dict:
    """Vytiahne text z nahraného PDF alebo .txt/.md súboru."""
    data = await file.read()
    name = (file.filename or "").lower()

    if name.endswith(".pdf"):
        try:
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:  # poškodené PDF a pod.
            raise HTTPException(400, f"PDF sa nepodarilo prečítať: {exc}") from exc
        pages = len(reader.pages)
    elif name.endswith((".txt", ".md")):
        text = data.decode("utf-8", errors="replace")
        pages = None
    else:
        raise HTTPException(400, "Podporované sú súbory .pdf, .txt a .md")

    text = text.strip()
    if len(text) < 50:
        raise HTTPException(
            400,
            "V súbore je príliš málo textu. Ak je to sken, treba najprv OCR.",
        )

    truncated = len(text) > MAX_CHARS
    return {
        "filename": file.filename,
        "pages": pages,
        "chars": len(text),
        "truncated": truncated,
        "text": text[:MAX_CHARS],
    }


@app.post("/api/generate")
def generate_endpoint(req: GenerateRequest) -> dict:
    try:
        return generate(req.text, req.mode, req.count)
    except ValueError as exc:
        raise HTTPException(502, str(exc)) from exc
