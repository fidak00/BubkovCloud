"""Výber AI a generovanie výstupov s automatickým prepínaním (fallback).

Režim „auto“ skúša poskytovateľov v poradí:
    Gemini (zadarmo) → Groq (zadarmo) → Claude (platené) → lokálna AI → demo
Keď jeden zlyhá alebo minie limit, použije sa ďalší.
"""

from __future__ import annotations

import json
import re
import time

from app import cloud, config, materials, ollama, prompts

MAX_CHARS = 200_000  # najviac, čo appka prijme

LABELS = {
    "gemini": "✨ Gemini",
    "groq": "⚡ Groq",
    "claude": "☁️ Claude",
    "ollama": "🖥️ Lokálna AI",
    "demo": "Demo",
}
AUTO_ORDER = ("gemini", "groq", "claude", "ollama")

# spätná kompatibilita (staršie importy / testy)
SYSTEM_PROMPT = prompts.SYSTEM_PROMPT
SCHEMAS = prompts.SCHEMAS


# ---------------------------------------------------------------- circuit breaker
# Poskytovateľ, ktorý zlyhal (limit, nepodporovaný región, výpadok), sa na chvíľu
# presunie na koniec poradia – ďalšie požiadavky idú rovno k fungujúcemu.
_down: dict[str, tuple[float, str]] = {}
DOWN_SECONDS_LIMIT = 15 * 60
DOWN_SECONDS_ERROR = 10 * 60


def mark_down(provider: str, exc: Exception) -> None:
    seconds = DOWN_SECONDS_LIMIT if isinstance(exc, cloud.RateLimited) else DOWN_SECONDS_ERROR
    _down[provider] = (time.time() + seconds, str(exc))


def mark_up(provider: str) -> None:
    _down.pop(provider, None)


def down_reason(provider: str) -> str | None:
    entry = _down.get(provider)
    if entry and entry[0] > time.time():
        return entry[1]
    _down.pop(provider, None)
    return None


def down_providers() -> dict[str, str]:
    return {p: r for p in list(_down) if (r := down_reason(p))}


def _available(provider: str) -> bool:
    if provider in config.KEY_PROVIDERS:
        return config.has_key(provider)
    if provider == "ollama":
        return ollama.has_model(config.get("ollama_model"))
    return provider == "demo"


def chain() -> list[str]:
    """Poradie poskytovateľov, ktoré sa skúsia pri generovaní."""
    choice = config.get("provider")
    if choice == "auto":
        found = [p for p in AUTO_ORDER if _available(p)]
        healthy = [p for p in found if not down_reason(p)]
        failing = [p for p in found if down_reason(p)]  # skúsia sa až nakoniec
        return healthy + failing or ["demo"]
    if choice == "ollama":
        return ["ollama"]  # chýbajúci model → zrozumiteľná chyba pri generovaní
    if choice in config.KEY_PROVIDERS and not config.has_key(choice):
        return ["demo"]
    return [choice]


def model_for(provider: str) -> str | None:
    return {
        "gemini": cloud.gemini_preferred_model(),
        "groq": cloud.GROQ_MODEL,
        "claude": config.get("claude_model"),
        "ollama": config.get("ollama_model"),
    }.get(provider)


def active_provider() -> tuple[str, str | None]:
    first = chain()[0]
    return first, model_for(first)


def is_demo_mode() -> bool:
    return active_provider()[0] == "demo"


def limit_for(provider: str) -> int:
    return {"gemini": cloud.GEMINI_MAX_CHARS, "groq": cloud.GROQ_MAX_CHARS,
            "claude": cloud.CLAUDE_MAX_CHARS, "ollama": ollama.MAX_LOCAL_CHARS}.get(provider, MAX_CHARS)


def ask(provider: str, system: str, user: str, schema: dict | None = None,
        pdf: bytes | None = None) -> tuple[str, str]:
    """Zavolá jedného poskytovateľa, vráti (surová odpoveď, model)."""
    if provider == "ollama":
        model = config.get("ollama_model")
        return ollama.chat(model, system, user, schema or {"type": "object"}), model
    if provider == "gemini":
        return cloud.gemini(config.get_key("gemini"), system, user, pdf=pdf)
    if provider == "groq":
        return cloud.groq(config.get_key("groq"), system, user)
    if provider == "claude":
        return cloud.claude(config.get_key("claude"), config.get("claude_model"), system, user)
    raise ValueError(f"Neznámy poskytovateľ: {provider}")


def _user_message(provider: str, text: str, mode: str, options: dict, pdf: bool) -> str:
    task = prompts.build_task(mode, options, pdf=pdf, pages=pdf or "[strana " in text)
    schema = f"\n\nJSON schéma odpovede:\n{json.dumps(prompts.SCHEMAS[mode], ensure_ascii=False)}"
    if pdf:  # materiál je priložené PDF – text navyše nepotrebuje
        return f"Materiál je priložený PDF dokument.\n\n{task}{schema}"
    material = prompts.fit_text(text, limit_for(provider), options.get("focus", ""))
    if provider == "ollama":  # schému dostane lokálny model zvlášť (vynútený formát)
        schema = ""
    return f"<material>\n{material}\n</material>\n\n{task}{schema}"


def _pdf_for(provider: str, material: dict | None, use_pdf: bool) -> bytes | None:
    """PDF dostane len Gemini (vidí aj obrázky); ostatní pracujú s textom."""
    if provider != "gemini" or not material or not use_pdf:
        return None
    if material.get("size", 0) > cloud.GEMINI_PDF_MAX_BYTES:
        return None
    if not (material.get("images") or material.get("scanned")):
        return None  # čisto textové PDF → text je lacnejší a rovnako presný
    try:
        return materials.get_pdf(material["id"])
    except KeyError:
        return None


def generate(text: str, mode: str, count: int | None = None, options: dict | None = None,
             material: dict | None = None, use_pdf: bool = True) -> dict:
    if mode not in prompts.SCHEMAS:
        raise ValueError(f"Neznámy režim: {mode}")
    opts = prompts.parse_options(mode, options, count)
    scanned_only = len(text.strip()) < 50

    errors: list[str] = []
    for provider in chain():
        pdf = _pdf_for(provider, material, use_pdf)
        if provider == "demo":
            if scanned_only:
                errors.append("Demo: naskenované PDF bez textu vie prečítať len Gemini")
                continue
            data, model = prompts.validate(mode, _demo(text[:MAX_CHARS], mode, opts)), None
        else:
            if scanned_only and pdf is None:
                too_big = provider == "gemini" and material and \
                    material.get("size", 0) > cloud.GEMINI_PDF_MAX_BYTES
                errors.append(f"{LABELS[provider]}: " + (
                    "PDF je na priame čítanie príliš veľké (najviac 14 MB) – rozdeľ ho na menšie časti"
                    if too_big else "naskenované PDF bez textu vie prečítať len Gemini"))
                continue
            try:
                raw, model = ask(provider, prompts.SYSTEM_PROMPT,
                                 _user_message(provider, text, mode, opts, pdf is not None),
                                 prompts.SCHEMAS[mode], pdf=pdf)
                data = prompts.validate(mode, prompts.parse_json(raw))
                data = prompts.verify(mode, data, text)
                if prompts.is_empty(mode, data):
                    raise ValueError("AI vrátila prázdny výsledok")
            except ValueError as exc:
                errors.append(f"{LABELS[provider]}: {exc}")
                mark_down(provider, exc)
                continue
            mark_up(provider)
        data.update(
            mode=mode,
            options=opts,
            provider=provider,
            provider_label=LABELS[provider],
            model=model,
            demo=provider == "demo",
            fallback_errors=errors,  # kto zlyhal predtým (pre info v appke)
            truncated=pdf is None and len(text) > limit_for(provider),
            used_pdf=pdf is not None,
            material_id=material["id"] if material else None,
        )
        return data

    raise ValueError(" · ".join(errors) or "Žiadna AI nie je dostupná")


# ---------------------------------------------------------------- demo režim
def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text))
    return [p.strip() for p in parts if len(p.strip()) > 30]


def _demo(text: str, mode: str, o: dict) -> dict:
    """Jednoduché výstupy bez AI – aby appka fungovala aj bez kľúča."""
    sents = _sentences(text) or [text[:200]]
    count = o.get("count", 10)

    if mode == "summary":
        return {
            "title": "Zhrnutie (demo režim – bez AI)",
            "sections": [
                {"heading": f"Časť {i + 1}", "points": sents[i * 3: i * 3 + 3]}
                for i in range(min(4, (len(sents) + 2) // 3))
            ],
            "key_terms": [],
            "formulas": [],
        }

    if mode == "flashcards":
        cards = []
        for s in sents[:count]:
            words = s.split()
            cards.append({"front": " ".join(words[: len(words) // 2]) + " …?", "back": s})
        return {"cards": cards}

    # doplňovačka: v každej vete skryjeme najdlhšie slovo
    vocab = sorted({w.strip(".,;:!?()\"'") for w in text.split() if len(w) > 6},
                   key=len, reverse=True)
    questions = []
    for i, s in enumerate(sents[:count]):
        words = [w.strip(".,;:!?()\"'") for w in s.split()]
        target = max(words, key=len)
        blanked = s.replace(target, "___", 1)
        if "fill" in o.get("types", []) and i % 2:
            questions.append({"type": "fill", "question": blanked, "accepted": [target],
                              "explanation": f"Celá veta: {s}"})
            continue
        distractors = [w for w in vocab if w.lower() != target.lower()][i: i + 3]
        while len(distractors) < 3:
            distractors.append(f"(možnosť {len(distractors) + 1})")
        pos = i % 4
        options = distractors[:]
        options.insert(pos, target)
        questions.append({
            "type": "single",
            "question": "Doplň chýbajúce slovo: " + blanked,
            "options": options,
            "correct": [pos],
            "explanation": f"Celá veta: {s} (demo režim – pre skutočné otázky zapni AI v ⚙️)",
        })
    return {"questions": questions}
