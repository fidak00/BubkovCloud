// Kartičky: otáčanie, „viem / neviem“, opakovanie neznámych, klávesnica

const Cards = (() => {
  function start(root, cards, cfg = {}) {
    let deck = cards.map((c, i) => ({ ...c, i }));
    let pos = 0;
    let flipped = false;
    const know = new Set();
    const dunno = new Set();
    let round = cfg.round || 1;

    function draw() {
      if (pos >= deck.length) return done();
      const c = deck[pos];
      root.innerHTML = `
        <div class="deck-bar">
          <span class="pile">Karta <b>${pos + 1} z ${deck.length}</b></span>
          <span class="pile know">Viem <b>${know.size}</b></span>
          <span class="pile dunno">Neviem <b>${dunno.size}</b></span>
          ${round > 1 ? `<span class="pile">Kolo <b>${round}</b></span>` : ""}
          <span class="spacer"></span>
          <button class="ghost" id="shuffle">Zamiešať</button>
        </div>
        <div class="flash ${flipped ? "flipped" : ""}" id="flash" role="button" tabindex="0"
             aria-label="Kartička, stlač medzerník na otočenie">
          <div class="flash-inner">
            <div class="flash-face"><span class="side">Otázka</span><div class="content">${esc(c.front)}</div></div>
            <div class="flash-face flash-back"><span class="side">Odpoveď</span><div class="content">${esc(c.back)}</div></div>
          </div>
        </div>
        <div class="deck-actions">
          <button class="danger" id="dunno">Neviem</button>
          <button class="secondary" id="flip">${flipped ? "Otočiť späť" : "Otočiť"}</button>
          <button class="secondary know-btn" id="know">Viem</button>
        </div>
        <p class="q-nav"><span class="keys"><kbd>Medzerník</kbd> otočiť, <kbd>1</kbd> neviem, <kbd>2</kbd> viem, <kbd>←</kbd><kbd>→</kbd> listovať</span></p>`;
      math(root);
      $("#flash", root).onclick = flip;
      $("#flip", root).onclick = flip;
      $("#know", root).onclick = () => mark(true);
      $("#dunno", root).onclick = () => mark(false);
      $("#shuffle", root).onclick = () => {
        deck = deck.slice(pos).sort(() => Math.random() - 0.5).concat(deck.slice(0, pos));
        pos = 0; flipped = false; draw();
      };
    }

    function flip() {
      flipped = !flipped;
      $("#flash", root)?.classList.toggle("flipped", flipped);
      const b = $("#flip", root);
      if (b) b.textContent = flipped ? "Otočiť späť" : "Otočiť";
    }

    function mark(known) {
      const id = deck[pos].i;
      (known ? know : dunno).add(id);
      (known ? dunno : know).delete(id);
      pos++;
      flipped = false;
      draw();
    }

    function done() {
      const missing = cards.filter((c, i) => dunno.has(i));
      root.innerHTML = `
        <section class="sheet deck-done">
          <h2>${missing.length ? "Kolo hotové" : "Všetky kartičky vieš"}</h2>
          <p class="muted">Vedel si ${know.size} z ${deck.length}${missing.length ? `. Neznáme si zopakuj ešte raz, kým ich nebudeš vedieť všetky` : ""}.</p>
          <div class="results-actions" style="justify-content:center">
            ${missing.length ? `<button class="primary" id="again-missing">Opakovať neznáme (${missing.length})</button>` : ""}
            <button class="secondary" id="again-all">Celý balíček znova</button>
            <button class="ghost" id="print">Vytlačiť kartičky</button>
          </div>
        </section>`;
      $("#again-missing", root)?.addEventListener("click", () => start(root, missing, { round: round + 1 }));
      $("#again-all", root).onclick = () => start(root, cards, { round: 1 });
      $("#print", root).onclick = () => printCards(root, cards);
    }

    function printCards(el, list) {
      el.innerHTML = `<section class="sheet doc"><h2>Kartičky</h2>
        <table class="formulas"><thead><tr><th>Otázka</th><th>Odpoveď</th></tr></thead><tbody>
        ${list.map((c) => `<tr><td class="n">${esc(c.front)}</td><td>${esc(c.back)}</td></tr>`).join("")}
        </tbody></table>
        <div class="doc-actions"><button class="secondary" id="back-deck">Späť ku kartičkám</button></div></section>`;
      math(el);
      $("#back-deck", el).onclick = () => start(root, cards, {});
      setTimeout(() => window.print(), 100);
    }

    const off = onKeys((e) => {
      if (!$("#flash", root)) return;
      if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip(); }
      else if (e.key === "1") mark(false);
      else if (e.key === "2") mark(true);
      else if (e.key === "ArrowRight" && pos < deck.length - 1) { pos++; flipped = false; draw(); }
      else if (e.key === "ArrowLeft" && pos > 0) { pos--; flipped = false; draw(); }
    });
    App.cleanup = off;
    draw();
  }

  return { start };
})();
