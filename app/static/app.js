const $ = (s) => document.querySelector(s);
const textEl = $("#text");
const resultCard = $("#result-card");
const resultEl = $("#result");

// escape HTML – text od AI / zo súboru nikdy nevkladáme ako HTML
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
  );

// ---------- nastavenia AI
const dlg = $("#settings");
let settings = null;

const LABEL = { gemini: "✨ Gemini", groq: "⚡ Groq", claude: "☁️ Claude", ollama: "🖥️ Lokálna AI", demo: "Demo" };

function fmtGB(bytes) {
  return (bytes / 1e9).toLocaleString("sk", { maximumFractionDigits: 1 }) + " GB";
}

function applySettings(s) {
  settings = s;
  const p = s.active_provider;

  // odznak v hlavičke
  const badge = $("#ai-badge");
  badge.className = "badge " + (p === "ollama" ? "local" : p === "demo" ? "" : "cloud");
  badge.textContent = p === "demo"
    ? "Demo režim – bez AI · zapni AI v ⚙️"
    : `${LABEL[p]} · ${s.active_model}`;

  // poradie pri automatickom režime
  $("#chain-info").textContent = s.chain[0] === "demo"
    ? "Zatiaľ nemáš nastavenú žiadnu AI. Najrýchlejšie: bezplatný kľúč pre Gemini nižšie ⬇️"
    : "Použije sa: " + s.chain.map((x) => LABEL[x]).join(" → ");

  document.querySelectorAll("[name=provider]").forEach((r) => (r.checked = r.value === s.provider));

  // kľúče
  document.querySelectorAll("details[data-key]").forEach((d) => {
    const k = s.keys[d.dataset.key];
    const st = d.querySelector(".status");
    st.textContent = k.set ? `✔ ${k.masked}` : "nenastavené";
    st.classList.toggle("ok", k.set);
    d.querySelector(".remove-key").hidden = !k.set;
  });

  // Claude model
  $("#claude-model").innerHTML = s.claude_models
    .map((m) => `<option value="${esc(m.id)}">${esc(m.label)}</option>`).join("");
  $("#claude-model").value = s.claude_model;

  // Ollama
  const o = s.ollama;
  $("#ollama-off").hidden = o.running;
  $("#ollama-on").hidden = !o.running;
  const installed = new Set(o.models.map((m) => m.name));
  const ready = installed.has(o.model) || installed.has(o.model + ":latest");
  $("#ollama-status").textContent = !o.running ? "nebeží" : ready ? `✔ ${o.model}` : "treba stiahnuť model";
  $("#ollama-status").classList.toggle("ok", o.running && ready);
  if (o.running) {
    const opts = [];
    for (const m of o.models) opts.push(`<option value="${esc(m.name)}">✔ ${esc(m.name)} (${fmtGB(m.size)})</option>`);
    for (const r of o.recommended)
      if (!installed.has(r.name))
        opts.push(`<option value="${esc(r.name)}">⬇️ ${esc(r.name)} – ${esc(r.size)}, RAM ${esc(r.ram)}</option>`);
    if (!installed.has(o.model) && !o.recommended.some((r) => r.name === o.model))
      opts.push(`<option value="${esc(o.model)}">⬇️ ${esc(o.model)}</option>`);
    $("#model-select").innerHTML = opts.join("");
    $("#model-select").value = o.model;
    updateModelNote();
  }
}

function updateModelNote() {
  const o = settings.ollama;
  const name = $("#model-select").value;
  const installed = o.models.some((m) => m.name === name || m.name === name + ":latest");
  const rec = o.recommended.find((r) => r.name === name);
  $("#model-note").textContent = (rec ? rec.note + ". " : "") +
    (installed ? "Model je stiahnutý a pripravený." : "Model treba najprv stiahnuť (len raz).");
  $("#pull-btn").hidden = installed;
  $("#pull-btn").textContent = `⬇️ Stiahnuť ${name}` + (rec ? ` (${rec.size})` : "");
}

async function postSettings(body) {
  $("#settings-error").hidden = true;
  const res = await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) {
    $("#settings-error").textContent = typeof data.detail === "string" ? data.detail : "Nepodarilo sa uložiť.";
    $("#settings-error").hidden = false;
    return null;
  }
  applySettings(data);
  return data;
}

async function loadSettings(fresh = false) {
  const s = await (await fetch("/api/settings" + (fresh ? "?fresh=1" : ""))).json();
  applySettings(s);
  return s;
}

async function pullModel() {
  const name = $("#model-select").value;
  const btn = $("#pull-btn");
  btn.disabled = true;
  $("#pull-progress").hidden = false;
  $("#pull-bar").value = 0;
  $("#pull-text").textContent = "Pripájam sa…";
  try {
    const res = await fetch("/api/ollama/pull", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: name }),
    });
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "", ok = false;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const ev = JSON.parse(line);
        if (ev.error) throw new Error(ev.error);
        if (ev.total && ev.completed) {
          const pct = Math.round((ev.completed / ev.total) * 100);
          $("#pull-bar").value = pct;
          $("#pull-text").textContent = `Sťahujem… ${pct} % (${fmtGB(ev.completed)} / ${fmtGB(ev.total)})`;
        } else if (ev.status) {
          $("#pull-text").textContent = ev.status === "success" ? "✔ Hotovo" : ev.status;
          if (ev.status === "success") ok = true;
        }
      }
    }
    if (!ok) throw new Error("Sťahovanie sa prerušilo.");
    await postSettings({ ollama_model: name });
    setTimeout(() => ($("#pull-progress").hidden = true), 1500);
  } catch (err) {
    $("#pull-text").textContent = "✖ " + err.message;
  } finally {
    btn.disabled = false;
  }
}

// ukladanie kľúčov (Gemini / Groq / Claude)
document.querySelectorAll("details[data-key]").forEach((d) => {
  const name = d.dataset.key;
  const input = d.querySelector(".key-input");
  const save = async () => {
    if (!input.value.trim()) return;
    if (await postSettings({ keys: { [name]: input.value } })) input.value = "";
  };
  d.querySelector(".save-key").onclick = save;
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } });
  d.querySelector(".remove-key").onclick = () => postSettings({ keys: { [name]: "" } });
});

$("#open-settings").onclick = () => { loadSettings(true); dlg.showModal(); };
$("#recheck").onclick = () => loadSettings(true);
$("#pull-btn").onclick = pullModel;
$("#model-select").onchange = () => {
  updateModelNote();
  const name = $("#model-select").value;
  if (settings.ollama.models.some((m) => m.name === name)) postSettings({ ollama_model: name });
};
$("#claude-model").onchange = () => postSettings({ claude_model: $("#claude-model").value });
document.querySelectorAll("[name=provider]").forEach((r) =>
  r.addEventListener("change", () => postSettings({ provider: r.value }))
);
$("#settings-form").addEventListener("submit", () => loadSettings());

fetch("/api/health").then((r) => r.json()).then((h) => ($("#version").textContent = "v" + h.version));

// pri prvom spustení bez AI rovno ukáž nastavenia
loadSettings().then((s) => {
  try {
    if (s.active_provider === "demo" && !localStorage.getItem("settingsShown")) {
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
  $("#meta").hidden = true;
  $("#loading").textContent = settings?.active_provider === "ollama"
    ? "🖥️ Lokálna AI premýšľa… na bežnom notebooku to môže trvať aj minútu."
    : `${LABEL[settings?.active_provider] || "AI"} premýšľa… 🤔`;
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
    showMeta(data);
    resultCard.scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    showError(err.message);
  } finally {
    $("#loading").hidden = true;
    buttons.forEach((b) => (b.disabled = false));
  }
}

function showMeta(d) {
  let txt = `Vytvoril: ${d.provider_label}` + (d.model ? ` (${d.model})` : "");
  if (d.fallback_errors?.length) txt += ` · automaticky prepnuté, lebo ${d.fallback_errors.join("; ")}`;
  if (d.truncated) txt += " · text bol dlhý, použil sa jeho začiatok";
  $("#meta").textContent = txt;
  $("#meta").hidden = false;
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
