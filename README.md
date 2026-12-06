# 📚 BubkovCloud – AI študijný parťák

Nahraj prednášku (PDF alebo text) a AI ti z nej za pár sekúnd pripraví:

- **📝 Zhrnutie** – štruktúrované body + kľúčové pojmy
- **🃏 Kartičky** – otočné kartičky otázka/odpoveď na aktívne učenie
- **✅ Test** – otázky s možnosťami, vyhodnotením a vysvetlením

Postavené na **Python + FastAPI** a **Claude API** (Anthropic). Frontend je čistý HTML/CSS/JS bez frameworku.

## 💻 Desktop appka (Windows / macOS)

Hotovú appku stiahneš v sekcii **Releases** tohto repozitára:

- **Windows:** `StudijnyPartak-Windows.zip` → rozbaľ → spusti `StudijnyPartak.exe`
  (pri hláške „Windows chránil váš počítač“ klikni *Ďalšie informácie → Spustiť aj tak*)
- **macOS:** `StudijnyPartak-macOS.zip` → rozbaľ → pravý klik na appku → *Otvoriť*

Pri prvom spustení zadaj v ⚙️ svoj Anthropic API kľúč – uloží sa iba v počítači
(`~/.studijny-partak/config.json`).

**Ako to funguje:** `desktop.py` spustí FastAPI server na pozadí (iba na `127.0.0.1`)
a zobrazí ho v natívnom okne cez [pywebview](https://pywebview.flowrl.com/).
PyInstaller to zbalí do jedného programu. Novú verziu vydáš takto:

```bash
git tag v0.2.0 && git push origin v0.2.0
```

GitHub Actions spustí testy, zostaví `.exe` aj `.app` a vytvorí Release.
Bez vydania stačí napísať `[build]` do správy commitu – hotové súbory nájdeš v záložke **Actions** → beh → **Artifacts**.

Zostavenie u seba: `pip install -r requirements.txt -r requirements-desktop.txt && python build.py`

## Spustenie ako web (vývoj)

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
  config.py      # uloženie API kľúča
  static/        # frontend (index.html, style.css, app.js)
desktop.py       # desktop spúšťač (pywebview)
build.py         # zostavenie cez PyInstaller
.github/workflows/build.yml  # CI: testy + .exe/.app + Release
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
- [x] Desktop appka (.exe / .app) + GitHub Actions CI
- [ ] Podpísanie appky (bez varovania Windows/macOS)
