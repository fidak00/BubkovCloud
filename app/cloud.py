"""Cloudové AI: Google Gemini (zadarmo), Groq (zadarmo) a Claude (platené).

Každá funkcia vráti (surový_text_odpovede, použitý_model) alebo vyhodí:
  * RateLimited – minul sa limit (appka skúsi ďalšieho poskytovateľa)
  * ValueError  – iná chyba so zrozumiteľnou správou
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import time

import httpx

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_URL = GEMINI_BASE + "/models/{model}:generateContent"
# záloha, keby sa nepodarilo zistiť zoznam modelov: najlepší Flash, potom Flash-Lite
GEMINI_MODELS = [m.strip() for m in os.getenv(
    "GEMINI_MODELS", "gemini-3.8-flash,gemini-3.5-flash-lite,gemini-flash-latest").split(",") if m.strip()]
GEMINI_MAX_CHARS = 200_000
GEMINI_PDF_MAX_BYTES = 14 * 1024 * 1024  # inline PDF (base64 v požiadavke ~20 MB)
_gemini_cache: dict[str, tuple[float, list[str]]] = {}

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
# bezplatný Groq má limit 8 000 tokenov za minútu – a do neho sa počíta vstup
# AJ maximálna dĺžka odpovede (max_completion_tokens); rozpočet ráta ai.groq_budget()
GROQ_MAX_CHARS = 12_000
GROQ_TPM = int(os.getenv("GROQ_TPM", "8000"))

CLAUDE_MODELS = [
    {"id": "claude-haiku-5-5", "label": "Haiku 5.5 – lacný a rýchly (~0,002 $ za test)"},
    {"id": "claude-sonnet-5-5", "label": "Sonnet 5.5 – najpresnejší (~0,04 $ za test)"},
]
CLAUDE_MAX_CHARS = 120_000


class RateLimited(ValueError):
    """Poskytovateľ odmietol požiadavku kvôli limitu."""


class TooLarge(RateLimited):
    """Požiadavka je na limit tokenov príliš veľká (dá sa skúsiť s kratším textom)."""

    def __init__(self, message: str, requested: int | None = None, limit: int | None = None):
        super().__init__(message)
        self.requested = requested
        self.limit = limit


def _client(timeout: float = 120.0) -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(timeout, connect=10.0))


def _error_message(r: httpx.Response) -> str:
    try:
        data = r.json()
        err = data.get("error", data)
        if isinstance(err, dict):
            return str(err.get("message") or err)
        return str(err)
    except ValueError:
        return r.text[:300]


def _check(r: httpx.Response) -> None:
    if r.status_code == 429:
        raise RateLimited("minul sa bezplatný limit, skús neskôr")
    if r.status_code in (401, 403):
        raise ValueError("neplatný alebo zablokovaný API kľúč")
    if r.status_code == 400 and "api key" in _error_message(r).lower():
        raise ValueError("neplatný API kľúč")
    if r.status_code >= 400:
        raise ValueError(_error_message(r))


# ---------------------------------------------------------------- Gemini
_SKIP = ("image", "tts", "audio", "live", "embedding", "native", "computer", "robotics",
         "learnlm", "gemma", "aqa", "veo", "imagen", "nano", "exp-")


def _gemini_rank(name: str) -> tuple | None:
    """Poradie modelov: najnovší stabilný Flash > Flash-Lite; ostatné vynechá."""
    if not name.startswith("gemini") or any(k in name for k in _SKIP):
        return None
    m = re.match(r"gemini-(\d+(?:\.\d+)?)-(flash(?:-lite)?)(.*)$", name)
    if m:
        version, family, rest = float(m.group(1)), m.group(2), m.group(3)
        if rest and not re.fullmatch(r"-(preview|latest|\d{3})(-[\w-]+)?", rest):
            return None
        stable = 0 if "preview" in rest else 1
        return (1 if family == "flash" else 0, stable, version)
    if name == "gemini-flash-latest":
        return (1, 1, 0.0)
    if name == "gemini-flash-lite-latest":
        return (0, 1, 0.0)
    return None


def _gemini_error(r: httpx.Response) -> Exception:
    msg = _error_message(r)
    low = msg.lower()
    if r.status_code == 429:
        return RateLimited("minul sa bezplatný limit (skús neskôr alebo zajtra)")
    if "location" in low and "not supported" in low:
        return ValueError("Gemini API nie je v tvojej krajine dostupné zadarmo – použi Groq "
                          "alebo v Google AI Studio zapni fakturáciu")
    if "api key not valid" in low or "api_key_invalid" in low or "api key expired" in low:
        return ValueError("neplatný API kľúč – skopíruj ho znova z aistudio.google.com/apikey")
    if "has not been used" in low or "is disabled" in low or "service_disabled" in low:
        return ValueError("v Google projekte nie je zapnuté Generative Language API – vytvor kľúč "
                          "priamo v aistudio.google.com/apikey (nový projekt)")
    if r.status_code in (401, 403):
        return ValueError(f"prístup zamietnutý: {msg}")
    return ValueError(msg)


def gemini_models(key: str, refresh: bool = False) -> list[str]:
    """Zistí, ktoré Gemini modely má kľúč k dispozícii (zoradené od najlepšieho)."""
    cache_key = hashlib.sha256(key.encode()).hexdigest()
    cached = _gemini_cache.get(cache_key)
    if cached and not refresh and time.time() - cached[0] < 6 * 3600:
        return cached[1]
    try:
        with _client(20.0) as c:
            r = c.get(GEMINI_BASE + "/models", params={"pageSize": 200},
                      headers={"x-goog-api-key": key})
    except httpx.HTTPError:
        return GEMINI_MODELS  # bez internetu / chyba siete → skúsime predvolené
    if r.status_code != 200:
        raise _gemini_error(r)
    ranked = []
    for m in r.json().get("models", []):
        name = m.get("name", "").removeprefix("models/")
        if "generateContent" not in m.get("supportedGenerationMethods", ["generateContent"]):
            continue
        rank = _gemini_rank(name)
        if rank:
            ranked.append((rank, name))
    ranked.sort(reverse=True)
    best_flash = [n for rk, n in ranked if rk[0] == 1][:2]
    best_lite = [n for rk, n in ranked if rk[0] == 0][:2]
    models = best_flash + best_lite or GEMINI_MODELS
    _gemini_cache[cache_key] = (time.time(), models)
    return models


def gemini_preferred_model() -> str:
    for _, models in _gemini_cache.values():
        if models:
            return models[0]
    return GEMINI_MODELS[0]


def gemini(key: str, system: str, user: str, pdf: bytes | None = None) -> tuple[str, str]:
    parts: list[dict] = []
    if pdf:  # Gemini „vidí“ celé PDF – text, obrázky, grafy, tabuľky aj skeny
        parts.append({"inlineData": {"mimeType": "application/pdf",
                                     "data": base64.b64encode(pdf).decode("ascii")}})
    parts.append({"text": user})
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }
    last_error: Exception | None = None
    with _client(300.0 if pdf else 120.0) as c:
        for model in gemini_models(key):
            try:
                r = c.post(GEMINI_URL.format(model=model), json=payload,
                           headers={"x-goog-api-key": key})
            except httpx.HTTPError as exc:
                raise ValueError(f"nedostupný (internet?): {exc}") from exc
            if r.status_code in (429, 404, 503):  # limit / model neexistuje / preťaženie → ďalší
                last_error = (_gemini_error(r) if r.status_code == 429
                              else RateLimited(f"model {model} nie je dostupný"))
                continue
            if r.status_code != 200:
                raise _gemini_error(r)
            data = r.json()
            try:
                parts = data["candidates"][0]["content"]["parts"]
            except (KeyError, IndexError) as exc:
                reason = (data.get("promptFeedback", {}).get("blockReason")
                          or (data.get("candidates") or [{}])[0].get("finishReason")
                          or "prázdna odpoveď")
                raise ValueError(f"odpoveď zablokovaná ({reason})") from exc
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            return text, model
    raise last_error or RateLimited("žiadny model nie je dostupný")


# ---------------------------------------------------------------- Groq
def groq(key: str, system: str, user: str, max_tokens: int = 4000) -> tuple[str, str]:
    payload = {
        "model": GROQ_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
        "max_completion_tokens": max_tokens,
        "reasoning_effort": "low",
        "include_reasoning": False,
    }
    headers = {"Authorization": f"Bearer {key}"}
    try:
        with _client() as c:
            r = c.post(GROQ_URL, json=payload, headers=headers)
            if r.status_code == 400 and "reasoning" in _error_message(r).lower():
                # model nepodporuje parametre „premýšľania“ → skús bez nich
                for k in ("reasoning_effort", "include_reasoning"):
                    payload.pop(k)
                r = c.post(GROQ_URL, json=payload, headers=headers)
            msg = _error_message(r) if r.status_code >= 400 else ""
            if r.status_code == 413 or (r.status_code == 429 and "too large" in msg.lower()):
                m = re.search(r"Limit (\d+), Requested (\d+)", msg)
                raise TooLarge("text je na bezplatný limit príliš dlhý",
                               requested=int(m.group(2)) if m else None,
                               limit=int(m.group(1)) if m else None)
            if r.status_code == 400:
                # JSON režim odmietol odpoveď (často LaTeX so spätnými lomkami) –
                # Groq ju vráti vo „failed_generation“, opravíme ju sami
                err = r.json().get("error", {}) if r.headers.get("content-type", "").startswith(
                    "application/json") else {}
                if isinstance(err, dict) and err.get("failed_generation"):
                    return err["failed_generation"], GROQ_MODEL
            _check(r)
            return r.json()["choices"][0]["message"]["content"], GROQ_MODEL
    except httpx.HTTPError as exc:
        raise ValueError(f"nedostupný (internet?): {exc}") from exc


# ---------------------------------------------------------------- Claude
def claude(key: str, model: str, system: str, user: str) -> tuple[str, str]:
    import anthropic

    client = anthropic.Anthropic(api_key=key)
    try:
        message = client.messages.create(
            model=model,
            max_tokens=8000,
            temperature=0.2,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.RateLimitError as exc:
        raise RateLimited("limit – skús neskôr") from exc
    except anthropic.AuthenticationError as exc:
        raise ValueError("neplatný API kľúč") from exc
    except anthropic.APIError as exc:
        raise ValueError(str(exc)) from exc
    return "".join(b.text for b in message.content if b.type == "text"), model
