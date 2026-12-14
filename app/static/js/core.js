// Spoločné pomôcky: DOM, API, vzorce (KaTeX), stav appky

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

// text od AI / zo súboru nikdy nevkladáme ako HTML
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
  );

// localStorage nemusí byť dostupný (súkromný režim, niektoré webview)
const store = {
  get(key, fallback) {
    try {
      const v = localStorage.getItem(key);
      return v === null ? fallback : JSON.parse(v);
    } catch { return fallback; }
  },
  set(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* nevadí */ }
  },
};

async function api(path, { method, body, signal } = {}) {
  const res = await fetch(path, {
    method: method || (body ? "POST" : "GET"),
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  let data = null;
  try { data = await res.json(); } catch { /* prázdna odpoveď */ }
  if (!res.ok) {
    const d = data?.detail;
    throw new Error(
      typeof d === "string" ? d
        : Array.isArray(d) ? d.map((x) => x.msg).join(", ")
        : `Chyba servera (${res.status})`
    );
  }
  return data;
}

// ---------- vzorce
const MATH_OPTIONS = {
  delimiters: [
    { left: "$$", right: "$$", display: true },
    { left: "\\[", right: "\\]", display: true },
    { left: "\\(", right: "\\)", display: false },
    { left: "$", right: "$", display: false },
  ],
  throwOnError: false,
  ignoredTags: ["script", "noscript", "style", "textarea", "pre", "code", "option", "input", "select"],
};

function math(el) {
  if (el && window.renderMathInElement) {
    try { renderMathInElement(el, MATH_OPTIONS); } catch { /* zlý LaTeX nechá text */ }
  }
  return el;
}

// samostatný vzorec (napr. v tabuľke vzorcov)
function tex(formula, display = true) {
  if (!window.katex) return esc(formula);
  try {
    return katex.renderToString(formula, { throwOnError: false, displayMode: display });
  } catch { return esc(formula); }
}

// ---------- slovenčina
function plural(n, one, few, many) {
  if (n === 1) return one;
  if (n >= 2 && n <= 4) return few;
  return many;
}

function shuffle(arr) {  // Fisher–Yates: rovnomerné zamiešanie
  const a = arr.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

function fmtTime(sec) {
  sec = Math.max(0, Math.round(sec));
  const m = Math.floor(sec / 60), s = sec % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function fmtDate(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  const y = new Date(now); y.setDate(now.getDate() - 1);
  const time = d.toLocaleTimeString("sk", { hour: "2-digit", minute: "2-digit" });
  if (sameDay) return `dnes ${time}`;
  if (d.toDateString() === y.toDateString()) return `včera ${time}`;
  return d.toLocaleDateString("sk", { day: "numeric", month: "numeric" });
}

const TYPE_LABEL = {
  single: "ABC", multi: "Viac správnych", truefalse: "Pravda / nepravda",
  fill: "Doplňovačka", numeric: "Výpočet", open: "Otvorená otázka",
};
const MODE_LABEL = { quiz: "Test", flashcards: "Kartičky", summary: "Zhrnutie" };

// ---------- hodnotenie: E od 56 %, pod tým FX (neprešiel)
const PASS_PCT = 56;
const GRADES = [
  [92, "A", "výborne"], [83, "B", "veľmi dobre"], [74, "C", "dobre"],
  [65, "D", "uspokojivo"], [56, "E", "dostatočne"], [0, "FX", "nedostatočne"],
];
// percentá sa zaokrúhľujú nadol – 55,9 % je stále FX
const percentOf = (points, total) => (total ? Math.floor((100 * points) / total + 1e-9) : 0);
const gradeFor = (pct) => GRADES.find(([min]) => pct >= min);
const pointsToPass = (total) => Math.ceil((PASS_PCT * total) / 100 - 1e-9);

// náhľad strany nahratého PDF
const pageUrl = (materialId, page, w = 900) => `/api/materials/${materialId}/pages/${page}.png?w=${w}`;
const PROVIDER_LABEL = { gemini: "Gemini", groq: "Groq", claude: "Claude", ollama: "Lokálna AI", demo: "Demo" };

// ---------- stav a obrazovky
const App = {
  mode: "quiz",          // aktívna záložka pri vytváraní
  current: null,         // otvorený záznam: {id, title, text, result}
  settings: null,        // nastavenia AI zo servera
  sourceName: null,      // názov nahratého súboru
  material: null,        // nahraté PDF: {id, pages, images, image_pages, scanned}
  cleanup: null,         // upratovanie aktuálnej obrazovky (časovač, klávesy)
  leaveGuard: null,      // () => true, ak by odchod zahodil rozpracovaný test
};

function showView(name) {
  if (App.cleanup) { App.cleanup(); App.cleanup = null; }
  if (name === "create") document.title = "Študijný parťák";
  $("#view-create").hidden = name !== "create";
  $("#view-session").hidden = name !== "session";
  window.scrollTo({ top: 0 });
}

// ktoré strany patria ku ktorému dokumentu (pri spojených PDF)
const _partsCache = {};
async function materialParts(materialId) {
  if (!(materialId in _partsCache)) {
    try { _partsCache[materialId] = (await api(`/api/materials/${materialId}`)).parts || null; }
    catch { _partsCache[materialId] = null; }
  }
  return _partsCache[materialId];
}

// zväčšený náhľad strany PDF
function showPage(materialId, page) {
  const dlg = $("#page-view");
  dlg.dataset.page = page;
  $("#page-view-title").textContent = `Strana ${page}`;
  $("#page-view-img").src = pageUrl(materialId, page, 1400);
  $("#page-view-img").alt = `Strana ${page} z materiálu`;
  dlg.showModal();
  materialParts(materialId).then((parts) => {
    const p = parts?.find((x) => page >= x.start && page <= x.end);
    if (p && dlg.dataset.page === String(page)) {
      $("#page-view-title").textContent = `${p.filename}, strana ${page - p.start + 1}`;
    }
  });
}

function onKeys(handler) {
  const fn = (e) => {
    if (document.querySelector("dialog[open]")) return;
    if (e.target.closest?.("input, textarea, select") && e.key !== "Enter") return;
    // Enter/medzerník na zameranom tlačidle ho „klikne“ – skratka by akciu spustila druhýkrát
    if ((e.key === "Enter" || e.key === " ") && e.target.closest?.("button, a, summary")) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    handler(e);
  };
  document.addEventListener("keydown", fn);
  return () => document.removeEventListener("keydown", fn);
}
