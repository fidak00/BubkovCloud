"""Komunikácia s AI: lokálna (Ollama), Claude API alebo demo režim."""

from __future__ import annotations

import json
import os
import re

from app import config, ollama

MAX_CHARS = 120_000  # približne 30k tokenov textu
MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")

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


def active_provider() -> tuple[str, str | None]:
    """Vráti (poskytovateľ, model), ktorý sa reálne použije.

    auto = lokálna AI, ak beží a má model → inak Claude, ak je kľúč → inak demo.
    """
    choice = config.get("provider")
    model = config.get("ollama_model")
    if choice == "demo":
        return "demo", None
    if choice == "claude":
        return ("claude", MODEL) if config.has_api_key() else ("demo", None)
    if choice == "ollama":
        return "ollama", model
    # auto
    if ollama.has_model(model):
        return "ollama", model
    if config.has_api_key():
        return "claude", MODEL
    return "demo", None


def is_demo_mode() -> bool:
    return active_provider()[0] == "demo"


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


def generate(text: str, mode: str, count: int = 10) -> dict:
    if mode not in PROMPTS:
        raise ValueError(f"Neznámy režim: {mode}")
    provider, model = active_provider()

    if provider == "demo":
        data = _demo(text[:MAX_CHARS], mode, count)
    elif provider == "ollama":
        text = text[: ollama.MAX_LOCAL_CHARS]
        raw = ollama.chat(
            model,
            SYSTEM_PROMPT,
            f"<material>\n{text}\n</material>\n\n" + PROMPTS[mode].format(count=count),
            SCHEMAS[mode],
        )
        data = _parse_json(raw)
    else:
        import anthropic

        text = text[:MAX_CHARS]

        client = anthropic.Anthropic()
        try:
            message = client.messages.create(
                model=MODEL,
                max_tokens=8000,
                system=SYSTEM_PROMPT,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            f"<material>\n{text}\n</material>\n\n"
                            + PROMPTS[mode].format(count=count)
                        ),
                    }
                ],
            )
        except anthropic.APIError as exc:
            raise ValueError(f"Chyba Claude API: {exc}") from exc
        raw = "".join(b.text for b in message.content if b.type == "text")
        data = _parse_json(raw)

    data = _validate(mode, data)
    data["mode"] = mode
    data["provider"] = provider
    data["model"] = model
    data["demo"] = provider == "demo"
    return data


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
