# 📚 BubkovCloud – AI študijný parťák

Nahraj prednášku (PDF alebo text) a AI ti z nej za pár sekúnd pripraví:

- **📝 Zhrnutie** – štruktúrované body + kľúčové pojmy
- **🃏 Kartičky** – otočné kartičky otázka/odpoveď na aktívne učenie
- **✅ Test** – otázky s možnosťami, vyhodnotením a vysvetlením

Postavené na **Python + FastAPI** a **Claude API** (Anthropic). Frontend je čistý HTML/CSS/JS bez frameworku.

## Spustenie

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # a doplň ANTHROPIC_API_KEY
uvicorn app.main:app --reload
```

Otvor <http://localhost:8000>.

> Bez API kľúča beží appka v **demo režime** – namiesto AI vytvorí jednoduché
> doplňovačky priamo z textu. Hodí sa na vývoj a testy bez míňania kreditu.

## Testy

```bash
pytest
```

## Štruktúra

```
app/
  main.py        # FastAPI – endpointy /api/extract, /api/generate
  ai.py          # prompty, volanie Claude API, validácia JSON, demo režim
  static/        # frontend (index.html, style.css, app.js)
tests/           # pytest testy
```

## API

| Metóda | Cesta           | Popis                                              |
|--------|-----------------|----------------------------------------------------|
| GET    | `/api/health`   | stav + či beží demo režim                          |
| POST   | `/api/extract`  | nahraj `.pdf` / `.txt` / `.md` → vráti text        |
| POST   | `/api/generate` | `{text, mode: summary\|flashcards\|quiz, count}`   |

## Plán (roadmap)

- [x] MVP: PDF/text → zhrnutie, kartičky, test
- [ ] Ukladanie predmetov a materiálov (SQLite)
- [ ] Opakovanie s rozostupmi (spaced repetition – algoritmus SM-2)
- [ ] „Vysvetli mi to inak“ – chat nad materiálom
- [ ] OCR pre naskenované skriptá
- [ ] Prihlasovanie a zdieľanie balíčkov kartičiek so spolužiakmi
- [ ] Docker + nasadenie (Render / Fly.io) + GitHub Actions CI
