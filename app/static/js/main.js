// Spustenie appky a prepínanie medzi vytváraním a učením

const Session = (() => {
  function metaLine(r) {
    const parts = [];
    if (r.mode === "quiz") {
      const types = [...new Set((r.questions || []).map((q) => TYPE_LABEL[q.type]))];
      parts.push(`${r.questions.length} ${plural(r.questions.length, "otázka", "otázky", "otázok")}: ${types.join(", ")}`);
    } else if (r.mode === "flashcards") {
      parts.push(`${r.cards.length} ${plural(r.cards.length, "kartička", "kartičky", "kartičiek")}`);
    }
    if (r.provider_label) parts.push(`vytvoril ${r.provider_label.replace(/^\S+\s/, "")}${r.model ? ` (${r.model})` : ""}`);
    if (r.used_pdf) parts.push("prečítal celé PDF aj s obrázkami");
    if (r.mode === "quiz") {
      const need = pointsToPass(r.questions.length);
      parts.push(`na prechod treba ${need} ${plural(need, "bod", "body", "bodov")} (${PASS_PCT} %)`);
    }
    return parts.join("; ");
  }

  function open(item) {
    showView("session");
    const r = item.result;
    $("#session-title").textContent = item.title || MODE_LABEL[r.mode];
    $("#session-meta").textContent = metaLine(r);
    const body = $("#session-body");

    const notes = [];
    if (r.fallback_errors?.length) notes.push(`Automaticky prepnuté, lebo ${r.fallback_errors.join("; ")}.`);
    if (r.truncated) notes.push("Materiál bol na túto AI príliš dlhý, použil sa jeho začiatok.");
    if (r.demo) notes.push("Ukážka bez AI. Skutočné otázky vytvorí AI, keď ju zapneš v nastaveniach.");
    const gr = r.grounding;
    if (gr?.dropped) notes.push(gr.dropped === 1
      ? "1 otázku appka vyradila, lebo jej zdroj sa v materiáli nenašiel (AI si ju pravdepodobne vymyslela)."
      : `${gr.dropped} ${plural(gr.dropped, "otázku", "otázky", "otázok")} appka vyradila, lebo ich zdroj sa v materiáli nenašiel (AI si ich pravdepodobne vymyslela).`);
    if (gr?.unverified) notes.push(`Pri ${gr.unverified} ${plural(gr.unverified, "otázke", "otázkach", "otázkach")} sa zdroj nepodarilo overiť, sú označené.`);
    const notice = notes.join(" ");

    if (r.mode === "quiz") {
      const run = Builder.runSettings();
      Quiz.start(body, r.questions, { ...run, id: item.id, notice, materialId: item.materialId || r.material_id });
    } else if (r.mode === "flashcards") {
      Cards.start(body, r.cards);
      if (notice) body.insertAdjacentHTML("afterbegin", `<p class="notice">${esc(notice)}</p>`);
    } else {
      Summary.render(body, r);
      if (notice) body.insertAdjacentHTML("afterbegin", `<p class="notice">${esc(notice)}</p>`);
    }
  }

  // späť na vytváranie s rovnakým materiálom (nový test, iné nastavenia)
  function backToBuilder() {
    if (App.current) {
      Builder.loadMaterial(App.current.text, App.current.sourceName, App.current.materialId);
      if (App.current.result?.mode) Builder.setMode(App.current.result.mode);
    }
    showView("create");
  }

  return { open, backToBuilder };
})();

document.addEventListener("DOMContentLoaded", async () => {
  Settings.init();
  Builder.init();
  $("#back-btn").onclick = () => Session.backToBuilder();
  $("#new-btn").onclick = () => {
    App.current = null;
    Builder.loadMaterial("", null, null);
    $("#create-status").hidden = true;
    Library.render();
    showView("create");
    $("#text").focus();
  };

  Library.refresh();
  api("/api/health").then((h) => ($("#version").textContent = "v" + h.version)).catch(() => {});

  // pri prvom spustení bez AI rovno ukáž nastavenia
  try {
    const s = await Settings.load();
    if (s.active_provider === "demo" && !store.get("settingsShown", false)) {
      store.set("settingsShown", true);
      Settings.open();
    }
  } catch { /* server ešte štartuje */ }
});
