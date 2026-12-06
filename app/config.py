"""Uloženie nastavení do priečinka používateľa.

Desktop appka nemá .env súbor, preto si nastavenia pamätáme v
~/.studijny-partak/config.json (Windows: C:\\Users\\<meno>\\.studijny-partak).
Kľúče sa dajú zadať aj cez premenné prostredia (tie majú prednosť).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

CONFIG_DIR = Path(os.getenv("STUDIJNY_PARTAK_HOME", Path.home() / ".studijny-partak"))
CONFIG_FILE = CONFIG_DIR / "config.json"

PROVIDERS = ("auto", "gemini", "groq", "ollama", "claude", "demo")
KEY_PROVIDERS = {  # poskytovateľ → premenná prostredia
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
}
DEFAULTS = {
    "provider": "auto",
    "ollama_model": "qwen3.5:4b",
    "claude_model": "claude-haiku-5-5",
}


def _read() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        CONFIG_FILE.chmod(0o600)  # kľúče čitateľné len pre používateľa
    except OSError:
        pass


def get(key: str) -> str:
    return _read().get(key) or DEFAULTS.get(key, "")


def set_value(key: str, value: str) -> None:
    data = _read()
    data[key] = value
    _write(data)


# ---------------------------------------------------------------- API kľúče
def get_key(provider: str) -> str:
    env = os.getenv(KEY_PROVIDERS[provider], "").strip()
    if env:
        return env
    data = _read()
    key = data.get("keys", {}).get(provider, "")
    if not key and provider == "claude":  # staršia verzia configu
        key = data.get("anthropic_api_key", "")
    return key


def has_key(provider: str) -> bool:
    return bool(get_key(provider))


def save_key(provider: str, key: str) -> None:
    key = key.strip()
    data = _read()
    keys = data.setdefault("keys", {})
    if key:
        keys[provider] = key
    else:
        keys.pop(provider, None)
        os.environ.pop(KEY_PROVIDERS[provider], None)
    if provider == "claude":
        data.pop("anthropic_api_key", None)
    _write(data)


def masked_key(provider: str) -> str | None:
    key = get_key(provider)
    if not key:
        return None
    return key[:6] + "…" + key[-4:] if len(key) > 12 else "••••"
