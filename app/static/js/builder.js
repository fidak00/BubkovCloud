// Vytváranie: materiál, výber režimu, nastavenia testu/kartičiek/zhrnutia

const Builder = (() => {
  const PRESETS = {
    quick: { types: ["single"], count: 10, difficulty: "medium", choices: 4, run: "learn", timer: 0 },
    exam: { types: ["single", "multi", "truefalse", "open"], count: 20, difficulty: "mixed", choices: 4, run: "exam", timer: 30 },
    calc: { types: ["numeric", "single"], count: 8, difficulty: "hard", choices: 4, run: "learn", timer: 0 },
    tf: { types: ["truefalse"], count: 15, difficulty: "easy", choices: 4, run: "learn", timer: 0 },
  };
  const BUTTON = { quiz: "Vytvoriť test", flashcards: "Vytvoriť kartičky", summary: "Vytvoriť zhrnutie" };
  const radio = (name) => $(`[name=${name}]:checked`)?.value;
  const setRadio = (name, value) => { const r = $(`[name=${name}][value="${value}"]`); if (r) r.checked = true; };

  // ---------- čítanie a zápis nastavení
  function quizOptions() {
    return {
      types: $$("#q-types input:checked").map((i) => i.value),
      count: +$("#q-count").value,
      difficulty: radio("q-difficulty"),
      choices: +radio("q-choices"),
      focus: $("#q-focus").value.trim(),
    };
  }
  function runSettings() {
    return { run: radio("q-run"), timer: +$("#q-timer").value };
  }
  function options(mode = App.mode) {
    if (mode === "quiz") return quizOptions();
    if (mode === "flashcards")
      return { count: +$("#c-count").value, kind: radio("c-kind"), focus: $("#c-focus").value.trim() };
    return { length: radio("s-length"), formulas: $("#s-formulas").checked, focus: $("#s-focus").value.trim() };
  }

  function applyQuiz(o) {
    if (o.types) $$("#q-types input").forEach((i) => (i.checked = o.types.includes(i.value)));
    if (o.count) { $("#q-count").value = o.count; }
    if (o.difficulty) setRadio("q-difficulty", o.difficulty);
    if (o.choices) setRadio("q-choices", o.choices);
    if (o.run) setRadio("q-run", o.run);
    if (o.timer !== undefined) $("#q-timer").value = String(o.timer);
    sync();
  }

  function sync() {
    $("#q-count-out").textContent = $("#q-count").value;
    $("#c-count-out").textContent = $("#c-count").value;
    const exam = radio("q-run") === "exam";
    $("#q-timer-field").style.visibility = exam ? "visible" : "hidden";
    $("#q-run-hint").textContent = exam
      ? "Odpovede sa vyhodnotia až po odovzdaní, ako na skutočnej skúške."
      : "Po každej otázke hneď uvidíš, či máš pravdu, aj s vysvetlením.";
    // aspoň jeden typ otázky
    const checked = $$("#q-types input:checked");
    if (!checked.length) $("#q-types input[value=single]").checked = true;
    // označ predvoľbu, ktorá presne sedí
    const cur = { ...quizOptions(), ...runSettings() };
    $$("[data-preset]").forEach((b) => {
      const p = PRESETS[b.dataset.preset];
      const same = p.types.length === cur.types.length && p.types.every((t) => cur.types.includes(t)) &&
        p.count === cur.count && p.difficulty === cur.difficulty && p.run === cur.run && p.timer === cur.timer;
      b.classList.toggle("on", same);
    });
    // názov súboru alebo počet znakov
    save();
  }

  function save() {
    store.set("builder", {
      mode: App.mode,
      quiz: { ...quizOptions(), ...runSettings() },
      flashcards: options("flashcards"),
      summary: options("summary"),
    });
  }

  function restore() {
    const b = store.get("builder", null);
    if (!b) return;
    if (b.quiz) { applyQuiz(b.quiz); $("#q-focus").value = b.quiz.focus || ""; }
    if (b.flashcards) {
      $("#c-count").value = b.flashcards.count || 15;
      setRadio("c-kind", b.flashcards.kind || "mix");
      $("#c-focus").value = b.flashcards.focus || "";
    }
    if (b.summary) {
      setRadio("s-length", b.summary.length || "normal");
      $("#s-formulas").checked = b.summary.formulas !== false;
      $("#s-focus").value = b.summary.focus || "";
    }
    if (b.mode) setMode(b.mode);
  }

  function setMode(mode) {
    App.mode = mode;
    $$(".modes [role=tab]").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.mode === mode)));
    ["quiz", "flashcards", "summary"].forEach((m) => ($(`#builder-${m}`).hidden = m !== mode));
    $("#create-btn").textContent = BUTTON[mode];
    save();
  }

  // ---------- materiál
  function setInfo(text, cls = "") {
    $("#info").textContent = text;
    $("#info").className = "info " + cls;
  }

  function describeText() {
    const n = $("#text").value.trim().length;
    if (!n) return setInfo("");
    const label = App.sourceName ? `${App.sourceName}: ` : "";
    setInfo(`${label}${n.toLocaleString("sk")} znakov`, "ok");
  }

  // PDF s obrázkami / sken → ponuka, aby Gemini čítal celé PDF
  function showPdfBox() {
    const m = App.material;
    const box = $("#pdf-box");
    if (!m || !(m.images || m.scanned)) { box.hidden = true; return; }
    box.hidden = false;
    $("#pdf-box-detail").textContent = m.scanned
      ? "(naskenované PDF)"
      : `(${m.images} ${plural(m.images, "obrázok", "obrázky", "obrázkov")} na ${m.image_pages.length} ${plural(m.image_pages.length, "strane", "stranách", "stranách")})`;
    const gemini = App.settings?.keys?.gemini?.set;
    $("#pdf-box-note").textContent = !gemini
      ? "Obrázky a skeny vie čítať len Gemini. Nastav si bezplatný kľúč v nastaveniach AI, ostatné AI použijú len text."
      : m.scanned
        ? "Tento dokument je sken bez textu, prečítať ho vie len Gemini."
        : "Gemini dostane celé PDF a z obrázkov vie robiť aj otázky. Ostatné AI použijú len text.";
    $("#use-pdf").disabled = !!m.scanned;
    if (m.scanned) $("#use-pdf").checked = true;
  }

  async function upload(file) {
    if (!file) return;
    setInfo(`Načítavam ${file.name}…`);
    App.material = null;
    showPdfBox();
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await fetch("/api/extract", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Súbor sa nepodarilo prečítať.");
      $("#text").value = data.text;
      App.sourceName = data.filename;
      App.material = data.material_id ? {
        id: data.material_id, pages: data.pages, images: data.images,
        image_pages: data.image_pages, scanned: data.scanned,
      } : null;
      const unit = /\.pptx$/i.test(data.filename) ? ["snímka", "snímky", "snímok"] : ["strana", "strany", "strán"];
      setInfo(`${data.filename}: ${data.pages ? `${data.pages} ${plural(data.pages, ...unit)}, ` : ""}` +
        (data.scanned ? "naskenované strany bez textu" : `${data.chars.toLocaleString("sk")} znakov`) +
        (data.truncated ? " (príliš dlhé, použije sa začiatok)" : ""), "ok");
      showPdfBox();
    } catch (err) {
      setInfo(err.message, "err");
    }
  }

  // ---------- vytvorenie
  let busy = false;
  let controller = null;
  async function create() {
    if (busy) return;
    const text = $("#text").value.trim();
    const status = $("#create-status");
    const scanned = App.material?.scanned;
    if (text.length < 50 && !scanned) {
      status.hidden = false;
      status.innerHTML = `<p class="error">Najprv nahraj súbor alebo vlož aspoň pár viet textu.</p>`;
      $("#text").focus();
      return;
    }
    busy = true;
    const btn = $("#create-btn");
    btn.disabled = true;
    const provider = App.settings?.active_provider;
    const slow = provider === "ollama";
    const what = { quiz: "test", flashcards: "kartičky", summary: "zhrnutie" }[App.mode];
    status.hidden = false;
    status.innerHTML = `
      <div class="sheet loading-card" role="status">
        <svg class="pencil" viewBox="0 0 34 34" aria-hidden="true"><path d="M4 26c5-8 8 4 13-4s7 3 13-6" fill="none" stroke="#2f5d50" stroke-width="2.4" stroke-linecap="round"/></svg>
        <div><b>${esc(PROVIDER_LABEL[provider] || "AI")} pripravuje ${what}…</b>
        <div class="muted small" id="elapsed">${slow ? "Lokálna AI môže na bežnom notebooku potrebovať aj minútu."
          : App.material && $("#use-pdf").checked && !$("#pdf-box").hidden ? "Číta celé PDF aj s obrázkami, môže to trvať do minúty."
          : "Zvyčajne to trvá 5 až 30 sekúnd."}</div></div>
        <button class="ghost" id="cancel-create">Zrušiť</button>
      </div>`;
    controller = new AbortController();
    $("#cancel-create").onclick = () => controller.abort();
    const t0 = Date.now();
    const tick = setInterval(() => {
      const el = $("#elapsed");
      if (el) el.textContent = `${Math.round((Date.now() - t0) / 1000)} s` + (slow ? ", lokálna AI je pomalšia" : "");
    }, 1000);

    try {
      const result = await api("/api/generate", {
        body: { text, mode: App.mode, options: options(), source_name: App.sourceName,
                material_id: App.material?.id || null, use_pdf: $("#use-pdf").checked },
        signal: controller.signal,
      });
      status.hidden = true;
      App.current = { id: result.id, title: result.library_title || MODE_LABEL[App.mode], text,
                      result, sourceName: App.sourceName, materialId: result.material_id };
      Library.refresh();
      Settings.load().catch(() => {});  // poradie AI sa mohlo zmeniť (circuit breaker)
      Session.open(App.current);
    } catch (err) {
      if (err.name === "AbortError") {
        status.hidden = true;  // používateľ zrušil
      } else {
        status.innerHTML = `<p class="error"><b>Nepodarilo sa to.</b> ${esc(err.message)}<br>
          Skús to znova, zmeň AI v nastaveniach alebo skontroluj internet.</p>`;
      }
    } finally {
      clearInterval(tick);
      btn.disabled = false;
      busy = false;
    }
  }

  async function loadMaterial(text, sourceName, materialId) {
    $("#text").value = text || "";
    App.sourceName = sourceName || null;
    App.material = null;
    showPdfBox();
    describeText();
    if (materialId) {
      try {
        const m = await api(`/api/materials/${materialId}`);
        App.material = { id: m.id, pages: m.pages, images: m.images, image_pages: m.image_pages, scanned: m.scanned };
        showPdfBox();
      } catch { /* PDF už nie je k dispozícii → len text */ }
    }
  }

  function init() {
    $$(".modes [role=tab]").forEach((t) => (t.onclick = () => setMode(t.dataset.mode)));
    $$(".builder input, .builder select").forEach((el) => el.addEventListener("input", sync));
    $$("[data-preset]").forEach((b) => (b.onclick = () => applyQuiz(PRESETS[b.dataset.preset])));
    $("#create-btn").onclick = create;

    const drop = $("#drop");
    $("#file").addEventListener("change", (e) => {
      upload(e.target.files[0]);
      e.target.value = ""; // aby šlo ten istý súbor nahrať znova (po úprave)
    });
    ["dragover", "dragenter"].forEach((ev) =>
      drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, () => drop.classList.remove("over")));
    drop.addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); });
    $("#text").addEventListener("input", () => {
      if (!$("#text").value.trim()) { App.sourceName = null; App.material = null; showPdfBox(); }
      describeText();
    });

    restore();
    sync();
  }

  return { init, runSettings, loadMaterial, setMode, showPdfBox };
})();
