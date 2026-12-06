# 📚 BubkovCloud – AI študijný parťák

Nahraj prednášku (PDF alebo text) a AI ti z nej pripraví:

- **📝 Zhrnutie** – štruktúrované body + kľúčové pojmy
- **🃏 Kartičky** – otočné kartičky otázka/odpoveď na aktívne učenie
- **✅ Test** – otázky s možnosťami, vyhodnotením a vysvetlením

**AI beží priamo v tvojom počítači** – zadarmo, offline a bez API kľúča
(lokálny model cez [Ollama](https://ollama.com)). Voliteľne môžeš použiť
Claude API pre najvyššiu kvalitu.

Postavené na **Python + FastAPI**, lokálnom LLM (**Ollama**, Qwen 3.5 / Gemma 4)
a **Claude API**. Frontend je čistý HTML/CSS/JS bez frameworku, desktop
okno cez **pywebview**, balenie cez **PyInstaller**.

## 🤖 Režimy AI

| Režim | Cena | Internet | Kvalita | Čo treba |
|---|---|---|---|---|
| 🖥️ **Lokálna AI** (predvolená) | zadarmo | nie | dobrá | [Ollama](https://ollama.com/download) + model (stiahneš v appke jedným klikom) |
| ☁️ **Claude API** | platené | áno | najlepšia | API kľúč z console.anthropic.com |
| Demo | zadarmo | nie | len doplňovačky | nič |

Režim *Automaticky* použije lokálnu AI, ak je pripravená, inak Claude, inak demo.

**Odporúčané lokálne modely:**

| Model | Veľkosť | RAM | Poznámka |
|---|---|---|---|
| `qwen3.5:4b` | 3,4 GB | 8 GB | odporúčaný – kvalita aj rýchlosť |
| `qwen3.5:2b` | 2,7 GB | 4–8 GB | pre slabšie notebooky |
| `qwen3.5:9b` | 6,6 GB | 16 GB | lepšia slovenčina |
| `gemma4:12b` | 7,7 GB | 16 GB | veľmi dobrá v európskych jazykoch |

Lokálny model dostane vynútenú **JSON schému** (structured outputs), takže
výstup je vždy platný a appka ho vie zobraziť.

## 💻 Desktop appka (Windows / macOS)

Hotovú appku stiahneš v sekcii **Releases** tohto repozitára:

- **Windows:** `StudijnyPartak-Windows.zip` → rozbaľ → spusti `StudijnyPartak.exe`
  (pri hláške „Windows chránil váš počítač“ klikni *Ďalšie informácie → Spustiť aj tak*)
- **macOS:** `StudijnyPartak-macOS.zip` → rozbaľ → pravý klik na appku → *Otvoriť*

Pri prvom spustení sa otvorí ⚙️ Nastavenia: nainštaluj Ollamu, klikni
*Skontrolovať znova* a *Stiahnuť model*. Hotovo – odteraz funguje aj offline.
Nastavenia sa ukladajú iba v počítači (`~/.studijny-partak/config.json`).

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
  ai.py          # prompty, JSON schémy, výber AI (lokálna / Claude / demo)
  ollama.py      # lokálna AI – stav, zoznam a sťahovanie modelov, chat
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
| GET/POST | `/api/settings` | režim AI, model, API kľúč                     |
| POST   | `/api/ollama/pull` | stiahne lokálny model, priebeh ako NDJSON stream |

## Plán (roadmap)

- [x] MVP: PDF/text → zhrnutie, kartičky, test
- [ ] Ukladanie predmetov a materiálov (SQLite)
- [ ] Opakovanie s rozostupmi (spaced repetition – algoritmus SM-2)
- [ ] „Vysvetli mi to inak“ – chat nad materiálom
- [ ] OCR pre naskenované skriptá
- [ ] Prihlasovanie a zdieľanie balíčkov kartičiek so spolužiakmi
- [x] Desktop appka (.exe / .app) + GitHub Actions CI
- [x] Lokálna AI cez Ollamu – zadarmo a offline
- [ ] Podpísanie appky (bez varovania Windows/macOS)
