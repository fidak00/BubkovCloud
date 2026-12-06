"""Uloženie nastavení do priečinka používateľa.

Desktop appka nemá .env súbor, preto si nastavenia pamätáme v
~/.studijny-partak/config.json (Windows: C:\\Users\\<meno>\\.studijny-partak).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

CONFIG_DIR = Path(os.getenv("STUDIJNY_PARTAK_HOME", Path.home() / ".studijny-partak"))
CONFIG_FILE = CONFIG_DIR / "config.json"

PROVIDERS = ("auto", "ollama", "claude", "demo")
DEFAULTS = {"provider": "auto", "ollama_model": "qwen3.5:4b"}


def _read() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        CONFIG_FILE.chmod(0o600)  # kľúč čitateľný len pre používateľa
    except OSError:
        pass


def get(key: str) -> str:
    return _read().get(key) or DEFAULTS.get(key, "")


def set_value(key: str, value: str) -> None:
    data = _read()
    data[key] = value
    _write(data)


def load_into_env() -> None:
    """Ak je v configu uložený kľúč a v prostredí žiadny nie je, nastav ho."""
    key = _read().get("anthropic_api_key")
    if key and not os.getenv("ANTHROPIC_API_KEY"):
        os.environ["ANTHROPIC_API_KEY"] = key


def save_api_key(key: str) -> None:
    key = key.strip()
    data = _read()
    if key:
        data["anthropic_api_key"] = key
        os.environ["ANTHROPIC_API_KEY"] = key
    else:
        data.pop("anthropic_api_key", None)
        os.environ.pop("ANTHROPIC_API_KEY", None)
    _write(data)


def has_api_key() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY"))


def masked_key() -> str | None:
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return None
    return key[:7] + "…" + key[-4:] if len(key) > 12 else "••••"
