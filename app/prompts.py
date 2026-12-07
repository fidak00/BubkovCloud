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

Ochrana proti halucináciám (vymysleným faktom):
  1. zadanie: len z materiálu, radšej menej otázok než vymyslené, nízka teplota
  2. každá otázka nesie doslovnú citáciu zdroja ("source") → appka ju
     overí v materiáli; otázky, ktorých zdroj v materiáli nie je, vyradí
  3. výpočtové príklady nesú výraz "calc" → appka ho prepočíta a
     výsledok AI opraví, ak sa pomýlila v aritmetike
  4. kontrola možností (duplicity, neplatné indexy, „všetky uvedené“…)
"""

from __future__ import annotations

import ast
import json
import math
import operator
import re
import unicodedata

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
    "easy": "ľahká – overenie základných pojmov, definícií a faktov",
    "medium": "stredná – pochopenie súvislostí a použitie poznatkov",
    "hard": "ťažká – ako na náročnej skúške: aplikácia, analýza, viac krokov, porovnania",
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
    "detailed": "podrobné – 6 až 10 sekcií, vysvetlenia aj príklady z materiálu",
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
    "Si skúsený vysokoškolský pedagóg, ktorý pripravuje študentov na skúšky. "
    "Pracuješ VÝHRADNE s materiálom, ktorý dostaneš (text alebo PDF aj s obrázkami). "
    "Každý fakt, číslo, meno, definícia aj vzorec v tvojej odpovedi musí vyplývať z materiálu – "
    "nič si nevymýšľaj a nedopĺňaj z vlastných vedomostí. Keď materiál na požadovaný počet "
    "nestačí, vytvor menej položiek: radšej menej, ale správne. "
    "Odpovedaj v jazyku materiálu (najčastejšie slovenčina), spisovne a gramaticky správne. "
    "Matematiku, vzorce, veličiny a jednotky píš v LaTeX: v texte $...$, samostatný vzorec $$...$$ "
    "(napr. $F = m \\cdot a$, $$E_k = \\frac{1}{2} m v^2$$, $9{,}81\\ \\mathrm{m/s^2}$). "
    "Vždy vráť IBA platný JSON bez ďalšieho textu a bez markdownu. "
    "V JSON reťazcoch musí byť KAŽDÁ spätná lomka zdvojená (\\\\frac, \\\\sqrt, \\\\Delta)."
)

_QUESTION_STYLE = (
    "Štýl otázok: formuluj ich ako skúšajúci na skúške – každá je zrozumiteľná sama osebe. "
    "NIKDY nepíš „podľa textu“, „podľa materiálu“, „podľa poskytnutého textu“, „v texte sa uvádza“, "
    "„podľa autora“ ani podobné odkazy na podklady. Netýkaj sa formy materiálu (strany, kapitoly, "
    "obrázky) okrem prípadu, keď sa otázka priamo pýta na graf alebo schému. "
    "Každá otázka má jedinú jednoznačnú správnu odpoveď. Otázky sa neopakujú a pokrývajú rôzne "
    "časti materiálu. Nesprávne možnosti sú vierohodné (typické omyly), podobne dlhé ako správna, "
    "bez možností „všetky uvedené“ / „žiadna z uvedených“. Správna odpoveď nesmie byť "
    "systematicky najdlhšia ani vždy na rovnakom mieste."
)

_TYPE_RULES = {
    "single": 'type "single": "options" = presne {choices} možností, "correct" = [index jedinej správnej].',
    "multi": 'type "multi": "options" = {choices} až {choices_plus} možností, "correct" = indexy VŠETKÝCH '
             "správnych (aspoň 2, nie všetky).",
    "truefalse": 'type "truefalse": "question" je jednoznačné tvrdenie, "options" = ["Pravda", "Nepravda"], '
                 '"correct" = [0] ak je pravdivé, [1] ak nepravdivé. Približne polovica nepravdivých – '
                 "nepravdivé tvrdenie vznikne zmenou jedného podstatného detailu.",
    "fill": 'type "fill": "question" je veta, kde chýbajúci výraz nahradí ___ , '
            '"accepted" = zoznam prijateľných odpovedí (tvary slova, synonymá, skratky, zápisy).',
    "numeric": 'type "numeric": výpočtový príklad s konkrétnymi číslami, riešiteľný vzorcami z materiálu. '
               '"answer_value" = číselný výsledok (číslo), "unit" = jednotka výsledku (môže byť prázdna), '
               '"calc" = výraz v syntaxi Pythonu, ktorý z čísel zo zadania vypočíta answer_value '
               "(len čísla, + - * / **, sqrt, sin, cos, tan, log, ln, exp, pi; uhly v radiánoch alebo "
               "radians(x)), napr. \"0.5 * 2 * 3**2\"; "
               '"explanation" = riešenie krok za krokom so vzorcami v LaTeX.',
    "open": 'type "open": otázka na vysvetlenie, porovnanie alebo zdôvodnenie, "model_answer" = vzorová '
            "odpoveď (2–5 viet), ktorú by skúšajúci uznal za plný počet bodov.",
}

_SOURCE_RULE = (
    '"source" = DOSLOVNÁ citácia (jedna veta alebo jej časť, 30–200 znakov) z materiálu, z ktorej '
    "správna odpoveď vyplýva – skopíruj ju presne tak, ako je v materiáli, bez úprav a bez vzorcov. "
    "Ak odpoveď vyplýva len z obrázka alebo grafu, nechaj \"source\" prázdne a nastav \"figure\": true."
)
_PAGE_RULE = ('"page" = číslo strany PDF, z ktorej otázka vychádza (v texte sú strany označené '
              '[strana N]); "figure": true, ak otázka potrebuje obrázok, graf alebo schému z tej strany.')


def build_task(mode: str, o: dict, pdf: bool = False, pages: bool | None = None) -> str:
    """pdf = Gemini dostane celé PDF; pages = materiál má čísla strán (PDF)."""
    pages = pdf if pages is None else pages
    focus = f"\nZameraj sa najmä na: {o['focus']}." if o.get("focus") else ""
    pdf_note = (
        "\nMateriál je PDF: čítaj aj obrázky, grafy, schémy a tabuľky – aj z nich tvor otázky."
        if pdf else ""
    )
    if mode == "summary":
        formulas = (
            '\n"formulas" = všetky dôležité vzorce z materiálu: "name" (čo počíta), '
            '"formula" (LaTeX BEZ $), "meaning" (význam veličín a ich jednotky). Ak žiadne nie sú, prázdny zoznam.'
            if o["formulas"] else '\n"formulas" nechaj prázdny zoznam.'
        )
        return (
            f"Vytvor zhrnutie na učenie. Rozsah: {SUMMARY_LENGTHS[o['length']]}.{focus}{pdf_note}\n"
            "Body sú stručné vety s konkrétnym obsahom (definície, fakty, súvislosti), nie všeobecné frázy. "
            "Nepíš „text hovorí o…“ – píš rovno fakty.\n"
            'Vráť JSON: {"title": str, "sections": [{"heading": str, "points": [str]}], '
            '"key_terms": [{"term": str, "definition": str}], '
            '"formulas": [{"name": str, "formula": str, "meaning": str}]}'
            + formulas
        )
    if mode == "flashcards":
        return (
            f"Vytvor {o['count']} kartičiek na učenie (aktívne vybavovanie). "
            f"Druh: {CARD_KINDS[o['kind']]}.{focus}{pdf_note}\n"
            "Predná strana je krátka konkrétna otázka alebo pojem, zadná strana stručná a presná odpoveď. "
            "Bez odkazov typu „podľa textu“.\n"
            '"title" = krátky výstižný názov témy (najviac 6 slov).\n'
            'Vráť JSON: {"title": str, "cards": [{"front": str, "back": str}]}'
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
        f"Vytvor test s {o['count']} otázkami, ako by mohli byť na skúške.\n"
        f"Obtiažnosť: {DIFFICULTIES[o['difficulty']]}.\n{spread}{focus}{numeric_note}{pdf_note}\n"
        f"{_QUESTION_STYLE}\n"
        f"Pravidlá pre typy:\n{rules}\n"
        'Každá otázka má "type", "question", "explanation" (stručne prečo je odpoveď správna, pri '
        f'výpočtoch postup) a "source".\n{_SOURCE_RULE}\n'
        + (_PAGE_RULE + "\n" if pages else "")
        + '"title" = krátky výstižný názov témy (najviac 6 slov).\n'
        'Vráť JSON: {"title": str, "questions": [{"type": str, "question": str, "options": [str], '
        '"correct": [int], "accepted": [str], "answer_value": number, "unit": str, "calc": str, '
        '"model_answer": str, "explanation": str, "source": str'
        + (', "page": int, "figure": bool' if pages else "")
        + "}]} – polia, ktoré pre daný typ nedávajú zmysel, vynechaj."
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
                "calc": _S,
                "model_answer": _S,
                "explanation": _S,
                "source": _S,
                "page": {"type": "integer"},
                "figure": {"type": "boolean"},
            },
            "required": ["type", "question", "explanation", "source"]}}},
        "required": ["questions"],
    },
}


# ---------------------------------------------------------------- výber textu pre limitovaných poskytovateľov
def fit_text(text: str, limit: int, focus: str = "") -> str:
    """Skráti dlhý materiál tak, aby pokryl celý dokument (nie len začiatok).

    Odseky so slovami zo „Zameraj sa na“ majú prednosť, zvyšok sa vyberie
    rovnomerne zo začiatku, stredu aj konca.
    """
    if len(text) <= limit:
        return text
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=[A-ZÁČĎÉÍĽĹŇÓÔŔŠŤÚÝŽ0-9])", text) if p.strip()]
    if len(paras) < 4:  # bez odsekov → rovnomerné bloky
        n = 6
        block = limit // n - 20
        step = len(text) // n
        return "\n[…]\n".join(text[i * step: i * step + block] for i in range(n))

    words = {w for w in re.findall(r"\w{4,}", focus.lower())} if focus else set()
    chosen: set[int] = set()
    budget = limit
    if words:  # najprv odseky k téme
        scored = sorted(range(len(paras)),
                        key=lambda i: -sum(w in paras[i].lower() for w in words))
        for i in scored:
            if not any(w in paras[i].lower() for w in words) or budget < len(paras[i]) * 0.5:
                break
            chosen.add(i)
            budget -= len(paras[i]) + 1
    # potom rovnomerne z celého dokumentu: k odsekov od prvého po posledný
    rest = [i for i in range(len(paras)) if i not in chosen]
    if rest:
        avg = sum(len(paras[i]) + 7 for i in rest) / len(rest)  # +7 = oddeľovač „[…]“
        k = max(1, min(len(rest), int(budget // avg)))
        picks = ([rest[round(j * (len(rest) - 1) / (k - 1))] for j in range(k)] if k > 1 else [rest[0]])
        for i in picks:
            if i not in chosen and len(paras[i]) + 1 <= budget:
                chosen.add(i)
                budget -= len(paras[i]) + 1
    for i in rest:  # zvyšné miesto dopln
        if i not in chosen and len(paras[i]) + 1 <= budget:
            chosen.add(i)
            budget -= len(paras[i]) + 1
    out, prev = [], -2
    for i in sorted(chosen):
        if prev >= 0 and i != prev + 1:
            out.append("[…]")
        out.append(paras[i])
        prev = i
    return "\n".join(out)[:limit]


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
        out.append("\\\\")  # neplatná escape sekvencia (\, \% \{ …) → zdvoj lomku
        i += 1
    return "".join(out)


def salvage_json(raw: str) -> str | None:
    """Useknutá odpoveď (limit dĺžky) → ponechá všetky celé položky zoznamu a JSON uzavrie."""
    stack: list[str] = []
    in_str = esc = False
    last_ok: tuple[int, list[str]] | None = None
    for i, ch in enumerate(raw):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack:
                break
            stack.pop()
            if ch == "}" and stack and stack[-1] == "[":  # skončil celý prvok zoznamu
                last_ok = (i, list(stack))
    if not last_ok or not stack:
        return None
    i, open_ = last_ok
    return raw[: i + 1] + "".join("}" if c == "{" else "]" for c in reversed(open_))


def parse_json(raw: str) -> dict:
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    start = raw.find("{")
    if start > 0:
        raw = raw[start:]
    end = raw.rfind("}")
    candidates = []
    for base in (raw[: end + 1] if end >= 0 else raw, raw):
        fixed = fix_json_escapes(base)
        candidates += [fixed, base]
    salvaged = salvage_json(fix_json_escapes(raw))
    if salvaged:
        candidates.append(salvaged)
    for candidate in candidates:
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    raise ValueError("AI nevrátila platný JSON")


# ---------------------------------------------------------------- bezpečný výpočet (overenie príkladov)
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod}
_UN = {ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUN = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin,
        "acos": math.acos, "atan": math.atan, "log": math.log, "ln": math.log, "log10": math.log10,
        "log2": math.log2, "exp": math.exp, "abs": abs, "radians": math.radians,
        "degrees": math.degrees, "round": round, "min": min, "max": max}
_CONST = {"pi": math.pi, "e": math.e}


def safe_eval(expr: str) -> float | None:
    """Vypočíta jednoduchý matematický výraz bez spúšťania ľubovoľného kódu."""
    if not isinstance(expr, str) or not expr.strip() or len(expr) > 300:
        return None
    expr = expr.replace("^", "**").replace("×", "*").replace("·", "*").replace("÷", "/").replace(",", ".")
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        return None

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e12):
                raise ValueError("príliš veľká mocnina")
            return _BIN[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UN:
            return _UN[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUN \
                and not node.keywords and 0 < len(node.args) <= 3:
            return float(_FUN[node.func.id](*[ev(a) for a in node.args]))
        if isinstance(node, ast.Name) and node.id in _CONST:
            return _CONST[node.id]
        raise ValueError("nepovolený výraz")

    try:
        value = ev(tree)
    except (ValueError, ZeroDivisionError, OverflowError, TypeError):
        return None
    return value if math.isfinite(value) else None


# ---------------------------------------------------------------- kontrola a úprava odpovedí
def _str(v) -> str:
    """Text z hodnoty od AI; zoznamy, slovníky a pod. → prázdny reťazec."""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, bool) or v is None:
        return ""
    if isinstance(v, (int, float)) and math.isfinite(v):
        return str(v)
    return ""


def _list(v) -> list:
    return v if isinstance(v, list) else []


def _strs(v) -> list[str]:
    if isinstance(v, str):
        v = [v]
    return [s for s in (_str(x) for x in _list(v)) if s]


def _number(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, str):
        m = re.search(r"-?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?", v.replace("\u2212", "-").replace(" ", ""))
        if m:
            return float(m.group(0).replace(",", "."))
    return None


def _indices(v, n: int) -> list[int]:
    if isinstance(v, (int, str)) and not isinstance(v, bool):
        v = [v]
    out = []
    for x in _list(v):
        try:
            k = int(x)
        except (TypeError, ValueError):
            continue
        if 0 <= k < n and k not in out:
            out.append(k)
    return sorted(out)


_META_RE = re.compile(
    r"^\s*(?:podľa|na základe|v zmysle|vzhľadom na|s ohľadom na)\s+"
    r"(?:poskytnutého|uvedeného|daného|tohto|vyššie uvedeného|predloženého)?\s*"
    r"(?:textu|materiálu|dokumentu|prednášky|úryvku|zdroja|podkladov|skrípt)\s*[,:]?\s*",
    re.IGNORECASE)
_META_INLINE_RE = re.compile(
    r",?\s*(?:podľa|ako uvádza|ako sa uvádza v)\s+(?:poskytnutého|uvedeného|daného)?\s*"
    r"(?:textu|materiálu|dokumentu|prednášky)\s*,?", re.IGNORECASE)
_BAD_OPTION_RE = re.compile(
    r"^(?:všetky|žiadna|žiadne|obe|ani jedna)\b.{0,25}\b(?:uveden|vyššie|možnost|odpoved)", re.IGNORECASE)


def clean_question(text: str) -> str:
    """Odstráni „podľa poskytnutého textu…“ a podobné odkazy na podklady."""
    t = _META_RE.sub("", text)
    t = _META_INLINE_RE.sub(" ", t).strip()
    t = re.sub(r"\s{2,}", " ", t).replace(" ?", "?").replace(" ,", ",")
    return (t[0].upper() + t[1:]) if t else text


def _dedupe(options: list[str], correct: list[int]) -> tuple[list[str], list[int]] | None:
    """Zlúči rovnaké možnosti; ak je tá istá odpoveď raz správna a raz nie, otázka je chybná."""
    first: dict[str, bool] = {}
    new_opts, new_correct = [], []
    for i, opt in enumerate(options):
        key = re.sub(r"\W+", "", opt.lower())
        ok = i in correct
        if key in first:
            if first[key] != ok:
                return None
            continue
        first[key] = ok
        if ok:
            new_correct.append(len(new_opts))
        new_opts.append(opt)
    return new_opts, new_correct


def normalize_question(q: dict) -> dict | None:
    if not isinstance(q, dict):
        return None
    question = clean_question(_str(q.get("question")))
    if not question:
        return None
    t = q.get("type") if isinstance(q.get("type"), str) else None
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
    source = _str(q.get("source"))
    if source:
        out["source"] = source[:400]
    page = _number(q.get("page"))
    if page and 1 <= page <= 5000:
        out["page"] = int(page)
    if q.get("figure") is True:
        out["figure"] = True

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
        deduped = _dedupe(options, idx)
        if not deduped or len(deduped[0]) < 2:
            return None
        options, idx = deduped
        # „všetky / žiadna z uvedených“ len ak nie je správnou odpoveďou
        keep = [i for i, o in enumerate(options) if not _BAD_OPTION_RE.match(o) or i in idx]
        if len(keep) >= 2 and len(keep) != len(options):
            idx = [keep.index(i) for i in idx]
            options = [options[i] for i in keep]
        if t == "single" and len(idx) > 1:
            t = "multi"
        if t == "multi" and len(idx) == len(options):
            return None  # všetko správne = nezmyselná otázka
        out.update(type=t, options=options, correct=idx)
    elif t == "fill":
        accepted = _strs(q.get("accepted") or q.get("answer"))
        if not accepted:
            return None
        if "___" not in question and "…" not in question:
            out["question"] = question.rstrip(".?") + ": ___"
        out["accepted"] = list(dict.fromkeys(accepted))
    elif t == "numeric":
        value = _number(q.get("answer_value", q.get("answer")))
        calc = safe_eval(_str(q.get("calc")))
        if value is None and calc is None:
            return None
        tol = _number(q.get("tolerance"))
        tol = tol if tol and 0 < tol < 0.5 else 0.02
        if calc is not None:
            if value is not None and abs(calc - value) > max(abs(calc) * tol, 1e-9):
                out["corrected"] = True  # AI sa pomýlila v aritmetike → platí prepočet
            value = calc
            out["verified"] = True
        out.update(answer_value=value, unit=_str(q.get("unit")), tolerance=tol)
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
            for s in _list(data.get("sections")) if isinstance(s, dict)
        ]
        return {
            "title": _str(data.get("title")) or "Zhrnutie",
            "sections": [s for s in sections if s["heading"] or s["points"]],
            "key_terms": [
                {"term": _str(t.get("term")), "definition": _str(t.get("definition"))}
                for t in _list(data.get("key_terms")) if isinstance(t, dict) and _str(t.get("term"))
            ],
            "formulas": [
                {"name": _str(f.get("name")), "formula": _str(f.get("formula")).strip("$ "),
                 "meaning": _str(f.get("meaning"))}
                for f in _list(data.get("formulas")) if isinstance(f, dict) and _str(f.get("formula"))
            ],
        }
    if mode == "flashcards":
        cards, seen = [], set()
        for c in _list(data.get("cards")):
            if not isinstance(c, dict):
                continue
            front, back = clean_question(_str(c.get("front"))), _str(c.get("back"))
            key = re.sub(r"\W+", "", front.lower())
            if front and back and key not in seen:
                seen.add(key)
                cards.append({"front": front, "back": back})
        return {"title": _str(data.get("title"))[:80], "cards": cards}
    if mode == "quiz":
        qs, seen = [], set()
        for raw in _list(data.get("questions")):
            q = normalize_question(raw)
            if not q:
                continue
            key = re.sub(r"\W+", "", q["question"].lower())
            if key in seen:  # rovnaká otázka dvakrát
                continue
            seen.add(key)
            qs.append(q)
        return {"title": _str(data.get("title"))[:80], "questions": qs}
    raise ValueError(f"Neznámy režim: {mode}")


# ---------------------------------------------------------------- overenie zdrojov (grounding)
def _norm_text(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"-\s*\n\s*", "", s)          # rozdelené slová na konci riadku v PDF
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _trigrams(words: list[str]) -> set[tuple[str, str, str]]:
    return {tuple(words[i:i + 3]) for i in range(len(words) - 2)}


class Grounding:
    """Overuje, či citácie od AI naozaj pochádzajú z materiálu."""

    def __init__(self, material: str):
        self.words = _norm_text(material).split()
        self.joined = " ".join(self.words)
        self.grams = _trigrams(self.words)
        self.vocab = set(self.words)
        # sken / skoro bez textu → nedá sa overovať
        self.usable = len(self.words) >= 80

    def score(self, quote: str) -> float | None:
        """0–1: aká časť citácie sa nachádza v materiáli (None = nedá sa posúdiť)."""
        if not self.usable:
            return None
        words = _norm_text(quote).split()
        if len(words) < 4:
            return None
        if " ".join(words) in self.joined:
            return 1.0
        grams = _trigrams(words)
        hit = sum(g in self.grams for g in grams) / max(1, len(grams))
        vocab = sum(w in self.vocab for w in words) / len(words)
        return round(max(hit, 0.85 * vocab if hit > 0.15 else hit), 2)


GROUNDED_MIN = 0.5   # citácia aspoň z polovice zodpovedá materiálu
DROP_BELOW = 0.25    # takmer nič z citácie v materiáli nie je → otázka je pravdepodobne vymyslená


def verify(mode: str, data: dict, material: str) -> dict:
    """Overí citácie zdrojov; zjavne vymyslené otázky vyradí, neoverené označí."""
    if mode != "quiz":
        return data
    g = Grounding(material)
    if not g.usable:
        data["grounding"] = {"checked": False}
        return data
    kept, dropped, unverified = [], 0, 0
    for q in data["questions"]:
        score = g.score(q.get("source", "")) if q.get("source") else None
        if score is None:
            if not q.get("figure"):
                q["unverified"] = True
                unverified += 1
            kept.append(q)
        elif score < DROP_BELOW:
            q["unverified"] = True
            q["_drop"] = True
            kept.append(q)
        else:
            if score < GROUNDED_MIN:
                q["unverified"] = True
                unverified += 1
            kept.append(q)
    to_drop = [q for q in kept if q.get("_drop")]
    # vyraď len vtedy, ak ostane aspoň 60 % otázok – inak radšej označ
    if to_drop and len(kept) - len(to_drop) >= max(3, 0.6 * len(kept)):
        kept = [q for q in kept if not q.get("_drop")]
        dropped = len(to_drop)
    else:
        unverified += len(to_drop)
    for q in kept:
        q.pop("_drop", None)
    data["questions"] = kept
    data["grounding"] = {"checked": True, "dropped": dropped, "unverified": unverified}
    return data


def is_empty(mode: str, data: dict) -> bool:
    key = {"summary": "sections", "flashcards": "cards", "quiz": "questions"}[mode]
    return not data.get(key)
