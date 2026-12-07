"""Knižnica: história vygenerovaných zhrnutí, kartičiek a testov.

Každý záznam je jeden JSON súbor v ~/.studijny-partak/library/<id>.json.
Ukladá sa aj zdrojový text, aby sa dal z rovnakého materiálu vytvoriť nový test.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

from app import config

ID_RE = re.compile(r"^[a-f0-9]{32}$")
MAX_ATTEMPTS = 50


def _dir() -> Path:
    d = Path(config.CONFIG_DIR) / "library"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(item_id: str) -> Path:
    if not ID_RE.match(item_id or ""):
        raise KeyError(item_id)
    return _dir() / f"{item_id}.json"


def _count(result: dict) -> int:
    return len(result.get("questions") or result.get("cards") or result.get("sections") or [])


def make_title(result: dict, source_name: str | None, text: str) -> str:
    if source_name:
        return re.sub(r"\.(pdf|txt|md|docx|pptx)$", "", source_name, flags=re.I)[:80]
    if result.get("title") and result.get("title") != "Zhrnutie":
        return result["title"][:80]
    first = re.sub(r"\[(strana|snímka) \d+\]", " ", text)  # značky strán do názvu nepatria
    first = re.sub(r"\s+", " ", first).strip()
    return (first[:60] + "…") if len(first) > 60 else first or "Bez názvu"


def save(result: dict, text: str, source_name: str | None = None,
         material_id: str | None = None) -> str:
    item_id = uuid.uuid4().hex
    entry = {
        "id": item_id,
        "title": make_title(result, source_name, text),
        "mode": result.get("mode"),
        "created": time.time(),
        "source_name": source_name,
        "material_id": material_id,
        "result": result,
        "attempts": [],
    }
    # text materiálu zvlášť – zoznam histórie potom nečíta megabajty textu
    (_dir() / f"{item_id}.txt").write_text(text, encoding="utf-8")
    _write(entry)
    return item_id


def _write(entry: dict) -> None:
    if "text" in entry:  # starší záznam s textom v JSON → presuň text do .txt (nestrať ho)
        (_dir() / f"{entry['id']}.txt").write_text(entry["text"] or "", encoding="utf-8")
    entry = {k: v for k, v in entry.items() if k != "text"}
    _path(entry["id"]).write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")


def _load(item_id: str) -> dict:
    try:
        return json.loads(_path(item_id).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise KeyError(item_id) from exc


def get(item_id: str) -> dict:
    """Celý záznam aj s textom materiálu."""
    entry = _load(item_id)
    txt = _dir() / f"{item_id}.txt"
    if "text" not in entry:  # staršie záznamy mali text priamo v JSON
        entry["text"] = txt.read_text(encoding="utf-8") if txt.exists() else ""
    return entry


def summary(entry: dict) -> dict:
    attempts = entry.get("attempts") or []
    best = max((a["percent"] for a in attempts), default=None)
    result = entry.get("result") or {}
    return {
        "id": entry["id"],
        "title": entry.get("title"),
        "mode": entry.get("mode"),
        "created": entry.get("created"),
        "count": _count(result),
        "provider_label": result.get("provider_label"),
        "options": result.get("options"),
        "attempts": len(attempts),
        "best_percent": best,
        "last_percent": attempts[-1]["percent"] if attempts else None,
        "history": [a["percent"] for a in attempts[-10:]],
    }


def list_all() -> list[dict]:
    items = []
    for f in _dir().glob("*.json"):
        try:
            items.append(summary(json.loads(f.read_text(encoding="utf-8"))))
        except (OSError, json.JSONDecodeError, KeyError):
            continue
    return sorted(items, key=lambda x: x.get("created") or 0, reverse=True)


def delete(item_id: str) -> None:
    path = _path(item_id)
    if not path.exists():
        raise KeyError(item_id)
    path.unlink()
    (_dir() / f"{item_id}.txt").unlink(missing_ok=True)


def add_attempt(item_id: str, score: float, total: int, seconds: int | None = None) -> dict:
    entry = _load(item_id)
    percent = int(100 * score / total) if total else 0  # nadol, ako pri známke
    entry.setdefault("attempts", []).append(
        {"at": time.time(), "score": score, "total": total, "percent": percent, "seconds": seconds})
    entry["attempts"] = entry["attempts"][-MAX_ATTEMPTS:]
    _write(entry)
    return summary(entry)


def rename(item_id: str, title: str) -> dict:
    entry = _load(item_id)
    entry["title"] = title.strip()[:80] or entry["title"]
    _write(entry)
    return summary(entry)
