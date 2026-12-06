const $ = (s) => document.querySelector(s);
const textEl = $("#text");
const resultCard = $("#result-card");
const resultEl = $("#result");

// escape HTML – text od AI / zo súboru nikdy nevkladáme ako HTML
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
  );

// ---------- nastavenia (API kľúč)
const dlg = $("#settings");

function applySettings(s) {
  $("#demo-badge").classList.toggle("hidden", s.has_key);
  $("#key-status").textContent = s.has_key
    ? `✔ Kľúč je nastavený (${s.key}). AI je zapnutá.`
    : "Kľúč nie je nastavený – appka beží v demo režime.";
}

async function loadSettings() {
  const s = await (await fetch("/api/settings")).json();
  applySettings(s);
  return s;
}

async function saveKey(key) {
  $("#settings-error").hidden = true;
  const res = await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ api_key: key }),
  });
  const data = await res.json();
  if (!res.ok) {
    $("#settings-error").textContent = data.detail || "Nepodarilo sa uložiť.";
    $("#settings-error").hidden = false;
    return false;
  }
  applySettings(data);
  $("#api-key").value = "";
  return true;
}

$("#open-settings").onclick = () => { loadSettings(); dlg.showModal(); };
$("#close-settings").onclick = () => dlg.close();
$("#remove-key").onclick = () => saveKey("");
$("#settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (await saveKey($("#api-key").value)) dlg.close();
});

// pri prvom spustení bez kľúča rovno ukáž nastavenia
loadSettings().then((s) => {
  try {
    if (!s.has_key && !localStorage.getItem("settingsShown")) {
      localStorage.setItem("settingsShown", "1");
      dlg.showModal();
    }
  } catch { /* localStorage nemusí byť dostupný */ }
});

// ---------- nahrávanie súboru
const drop = $("#drop");
$("#file").addEventListener("change", (e) => upload(e.target.files[0]));
["dragover", "dragenter"].forEach((ev) =>
  drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); })
);
["dragleave", "drop"].forEach((ev) =>
  drop.addEventListener(ev, () => drop.classList.remove("over"))
);
drop.addEventListener("drop", (e) => {
  e.preventDefault();
  if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]);
});

async function upload(file) {
  if (!file) return;
  $("#info").textContent = `Načítavam ${file.name}…`;
  const fd = new FormData();
  fd.append("file", file);
  try {
    const res = await fetch("/api/extract", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Chyba pri čítaní súboru");
    textEl.value = data.text;
    $("#info").textContent =
      `✔ ${data.filename}` +
      (data.pages ? ` · ${data.pages} strán` : "") +
      ` · ${data.chars.toLocaleString("sk")} znakov` +
      (data.truncated ? " · (príliš dlhé, použije sa začiatok)" : "");
  } catch (err) {
    $("#info").textContent = "✖ " + err.message;
  }
}

// ---------- generovanie
document.querySelectorAll("[data-mode]").forEach((btn) =>
  btn.addEventListener("click", () => generate(btn.dataset.mode))
);

async function generate(mode) {
  const text = textEl.value.trim();
  resultCard.hidden = false;
  $("#error").hidden = true;
  resultEl.innerHTML = "";
  if (text.length < 50) {
    showError("Najprv nahraj súbor alebo vlož aspoň pár viet textu.");
    return;
  }
  const buttons = document.querySelectorAll("[data-mode]");
  buttons.forEach((b) => (b.disabled = true));
  $("#loading").hidden = false;
  try {
    const res = await fetch("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, mode, count: Number($("#count").value) || 10 }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Chyba servera");
    ({ summary: renderSummary, flashcards: renderFlashcards, quiz: renderQuiz })[mode](data);
    resultCard.scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    showError(err.message);
  } finally {
    $("#loading").hidden = true;
    buttons.forEach((b) => (b.disabled = false));
  }
}

function showError(msg) {
  $("#error").textContent = msg;
  $("#error").hidden = false;
}

// ---------- zhrnutie
function renderSummary(d) {
  let html = `<div class="summary"><h2>${esc(d.title || "Zhrnutie")}</h2>`;
  for (const s of d.sections || []) {
    html += `<h3>${esc(s.heading)}</h3><ul>${(s.points || [])
      .map((p) => `<li>${esc(p)}</li>`).join("")}</ul>`;
  }
  if (d.key_terms?.length) {
    html += `<h3>Kľúčové pojmy</h3><dl class="terms">${d.key_terms
      .map((t) => `<dt>${esc(t.term)}</dt><dd>${esc(t.definition)}</dd>`).join("")}</dl>`;
  }
  resultEl.innerHTML = html + "</div>";
}

// ---------- kartičky
function renderFlashcards(d) {
  const cards = d.cards || [];
  let i = 0;
  const known = new Set();
  const draw = () => {
    const c = cards[i];
    resultEl.innerHTML = `
      <h2>Kartičky</h2>
      <p class="muted">Klikni na kartičku pre otočenie · viem: ${known.size}/${cards.length}</p>
      <div class="flash" id="flash"><div class="flash-inner">
        <div class="flash-face">${esc(c.front)}</div>
        <div class="flash-face flash-back">${esc(c.back)}</div>
      </div></div>
      <div class="flash-nav">
        <button class="secondary" id="prev">← Späť</button>
        <span>${i + 1} / ${cards.length}</span>
        <button class="secondary" id="known">${known.has(i) ? "✔ Viem" : "Viem to"}</button>
        <button class="secondary" id="next">Ďalej →</button>
      </div>`;
    $("#flash").onclick = () => $("#flash").classList.toggle("flipped");
    $("#prev").onclick = () => { i = (i - 1 + cards.length) % cards.length; draw(); };
    $("#next").onclick = () => { i = (i + 1) % cards.length; draw(); };
    $("#known").onclick = () => { known.has(i) ? known.delete(i) : known.add(i); draw(); };
  };
  if (!cards.length) return showError("AI nevytvorila žiadne kartičky.");
  draw();
}

// ---------- test
function renderQuiz(d) {
  const qs = d.questions || [];
  if (!qs.length) return showError("AI nevytvorila žiadne otázky.");
  let answered = 0, correct = 0;
  resultEl.innerHTML = `<h2>Test</h2><div id="qs"></div><div id="score"></div>`;
  qs.forEach((q, qi) => {
    const div = document.createElement("div");
    div.className = "q";
    div.innerHTML = `<p>${qi + 1}. ${esc(q.question)}</p>` +
      q.options.map((o, oi) => `<button class="opt" data-i="${oi}">${esc(o)}</button>`).join("") +
      `<p class="explain" hidden>${esc(q.explanation)}</p>`;
    div.querySelectorAll(".opt").forEach((btn) =>
      btn.addEventListener("click", () => {
        if (div.dataset.done) return;
        div.dataset.done = "1";
        const pick = Number(btn.dataset.i);
        div.querySelectorAll(".opt")[q.answer].classList.add("correct");
        if (pick === q.answer) correct++; else btn.classList.add("wrong");
        div.querySelector(".explain").hidden = false;
        answered++;
        if (answered === qs.length) {
          const pct = Math.round((correct / qs.length) * 100);
          $("#score").innerHTML = `<div class="score">Výsledok: ${correct}/${qs.length} (${pct} %) ${
            pct >= 90 ? "🏆" : pct >= 60 ? "👍" : "📖 ešte sa poduč"}</div>`;
        }
      })
    );
    $("#qs").appendChild(div);
  });
}
