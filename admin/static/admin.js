// uzbench admin: kichik progressiv qo'shimchalar. DOM faqat textContent bilan quriladi (innerHTML yo'q).
"use strict";
(() => {
const CSRF = document.body.dataset.csrf || "";
const P = document.body.dataset.prefix || "";  // aichat.rifqat.uz/uzbench/admin orqali ochilganda
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const money = v => v == null ? "—" : "$" + Number(v).toFixed(2);
const el = (tag, props = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") e.className = v; else if (k === "text") e.textContent = v;
    else if (k === "style") e.style.cssText = v; else e.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k != null) e.append(k);
  return e;
};
const api = async (url, body) => {
  const r = await fetch(P + url, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json", "X-CSRF-Token": CSRF}, body: JSON.stringify(body)});
  if (r.status === 401) { location.href = P + "/login"; throw new Error("login"); }
  const j = await r.json().catch(() => ({error: "HTTP " + r.status}));
  if (!r.ok) throw new Error(j.error || j.detail || "HTTP " + r.status);
  return j;
};
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const pollJob = async (jid, onTick) => {
  for (;;) {
    const j = await api("/api/jobs/" + jid);
    if (j.status !== "running") return j;
    onTick && onTick();
    await new Promise(r => setTimeout(r, 1500));
  }
};

// Tasdiq so'raydigan formalar
$$("select[data-autosubmit]").forEach(s => s.addEventListener("change", () => s.form.submit()));
$$("form[data-confirm]").forEach(f => f.addEventListener("submit", e => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));

// ---------- Yangi baholash ----------
const nr = $("#newrun");
if (nr) {
  const boxes = $$('input[name="models"]', nr);
  const thinks = $$(".think select", nr);
  const mode = () => ($('input[name="mode"]:checked', nr) || {}).value || "min";
  // Kartochkadagi "Avto" rejimga moslanadi; rejimdan farq qiladigan qo'lda tanlov belgilanadi
  const syncThink = () => {
    const md = mode();
    thinks.forEach(sel => {
      sel.options[0].textContent = "Avto: " + sel.dataset[md + "L"];
      const manual = sel.value !== "auto" && sel.value !== sel.dataset[md];
      sel.classList.toggle("manual", manual);
      sel.nextElementSibling.hidden = !manual;
    });
  };
  const start = $("#start"), warn = $("#est-warn");
  const startDisabled = start.disabled;
  $$("[data-sel]", nr).forEach(b => b.addEventListener("click", () => {
    boxes.forEach(x => x.checked = b.dataset.sel === "all" || (b.dataset.sel === "open" && x.dataset.open === "1"));
    update();
  }));
  let seq = 0;
  const estimate = debounce(async () => {
    const my = ++seq;
    const body = {models: boxes.filter(x => x.checked).map(x => x.value),
      suites: $$('input[name="suites"]:checked', nr).map(x => x.value),
      limit: ($('input[name="limit"]:checked', nr) || {}).value || "", judge: nr.judge.value.trim(),
      mode: mode(), reasoning: Object.fromEntries(thinks.map(s => [s.name.slice(2), s.value]))};
    const problems = [];
    if (!body.models.length) problems.push("Kamida bitta model tanlang.");
    if (!body.suites.length) problems.push("Kamida bitta savollar to'plamini tanlang.");
    if (problems.length) { show(null, problems); return; }
    try {
      const e = await api("/api/estimate", body);
      if (my !== seq) return;
      const budget = Number($("#budget").value || 0);
      if (e.total > budget) problems.push(`Taxminiy narx byudjetdan oshadi. Modellar yoki to'plamni kamaytiring, yoki chegarani oshiring.`);
      if (e.total > e.month_left) problems.push(`Oylik limitdan ${money(e.month_left)} qolgan.`);
      if (e.unknown.length) problems.push(`Narxi noma'lum: ${e.unknown.join(", ")}. Bu modellar hisobga olinmadi.`);
      if (e.manual.length) problems.push(`Qo'lda: ${e.manual.join(", ")} thinking'i rejimdan farq qiladi. Natijalarni solishtirishda buni hisobga oling.`);
      show(e, problems);
    } catch (err) { if (my === seq) show(null, [err.message]); }
  }, 250);
  const show = (e, problems) => {
    $("#est-total").textContent = e ? money(e.total) : "—";
    const h = e ? (e.minutes >= 60 ? `${Math.floor(e.minutes / 60)} soat ${e.minutes % 60} daq` : `${e.minutes} daqiqa`) : "";
    $("#est-sub").textContent = e ? `${e.answers.toLocaleString("ru-RU")} javob · ${e.tasks} topshiriq · taxminan ${h}` : "";
    $("#est-rows").replaceChildren(...(e ? e.rows.map(r => el("div", {}, el("span", {text: r.model + (r.think ? " · " + r.think : ""), title: r.model}), el("b", {text: money(r.cost)}))) : []));
    if (e && e.calibrated) $("#est-cal").textContent = "oldingi baholashlardagi haqiqiy token soni hisobga olindi, lekin ±25% farq bo'lishi mumkin";
    warn.hidden = !problems.length;
    warn.replaceChildren(...problems.map(p => el("div", {text: p})));
    start.disabled = startDisabled || problems.some(p => !p.startsWith("Narxi noma'lum") && !p.startsWith("Qo'lda"));
  };
  const update = () => { syncThink(); $("#nsel").textContent = `${boxes.filter(x => x.checked).length} / ${boxes.length} tanlangan`; estimate(); };
  nr.addEventListener("input", update);
  nr.addEventListener("change", update);
  update();
}

// ---------- Jarayon ----------
const run = $("#run");
if (run && run.dataset.status === "running") {
  const STATE = {done: ["ok", "tugadi"], run: ["run", "ishlayapti"], err: ["bad", "xato"], wait: ["mut", "navbatda"]};
  const STATUS = {running: "ishlayapti", finished: "tugadi", stopped: "to'xtatildi", failed: "xato", interrupted: "uzilib qoldi"};
  const tick = async () => {
    let p;
    try { p = await api(`/api/runs/${encodeURIComponent(run.dataset.id)}/progress`); } catch { return setTimeout(tick, 5000); }
    $("#pct").textContent = p.pct + "%";
    $("#bar").style.width = p.pct + "%";
    $("#status").textContent = STATUS[p.status] || p.status;
    $("#sub").textContent = `${p.done} / ${p.expected} topshiriq` + (p.failed ? ` · ${p.failed} ta xato` : "");
    $("#cost").textContent = money(p.cost);
    $("#failed").textContent = p.failed;
    $("#rows").replaceChildren(...p.rows.map(r => el("tr", {},
      el("td", {}, el("b", {text: r.model}), r.think ? [el("br"), el("small", {class: "note", text: "thinking: " + r.think + (r.manual ? " · qo'lda" : "")})] : null),
      el("td", {}, el("span", {class: "cells"}, r.cells.map(c => el("i", {class: c.st, title: c.label})))),
      el("td", {class: "r", text: `${r.done} / ${r.total}`}),
      el("td", {}, el("span", {class: "pill " + STATE[r.state][0], text: STATE[r.state][1]})))));
    $("#events").replaceChildren(...p.events.map(e => el("li", {}, el("time", {text: e.t.slice(11, 16)}), el("span", {text: e.m}))));
    const log = $("#log"), atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 20;
    log.textContent = p.log;
    if (atBottom) log.scrollTop = log.scrollHeight;
    if (p.status !== "running") return setTimeout(() => location.reload(), 1200);
    setTimeout(tick, 3000);
  };
  setTimeout(tick, 2000);
}

// ---------- Natijalar va e'lon ----------
const pv = $("#preview");
if (pv) {
  const rid = pv.dataset.run, msg = $("#preview-msg"), btn = $("#preview-btn");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    msg.textContent = "Hisoblanmoqda…";
    try {
      const {job} = await api(`/api/results/${encodeURIComponent(rid)}/preview`, {});
      let dots = 0;
      const j = await pollJob(job, () => { msg.textContent = "Hisoblanmoqda" + ".".repeat(++dots % 4); });
      if (j.status === "error") throw new Error(j.msg);
      renderPreview(j.result);
    } catch (e) { msg.textContent = "Xato: " + e.message; }
    btn.disabled = false;
  });
  const renderPreview = res => {
    msg.textContent = res.site_version ? `Yangi versiya ${res.version} saytdagi ${res.site_version} bilan solishtirildi. O'rtacha ball, 0–100.` : `Saytda solishtiriladigan haqiqiy natija yo'q: bu ${res.version} bo'ladi.`;
    const tb = $("#preview-table tbody");
    tb.replaceChildren(...res.board.map(r => {
      const p = r.prev && typeof r.prev === "object" ? r.prev : null;
      const mv = r.prev === null ? ["yangi", "var(--run)"] : p && p.rank && r.rank ? (p.rank > r.rank ? ["▲" + (p.rank - r.rank), "var(--ok)"] : p.rank < r.rank ? ["▼" + (r.rank - p.rank), "var(--bad)"] : ["", ""]) : ["", ""];
      const d = p && p.avg != null && r.avg != null ? r.avg - p.avg : null;
      return el("tr", {},
        el("td", {}, el("b", {text: r.rank ?? "—"}), " ", el("span", {text: mv[0], style: `font-size:12px;color:${mv[1]}`})),
        el("td", {}, el("b", {text: r.n}), " ", el("span", {class: "pill " + (r.t === "o" ? "open" : "closed"), text: r.t === "o" ? "ochiq" : "yopiq"})),
        el("td", {}, el("div", {style: "display:flex;align-items:center;gap:8px"},
          el("div", {class: "meter", style: "flex:1"}, el("i", {style: `width:${r.avg ?? 0}%;background:${r.t === "o" ? "#10a3b5" : "var(--lap)"}`})),
          el("b", {text: r.avg == null ? "—" : r.avg.toFixed(1), style: "width:2.8em;text-align:right"}))),
        el("td", {class: "r note", text: p && p.avg != null ? p.avg.toFixed(1) : "—"}),
        el("td", {class: "r", text: d == null ? "—" : (d >= 0 ? "+" : "−") + Math.abs(d).toFixed(1), style: `font-weight:600;color:${d == null ? "var(--mut)" : d >= 0 ? "var(--ok)" : "var(--bad)"}`}));
    }));
    $("#preview-table").hidden = false;
    $("#checks").replaceChildren(...res.checks.map(c => el("li", {}, el("i", {class: c.ok ? "y" : "n", text: c.ok ? "✓" : "!", "aria-label": c.ok ? "yaxshi" : "diqqat"}),
      el("span", {}, el("b", {text: c.t}), " ", el("span", {class: "note", style: "font-size:14px", text: c.d})))));
    $("#checks-card").hidden = false;
  };
  const conf = $("#pub-confirm"), pub = $("#pub-btn"), out = $("#pub-result");
  if (conf) {
    conf.addEventListener("change", () => pub.disabled = !conf.checked);
    pub.addEventListener("click", async () => {
      pub.disabled = true;
      out.className = "note"; out.textContent = "E'lon qilinmoqda: eksport va yuborish…";
      try {
        const {job} = await api(`/api/results/${encodeURIComponent(rid)}/publish`, {version: $("#pub-version").value.trim(), note: $("#pub-note").value.trim(), confirm: conf.checked});
        const j = await pollJob(job);
        if (j.status === "error") throw new Error(j.msg);
        out.className = "flash ok"; out.textContent = `${j.result.version} e'lon qilindi. ${j.result.msg}`;
      } catch (e) { out.className = "flash bad"; out.textContent = "E'lon qilinmadi: " + e.message; pub.disabled = false; }
    });
  }
}

// ---------- Model katalogi ----------
const cat = $("#cat");
if (cat) {
  const search = async () => {
    try {
      const r = await api("/api/catalog?q=" + encodeURIComponent($("#cat-q").value));
      $("#cat-total").textContent = `OpenRouter katalogida ${r.total} model. Qo'shilgan model avval kichik sinovdan o'tkazilsin: format va o'zbekcha javobni tekshirish uchun.`;
      cat.replaceChildren(...(r.models.length ? r.models.map(m => el("div", {style: "display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;padding:12px 14px;border:1px solid #e6ebf2;border-radius:10px"},
        el("span", {style: "flex:1 1 260px;min-width:0;line-height:1.35"}, el("b", {text: m.name}), " ", el("span", {class: "pill " + (m.open ? "open" : "closed"), text: m.open ? "ochiq" : "yopiq"}), el("br"), el("span", {class: "mono note", text: m.id})),
        el("span", {class: "note", style: "font-size:14px", text: `${m.ctx ? Math.round(m.ctx / 1000) + "K kontekst · " : ""}$${m.pin} / $${m.pout}`}),
        m.added ? el("span", {style: "font-weight:600;color:var(--ok);font-size:14px;padding:0 14px", text: "Ro'yxatda ✓"})
          : el("form", {method: "post", action: P + "/models/add", class: "inline"}, el("input", {type: "hidden", name: "csrf", value: CSRF}),
              el("input", {type: "hidden", name: "model", value: "openrouter/" + m.id}), el("button", {class: "btn blue sm", type: "submit", text: "+ Qo'shish"}))))
        : [el("p", {class: "note", text: "Topilmadi."})]));
    } catch (e) { $("#cat-total").textContent = "Katalog yuklanmadi: " + e.message; }
  };
  $("#cat-q").addEventListener("input", debounce(search, 250));
  search();
}
})();
