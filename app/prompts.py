"""Zadania pre AI, JSON schémy, nastavenia výstupov a kontrola odpovedí.

Tri režimy:
  * summary    – zhrnutie (stručné / bežné / podrobné / ťahák) so vzorcami
  * flashcards – kartičky (mix / pojmy / vzorce / otázky)
  * quiz       – test s typmi otázok:
        single     ABC – jedna správna
        multi      viac správnych odpovedí
        truefalse  pravda / nepravda
        fill       doplň chýbajúci výraz
        numeric    výpočtový príklad (číselný výsledok + jednotka)
        open       otvorená otázka so vzorovou odpoveďou
"""

from __future__ import annotations

import json
import re

# ---------------------------------------------------------------- nastavenia
QUESTION_TYPES = {
    "single": "ABC – jedna správna odpoveď",
    "multi": "viac správnych odpovedí",
    "truefalse": "pravda / nepravda",
    "fill": "doplň chýbajúci výraz",
    "numeric": "výpočtový príklad",
    "open": "otvorená otázka",
}
DIFFICULTIES = {
    "easy": "ľahká – overenie základných pojmov a faktov",
    "medium": "stredná – pochopenie súvislostí a použitie poznatkov",
    "hard": "ťažká – ako na náročnej skúške: aplikácia, analýza, viac krokov, chytáky",
    "mixed": "zmiešaná – približne tretina ľahkých, tretina stredných, tretina ťažkých",
}
CARD_KINDS = {
    "mix": "mix pojmov, vzorcov a otázok",
    "terms": "pojmy a ich definície",
    "formulas": "vzorce – na prednej strane čo vyjadruje, na zadnej vzorec, význam veličín a jednotky",
    "questions": "kontrolné otázky a stručné odpovede",
}
SUMMARY_LENGTHS = {
    "short": "stručné – 3 až 4 sekcie, len to najdôležitejšie",
    "normal": "bežné – 4 až 7 sekcií",
    "detailed": "podrobné – 6 až 10 sekcií, vysvetlenia aj príklady",
    "cheatsheet": "ťahák na skúšku – čo najhutnejšie: kľúčové fakty, definície a všetky vzorce",
}


def _clamp(value, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def _focus(value) -> str:
    return str(value or "").strip()[:300]


def parse_options(mode: str, options: dict | None, count: int | None = None) -> dict:
    """Doplní predvolené hodnoty a ohraničí nezmyselné vstupy (nič nezhodí)."""
    o = dict(options or {})
    if count is not None and "count" not in o:
        o["count"] = count
    if mode == "quiz":
        types = [t for t in (o.get("types") or []) if t in QUESTION_TYPES] or ["single"]
        return {
            "types": list(dict.fromkeys(types)),
            "count": _clamp(o.get("count"), 3, 40, 10),
            "difficulty": o.get("difficulty") if o.get("difficulty") in DIFFICULTIES else "mixed",
            "choices": _clamp(o.get("choices"), 3, 5, 4),
            "focus": _focus(o.get("focus")),
        }
    if mode == "flashcards":
        return {
            "count": _clamp(o.get("count"), 5, 60, 15),
            "kind": o.get("kind") if o.get("kind") in CARD_KINDS else "mix",
            "focus": _focus(o.get("focus")),
        }
    if mode == "summary":
        return {
            "length": o.get("length") if o.get("length") in SUMMARY_LENGTHS else "normal",
            "formulas": bool(o.get("formulas", True)),
            "focus": _focus(o.get("focus")),
        }
    raise ValueError(f"Neznámy režim: {mode}")


# ---------------------------------------------------------------- zadania
SYSTEM_PROMPT = (
    "Si skúsený vysokoškolský pedagóg a tútor, ktorý pomáha študentom pripraviť sa na skúšky. "
    "Pracuješ VÝHRADNE s materiálom, ktorý dostaneš – nič si nevymýšľaj a neopisuj fakty, "
    "ktoré v ňom nie sú. Odpovedaj v rovnakom jazyku, v akom je materiál (najčastejšie slovenčina). "
    "Matematiku, vzorce, veličiny a jednotky píš v LaTeX: v texte $...$, samostatný vzorec $$...$$ "
    "(napr. $F = m \\cdot a$, $$E_k = \\frac{1}{2} m v^2$$, $9{,}81\\ \\mathrm{m/s^2}$). "
    "Vždy vráť IBA platný JSON bez ďalšieho textu a bez markdownu. "
    "V JSON reťazcoch musí byť KAŽDÁ spätná lomka zdvojená (\\\\frac, \\\\sqrt, \\\\Delta)."
)

_TYPE_RULES = {
    "single": 'type "single": "options" = presne {choices} možností, "correct" = [index jedinej správnej]. '
              "Nesprávne možnosti musia byť vierohodné (typické omyly študentov), nie zjavne hlúpe.",
    "multi": 'type "multi": "options" = {choices} až {choices_plus} možností, "correct" = indexy VŠETKÝCH '
             "správnych (aspoň 2). Do otázky napíš „(vyber všetky správne)“.",
    "truefalse": 'type "truefalse": "question" je tvrdenie, "options" = ["Pravda", "Nepravda"], '
                 '"correct" = [0] ak je pravdivé, [1] ak nepravdivé. Približne polovica nepravdivých.',
    "fill": 'type "fill": "question" je veta, kde chýbajúci výraz nahradí ___ , '
            '"accepted" = zoznam prijateľných odpovedí (tvary slova, synonymá, zápisy).',
    "numeric": 'type "numeric": výpočtový príklad s konkrétnymi číslami podľa vzorcov z materiálu. '
               '"answer_value" = číselný výsledok (číslo, nie text), "unit" = jednotka (môže byť prázdna), '
               '"explanation" = riešenie krok za krokom so vzorcami v LaTeX.',
    "open": 'type "open": otázka na vysvetlenie alebo porovnanie, "model_answer" = vzorová odpoveď '
            "(2–5 viet), ktorú by učiteľ uznal za plný počet bodov.",
}


def build_task(mode: str, o: dict) -> str:
    focus = f"\nZameraj sa najmä na: {o['focus']}." if o.get("focus") else ""
    if mode == "summary":
        formulas = (
            '\n"formulas" = všetky dôležité vzorce z materiálu: "name" (čo počíta), '
            '"formula" (LaTeX BEZ $), "meaning" (význam veličín a jednotky). Ak žiadne nie sú, prázdny zoznam.'
            if o["formulas"] else '\n"formulas" nechaj prázdny zoznam.'
        )
        return (
            f"Vytvor zhrnutie na učenie. Rozsah: {SUMMARY_LENGTHS[o['length']]}.{focus}\n"
            'Vráť JSON: {"title": str, "sections": [{"heading": str, "points": [str]}], '
            '"key_terms": [{"term": str, "definition": str}], '
            '"formulas": [{"name": str, "formula": str, "meaning": str}]}'
            + formulas
        )
    if mode == "flashcards":
        return (
            f"Vytvor presne {o['count']} kartičiek na učenie (aktívne vybavovanie). "
            f"Druh: {CARD_KINDS[o['kind']]}.{focus}\n"
            "Predná strana je krátka otázka alebo pojem, zadná strana stručná a presná odpoveď.\n"
            'Vráť JSON: {"title": str, "cards": [{"front": str, "back": str}]}\n'
            '"title" = krátky výstižný názov témy (najviac 6 slov).'
        )
    # quiz
    types = o["types"]
    rules = "\n".join(
        "- " + _TYPE_RULES[t].format(choices=o["choices"], choices_plus=o["choices"] + 1) for t in types
    )
    spread = (
        f"Použi tieto typy otázok a rozlož ich približne rovnomerne: {', '.join(types)}."
        if len(types) > 1 else f"Všetky otázky sú typu {types[0]}."
    )
    numeric_note = (
        "\nAk materiál neobsahuje vzorce ani čísla na výpočty, nahraď výpočtové príklady typom single."
        if "numeric" in types else ""
    )
    return (
        f"Vytvor test s presne {o['count']} otázkami, ako by mohli byť na skúške.\n"
        f"Obtiažnosť: {DIFFICULTIES[o['difficulty']]}.\n{spread}{focus}{numeric_note}\n"
        f"Pravidlá pre typy:\n{rules}\n"
        'Každá otázka má "type", "question" a "explanation" (prečo je odpoveď správna, '
        "pri výpočtoch postup).\n"
        '"title" = krátky výstižný názov témy (najviac 6 slov).\n'
        'Vráť JSON: {"title": str, "questions": [{"type": str, "question": str, "options": [str], "correct": [int], '
        '"accepted": [str], "answer_value": number, "unit": str, "model_answer": str, "explanation": str}]} '
        "– polia, ktoré pre daný typ nedávajú zmysel, vynechaj."
    )


# ---------------------------------------------------------------- JSON schémy (lokálny model)
_S = {"type": "string"}
SCHEMAS = {
    "summary": {
        "type": "object",
        "properties": {
            "title": _S,
            "sections": {"type": "array", "items": {
                "type": "object",
                "properties": {"heading": _S, "points": {"type": "array", "items": _S}},
                "required": ["heading", "points"]}},
            "key_terms": {"type": "array", "items": {
                "type": "object", "properties": {"term": _S, "definition": _S},
                "required": ["term", "definition"]}},
            "formulas": {"type": "array", "items": {
                "type": "object", "properties": {"name": _S, "formula": _S, "meaning": _S},
                "required": ["name", "formula", "meaning"]}},
        },
        "required": ["title", "sections", "key_terms", "formulas"],
    },
    "flashcards": {
        "type": "object",
        "properties": {"title": _S, "cards": {"type": "array", "items": {
            "type": "object", "properties": {"front": _S, "back": _S},
            "required": ["front", "back"]}}},
        "required": ["cards"],
    },
    "quiz": {
        "type": "object",
        "properties": {"title": _S, "questions": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": list(QUESTION_TYPES)},
                "question": _S,
                "options": {"type": "array", "items": _S},
                "correct": {"type": "array", "items": {"type": "integer"}},
                "accepted": {"type": "array", "items": _S},
                "answer_value": {"type": "number"},
                "unit": _S,
                "model_answer": _S,
                "explanation": _S,
            },
            "required": ["type", "question", "explanation"]}}},
        "required": ["questions"],
    },
}


# ---------------------------------------------------------------- čítanie JSON s LaTeX
# LaTeX príkazy, ktoré modely často zapíšu s jednou spätnou lomkou ("\frac"
# by sa v JSON prečítalo ako form-feed + "rac", "\theta" ako tabulátor + "heta").
LATEX_COMMANDS = set("""
frac dfrac tfrac sqrt cdot cdots ldots dots times div pm mp approx neq ne leq le geq ge ll gg
equiv sim simeq propto infty partial nabla sum prod int iint iiint oint lim log ln exp sin cos
tan cot sec csc arcsin arccos arctan sinh cosh tanh max min det
alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi
omicron pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega
Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega
vec hat bar dot ddot tilde overline underline overrightarrow widehat boxed
mathrm mathbf mathit mathcal mathbb mathsf text textbf textit textrm operatorname
left right big Big bigg Bigg quad qquad
to rightarrow leftarrow Rightarrow Leftarrow leftrightarrow Leftrightarrow iff implies mapsto
circ degree angle perp parallel triangle in notin subset subseteq supset cup cap emptyset
forall exists neg land lor hbar ell prime displaystyle begin end cases matrix pmatrix bmatrix
over binom choose langle rangle vert Vert mid cdotp ohm Omega
""".split())

_HEX = set("0123456789abcdefABCDEF")


def fix_json_escapes(raw: str) -> str:
    """Opraví spätné lomky v JSON reťazcoch (LaTeX zapísaný s jednou lomkou)."""
    out: list[str] = []
    i, n = 0, len(raw)
    while i < n:
        ch = raw[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        nxt = raw[i + 1] if i + 1 < n else ""
        if nxt == "\\":  # už zdvojená
            out.append("\\\\")
            i += 2
            continue
        # celé slovo za lomkou (\frac, \nu, \text…)
        j = i + 1
        while j < n and raw[j].isalpha():
            j += 1
        word = raw[i + 1:j]
        if word and (word in LATEX_COMMANDS or (len(word) > 1 and word.isascii() and word[0] not in "bfnrtu")):
            out.append("\\\\" + word)
            i = j
            continue
        if nxt in '"/bfnrt':
            out.append("\\" + nxt)
            i += 2
            continue
        if nxt == "u" and i + 6 <= n and all(c in _HEX for c in raw[i + 2:i + 6]):
            out.append(raw[i:i + 6])
            i += 6
            continue
        # neplatná escape sekvencia (\, \% \{ \ …) → zdvoj lomku
        out.append("\\\\")
        i += 1
    return "".join(out)


def parse_json(raw: str) -> dict:
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match:
        raw = match.group(0)
    for candidate in (fix_json_escapes(raw), raw):
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    raise ValueError("AI nevrátila platný JSON")


# ---------------------------------------------------------------- kontrola a úprava odpovedí
def _str(v) -> str:
    return v.strip() if isinstance(v, str) else ("" if v is None else str(v).strip())


def _strs(v) -> list[str]:
    if isinstance(v, str):
        v = [v]
    return [s for s in (_str(x) for x in (v or [])) if s]


def _number(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r"-?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?", v.replace("\u2212", "-").replace(" ", ""))
        if m:
            return float(m.group(0).replace(",", "."))
    return None


def _indices(v, n: int) -> list[int]:
    if isinstance(v, (int, str)) and not isinstance(v, bool):
        v = [v]
    out = []
    for x in v or []:
        try:
            k = int(x)
        except (TypeError, ValueError):
            continue
        if 0 <= k < n and k not in out:
            out.append(k)
    return sorted(out)


def normalize_question(q: dict) -> dict | None:
    if not isinstance(q, dict):
        return None
    question = _str(q.get("question"))
    if not question:
        return None
    t = q.get("type")
    options = _strs(q.get("options"))
    correct = q.get("correct", q.get("answer"))
    if t not in QUESTION_TYPES:  # starší formát / chýbajúci typ
        if q.get("answer_value") is not None:
            t = "numeric"
        elif q.get("accepted"):
            t = "fill"
        elif q.get("model_answer") and not options:
            t = "open"
        else:
            t = "single"
    out = {"type": t, "question": question, "explanation": _str(q.get("explanation"))}

    if t == "truefalse":
        if isinstance(correct, bool):
            idx = [0 if correct else 1]
        elif isinstance(correct, str) and correct.lower() in ("pravda", "true", "áno"):
            idx = [0]
        elif isinstance(correct, str) and correct.lower() in ("nepravda", "false", "nie"):
            idx = [1]
        else:
            idx = _indices(correct, 2)
        if len(idx) != 1:
            return None
        out.update(options=["Pravda", "Nepravda"], correct=idx)
    elif t in ("single", "multi"):
        idx = _indices(correct, len(options))
        if len(options) < 2 or not idx:
            return None
        if t == "single" and len(idx) > 1:
            t = "multi"
        out.update(type=t, options=options, correct=idx)
    elif t == "fill":
        accepted = _strs(q.get("accepted") or q.get("answer"))
        if not accepted:
            return None
        out["accepted"] = accepted
    elif t == "numeric":
        value = _number(q.get("answer_value", q.get("answer")))
        if value is None:
            return None
        tol = _number(q.get("tolerance"))
        out.update(answer_value=value, unit=_str(q.get("unit")),
                   tolerance=tol if tol and 0 < tol < 0.5 else 0.02)
    elif t == "open":
        model_answer = _str(q.get("model_answer") or q.get("answer"))
        if not model_answer:
            return None
        out["model_answer"] = model_answer
    return out


def validate(mode: str, data: dict) -> dict:
    if mode == "summary":
        sections = [
            {"heading": _str(s.get("heading")), "points": _strs(s.get("points"))}
            for s in data.get("sections") or [] if isinstance(s, dict)
        ]
        return {
            "title": _str(data.get("title")) or "Zhrnutie",
            "sections": [s for s in sections if s["heading"] or s["points"]],
            "key_terms": [
                {"term": _str(t.get("term")), "definition": _str(t.get("definition"))}
                for t in data.get("key_terms") or [] if isinstance(t, dict) and _str(t.get("term"))
            ],
            "formulas": [
                {"name": _str(f.get("name")), "formula": _str(f.get("formula")).strip("$ "),
                 "meaning": _str(f.get("meaning"))}
                for f in data.get("formulas") or [] if isinstance(f, dict) and _str(f.get("formula"))
            ],
        }
    if mode == "flashcards":
        return {"title": _str(data.get("title"))[:80], "cards": [
            {"front": _str(c.get("front")), "back": _str(c.get("back"))}
            for c in data.get("cards") or []
            if isinstance(c, dict) and _str(c.get("front")) and _str(c.get("back"))
        ]}
    if mode == "quiz":
        qs = [normalize_question(q) for q in data.get("questions") or []]
        return {"title": _str(data.get("title"))[:80], "questions": [q for q in qs if q]}
    raise ValueError(f"Neznámy režim: {mode}")


def is_empty(mode: str, data: dict) -> bool:
    key = {"summary": "sections", "flashcards": "cards", "quiz": "questions"}[mode]
    return not data.get(key)
