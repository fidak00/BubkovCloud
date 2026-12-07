// História (knižnica) na tabuli vľavo

const Library = (() => {
  let items = [];

  function meta(it) {
    const n = it.count;
    if (it.mode === "quiz") {
      let m = `Test, ${n} ${plural(n, "otázka", "otázky", "otázok")}`;
      if (it.best_percent !== null && it.best_percent !== undefined) {
        const [, letter] = gradeFor(it.best_percent);
        const ok = it.best_percent >= PASS_PCT;
        m += `, <span class="${ok ? "best" : "best fail"}">najlepšie ${it.best_percent} % (${letter})</span>`;
      }
      return m;
    }
    if (it.mode === "flashcards") return `Kartičky, ${n} ${plural(n, "kus", "kusy", "kusov")}`;
    return "Zhrnutie";
  }

  function render() {
    const ul = $("#history");
    $("#history-empty").hidden = items.length > 0;
    ul.innerHTML = items.map((it) => `
      <li data-id="${it.id}" class="${App.current?.id === it.id ? "current" : ""}">
        <button class="item" title="${esc(it.title)}">
          <span class="t">${esc(it.title)}</span>
          <span class="m">${meta(it)}, ${esc(fmtDate(it.created))}</span>
        </button>
        <button class="del" aria-label="Zmazať ${esc(it.title)}" title="Zmazať">×</button>
      </li>`).join("");

    $$("li", ul).forEach((li) => {
      $(".item", li).onclick = () => open(li.dataset.id);
      const del = $(".del", li);
      del.onclick = async (e) => {
        e.stopPropagation();
        if (!del.classList.contains("armed")) {   // prvý klik = potvrdenie
          $$(".del.armed", ul).forEach((x) => { x.classList.remove("armed"); x.textContent = "×"; });
          del.classList.add("armed");
          del.textContent = "Zmazať";
          setTimeout(() => { del.classList.remove("armed"); del.textContent = "×"; }, 3500);
          return;
        }
        await api(`/api/library/${li.dataset.id}`, { method: "DELETE" });
        if (App.current?.id === li.dataset.id) App.current = null;
        refresh();
      };
    });
  }

  async function refresh() {
    try { items = await api("/api/library"); } catch { items = []; }
    render();
  }

  async function open(id) {
    if (!(await Session.confirmLeave())) return;
    const entry = await api(`/api/library/${id}`);
    App.current = { id: entry.id, title: entry.title, text: entry.text, result: entry.result,
                    sourceName: entry.source_name, materialId: entry.material_id };
    render();
    Session.open(App.current);
  }

  async function attempt(id, score, total, seconds) {
    if (!id) return null;
    try {
      const summary = await api(`/api/library/${id}/attempt`, { body: { score, total, seconds } });
      refresh();
      return summary;
    } catch { return null; /* história je bonus */ }
  }

  return { refresh, open, attempt, render };
})();
