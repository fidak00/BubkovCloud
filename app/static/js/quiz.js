// Test: otázka po otázke, režim učenie / skúška, časovač, výsledky so známkou

const Quiz = (() => {
  const LETTERS = "ABCDEFGH";

  // ---------- vyhodnotenie
  const norm = (s) => String(s ?? "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "")
    .replace(/[^\p{L}\p{N}\s.,/-]/gu, " ").replace(/\s+/g, " ").trim();

  function lev(a, b) {
    if (Math.abs(a.length - b.length) > 1) return 2;
    const d = Array.from({ length: a.length + 1 }, (_, i) => [i]);
    for (let j = 1; j <= b.length; j++) d[0][j] = j;
    for (let i = 1; i <= a.length; i++)
      for (let j = 1; j <= b.length; j++)
        d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    return d[a.length][b.length];
  }

  function parseNumber(s) {
    const m = String(s ?? "").replace(/\s/g, "").replace(",", ".").replace("−", "-")
      .match(/-?\d+(?:\.\d+)?(?:e[-+]?\d+)?/i);
    return m ? parseFloat(m[0]) : null;
  }

  // penalty = zlá odpoveď stojí 1 bod; vynechaná („Neodpovedať“) a nevyplnená otázka je 0 b.
  function gradeAnswer(q, a, penalty = false) {
    const v = a.value;
    const empty = v === undefined || v === null || v === "" || (Array.isArray(v) && !v.length);
    const WRONG = { points: penalty ? -1 : 0, status: "wrong" };
    if (empty && a.skipped) return { points: 0, status: "skipped" };
    if (q.type === "open") {
      if (a.self === undefined || a.self === null) return { points: 0, status: empty ? "empty" : "pending" };
      return { points: a.self, status: a.self === 1 ? "right" : a.self > 0 ? "part" : "wrong" };
    }
    if (empty) return { points: 0, status: "empty" };
    if (q.type === "single" || q.type === "truefalse")
      return v === q.correct[0] ? { points: 1, status: "right" } : WRONG;
    if (q.type === "multi") {
      const hits = v.filter((i) => q.correct.includes(i)).length;
      const wrong = v.length - hits;
      const raw = (hits - wrong) / q.correct.length;
      const pts = penalty ? Math.max(-1, raw) : Math.max(0, raw);
      return { points: Math.round(pts * 100) / 100, status: pts === 1 ? "right" : pts > 0 ? "part" : "wrong" };
    }
    if (q.type === "fill") {
      const ans = norm(v);
      const ok = q.accepted.some((acc) => {
        const n = norm(acc);
        return n === ans || (n.length >= 5 && lev(n, ans) <= 1);
      });
      return ok ? { points: 1, status: "right" } : WRONG;
    }
    if (q.type === "numeric") {
      const x = parseNumber(v);
      if (x === null) return WRONG;
      const target = q.answer_value;
      const tol = Math.max(Math.abs(target) * (q.tolerance || 0.02), 1e-9);
      return Math.abs(x - target) <= tol ? { points: 1, status: "right" } : WRONG;
    }
    return WRONG;
  }

  // ---------- príprava: zamiešanie možností (AI má sklon dávať správnu na začiatok)
  function prepare(questions) {
    return questions.map((q) => {
      if (q.type !== "single" && q.type !== "multi") return { ...q };
      const order = shuffle(q.options.map((_, i) => i));
      return {
        ...q,
        options: order.map((i) => q.options[i]),
        correct: q.correct.map((c) => order.indexOf(c)).sort((x, y) => x - y),
      };
    });
  }

  // výsledok na rozumný počet platných číslic (19,809088… → 19,81)
  const fmtNumber = (x) => {
    const v = Number(x);
    if (Number.isInteger(v)) return v.toLocaleString("sk");
    return v.toLocaleString("sk", { maximumSignificantDigits: 4 });
  };
  const unitHTML = (u) => (!u ? "" : /[\\^_{]/.test(u) ? esc(`$${u}$`) : esc(u));

  function correctText(q) {
    if (q.type === "fill") return q.accepted.map(esc).join(" / ");
    if (q.type === "numeric") return `${fmtNumber(q.answer_value)} ${unitHTML(q.unit)}`;
    if (q.type === "open") return esc(q.model_answer);
    return q.correct.map((i) => `${LETTERS[i]}) ${esc(q.options[i])}`).join(", ");
  }

  // odkiaľ odpoveď pochádza: citácia, strana PDF, upozornenie na neoverenú otázku
  function sourceHTML(q, materialId) {
    const bits = [];
    if (q.source) bits.push(`„${esc(q.source)}“`);
    if (q.page && materialId)
      bits.push(`<button class="link" data-page="${q.page}">strana ${q.page}</button>`);
    else if (q.page) bits.push(`strana ${q.page}`);
    let html = bits.length ? `<p class="source"><span>Zdroj:</span> ${bits.join(", ")}</p>` : "";
    if (q.unverified)
      html += `<p class="warn">Zdroj tejto otázky sa v materiáli nepodarilo overiť. Ak ti odpoveď nesedí, over si ju v poznámkach.</p>`;
    if (q.corrected) html += `<p class="source">Výsledok prepočítala appka (AI sa pomýlila v aritmetike).</p>`;
    return html;
  }

  const aiAvailable = () => App.settings && App.settings.active_provider !== "demo";
  const ptsText = (p) => `${String(p).replace(".", ",")} b.`;

  // výsledok AI hodnotenia otvorenej otázky
  function aiGradeHTML(g) {
    if (!g) return "";
    const list = (title, items, cls) => items?.length
      ? `<div class="ai-list ${cls}"><b>${title}</b><ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : "";
    return `<div class="ai-grade">
      ${g.feedback ? `<p>${esc(g.feedback)}</p>` : ""}
      ${list("Máš správne", g.correct, "ok")}${list("Chýba", g.missing, "miss")}${list("Chyby", g.mistakes, "bad")}
      <p class="muted small">Ohodnotil ${esc(g.provider_label || "AI")}${g.overridden ? ", body si upravil sám" : ""}.</p>
    </div>`;
  }

  function overrideHTML(a, qi = null) {
    const data = qi === null ? "data-self" : `data-q="${qi}" data-grade`;
    return `<div class="self-grade"><span class="muted small">${a.ai ? "Nesúhlasíš? Ohodnoť sám:" : ""}</span>
      ${[[1, "Vedel som"], [0.5, "Čiastočne"], [0, "Nevedel som"]].map(([v, l]) =>
        `<button class="${a.self === v ? "primary" : "secondary"}" ${data}="${v}">${l}</button>`).join("")}</div>`;
  }

  async function aiGrade(list, itemId) {
    const res = await api("/api/grade", {
      body: {
        item_id: itemId || null,
        items: list.map(({ q, a }) => ({
          question: q.question, model_answer: q.model_answer || "", explanation: q.explanation || "",
          source: q.source || "", answer: String(a.value || ""),
        })),
      },
    });
    res.results.forEach((g, k) => {
      if (!g) return;
      const a = list[k].a;
      a.ai = { ...g, provider_label: res.provider_label };
      a.self = g.points;
    });
    return res;
  }

  function figureHTML(q, materialId) {
    if (!q.figure || !q.page || !materialId) return "";
    return `<figure class="q-figure"><button class="fig-btn" data-page="${q.page}" aria-label="Zväčšiť stranu ${q.page}">
      <img src="${pageUrl(materialId, q.page, 900)}&crop=1" alt="Obrázok zo strany ${q.page}" loading="lazy"
        onerror="this.closest('figure').hidden = true" /></button>
      <figcaption>Obrázok zo strany ${q.page}, klikni pre celú stranu</figcaption></figure>`;
  }

  function yourText(q, a) {
    const v = a.value;
    if (v === undefined || v === null || v === "" || (Array.isArray(v) && !v.length)) return a.skipped ? "preskočené (0 b.)" : "bez odpovede";
    if (q.type === "single" || q.type === "truefalse") return `${LETTERS[v]}) ${esc(q.options[v])}`;
    if (q.type === "multi") return v.map((i) => `${LETTERS[i]}) ${esc(q.options[i])}`).join(", ");
    if (q.type === "numeric") return `${esc(v)} ${unitHTML(q.unit)}`;
    return esc(v);
  }

  // ======================================================== spustenie
  function start(root, questions, cfg) {
    const qs = prepare(questions);
    const n = qs.length;
    const exam = cfg.run === "exam";
    const penalty = !!cfg.penalty;
    const grade = (q, a) => gradeAnswer(q, a, penalty);
    const isEmpty = (a) => a.value === null || a.value === undefined || a.value === "" || (Array.isArray(a.value) && !a.value.length);
    const answers = qs.map(() => ({ value: null, locked: false }));
    let idx = 0;
    const t0 = Date.now();
    const deadline = exam && cfg.timer ? t0 + cfg.timer * 60_000 : null;
    let timerId = null;
    let finished = false;
    let retired = false; // obrazovka bola opustená (iný test, späť…) → nič už nekresli
    let submitArmed = false;

    // ---------- kreslenie otázky
    function bubbleClass(i) {
      const a = answers[i];
      let c = "bubble";
      if (i === idx) c += " current";
      if (!exam && a.locked) c += " " + grade(qs[i], a).status.replace("pending", "part");
      else if (!isEmpty(a)) c += " answered";
      else if (a.skipped) c += " skipped";
      return c;
    }

    function optionsHTML(q, a) {
      const multi = q.type === "multi";
      const reveal = !exam && a.locked;
      const sel = multi ? (a.value || []) : [a.value];
      return `<div class="opts" role="${multi ? "group" : "radiogroup"}">` + q.options.map((opt, i) => {
        let cls = "opt" + (multi ? " square" : "");
        const chosen = sel.includes(i);
        if (reveal) {
          if (q.correct.includes(i)) cls += chosen || !multi ? " right" : " right missed";
          else if (chosen) cls += " wrong";
        } else if (chosen) cls += " chosen";
        return `<button class="${cls}" data-i="${i}" ${reveal ? "disabled" : ""}
          aria-pressed="${chosen}"><span class="key">${LETTERS[i]}</span><span class="txt">${esc(opt)}</span></button>`;
      }).join("") + "</div>";
    }

    function inputHTML(q, a) {
      const reveal = !exam && a.locked;
      const st = reveal ? grade(q, a).status : "";
      if (q.type === "open")
        return `<textarea id="ans" class="open-answer" placeholder="Napíš odpoveď vlastnými slovami…" ${reveal ? "readonly" : ""}>${esc(a.value || "")}</textarea>`;
      const numeric = q.type === "numeric";
      return `<div class="answer-input ${st}">
        <input id="ans" type="text" ${numeric ? 'inputmode="decimal"' : ""} autocomplete="off" spellcheck="false"
          value="${esc(a.value || "")}" placeholder="${numeric ? "Výsledok (číslo)" : "Napíš chýbajúci výraz"}" ${reveal ? "readonly" : ""} />
        ${numeric && q.unit ? `<span class="unit">${unitHTML(q.unit)}</span>` : ""}</div>`;
    }

    function feedbackHTML(q, a) {
      if (!exam && a.grading)
        return `<div class="feedback neutral" role="status"><h3>AI hodnotí tvoju odpoveď…</h3><p class="muted">Porovnáva ju so vzorovou odpoveďou a materiálom.</p></div>`;
      if (exam || !a.locked) {
        if (!exam && q.type === "open" && a.shown) return selfGradeHTML(q, a);
        return "";
      }
      const g = grade(q, a);
      const title = { right: "Správne", wrong: penalty && g.points < 0 ? `Nesprávne (${String(g.points).replace(".", ",").replace("-", "−")} b.)` : "Nesprávne", part: `Čiastočne správne (${String(g.points).replace(".", ",")} b.)`, skipped: "Preskočené, 0 bodov" }[g.status] || "";
      let body = "";
      if (g.status !== "right" && q.type !== "open") body = `<p>Správna odpoveď: <b>${correctText(q)}</b></p>`;
      if (q.type === "open") body = aiGradeHTML(a.ai) + `<p><b>Vzorová odpoveď:</b> ${esc(q.model_answer)}</p>`
        + (a.ai ? overrideHTML(a) : "");
      return `<div class="feedback ${g.status}"><h3>${title}</h3>${body}
        ${q.explanation ? `<p class="expl">${esc(q.explanation)}</p>` : ""}
        ${sourceHTML(q, cfg.materialId)}</div>`;
    }

    function selfGradeHTML(q, a) {
      return `<div class="feedback neutral"><h3>Porovnaj so vzorovou odpoveďou</h3>
        ${a.aiError ? `<p class="warn">AI hodnotenie sa nepodarilo (${esc(a.aiError)}). Ohodnoť sa sám.</p>` : ""}
        <p>${esc(q.model_answer)}</p>
        ${q.explanation ? `<p class="expl">${esc(q.explanation)}</p>` : ""}
        ${overrideHTML(a)}</div>`;
    }

    function primaryAction(q, a) {
      const last = idx === n - 1;
      if (exam) return last ? ["submit", submitArmed ? "Naozaj odovzdať" : "Odovzdať test"] : ["next", "Ďalšia otázka"];
      if (a.locked) return last ? ["results", "Zobraziť výsledky"] : ["next", "Ďalšia otázka"];
      if (q.type === "open") {
        if (a.shown || a.grading) return null;
        return aiAvailable() ? ["grade-ai", "Vyhodnotiť cez AI"] : ["reveal", "Ukázať vzorovú odpoveď"];
      }
      if (q.type === "single" || q.type === "truefalse") return null; // vyhodnotí klik
      return ["check", "Skontrolovať"];
    }

    function unansweredCount() {
      return answers.filter((a) => isEmpty(a) && !a.skipped).length;
    }

    // „Neodpovedať“: v učení hneď ukáže správnu odpoveď (0 b.), na skúške ide na ďalšiu otázku
    const canSkip = (a) => exam || !a.locked;
    function skip() {
      const a = answers[idx];
      if (!canSkip(a) || a.grading) return;
      const input = $("#ans", root);
      if (input) input.value = "";
      a.value = null;
      a.skipped = true;
      a.shown = false;
      submitArmed = false;
      if (!exam) { a.locked = true; draw(); }
      else if (idx < n - 1) go(idx + 1);
      else draw();
    }

    function draw(focusInput = false) {
      const q = qs[idx], a = answers[idx];
      const act = primaryAction(q, a);
      const pending = unansweredCount();
      root.innerHTML = `
        ${cfg.notice ? `<p class="notice">${esc(cfg.notice)}</p>` : ""}
        <div class="answer-sheet">
          <div class="bubbles" aria-label="Prehľad otázok">${qs.map((_, i) =>
            `<button class="${bubbleClass(i)}" data-go="${i}" aria-label="Otázka ${i + 1}">${i + 1}</button>`).join("")}</div>
          ${deadline ? `<div class="timer" id="timer" aria-live="off"></div>` : ""}
        </div>
        <article class="sheet q-card">
          <div class="q-head">
            <span class="q-num">Otázka ${idx + 1} z ${n}</span>
            <span class="q-type">${TYPE_LABEL[q.type]}${q.type === "multi" ? ", vyber všetky správne" : ""}</span>${penalty && q.type !== "open" ? `<span class="q-pen">zlá odpoveď −1 b.</span>` : ""}
          </div>
          <h2 class="q-text">${esc(q.question)}</h2>
          ${figureHTML(q, cfg.materialId)}
          ${["single", "multi", "truefalse"].includes(q.type) ? optionsHTML(q, a) : inputHTML(q, a)}
          ${exam && a.skipped && isEmpty(a) ? `<p class="muted small">Preskočené, 0 bodov. Ak si to rozmyslíš, vyber odpoveď.</p>` : ""}
          <div id="fb">${feedbackHTML(q, a)}</div>
        </article>
        <div class="q-nav">
          <button class="ghost" id="prev" ${idx === 0 ? "disabled" : ""}>‹ Predchádzajúca</button>
          <span class="keys">${["single", "multi", "truefalse"].includes(q.type) ? "<kbd>A</kbd>–<kbd>" + LETTERS[q.options.length - 1] + "</kbd> výber, " : ""}<kbd>Enter</kbd> pokračovať</span>
          <span>
            ${exam && idx < n - 1 ? `<button class="ghost" id="submit-early">${submitArmed ? "Naozaj odovzdať" : "Odovzdať"}</button>` : ""}
            ${canSkip(a) ? `<button class="ghost" id="skip">Neodpovedať</button>` : ""}
            ${act && act[0] === "grade-ai" ? `<button class="ghost" id="self-reveal">Porovnať sám</button>` : ""}
            ${act ? `<button class="primary" id="act" data-act="${act[0]}">${act[1]}</button>` : ""}
          </span>
        </div>
        ${exam && submitArmed && pending ? `<p class="notice">Nezodpovedané: ${pending} ${plural(pending, "otázka", "otázky", "otázok")}. Klikni ešte raz na odovzdanie.</p>` : ""}`;
      math(root);
      bind();
      updateTimer();
      if (focusInput) $("#ans", root)?.focus();
    }

    // ---------- interakcia
    function choose(i) {
      const q = qs[idx], a = answers[idx];
      if (a.locked && !exam) return;
      if (i >= q.options.length) return;
      a.skipped = false;
      if (q.type === "multi") {
        const v = new Set(a.value || []);
        v.has(i) ? v.delete(i) : v.add(i);
        a.value = [...v].sort((x, y) => x - y);
      } else {
        a.value = i;
        if (!exam) a.locked = true; // v učení hneď vyhodnoť
      }
      submitArmed = false;
      draw();
    }

    function act(kind) {
      const q = qs[idx], a = answers[idx];
      const input = $("#ans", root);
      if (input) a.value = input.value.trim();
      if (kind === "check") {
        if (a.value === null || a.value === "" || (Array.isArray(a.value) && !a.value.length)) {
          input?.focus();
          return;
        }
        a.locked = true;
        draw();
      } else if (kind === "reveal") {
        a.shown = true;
        draw();
      } else if (kind === "grade-ai") {
        if (!a.value) { input?.focus(); return; }
        a.grading = true;
        draw();
        const myIdx = idx;
        aiGrade([{ q, a }], cfg.id).then(() => {
          a.locked = true;
        }).catch((err) => {
          a.aiError = err.message;
          a.shown = true;
        }).finally(() => {
          a.grading = false;
          if (!finished && !retired && idx === myIdx) draw();
        });
      } else if (kind === "next") {
        go(idx + 1);
      } else if (kind === "results") {
        finish();
      } else if (kind === "submit") {
        if (!submitArmed && unansweredCount() > 0) { submitArmed = true; draw(); return; }
        finish();
      }
    }

    function go(i) {
      const input = $("#ans", root);
      if (input && !answers[idx].locked) answers[idx].value = input.value.trim();
      if (i < 0 || i >= n) return;
      idx = i;
      submitArmed = false;
      draw(true);
      window.scrollTo({ top: 0 });
    }

    function bind() {
      $$("[data-page]", root).forEach((b) => (b.onclick = () => showPage(cfg.materialId, +b.dataset.page)));
      $$(".opt", root).forEach((b) => (b.onclick = () => choose(+b.dataset.i)));
      $$("[data-go]", root).forEach((b) => (b.onclick = () => go(+b.dataset.go)));
      $("#prev", root).onclick = () => go(idx - 1);
      const actBtn = $("#act", root);
      if (actBtn) actBtn.onclick = () => act(actBtn.dataset.act);
      const skipBtn = $("#skip", root);
      if (skipBtn) skipBtn.onclick = skip;
      const early = $("#submit-early", root);
      if (early) early.onclick = () => {
        if (!submitArmed) { submitArmed = true; draw(); return; }
        finish();
      };
      $$("[data-self]", root).forEach((b) => (b.onclick = () => {
        const a = answers[idx];
        if (!a.locked) a.value = $("#ans", root)?.value.trim() || a.value;
        a.self = +b.dataset.self;
        if (a.ai) a.ai.overridden = a.self !== a.ai.points;
        a.locked = true;
        draw();
      }));
      const selfReveal = $("#self-reveal", root);
      if (selfReveal) selfReveal.onclick = () => {
        const a = answers[idx];
        a.value = $("#ans", root)?.value.trim() || a.value;
        a.shown = true;
        draw();
      };
      const input = $("#ans", root);
      if (input) input.addEventListener("input", () => {
        answers[idx].value = input.value.trim();
        if (answers[idx].value) answers[idx].skipped = false;
        if (exam) $$("[data-go]", root)[idx].className = bubbleClass(idx);
      });
    }

    const offKeys = onKeys((e) => {
      if (finished) return;
      const q = qs[idx];
      const typing = e.target.closest?.("input, textarea");
      if (e.key === "Enter") {
        if (typing && e.target.tagName === "TEXTAREA" && !e.ctrlKey) return;
        const b = $("#act", root);
        if (b) { e.preventDefault(); act(b.dataset.act); }
        return;
      }
      if (typing) return;
      if (e.key === "ArrowRight") { go(idx + 1); return; }
      if (e.key === "ArrowLeft") { go(idx - 1); return; }
      if (["single", "multi", "truefalse"].includes(q.type)) {
        const k = e.key.toUpperCase();
        let i = LETTERS.indexOf(k);
        if (i < 0 && /^[1-9]$/.test(e.key)) i = +e.key - 1;
        if (i >= 0) { e.preventDefault(); choose(i); }
      }
    });

    // ---------- časovač
    function updateTimer() {
      if (!deadline) return;
      const left = (deadline - Date.now()) / 1000;
      const el = $("#timer", root);
      if (el) {
        el.textContent = fmtTime(left);
        el.classList.toggle("low", left <= 60);
      }
      if (left <= 0 && !finished) finish(true);
    }
    if (deadline) timerId = setInterval(updateTimer, 500);

    // ======================================================== výsledky
    let recorded = false;
    function record(results, force = false) {
      if (recorded || cfg.retake || !cfg.id) return;
      if (results.pending > 0 && !force) return; // počká na ohodnotenie otvorených otázok
      recorded = true;
      Library.attempt(cfg.id, Math.max(0, results.points), n, Math.round((Date.now() - t0) / 1000)).then((sum) => {
        const el = $("#attempts", root);
        if (!sum || !el || retired || sum.history.length < 2) return;
        const h = sum.history;
        const diff = h[h.length - 1] - h[h.length - 2];
        el.innerHTML = `Tvoje pokusy: ${h.map((p, i) => i === h.length - 1 ? `<b>${p} %</b>` : `${p} %`).join(" → ")}` +
          (diff ? ` (${diff > 0 ? "zlepšenie" : "zhoršenie"} o ${Math.abs(diff)} ${plural(Math.abs(diff), "percentuálny bod", "percentuálne body", "percentuálnych bodov")})` : "");
        el.hidden = false;
      });
    }

    function compute() {
      let points = 0, pending = 0;
      const per = qs.map((q, i) => {
        const g = grade(q, answers[i]);
        points += g.points;
        if (g.status === "pending") pending++;
        return g;
      });
      points = Math.round(points * 100) / 100;
      return { per, points, pending, pct: percentOf(Math.max(0, points), n) };
    }

    function finish(timeUp = false) {
      if (finished) return;
      const input = $("#ans", root);
      if (input && !answers[idx].locked) answers[idx].value = input.value.trim();
      finished = true;
      clearInterval(timerId);
      offKeys();
      answers.forEach((a) => (a.locked = true));
      renderResults(timeUp);
    }

    let batchState = null; // null | "running" | "done" | chybová správa
    function gradeOpenInBatch() {
      const list = qs.map((q, i) => ({ q, a: answers[i] }))
        .filter(({ q, a }) => q.type === "open" && a.value && (a.self === undefined || a.self === null));
      if (!list.length || !aiAvailable() || batchState) return;
      batchState = "running";
      aiGrade(list, cfg.id)
        .then(() => { batchState = "done"; })
        .catch((err) => { batchState = err.message; })
        .finally(() => { if (finished && !retired) renderResults(false); });
    }

    function renderResults(timeUp) {
      gradeOpenInBatch();
      const r = compute();
      const [, letter, word] = gradeFor(r.pct);
      const passed = r.pct >= PASS_PCT;
      const need = pointsToPass(n);
      const secs = Math.round((Date.now() - t0) / 1000);
      const wrong = qs.filter((_, i) => r.per[i].points < 1);
      const pts = String(r.points).replace(".", ",").replace("-", "−");
      const count = (st) => r.per.filter((g) => g.status === st).length;
      const nRight = count("right"), nPart = count("part"), nWrong = count("wrong"), nSkipped = count("skipped"), nEmpty = count("empty");
      root.innerHTML = `
        ${timeUp ? `<p class="notice">Čas vypršal, test sa odovzdal automaticky.</p>` : ""}
        <section class="sheet results-head ${passed ? "passed" : "failed"}">
          <div class="stamp ${letter === "FX" ? "fx" : ""}" aria-label="Známka ${letter}">${letter}</div>
          <div>
            <p class="verdict">${passed ? "Prešiel si" : "Neprešiel si"}</p>
            <h2>${pts} z ${n} ${plural(n, "bodu", "bodov", "bodov")}, ${r.pct} %</h2>
            <div class="grade-word">${word}</div>
            <p>${passed
              ? `Na prechod treba ${need} ${plural(need, "bod", "body", "bodov")} (${PASS_PCT} %).`
              : `Na prechod treba ${need} ${plural(need, "bod", "body", "bodov")} (${PASS_PCT} %), chýba ti ${String(Math.max(0, Math.round((need - r.points) * 100) / 100)).replace(".", ",")}.`}
              Čas ${fmtTime(secs)}.</p>
            <p class="muted small">Správne ${nRight}${nPart ? `, čiastočne ${nPart}` : ""}, zlé ${nWrong}${penalty && nWrong ? ` (−${nWrong} ${plural(nWrong, "bod", "body", "bodov")})` : ""}, neodpovedané ${nSkipped + nEmpty}.${penalty && r.points < 0 ? " Záporný súčet sa pri známke berie ako 0 %." : ""}</p>
            ${batchState === "running" ? `<p class="notice" role="status">AI hodnotí otvorené otázky, známka sa o chvíľu prepočíta…</p>`
              : r.pending ? `<p class="warn">${batchState && batchState !== "done" ? `AI hodnotenie sa nepodarilo (${esc(batchState)}). ` : ""}Ohodnoť ešte ${r.pending} ${plural(r.pending, "otvorenú otázku", "otvorené otázky", "otvorených otázok")} nižšie, známka sa prepočíta.</p>` : ""}
          </div>
        </section>
        <p id="attempts" class="attempts" hidden></p>
        <div class="grade-scale" aria-label="Stupnica">${GRADES.map(([min, l]) =>
          `<span class="${l === letter ? "on" : ""} ${min < PASS_PCT ? "fail" : ""}"><b>${l}</b>${min ? ` od ${min} %` : ` pod ${PASS_PCT} %`}</span>`).join("")}</div>
        <div class="results-actions">
          ${wrong.length ? `<button class="primary" id="retake-wrong">Zopakovať chybné (${wrong.length})</button>` : ""}
          <button class="secondary" id="retake-all">${cfg.retake ? "Skúsiť znova" : "Skúsiť celý test znova"}</button>
          <button class="ghost" id="new-from-same">Nový test z rovnakého materiálu</button>
          <button class="ghost" id="print">Vytlačiť</button>
        </div>
        <div class="review">${qs.map((q, i) => reviewItem(q, answers[i], r.per[i], i)).join("")}</div>`;
      math(root);
      // odchod z výsledkov: ulož pokus (aj s neohodnotenými otvorenými = 0 b.) a nič už nekresli
      const leave = () => { record(compute(), true); retired = true; };
      $("#retake-wrong", root)?.addEventListener("click", () => leave() ||
        start(root, wrong.map(original), { ...cfg, retake: true,
          notice: `Opakuješ ${wrong.length} ${plural(wrong.length, "otázku", "otázky", "otázok")}, ktoré nevyšli.` }));
      // opakovanie chybných ostáva opakovaním (nezapisuje sa ako celý pokus)
      $("#retake-all", root).onclick = () => { leave(); start(root, questions, { ...cfg, notice: "" }); };
      $("#new-from-same", root).onclick = () => Session.backToBuilder();
      $("#print", root).onclick = () => window.print();
      $$("[data-page]", root).forEach((b) => (b.onclick = () => showPage(cfg.materialId, +b.dataset.page)));
      $$("[data-grade]", root).forEach((b) => (b.onclick = () => {
        const a = answers[+b.dataset.q];
        a.self = +b.dataset.grade;
        if (a.ai) a.ai.overridden = a.self !== a.ai.points;
        renderResults(false);
      }));
      record(r);
      window.scrollTo({ top: 0 });
    }

    // otázka v pôvodnom poradí možností (pre zopakovanie)
    function original(q) {
      return questions[qs.indexOf(q)];
    }

    function reviewItem(q, a, g, i) {
      const pts = `${String(g.points).replace(".", ",").replace("-", "−")} b.`;
      let body = "";
      if (["single", "multi", "truefalse"].includes(q.type)) {
        const sel = q.type === "multi" ? (a.value || []) : [a.value];
        body = "<ul>" + q.options.map((o, k) => {
          const cls = q.correct.includes(k) ? "right" : sel.includes(k) ? "wrong" : "";
          const mark = sel.includes(k) ? " (tvoja odpoveď)" : "";
          return `<li class="${cls}">${LETTERS[k]}) ${esc(o)}${mark}</li>`;
        }).join("") + "</ul>";
      } else {
        body = `<p class="yours">Tvoja odpoveď: ${yourText(q, a)}</p>
                <p><b>${q.type === "open" ? "Vzorová odpoveď" : "Správne"}:</b> ${correctText(q)}</p>`;
      }
      const selfBtns = q.type === "open" && a.value ? aiGradeHTML(a.ai) + overrideHTML(a, i) : "";
      return `<article class="sheet review-item ${g.status === "pending" || g.status === "empty" ? (g.status === "empty" ? "wrong" : "") : g.status}">
        <h3><span class="pts">${g.status === "pending" ? "?" : pts}</span>${i + 1}. ${esc(q.question)}</h3>
        ${figureHTML(q, cfg.materialId)}
        ${body}${selfBtns}
        ${q.explanation ? `<p class="expl">${esc(q.explanation)}</p>` : ""}
        ${sourceHTML(q, cfg.materialId)}
      </article>`;
    }

    // rozpracovaný test: pred odchodom sa opýtaj (odpovede by sa stratili)
    App.leaveGuard = () => !finished && answers.some((a) => a.skipped || (a.value !== null && a.value !== ""));
    App.cleanup = () => {
      retired = true;
      App.leaveGuard = null;
      clearInterval(timerId);
      offKeys();
      if (finished) record(compute(), true); // neohodnotené otvorené otázky = 0 b.
    };
    draw();
  }

  return { start, grade: gradeAnswer, norm, parseNumber };
})();
