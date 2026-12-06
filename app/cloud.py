"""Cloudové AI: Google Gemini (zadarmo), Groq (zadarmo) a Claude (platené).

Každá funkcia vráti (surový_text_odpovede, použitý_model) alebo vyhodí:
  * RateLimited – minul sa limit (appka skúsi ďalšieho poskytovateľa)
  * ValueError  – iná chyba so zrozumiteľnou správou
"""

from __future__ import annotations

import os

import httpx

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# najprv najlepší Flash; keď sa minie jeho denný limit, Flash-Lite (vyšší limit)
GEMINI_MODELS = os.getenv("GEMINI_MODELS", "gemini-3.8-flash,gemini-3.5-flash-lite").split(",")
GEMINI_MAX_CHARS = 200_000

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
# bezplatný Groq má limit ~8 000 tokenov/min → kratší vstup
GROQ_MAX_CHARS = 12_000

CLAUDE_MODELS = [
    {"id": "claude-haiku-5-5", "label": "Haiku 5.5 – lacný a rýchly (~0,002 $ za test)"},
    {"id": "claude-sonnet-5-5", "label": "Sonnet 5.5 – najpresnejší (~0,04 $ za test)"},
]
CLAUDE_MAX_CHARS = 120_000


class RateLimited(ValueError):
    """Poskytovateľ odmietol požiadavku kvôli limitu."""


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
def gemini(key: str, system: str, user: str) -> tuple[str, str]:
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
    }
    last_error: Exception | None = None
    with _client() as c:
        for model in GEMINI_MODELS:
            model = model.strip()
            try:
                r = c.post(GEMINI_URL.format(model=model), json=payload,
                           headers={"x-goog-api-key": key})
            except httpx.HTTPError as exc:
                raise ValueError(f"nedostupný (internet?): {exc}") from exc
            if r.status_code in (429, 404):  # limit / model neexistuje → ďalší model
                last_error = RateLimited(
                    "minul sa bezplatný denný limit" if r.status_code == 429
                    else f"model {model} nie je dostupný")
                continue
            _check(r)
            data = r.json()
            try:
                parts = data["candidates"][0]["content"]["parts"]
            except (KeyError, IndexError) as exc:
                reason = data.get("promptFeedback", {}).get("blockReason") or "prázdna odpoveď"
                raise ValueError(f"odpoveď zablokovaná ({reason})") from exc
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            return text, model
    raise last_error or RateLimited("žiadny model nie je dostupný")


# ---------------------------------------------------------------- Groq
def groq(key: str, system: str, user: str) -> tuple[str, str]:
    payload = {
        "model": GROQ_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
        "temperature": 0.4,
        "max_completion_tokens": 4000,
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
            if r.status_code == 413:
                raise RateLimited("text je na bezplatný limit príliš dlhý")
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
