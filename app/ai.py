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


GROQ_MAX_QUESTIONS = 18   # viac sa do bezplatnej odpovede Groqu (~5 000 tokenov) nezmestí
GROQ_MAX_CARDS = 50


def groq_options(mode: str, opts: dict) -> dict:
    """Bezplatný Groq zvládne naraz len obmedzený počet otázok/kartičiek."""
    if mode == "quiz" and opts["count"] > GROQ_MAX_QUESTIONS:
        return {**opts, "count": GROQ_MAX_QUESTIONS}
    if mode == "flashcards" and opts["count"] > GROQ_MAX_CARDS:
        return {**opts, "count": GROQ_MAX_CARDS}
    return opts


def groq_budget(mode: str, opts: dict) -> tuple[int, int]:
    """(max znakov materiálu, max tokenov odpovede) tak, aby sa požiadavka zmestila
    do bezplatného limitu Groqu (vstup + max. odpoveď ≤ ~8 000 tokenov za minútu)."""
    if mode == "quiz":
        out = 260 * opts.get("count", 10) + 200
    elif mode == "flashcards":
        out = 90 * opts.get("count", 15) + 150
    else:
        out = {"short": 900, "normal": 1600, "detailed": 2800, "cheatsheet": 2400}.get(
            opts.get("length", "normal"), 1600) + (600 if opts.get("formulas", True) else 0)
    out = max(1200, min(5000, out))
    overhead = 1900  # systémové pokyny + zadanie + JSON schéma
    material_tokens = max(700, int(cloud.GROQ_TPM * 0.9) - overhead - out)
    return min(cloud.GROQ_MAX_CHARS, int(material_tokens * 2.7)), out  # ~2,7 znaku slovenčiny na token


def ask(provider: str, system: str, user: str, schema: dict | None = None,
        pdf: bytes | None = None, max_tokens: int | None = None) -> tuple[str, str]:
    """Zavolá jedného poskytovateľa, vráti (surová odpoveď, model)."""
    if provider == "ollama":
        model = config.get("ollama_model")
        return ollama.chat(model, system, user, schema or {"type": "object"}), model
    if provider == "gemini":
        return cloud.gemini(config.get_key("gemini"), system, user, pdf=pdf)
    if provider == "groq":
        return cloud.groq(config.get_key("groq"), system, user, max_tokens or 4000)
    if provider == "claude":
        return cloud.claude(config.get_key("claude"), config.get("claude_model"), system, user)
    raise ValueError(f"Neznámy poskytovateľ: {provider}")


def _user_message(provider: str, text: str, mode: str, options: dict, pdf: bool,
                  limit: int | None = None) -> str:
    task = prompts.build_task(mode, options, pdf=pdf, pages=pdf or "[strana " in text)
    schema = f"\n\nJSON schéma odpovede:\n{json.dumps(prompts.SCHEMAS[mode], ensure_ascii=False)}"
    if pdf:  # materiál je priložené PDF – text navyše nepotrebuje
        docs = re.findall(r"^===== Dokument .+? =====$", text, flags=re.M)
        if docs:  # spojených viac dokumentov → povedz, ktoré strany patria ku ktorému
            listing = "\n".join(d.strip("= ") for d in docs)
            return (f"Materiál je priložený PDF zložené z viacerých dokumentov, strany sú číslované "
                    f"súvisle:\n{listing}\n\n{task}{schema}")
        return f"Materiál je priložený PDF dokument.\n\n{task}{schema}"
    material = prompts.fit_text(text, limit or limit_for(provider), options.get("focus", ""))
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
            popts = groq_options(mode, opts) if provider == "groq" else opts
            chars, max_tokens = (groq_budget(mode, popts) if provider == "groq"
                                 else (limit_for(provider), None))
            try:
                try:
                    raw, model = ask(provider, prompts.SYSTEM_PROMPT,
                                     _user_message(provider, text, mode, popts, pdf is not None, chars),
                                     prompts.SCHEMAS[mode], pdf=pdf, max_tokens=max_tokens)
                except cloud.TooLarge as big:
                    # odhad tokenov nevyšiel → raz skús s kratším textom podľa čísel od Groqu
                    if not (big.requested and big.limit and max_tokens):
                        raise
                    room = big.limit * 0.85 - max_tokens
                    chars = int(chars * max(0.15, room / max(1, big.requested - max_tokens)))
                    raw, model = ask(provider, prompts.SYSTEM_PROMPT,
                                     _user_message(provider, text, mode, popts, pdf is not None, chars),
                                     prompts.SCHEMAS[mode], pdf=pdf, max_tokens=max_tokens)
                try:
                    data = prompts.validate(mode, prompts.parse_json(raw))
                    data = prompts.verify(mode, data, text)
                except (TypeError, KeyError, AttributeError, IndexError) as exc:
                    # poistka: odpoveď v nečakanom tvare nesmie zhodiť appku → skús ďalšiu AI
                    raise ValueError(f"AI vrátila odpoveď v nečakanom tvare ({type(exc).__name__})") from exc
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
            truncated=pdf is None and provider != "demo" and len(text) > chars,
            limited_to=(popts.get("count") if provider != "demo" and popts.get("count") != opts.get("count")
                        else None),
            used_pdf=pdf is not None,
            material_id=material["id"] if material else None,
        )
        return data

    raise ValueError(" · ".join(errors) or "Žiadna AI nie je dostupná")


def run_with_fallback(build, schema: dict, parse, text: str = "", material: dict | None = None,
                      use_pdf: bool = True) -> tuple[dict, str, str | None, list[str]]:
    """Spoločné volanie AI s automatickým prepínaním (pre hodnotenie a chat).

    build(provider, has_pdf) → (system, user); parse(dict) → dict alebo ValueError.
    Vráti (dáta, poskytovateľ, model, chyby predchádzajúcich poskytovateľov).
    """
    errors: list[str] = []
    scanned_only = len(text.strip()) < 50 and bool(material)
    for provider in chain():
        if provider == "demo":
            continue  # tieto funkcie bez AI nedávajú zmysel
        pdf = _pdf_for(provider, material, use_pdf)
        if scanned_only and pdf is None:
            errors.append(f"{LABELS[provider]}: naskenované PDF vie prečítať len Gemini")
            continue
        try:
            built = build(provider, pdf is not None)  # (system, user[, max_tokens])
            system, user = built[0], built[1]
            raw, model = ask(provider, system, user, schema, pdf=pdf,
                             max_tokens=built[2] if len(built) > 2 else None)
            try:
                data = parse(prompts.parse_json(raw))
            except (TypeError, KeyError, AttributeError, IndexError) as exc:
                raise ValueError(f"AI vrátila odpoveď v nečakanom tvare ({type(exc).__name__})") from exc
        except ValueError as exc:
            errors.append(f"{LABELS[provider]}: {exc}")
            mark_down(provider, exc)
            continue
        mark_up(provider)
        return data, provider, model, errors
    raise ValueError(" · ".join(errors) or "Na túto funkciu treba AI – zapni ju v nastaveniach AI.")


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
