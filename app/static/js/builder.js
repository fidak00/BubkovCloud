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
    return { run: radio("q-run"), timer: +$("#q-timer").value, penalty: $("#q-penalty").checked };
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
    if (o.penalty !== undefined) $("#q-penalty").checked = !!o.penalty;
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
    $("#q-penalty-hint").textContent = $("#q-penalty").checked
      ? "Zlá odpoveď má −1 bod, vynechaná alebo nevyplnená otázka 0 bodov. Otvorené otázky sa nezrážajú."
      : "Každú otázku môžeš vynechať tlačidlom „Neodpovedať“, to dáva 0 bodov. Nevyplnená otázka je tiež 0.";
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
  const GEMINI_PDF_MAX = 14 * 1024 * 1024;
  let mixed = false;  // PDF + Word/PowerPoint/TXT naraz
  function showPdfBox() {
    const m = App.material;
    const box = $("#pdf-box");
    if (!m || !(m.images || m.scanned)) { box.hidden = true; return; }
    box.hidden = false;
    $("#pdf-box-detail").textContent = m.scanned
      ? "(naskenované PDF)"
      : `(${m.images} ${plural(m.images, "obrázok", "obrázky", "obrázkov")} na ${m.image_pages.length} ${plural(m.image_pages.length, "strane", "stranách", "stranách")})`;
    const gemini = App.settings?.keys?.gemini?.set;
    const tooBig = m.size > GEMINI_PDF_MAX;
    let note = !gemini
      ? "Obrázky a skeny vie čítať len Gemini. Nastav si bezplatný kľúč v nastaveniach AI, ostatné AI použijú len text."
      : tooBig
        ? `PDF má spolu ${(m.size / 1048576).toFixed(1)} MB, na čítanie obrázkov je to príliš veľa (najviac 14 MB). Použije sa len text. Odstráň niektorý dokument alebo nahraj menej súborov.`
        : m.scanned
          ? "Tento dokument je sken bez textu, prečítať ho vie len Gemini."
          : "Gemini dostane celé PDF a z obrázkov vie robiť aj otázky. Ostatné AI použijú len text.";
    if (mixed) note += " Word, PowerPoint a TXT súbory sa pri čítaní obrázkov nepoužijú, preto je voľba vypnutá.";
    $("#pdf-box-note").textContent = note;
    $("#use-pdf").disabled = !!m.scanned;
    if (m.scanned) $("#use-pdf").checked = true;
  }

  // ---------- nahrávanie (aj viac súborov naraz, ďalšie sa pridávajú)
  let files = [];  // {name, ok, d: odpoveď servera | error}
  let rebuildSeq = 0;

  function renderFiles(readonly = null) {
    const ul = $("#files-list");
    const rows = readonly
      ? readonly.map((r) => `<li><span aria-hidden="true">✓</span><b>${esc(r.name)}</b><span>${esc(r.detail)}</span></li>`)
      : files.map((f, i) => {
          const d = f.d;
          const detail = !f.ok ? f.error
            : [d.pages ? `${d.pages} ${plural(d.pages, "strana", "strany", "strán")}` : "",
               d.scanned ? "sken bez textu, číta ho len Gemini" : `${d.chars.toLocaleString("sk")} znakov`]
              .filter(Boolean).join(", ");
          return `<li class="${f.ok ? "" : "bad"}"><span aria-hidden="true">${f.ok ? "✓" : "✗"}</span><b>${esc(f.name)}</b>` +
            `<span class="sp">${esc(detail)}</span>` +
            `<button type="button" class="rm" data-i="${i}" aria-label="Odstrániť ${esc(f.name)}" title="Odstrániť">✕</button></li>`;
        });
    if (!readonly && files.length > 1) rows.push(`<li><button type="button" class="clear-all">Vymazať všetky</button></li>`);
    ul.hidden = !rows.length;
    ul.innerHTML = rows.join("");
  }

  function pdfMaterial(d) {
    return { id: d.material_id || d.id, pages: d.pages, images: d.images,
             image_pages: d.image_pages, scanned: d.scanned, size: d.size };
  }

  async function extractOne(file) {
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch("/api/extract", { method: "POST", body: fd });
    let data = null;
    try { data = await res.json(); } catch { /* prázdna odpoveď */ }
    if (!res.ok) throw new Error(data?.detail || "Súbor sa nepodarilo prečítať.");
    return data;
  }

  // z nahratých súborov poskladá jeden materiál: PDF sa spoja do jedného, ostatné sa pridajú ako text
  async function rebuild() {
    const seq = ++rebuildSeq;
    renderFiles();
    const good = files.filter((f) => f.ok);
    App.material = null;
    mixed = false;
    if (!good.length) {
      $("#text").value = "";
      App.sourceName = null;
      showPdfBox();
      return files.length ? setInfo("Žiadny zo súborov sa nepodarilo načítať.", "err") : setInfo("");
    }

    const pdfs = good.filter((f) => f.d.material_id);
    const others = good.filter((f) => !f.d.material_id);
    const parts = [];
    let material = null;

    if (good.length === 1) {
      const d = good[0].d;
      parts.push(d.text);
      material = d.material_id ? pdfMaterial(d) : null;
    } else {
      if (pdfs.length >= 2) {
        setInfo("Spájam dokumenty…");
        try {
          const m = await api("/api/materials/merge", {
            body: { items: pdfs.map((f) => ({ id: f.d.material_id, filename: f.name })) },
          });
          if (seq !== rebuildSeq) return;
          parts.push(m.text);
          material = pdfMaterial(m);
        } catch (err) {
          if (seq !== rebuildSeq) return;
          return setInfo(err.message, "err");
        }
      } else if (pdfs.length === 1) {
        parts.push(`===== Dokument: ${pdfs[0].name} =====\n${pdfs[0].d.text}`);
        material = pdfMaterial(pdfs[0].d);
      }
      for (const f of others) parts.push(`===== Dokument: ${f.name} =====\n${f.d.text}`);
    }
    if (seq !== rebuildSeq) return;

    mixed = !!(material && others.length && good.length > 1);
    $("#use-pdf").checked = !mixed;
    App.material = material;
    $("#text").value = parts.join("\n\n");
    App.sourceName = good.length === 1 ? good[0].name : `${good[0].name} +${good.length - 1}`;
    const n = good.length, bad = files.length - n;
    const pages = material?.pages;
    setInfo(
      n === 1
        ? `${good[0].name}: ${good[0].d.pages ? `${good[0].d.pages} ${plural(good[0].d.pages, "strana", "strany", "strán")}, ` : ""}` +
          (good[0].d.scanned ? "naskenované strany bez textu" : `${good[0].d.chars.toLocaleString("sk")} znakov`) +
          (good[0].d.truncated ? " (príliš dlhé, použije sa začiatok)" : "")
        : `${n} ${plural(n, "súbor", "súbory", "súborov")} spolu` + (pages ? `, ${pages} strán PDF` : "") +
          `, ${$("#text").value.length.toLocaleString("sk")} znakov` + (bad ? `, ${bad} sa nepodarilo načítať` : ""),
      bad ? "err" : "ok");
    showPdfBox();
  }

  async function addFiles(fileList) {
    const list = [...fileList];
    if (!list.length) return;
    for (const [i, f] of list.entries()) {
      setInfo(`Načítavam ${i + 1} z ${list.length}: ${f.name}…`);
      try {
        const d = await extractOne(f);
        const dup = files.some((x) => x.ok && (d.material_id
          ? x.d.material_id === d.material_id : x.name === f.name && x.d.chars === d.chars));
        if (!dup) files.push({ name: f.name, ok: true, d });
      } catch (err) {
        files.push({ name: f.name, ok: false, error: err.message });
      }
      renderFiles();
    }
    await rebuild();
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
    files = [];
    rebuildSeq++;
    mixed = false;
    renderFiles();
    showPdfBox();
    describeText();
    if (materialId) {
      try {
        const m = await api(`/api/materials/${materialId}`);
        App.material = pdfMaterial(m);
        if (m.parts) renderFiles(m.parts.map((p) => ({ name: p.filename, detail: `strany ${p.start}–${p.end}` })));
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
      addFiles(e.target.files);
      e.target.value = ""; // aby šlo ten istý súbor nahrať znova (po úprave)
    });
    ["dragover", "dragenter"].forEach((ev) =>
      drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, () => drop.classList.remove("over")));
    drop.addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files); });
    $("#text").addEventListener("input", () => {
      if (!$("#text").value.trim()) { App.sourceName = null; App.material = null; files = []; rebuildSeq++; renderFiles(); showPdfBox(); }
      describeText();
    });

    $("#files-list").addEventListener("click", (e) => {
      const rm = e.target.closest(".rm");
      if (rm) { files.splice(+rm.dataset.i, 1); rebuild(); }
      else if (e.target.closest(".clear-all")) { files = []; rebuild(); }
    });

    restore();
    sync();
  }

  return { init, runSettings, loadMaterial, setMode, showPdfBox };
})();
