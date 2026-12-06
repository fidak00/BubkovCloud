"""Výber AI a generovanie výstupov s automatickým prepínaním (fallback).

Režim „auto“ skúša poskytovateľov v poradí:
    Gemini (zadarmo) → Groq (zadarmo) → Claude (platené) → lokálna AI → demo
Keď jeden zlyhá alebo minie limit, použije sa ďalší.
"""

from __future__ import annotations

import json
import re

from app import cloud, config, ollama

MAX_CHARS = 200_000  # najviac, čo appka prijme

LABELS = {
    "gemini": "✨ Gemini",
    "groq": "⚡ Groq",
    "claude": "☁️ Claude",
    "ollama": "🖥️ Lokálna AI",
    "demo": "Demo",
}
AUTO_ORDER = ("gemini", "groq", "claude", "ollama")

SYSTEM_PROMPT = (
    "Si trpezlivý tútor, ktorý pomáha študentom pripraviť sa na skúšky. "
    "Pracuješ VÝHRADNE s textom, ktorý dostaneš – nič si nevymýšľaj. "
    "Odpovedaj v rovnakom jazyku, v akom je text (najčastejšie slovenčina). "
    "Vždy vráť IBA platný JSON bez ďalšieho textu a bez markdownu."
)

PROMPTS = {
    "summary": (
        "Vytvor štruktúrované zhrnutie na učenie. Vráť JSON:\n"
        '{{"title": str, "sections": [{{"heading": str, "points": [str]}}], '
        '"key_terms": [{{"term": str, "definition": str}}]}}\n'
        "Maximálne 8 sekcií, body stručné a vecné."
    ),
    "flashcards": (
        "Vytvor presne {count} kartičiek na učenie (aktívne vybavovanie). "
        "Pokry najdôležitejšie pojmy, definície, vzťahy a príklady. Vráť JSON:\n"
        '{{"cards": [{{"front": str, "back": str}}]}}'
    ),
    "quiz": (
        "Vytvor test s presne {count} otázkami, ako by mohli byť na skúške. "
        "Každá má 4 možnosti a práve jednu správnu. Mix ľahkých aj ťažších. "
        "Vráť JSON:\n"
        '{{"questions": [{{"question": str, "options": [str, str, str, str], '
        '"answer": int, "explanation": str}}]}}\n'
        "answer je index správnej možnosti (0–3)."
    ),
}


# JSON schémy – lokálny model cez ne dostane vynútený formát výstupu
_STR = {"type": "string"}
SCHEMAS = {
    "summary": {
        "type": "object",
        "properties": {
            "title": _STR,
            "sections": {"type": "array", "items": {
                "type": "object",
                "properties": {"heading": _STR, "points": {"type": "array", "items": _STR}},
                "required": ["heading", "points"]}},
            "key_terms": {"type": "array", "items": {
                "type": "object",
                "properties": {"term": _STR, "definition": _STR},
                "required": ["term", "definition"]}},
        },
        "required": ["title", "sections", "key_terms"],
    },
    "flashcards": {
        "type": "object",
        "properties": {"cards": {"type": "array", "items": {
            "type": "object",
            "properties": {"front": _STR, "back": _STR},
            "required": ["front", "back"]}}},
        "required": ["cards"],
    },
    "quiz": {
        "type": "object",
        "properties": {"questions": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "question": _STR,
                "options": {"type": "array", "items": _STR, "minItems": 4, "maxItems": 4},
                "answer": {"type": "integer", "minimum": 0, "maximum": 3},
                "explanation": _STR},
            "required": ["question", "options", "answer", "explanation"]}}},
        "required": ["questions"],
    },
}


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
        return found or ["demo"]
    if choice == "ollama":
        return ["ollama"]  # chýbajúci model → zrozumiteľná chyba pri generovaní
    if choice in config.KEY_PROVIDERS and not config.has_key(choice):
        return ["demo"]
    return [choice]


def model_for(provider: str) -> str | None:
    return {
        "gemini": cloud.GEMINI_MODELS[0],
        "groq": cloud.GROQ_MODEL,
        "claude": config.get("claude_model"),
        "ollama": config.get("ollama_model"),
    }.get(provider)


def active_provider() -> tuple[str, str | None]:
    first = chain()[0]
    return first, model_for(first)


def is_demo_mode() -> bool:
    return active_provider()[0] == "demo"


def _ask(provider: str, text: str, mode: str, count: int) -> tuple[str, str]:
    """Zavolá jedného poskytovateľa, vráti (surová odpoveď, model)."""
    material = text[: _limit_for(provider)]
    task = PROMPTS[mode].format(count=count)
    if provider == "ollama":
        user = f"<material>\n{material}\n</material>\n\n{task}"
        model = config.get("ollama_model")
        return ollama.chat(model, SYSTEM_PROMPT, user, SCHEMAS[mode]), model
    # cloud modelom pošleme aj schému v texte – pomáha dodržať formát
    user = (f"<material>\n{material}\n</material>\n\n{task}\n\n"
            f"JSON schéma odpovede:\n{json.dumps(SCHEMAS[mode], ensure_ascii=False)}")
    if provider == "gemini":
        return cloud.gemini(config.get_key("gemini"), SYSTEM_PROMPT, user)
    if provider == "groq":
        return cloud.groq(config.get_key("groq"), SYSTEM_PROMPT, user)
    if provider == "claude":
        return cloud.claude(config.get_key("claude"), config.get("claude_model"),
                            SYSTEM_PROMPT, user)
    raise ValueError(f"Neznámy poskytovateľ: {provider}")


def _parse_json(raw: str) -> dict:
    raw = raw.strip()
    # odstráň prípadné ```json ... ```
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise ValueError("AI nevrátila platný JSON, skús to znova.")


def _validate(mode: str, data: dict) -> dict:
    if mode == "summary" and not isinstance(data.get("sections"), list):
        raise ValueError("Neplatné zhrnutie od AI.")
    if mode == "flashcards" and not isinstance(data.get("cards"), list):
        raise ValueError("Neplatné kartičky od AI.")
    if mode == "quiz":
        qs = data.get("questions")
        if not isinstance(qs, list):
            raise ValueError("Neplatný test od AI.")
        data["questions"] = [
            q
            for q in qs
            if isinstance(q.get("options"), list)
            and len(q["options"]) >= 2
            and isinstance(q.get("answer"), int)
            and 0 <= q["answer"] < len(q["options"])
        ]
    return data


def _limit_for(provider: str) -> int:
    return {"gemini": cloud.GEMINI_MAX_CHARS, "groq": cloud.GROQ_MAX_CHARS,
            "claude": cloud.CLAUDE_MAX_CHARS, "ollama": ollama.MAX_LOCAL_CHARS}.get(provider, MAX_CHARS)


def generate(text: str, mode: str, count: int = 10) -> dict:
    if mode not in PROMPTS:
        raise ValueError(f"Neznámy režim: {mode}")

    errors: list[str] = []
    for provider in chain():
        if provider == "demo":
            data, model = _demo(text[:MAX_CHARS], mode, count), None
        else:
            try:
                raw, model = _ask(provider, text, mode, count)
                data = _validate(mode, _parse_json(raw))
                if not any(data.get(k) for k in ("sections", "cards", "questions")):
                    raise ValueError("AI vrátila prázdny výsledok")
            except ValueError as exc:
                errors.append(f"{LABELS[provider]}: {exc}")
                continue
        data = _validate(mode, data)
        data.update(
            mode=mode,
            provider=provider,
            provider_label=LABELS[provider],
            model=model,
            demo=provider == "demo",
            fallback_errors=errors,  # kto zlyhal predtým (pre info v appke)
            truncated=len(text) > _limit_for(provider),
        )
        return data

    raise ValueError(" · ".join(errors) or "Žiadna AI nie je dostupná")


# ---------------------------------------------------------------- demo režim
def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text))
    return [p.strip() for p in parts if len(p.strip()) > 30]


def _demo(text: str, mode: str, count: int) -> dict:
    """Jednoduché výstupy bez AI – aby appka fungovala aj bez API kľúča."""
    sents = _sentences(text) or [text[:200]]

    if mode == "summary":
        return {
            "title": "Zhrnutie (demo režim – bez AI)",
            "sections": [
                {"heading": f"Časť {i + 1}", "points": sents[i * 3 : i * 3 + 3]}
                for i in range(min(4, (len(sents) + 2) // 3))
            ],
            "key_terms": [],
        }

    if mode == "flashcards":
        cards = []
        for s in sents[:count]:
            words = s.split()
            cards.append(
                {"front": " ".join(words[: len(words) // 2]) + " …?",
                 "back": s}
            )
        return {"cards": cards}

    # doplňovačka: v každej vete skryjeme najdlhšie slovo
    vocab = sorted(
        {w.strip(".,;:!?()\"'") for w in text.split() if len(w) > 6},
        key=len,
        reverse=True,
    )
    questions = []
    for i, s in enumerate(sents[:count]):
        words = [w.strip(".,;:!?()\"'") for w in s.split()]
        target = max(words, key=len)
        distractors = [w for w in vocab if w.lower() != target.lower()][i : i + 3]
        while len(distractors) < 3:
            distractors.append(f"(možnosť {len(distractors) + 1})")
        pos = i % 4
        options = distractors[:]
        options.insert(pos, target)
        questions.append(
            {
                "question": "Doplň chýbajúce slovo: "
                + s.replace(target, "_____", 1),
                "options": options,
                "answer": pos,
                "explanation": f"Celá veta: {s} (demo režim – pre skutočné "
                "otázky nastav ANTHROPIC_API_KEY)",
            }
        )
    return {"questions": questions}
