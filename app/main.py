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
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pypdf import PdfReader

from app.ai import MAX_CHARS, generate, is_demo_mode
from app.config import load_into_env, masked_key, save_api_key

load_into_env()

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="AI študijný parťák")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class GenerateRequest(BaseModel):
    text: str = Field(min_length=50, description="Text z prednášky / skrípt")
    mode: str = Field(pattern="^(summary|flashcards|quiz)$")
    count: int = Field(default=10, ge=3, le=30)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "demo_mode": is_demo_mode()}


class SettingsRequest(BaseModel):
    api_key: str = Field(default="", max_length=300)


@app.get("/api/settings")
def get_settings() -> dict:
    return {"has_key": not is_demo_mode(), "key": masked_key()}


@app.post("/api/settings")
def set_settings(req: SettingsRequest) -> dict:
    key = req.api_key.strip()
    if key and not key.startswith("sk-"):
        raise HTTPException(400, "Toto nevyzerá ako Anthropic API kľúč (začína na sk-).")
    save_api_key(key)
    return get_settings()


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
