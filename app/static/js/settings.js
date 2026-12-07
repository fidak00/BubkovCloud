// Nastavenia AI: poskytovatelia, kľúče, test kľúča, lokálne modely

const Settings = (() => {
  const dlg = () => $("#settings");

  function fmtGB(bytes) {
    return (bytes / 1e9).toLocaleString("sk", { maximumFractionDigits: 1 }) + " GB";
  }

  function apply(s) {
    App.settings = s;
    if (typeof Builder !== "undefined") Builder.showPdfBox();
    const p = s.active_provider;
    const name = PROVIDER_LABEL[p];

    // spodok tabule
    $("#ai-dot").className = "dot " + (p === "demo" ? "off" : "on");
    $("#ai-badge").textContent = p === "demo" ? "Zapni AI v nastaveniach" : `${name}: ${s.active_model}`;

    // pod tlačidlom Vytvoriť
    const backups = s.chain.slice(1).map((x) => PROVIDER_LABEL[x]);
    $("#create-note").textContent = p === "demo"
      ? "Bez AI vznikne len jednoduchá ukážka. Bezplatný kľúč nastavíš v nastaveniach AI."
      : `Vytvorí ${name}` + (backups.length ? `, záloha: ${backups.join(", ")}` : "");

    const down = s.down || {};
    $("#chain-info").textContent = s.chain[0] === "demo"
      ? "Zatiaľ nemáš nastavenú žiadnu AI. Najrýchlejšie: bezplatný kľúč pre Gemini alebo Groq nižšie."
      : "Poradie: " + s.chain.map((x) => PROVIDER_LABEL[x] + (down[x] ? " (naposledy zlyhal, skúsi sa až nakoniec)" : "")).join(", potom ");

    $$("[name=provider]").forEach((r) => (r.checked = r.value === s.provider));

    $$("details[data-key]").forEach((d) => {
      const k = s.keys[d.dataset.key];
      const st = $(".status-txt", d);
      const why = down[d.dataset.key];
      st.textContent = !k.set ? "nenastavený" : why ? "naposledy zlyhal" : `nastavený (${k.masked})`;
      st.title = why || "";
      st.classList.toggle("ok", k.set && !why);
      $(".remove-key", d).hidden = !k.set;
      $(".test-key", d).hidden = !k.set;
    });

    $("#claude-model").innerHTML = s.claude_models
      .map((m) => `<option value="${esc(m.id)}">${esc(m.label)}</option>`).join("");
    $("#claude-model").value = s.claude_model;

    const o = s.ollama;
    $("#ollama-off").hidden = o.running;
    $("#ollama-on").hidden = !o.running;
    const installed = new Set(o.models.map((m) => m.name));
    const ready = installed.has(o.model) || installed.has(o.model + ":latest");
    $("#ollama-status").textContent = !o.running ? "nebeží" : ready ? `pripravená (${o.model})` : "treba stiahnuť model";
    $("#ollama-status").classList.toggle("ok", o.running && ready);
    if (o.running) {
      const opts = [];
      for (const m of o.models) opts.push(`<option value="${esc(m.name)}">${esc(m.name)}, stiahnutý (${fmtGB(m.size)})</option>`);
      for (const r of o.recommended)
        if (!installed.has(r.name))
          opts.push(`<option value="${esc(r.name)}">${esc(r.name)}: ${esc(r.size)}, treba ${esc(r.ram)} RAM</option>`);
      if (!installed.has(o.model) && !o.recommended.some((r) => r.name === o.model))
        opts.push(`<option value="${esc(o.model)}">${esc(o.model)}</option>`);
      $("#model-select").innerHTML = opts.join("");
      $("#model-select").value = o.model;
      updateModelNote();
    }
  }

  function updateModelNote() {
    const o = App.settings.ollama;
    const name = $("#model-select").value;
    const installed = o.models.some((m) => m.name === name || m.name === name + ":latest");
    const rec = o.recommended.find((r) => r.name === name);
    $("#model-note").textContent = (rec ? rec.note + ". " : "") +
      (installed ? "Model je stiahnutý a pripravený." : "Model treba najprv stiahnuť (len raz).");
    $("#pull-btn").hidden = installed;
    $("#pull-btn").textContent = `Stiahnuť ${name}` + (rec ? ` (${rec.size})` : "");
  }

  async function post(body) {
    $("#settings-error").hidden = true;
    try {
      const s = await api("/api/settings", { body });
      apply(s);
      return s;
    } catch (err) {
      $("#settings-error").textContent = err.message;
      $("#settings-error").hidden = false;
      return null;
    }
  }

  async function load(fresh = false) {
    const s = await api("/api/settings" + (fresh ? "?fresh=1" : ""));
    apply(s);
    return s;
  }

  async function testKey(panel) {
    const out = $(".test-result", panel);
    const btn = $(".test-key", panel);
    btn.disabled = true;
    out.hidden = false;
    out.className = "test-result";
    out.textContent = "Skúšam spojenie…";
    try {
      const r = await api("/api/settings/test", { body: { provider: panel.dataset.key } });
      out.classList.add(r.ok ? "ok" : "bad");
      out.textContent = r.ok
        ? `Funguje. Odpovedal model ${r.model} za ${(r.ms / 1000).toFixed(1)} s.`
        : `Nefunguje: ${r.error}`;
      if (r.ok && r.models?.length > 1) out.textContent += ` Dostupné modely: ${r.models.join(", ")}.`;
      load(); // test mení poradie (zlyhaný ide na koniec, funkčný späť)
    } catch (err) {
      out.classList.add("bad");
      out.textContent = `Nefunguje: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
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
        method: "POST", headers: { "Content-Type": "application/json" },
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
            $("#pull-text").textContent = `Sťahujem ${pct} % (${fmtGB(ev.completed)} z ${fmtGB(ev.total)})`;
          } else if (ev.status) {
            $("#pull-text").textContent = ev.status === "success" ? "Stiahnuté" : ev.status;
            if (ev.status === "success") ok = true;
          }
        }
      }
      if (!ok) throw new Error("Sťahovanie sa prerušilo. Skús to znova.");
      await post({ ollama_model: name });
      setTimeout(() => ($("#pull-progress").hidden = true), 1500);
    } catch (err) {
      $("#pull-text").textContent = "Chyba: " + err.message;
    } finally {
      btn.disabled = false;
    }
  }

  function init() {
    $$("details[data-key]").forEach((d) => {
      const name = d.dataset.key;
      const input = $(".key-input", d);
      const save = async () => {
        if (!input.value.trim()) return;
        if (await post({ keys: { [name]: input.value } })) {
          input.value = "";
          testKey(d); // hneď over, či kľúč funguje
        }
      };
      $(".save-key", d).onclick = save;
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } });
      $(".remove-key", d).onclick = () => { $(".test-result", d).hidden = true; post({ keys: { [name]: "" } }); };
      $(".test-key", d).onclick = () => testKey(d);
    });
    $("#open-settings").onclick = () => open();
    $("#recheck").onclick = () => load(true);
    $("#pull-btn").onclick = pullModel;
    $("#model-select").onchange = () => {
      updateModelNote();
      const name = $("#model-select").value;
      if (App.settings.ollama.models.some((m) => m.name === name)) post({ ollama_model: name });
    };
    $("#claude-model").onchange = () => post({ claude_model: $("#claude-model").value });
    $$("[name=provider]").forEach((r) => r.addEventListener("change", () => post({ provider: r.value })));
    $("#settings-form").addEventListener("submit", () => load());
  }

  function open() {
    load(true);
    dlg().showModal();
  }

  return { init, load, open };
})();
