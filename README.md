# 📚 BubkovCloud – AI študijný parťák

Nahraj prednášku (PDF alebo text) a AI ti z nej pripraví:

- **✅ Test podľa teba** – 6 typov otázok (ABC, viac správnych, pravda/nepravda,
  doplňovačka, výpočtový príklad, otvorená otázka), počet, obtiažnosť, počet
  možností, zameranie na tému; režim **učenie** (vyhodnotenie hneď) alebo
  **skúška** (s časovým limitom); prehľad chýb, **zopakovanie chybných otázok**, tlač
- **🎓 Hodnotenie** – na prechod treba **aspoň 56 %**: A od 92 %, B od 83 %, C od 74 %,
  D od 65 %, E od 56 %, pod tým FX (percentá sa zaokrúhľujú nadol)
- **🖼 Obrázky z PDF** – Gemini dostane celé PDF a číta aj grafy, schémy, tabuľky
  a naskenované strany; otázka k obrázku ho priamo zobrazí (vystrihnutý zo strany)
- **🛡 Proti halucináciám** – každá otázka má doslovnú citáciu zdroja, ktorú appka
  overí v materiáli (vymyslené otázky vyradí), výpočty prepočíta bezpečnou
  kalkulačkou a opraví chybnú aritmetiku AI, odstráni duplicitné možnosti
  a „všetky uvedené“, otázky formuluje bez „podľa textu…“
- **🤖 AI hodnotí otvorené otázky** – body 0 / 0,5 / 1, čo máš správne, čo chýba a chyby;
  v skúške ohodnotí všetky otvorené otázky naraz po odovzdaní; hodnotenie sa dá prepísať
- **🃏 Kartičky** – pojmy / vzorce / otázky, „viem – neviem“, opakovanie neznámych,
  ovládanie klávesnicou
- **📝 Zhrnutie** – od stručného po **ťahák na skúšku**, s tabuľkou všetkých vzorcov
- **∑ Vzorce** – matematika a fyzika sa zobrazujú ako skutočné vzorce (KaTeX,
  funguje offline); appka opraví aj LaTeX, ktorý AI pošle s chybnými lomkami
- **🗂 História** – každý test, kartičky aj zhrnutie sa uložia aj s výsledkami pokusov
  („Tvoje pokusy: 50 % → 66 % → 83 %“), dajú sa premenovať
- **📄 Formáty** – PDF, Word (.docx), PowerPoint (.pptx, aj poznámky prednášajúceho),
  TXT/MD (UTF-8 aj Windows-1250)

**Funguje zadarmo** – appka kombinuje viac bezplatných AI a keď jednej
dôjde limit, **sama prepne na ďalšiu**. Bez internetu použije lokálny model.

Postavené na **Python + FastAPI**, frontend v čistom HTML/CSS/JS, desktop
okno cez **pywebview**, balenie cez **PyInstaller**, CI cez **GitHub Actions**.

## 🤖 AI poskytovatelia

| | Cena | Kvalita | Limit zadarmo | Kľúč |
|---|---|---|---|---|
| ✨ **Google Gemini** (`gemini-3.8-flash` → `gemini-3.5-flash-lite`) | zadarmo | veľmi dobrá | denný limit | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| ⚡ **Groq** (`openai/gpt-oss-120b`) | zadarmo | dobrá, bleskovo rýchla | ~1 000 požiadaviek/deň, kratšie texty | [console.groq.com/keys](https://console.groq.com/keys) |
| ☁️ **Claude** (Haiku 5.5 / Sonnet 5.5) | platené | najlepšia | – | [console.anthropic.com](https://console.anthropic.com/settings/keys) |
| 🖥️ **Lokálna AI** ([Ollama](https://ollama.com)) | zadarmo, offline | slabšia, pomalšia | bez limitu | netreba |
| Demo | zadarmo | len doplňovačky | – | – |

**Režim „Automaticky“** skúša poradie **Gemini → Groq → Claude → lokálna AI → demo**
a použije prvého, ktorý má kľúč a odpovie. Poskytovateľ, ktorý zlyhá, sa na
10–15 minút presunie na koniec poradia (*circuit breaker*), takže ďalšie
požiadavky idú rovno k fungujúcemu. Gemini modely appka zisťuje automaticky
cez `GET /v1beta/models` a tlačidlo **Otestovať** v nastaveniach vypíše presnú
príčinu chyby (neplatný kľúč, nepodporovaný región, vypnuté API, limit). Keď Gemini minie denný limit
(HTTP 429), požiadavka ide automaticky ďalej – používateľ len uvidí, kto
odpoveď vytvoril. Kľúče sa ukladajú iba v počítači
(`~/.studijny-partak/config.json`, práva 600) alebo cez premenné
`GEMINI_API_KEY`, `GROQ_API_KEY`, `ANTHROPIC_API_KEY`.

**Bezplatný Groq** má limit 8 000 tokenov za minútu, do ktorého sa počíta vstup aj
maximálna dĺžka odpovede. Appka preto podľa typu výstupu vypočíta, koľko textu
sa zmestí (`groq_budget`), test obmedzí na 18 otázok a pri odmietnutí (HTTP 413)
to raz skúsi s kratším textom. Useknutú odpoveď ktorejkoľvek AI vie zachrániť
(ponechá všetky celé otázky).

Výstup je vždy JSON: lokálny model dostane vynútenú **JSON schému**
(structured outputs), Gemini `responseMimeType: application/json`, Groq
`response_format: json_object`. Odpoveď sa navyše validuje (napr. index
správnej odpovede v teste) a pri chybe sa skúsi ďalší poskytovateľ.

**Odporúčané lokálne modely:**

| Model | Veľkosť | RAM | Poznámka |
|---|---|---|---|
| `qwen3.5:4b` | 3,4 GB | 8 GB | odporúčaný – kvalita aj rýchlosť |
| `qwen3.5:2b` | 2,7 GB | 4–8 GB | pre slabšie notebooky |
| `qwen3.5:9b` | 6,6 GB | 16 GB | lepšia slovenčina |
| `gemma4:12b` | 7,7 GB | 16 GB | veľmi dobrá v európskych jazykoch |

## 💻 Desktop appka (Windows / macOS)

Hotovú appku stiahneš v sekcii **Releases** tohto repozitára:

- **Windows:** `StudijnyPartak-Windows.zip` → rozbaľ → spusti `StudijnyPartak.exe`
  (pri hláške „Windows chránil váš počítač“ klikni *Ďalšie informácie → Spustiť aj tak*)
- **macOS:** `StudijnyPartak-macOS.zip` → rozbaľ → pravý klik na appku → *Otvoriť*

Pri prvom spustení sa otvorí ⚙️ Nastavenia. Najrýchlejší štart: vytvor si
**bezplatný Gemini kľúč** (minúta práce) a vlož ho. Pre istotu pridaj aj
bezplatný **Groq** kľúč a prípadne **Ollamu** na prácu offline.

**Ako to funguje:** `desktop.py` spustí FastAPI server na pozadí (iba na `127.0.0.1`)
a zobrazí ho v natívnom okne cez [pywebview](https://pywebview.flowrl.com/).
PyInstaller to zbalí do jedného programu. Novú verziu vydáš takto:

```bash
git tag v1.2.0 && git push origin v1.2.0        # normálny release
git tag v1.2.0-beta && git push origin v1.2.0-beta   # pre-release (s pomlčkou)
```

Alebo cez web: **Releases → Draft a new release**, nový tag, *Target: main*.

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

70+ testov pokrýva generovanie, prepínanie AI, overovanie zdrojov, opravu LaTeX,
záchranu useknutých odpovedí, prepočet výpočtov, PDF/Word/PowerPoint, históriu
aj hodnotenie. Spracovanie odpovedí AI bolo navyše preverené fuzz testom
(desaťtisíce náhodne pokazených odpovedí bez jediného pádu).

## Štruktúra

```
app/
  main.py        # FastAPI – endpointy /api/extract, /api/generate
  ai.py          # poradie AI, automatické prepínanie, circuit breaker
  prompts.py     # zadania pre AI, typy otázok, JSON schémy, oprava LaTeX, kontrola odpovedí
  library.py     # história testov a pokusov
  materials.py   # nahraté PDF: strany, obrázky, skeny, náhľady (pdfium)
  documents.py   # Word, PowerPoint, TXT v správnom kódovaní
  tutor.py       # AI hodnotenie otvorených otázok
  cloud.py       # Gemini, Groq, Claude
  ollama.py      # lokálna AI – stav, zoznam a sťahovanie modelov, chat
  config.py      # uloženie API kľúča
  static/        # frontend: index.html, style.css, js/ (moduly), vendor/ (KaTeX, písma)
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
| GET/POST | `/api/settings` | režim AI, poradie, kľúče, modely              |
| POST   | `/api/settings/test` | skúšobná požiadavka, vráti presnú chybu      |
| GET/DELETE/PATCH | `/api/library[/{id}]` | história                          |
| POST   | `/api/library/{id}/attempt` | uloží výsledok pokusu               |
| POST   | `/api/grade` | AI ohodnotí odpovede na otvorené otázky              |
| GET    | `/api/materials/{id}` | údaje o nahratom PDF                     |
| GET    | `/api/materials/{id}/pages/{n}.png` | náhľad strany (`?crop=1` = len obrázok) |
| POST   | `/api/ollama/pull` | stiahne lokálny model, priebeh ako NDJSON stream |

## Plán (roadmap)

- [x] MVP: PDF/text → zhrnutie, kartičky, test
- [ ] Ukladanie predmetov a materiálov (SQLite)
- [ ] Opakovanie s rozostupmi (spaced repetition – algoritmus SM-2)
- [x] Hodnotenie otvorených otázok pomocou AI
- [ ] Chat nad materiálom („Vysvetli mi to“)
- [ ] „Vysvetli mi to inak“ – chat nad materiálom
- [ ] OCR pre naskenované skriptá
- [ ] Prihlasovanie a zdieľanie balíčkov kartičiek so spolužiakmi
- [x] Desktop appka (.exe / .app) + GitHub Actions CI
- [x] Lokálna AI cez Ollamu – zadarmo a offline
- [x] Viac bezplatných AI (Gemini, Groq) s automatickým prepínaním
- [x] Nastaviteľné testy (6 typov otázok), režim skúšky, známky, história
- [x] Vzorce cez KaTeX
- [x] Obrázky a skeny z PDF (Gemini), overovanie zdrojov, prepočet výpočtov
- [ ] Podpísanie appky (bez varovania Windows/macOS)
