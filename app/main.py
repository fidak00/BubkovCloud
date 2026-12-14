"""AI študijný parťák – backend (FastAPI).

Nahráš PDF alebo text z prednášky a AI z neho vytvorí:
  * zhrnutie
  * kartičky na učenie (otázka / odpoveď)
  * test s možnosťami a vysvetlením
"""

from __future__ import annotations

from pathlib import Path

try:  # načítaj .env (ANTHROPIC_API_KEY), ak je python-dotenv nainštalovaný
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import time

from app import __version__, cloud, config, documents, library, materials, ollama, tutor
from app.ai import (LABELS, MAX_CHARS, active_provider, ask, chain, down_providers, generate,
                    mark_down, mark_up)

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="AI študijný parťák", version=__version__)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class GenerateRequest(BaseModel):
    text: str = Field(default="", description="Text z prednášky / skrípt")
    mode: str = Field(pattern="^(summary|flashcards|quiz)$")
    count: int | None = Field(default=None, ge=1, le=100)  # staršie API
    options: dict = Field(default_factory=dict)
    source_name: str | None = Field(default=None, max_length=200)
    material_id: str | None = Field(default=None, max_length=64)  # nahraté PDF
    use_pdf: bool = True  # poslať Gemini celé PDF (obrázky, grafy, skeny)
    save: bool = True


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
        "down": down_providers(),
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
    """Vytiahne text z PDF, Wordu, PowerPointu alebo TXT/MD (PDF si aj uloží)."""
    data = await file.read()
    name = (file.filename or "").lower()
    info: dict = {"filename": file.filename, "pages": None, "material_id": None,
                  "images": 0, "image_pages": [], "scanned": False, "size": len(data)}

    if name.endswith(".pdf"):
        try:
            m = materials.save_pdf(data, file.filename or "dokument.pdf")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(400, f"PDF sa nepodarilo prečítať: {exc}") from exc
        text = m["text"]
        info.update(pages=m["pages"], material_id=m["id"], images=m["images"],
                    image_pages=m["image_pages"], scanned=m["scanned"])
    elif name.endswith((".txt", ".md")):
        text = documents.decode_text(data)
    elif name.endswith(".docx"):
        try:
            text = documents.docx_text(data)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    elif name.endswith(".pptx"):
        try:
            text, slides = documents.pptx_text(data)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        info["pages"] = slides
    elif name.endswith((".doc", ".ppt")):
        raise HTTPException(400, "Starý formát Office (.doc/.ppt) – ulož ho ako .docx/.pptx alebo PDF.")
    else:
        raise HTTPException(400, "Podporované sú súbory PDF, Word (.docx), PowerPoint (.pptx), TXT a MD.")

    text = text.strip()
    if len(text) < 50 and not info["scanned"]:
        raise HTTPException(400, "V súbore je príliš málo textu na vytvorenie testu.")

    return {
        **info,
        "chars": len(text),
        "truncated": len(text) > MAX_CHARS,
        "text": text[:MAX_CHARS],
    }


class MergeItem(BaseModel):
    id: str = Field(max_length=64)
    filename: str = Field(max_length=200)


class MergeRequest(BaseModel):
    items: list[MergeItem] = Field(min_length=2, max_length=30)


@app.post("/api/materials/merge")
def materials_merge(req: MergeRequest) -> dict:
    """Spojí už nahraté PDF do jedného materiálu (obrázky, skeny a strany fungujú ako pri jednom PDF)."""
    try:
        m = materials.merge([(i.id, i.filename) for i in req.items])
    except KeyError as exc:
        raise HTTPException(400, "Neplatný materiál.") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"PDF sa nepodarilo spojiť: {exc}") from exc
    return m


@app.get("/api/materials/{material_id}")
def material_meta(material_id: str) -> dict:
    try:
        return materials.get_meta(material_id)
    except KeyError as exc:
        raise HTTPException(404, "Materiál neexistuje") from exc


@app.get("/api/materials/{material_id}/pages/{page}.png")
def material_page(material_id: str, page: int, w: int = 900, crop: bool = False) -> Response:
    try:
        png = materials.render_page(material_id, page, w, crop)
    except KeyError as exc:
        raise HTTPException(404, "Strana neexistuje") from exc
    except Exception as exc:
        raise HTTPException(500, f"Stranu sa nepodarilo vykresliť: {exc}") from exc
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@app.post("/api/generate")
def generate_endpoint(req: GenerateRequest) -> dict:
    material = None
    if req.material_id:
        try:
            material = materials.get_meta(req.material_id)
        except KeyError:
            material = None  # PDF medzičasom zmizlo → pokračuj len s textom
    text = req.text.strip()
    if len(text) < 50 and not (material and material.get("scanned")):
        raise HTTPException(422, "Materiál je príliš krátky – vlož aspoň pár viet textu.")
    try:
        result = generate(text, req.mode, req.count, req.options,
                          material=material, use_pdf=req.use_pdf)
    except ValueError as exc:
        raise HTTPException(502, str(exc)) from exc
    if req.save:
        try:
            result["id"] = library.save(result, text, req.source_name, req.material_id if material else None)
            result["library_title"] = library.make_title(result, req.source_name, text)
        except OSError:
            result["id"] = None  # história je bonus – nepodarené uloženie nezhodí výsledok
    return result


# ---------------------------------------------------------------- AI hodnotenie otvorených otázok
class GradeItem(BaseModel):
    question: str = Field(max_length=2000)
    model_answer: str = Field(default="", max_length=4000)
    explanation: str = Field(default="", max_length=4000)
    source: str = Field(default="", max_length=1000)
    answer: str = Field(default="", max_length=6000)


class GradeRequest(BaseModel):
    items: list[GradeItem] = Field(min_length=1, max_length=tutor.MAX_GRADE_ITEMS)
    item_id: str | None = Field(default=None, max_length=64)  # test z histórie → materiál


@app.post("/api/grade")
def grade_endpoint(req: GradeRequest) -> dict:
    text, material = "", None
    if req.item_id:
        try:
            entry = library.get(req.item_id)
            text = entry.get("text") or ""
            if entry.get("material_id"):
                material = materials.get_meta(entry["material_id"])
        except KeyError:
            pass  # bez materiálu sa hodnotí podľa vzorovej odpovede a zdroja
    try:
        return tutor.grade([i.model_dump() for i in req.items], text, material)
    except ValueError as exc:
        raise HTTPException(502, str(exc)) from exc


# ---------------------------------------------------------------- test kľúča
class TestKeyRequest(BaseModel):
    provider: str = Field(pattern="^(gemini|groq|claude|ollama)$")


@app.post("/api/settings/test")
def test_provider(req: TestKeyRequest) -> dict:
    """Krátka skúšobná požiadavka – overí kľúč a vráti presnú chybu."""
    p = req.provider
    if p in config.KEY_PROVIDERS and not config.has_key(p):
        return {"ok": False, "error": "kľúč nie je nastavený"}
    start = time.monotonic()
    extra: dict = {}
    try:
        if p == "gemini":
            extra["models"] = cloud.gemini_models(config.get_key("gemini"), refresh=True)
        raw, model = ask(p, "Odpovedz iba platným JSON.", 'Vráť presne {"ok": true}',
                         {"type": "object", "properties": {"ok": {"type": "boolean"}}})
    except ValueError as exc:
        mark_down(p, exc)
        return {"ok": False, "error": str(exc), **extra}
    mark_up(p)
    return {"ok": True, "model": model, "ms": round((time.monotonic() - start) * 1000), **extra}


# ---------------------------------------------------------------- knižnica
def _lib_call(fn, *args):
    try:
        return fn(*args)
    except KeyError as exc:
        raise HTTPException(404, "Záznam neexistuje") from exc


@app.get("/api/library")
def library_list() -> list[dict]:
    return library.list_all()


@app.get("/api/library/{item_id}")
def library_get(item_id: str) -> dict:
    return _lib_call(library.get, item_id)


@app.delete("/api/library/{item_id}")
def library_delete(item_id: str) -> dict:
    _lib_call(library.delete, item_id)
    return {"ok": True}


class AttemptRequest(BaseModel):
    score: float = Field(ge=0)
    total: int = Field(ge=1, le=1000)
    seconds: int | None = Field(default=None, ge=0)


@app.post("/api/library/{item_id}/attempt")
def library_attempt(item_id: str, req: AttemptRequest) -> dict:
    return _lib_call(library.add_attempt, item_id, min(req.score, req.total), req.total, req.seconds)


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=80)


@app.patch("/api/library/{item_id}")
def library_rename(item_id: str, req: RenameRequest) -> dict:
    return _lib_call(library.rename, item_id, req.title)
