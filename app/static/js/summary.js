// Zhrnutie: sekcie, prehľad vzorcov, kľúčové pojmy

const Summary = (() => {
  function render(root, d) {
    const sections = (d.sections || []).map((s) => `
      <h3>${esc(s.heading)}</h3>
      <ul>${(s.points || []).map((p) => `<li>${esc(p)}</li>`).join("")}</ul>`).join("");

    const formulas = d.formulas?.length ? `
      <h3>Vzorce</h3>
      <table class="formulas">
        <thead><tr><th>Čo počíta</th><th>Vzorec</th><th>Význam veličín</th></tr></thead>
        <tbody>${d.formulas.map((f) => `
          <tr><td class="n">${esc(f.name)}</td><td class="f">${tex(f.formula, true)}</td><td class="m">${esc(f.meaning)}</td></tr>`).join("")}
        </tbody>
      </table>` : "";

    const terms = d.key_terms?.length ? `
      <h3>Kľúčové pojmy</h3>
      <dl class="terms">${d.key_terms.map((t) => `<dt>${esc(t.term)}</dt><dd>${esc(t.definition)}</dd>`).join("")}</dl>` : "";

    root.innerHTML = `
      <article class="sheet doc">
        <h2>${esc(d.title || "Zhrnutie")}</h2>
        ${sections}${formulas}${terms}
      </article>
      <div class="doc-actions">
        <button class="secondary" id="print">Vytlačiť alebo uložiť ako PDF</button>
        <button class="ghost" id="copy">Kopírovať text</button>
      </div>`;
    // vzorce v tabuľke sú už vykreslené, ostatný text prejde KaTeX auto-render
    $$(".doc h2, .doc h3, .doc li, .doc td.n, .doc td.m, .doc dt, .doc dd", root).forEach(math);
    $("#print", root).onclick = () => window.print();
    $("#copy", root).onclick = async () => {
      const text = [d.title, ...(d.sections || []).flatMap((s) => ["", s.heading, ...s.points.map((p) => "• " + p)]),
        ...(d.formulas?.length ? ["", "Vzorce", ...d.formulas.map((f) => `${f.name}: ${f.formula} (${f.meaning})`)] : []),
        ...(d.key_terms?.length ? ["", "Kľúčové pojmy", ...d.key_terms.map((t) => `${t.term}: ${t.definition}`)] : [])].join("\n");
      try {
        await navigator.clipboard.writeText(text);
        $("#copy", root).textContent = "Skopírované";
      } catch {
        $("#copy", root).textContent = "Kopírovanie tu nie je dostupné";
      }
    };
  }

  return { render };
})();
