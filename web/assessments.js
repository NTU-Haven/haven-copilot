"use strict";
// 量表（選填） (ticket 05; in the side drawer since UX3 ticket 09): the therapist copies a paper BSRS-5 into the
// session. The server holds the questions, adds up the total and keeps every revision; this page
// only shows them. Loaded after app.js and uses its helpers (el, api, post, busy, toast, put).
// All text goes in as text nodes. The questionnaire is not part of the signed note.

let assessmentDefs = null; // GET /api/assessments/instruments, fetched once

async function loadAssessmentDefs() {
  if (!assessmentDefs) assessmentDefs = await api("/api/assessments/instruments");
  return assessmentDefs;
}

// ---------- state of this session's questionnaires (UX3 ticket 09) ----------
// The status line carries one entry (scaleEntry) that says what is filled in; the questionnaires
// themselves live in the side drawer (kind "assessments", drawerSpecs in app.js). Only a number
// goes in the entry: no colour and no band, whatever HAVEN_CLINICAL_AIDS says.
let scales = null; // { sid, current: {BSRS5, CLINICIAN6}, failed } for the open session; null while loading

const SCALES_NOTE = "選填，不會簽入紀錄，也不會出現在匯出檔裡；確認紀錄後仍可補填或修改。";

// 「量表：BSRS-5 13・心理師評估 未填」, or null while it is not known yet.
function scaleEntryText() {
  if (!scales || !session || scales.sid !== session.session_id) return null;
  if (scales.failed) return "量表：載入失敗，按此重試";
  const b = scales.current.BSRS5, c = scales.current.CLINICIAN6;
  return `量表：${b ? `BSRS-5 ${b.data.total}` : "BSRS-5 未填"}・心理師評估 ${c ? "已填" : "未填"}`;
}

function scaleDrawerShowing() {
  return drawerOpen && !!drawerSpec && drawerSpec.kind === "assessments";
}

// The status line's right side. A failed load retries; otherwise it opens or closes the drawer.
function scaleEntry() {
  const text = scaleEntryText();
  if (!text) return null;
  if (scales.failed) return el("button", { type: "button", class: "scales-entry", id: "scales-btn", onclick: () => decorateAssessments(session) }, text);
  return el("button", { type: "button", class: "scales-entry", id: "scales-btn", "data-drawer-kind": "assessments", "aria-controls": "drawer",
    "aria-expanded": String(scaleDrawerShowing()), onclick: (e) => toggleDrawer("assessments", e.currentTarget) }, text);
}

// Show the questionnaires in the drawer (the dashboard's click-through, the sign-area reminder).
function openScalesDrawer(trigger) {
  if (!drawerSpecs.assessments) return;
  showDrawerKind("assessments");
  openDrawer(trigger);
}

// In the sign area: shown only while neither questionnaire has a current version, and only on a
// draft. It is a reminder: signTodo, ready_to_sign and the sign button never look at it.
function renderScaleReminder() {
  const box = document.getElementById("sign-scales");
  if (!box) return;
  const show = !!session && !session.signed && !!scales && !scales.failed && scales.sid === session.session_id
    && !scales.current.BSRS5 && !scales.current.CLINICIAN6;
  if (box.hidden === !show) return;
  box.hidden = !show;
  put(box, show ? [el("span", {}, "這次還沒填量表（選填） "),
    el("button", { type: "button", id: "sign-scales-btn", onclick: (e) => openScalesDrawer(e.currentTarget) }, "填寫")] : null);
}

function scalesSaved(instrument, record) {
  if (!scales || !session || scales.sid !== session.session_id) return;
  scales.current[instrument] = record;
  renderStatusLine();
  renderScaleReminder();
}

// Called by renderSession after the page is drawn, on a signed note too. It builds the drawer's
// content at once (the entry and the dashboard click-through need it) and fills it when loaded.
// reopen: the drawer was showing the questionnaires before this redraw (or a reload): show them again.
async function decorateAssessments(r, reopen) {
  if (!r) return;
  const sid = r.session_id;
  const keep = reopen === undefined ? scaleDrawerShowing() : !!reopen;
  const tabBsrs = el("button", { type: "button", role: "tab", class: "assessment-tab", "aria-selected": "true", id: "tab-bsrs5" }, "BSRS-5");
  const tabClin = el("button", { type: "button", role: "tab", class: "assessment-tab", "aria-selected": "false", id: "tab-clinician6" }, "心理師評估");
  const body = el("div", { id: "assessment-body", class: "assessments-body", role: "tabpanel", "aria-labelledby": "tab-bsrs5" }, el("p", { class: "muted" }, "載入中…"));
  const spec = {
    kind: "assessments", className: "assessments", focus: '.assessment-tab[aria-selected="true"]',
    title: "量表（選填）", pinTitle: "釘住：量表留在右側，紀錄往左移（視窗 1440 px 以上）", closeLabel: "關閉量表（Esc）",
    body: [el("p", { class: "draft-sub", id: "scales-note" }, SCALES_NOTE),
      el("div", { class: "assessment-tabs", role: "tablist" }, tabBsrs, tabClin), body],
  };
  drawerSpecs.assessments = spec;
  scales = null;
  if (keep) setDrawerContent(spec);
  renderStatusLine();
  renderScaleReminder();
  const stale = () => !session || session.session_id !== sid || drawerSpecs.assessments !== spec;
  try {
    const [defs, current] = await Promise.all([loadAssessmentDefs(), api(`/api/sessions/${encodeURIComponent(sid)}/assessments`)]);
    if (stale()) return; // the therapist moved to another page meanwhile
    scales = { sid, current: { BSRS5: current.BSRS5 || null, CLINICIAN6: current.CLINICIAN6 || null } };
    const show = (which) => {
      tabBsrs.setAttribute("aria-selected", which === "bsrs5" ? "true" : "false");
      tabClin.setAttribute("aria-selected", which === "clinician6" ? "true" : "false");
      body.setAttribute("aria-labelledby", `tab-${which}`);
      if (which === "bsrs5") drawBsrs5(body, sid, defs.BSRS5, scales.current.BSRS5);
      else drawClinician6(body, sid, defs.CLINICIAN6, scales.current.CLINICIAN6);
    };
    tabBsrs.addEventListener("click", () => show("bsrs5"));
    tabClin.addEventListener("click", () => show("clinician6"));
    show("bsrs5");
  } catch (err) {
    if (stale()) return;
    scales = { sid, failed: true };
    put(body, el("p", { class: "muted", role: "alert" }, `量表載入失敗：${err.message}`));
  }
  renderStatusLine();
  renderScaleReminder();
}

// A row of segmented buttons that behaves as one radio group (UX3 ticket 10). Buttons are
// role="radio" with a roving tabindex: Tab enters the row once, the arrow keys (and Home/End) move
// and choose, a typed digit chooses that score. The chosen one is solid ink, bold and underlined,
// so it does not rely on colour. Every button's accessible name is its full text.
// options: [{value, text, name?, title?}]; value() is the chosen value or null.
function segmented(label, options, initial, onPick) {
  let chosen = null, locked = false;
  const buttons = options.map((o) => el("button", { type: "button", role: "radio", class: "segbtn", "data-value": o.value,
    title: o.title || o.name || o.text, "aria-label": o.name || o.text, "aria-checked": "false", tabindex: "-1" }, o.text));
  const node = el("div", { class: "segbtns", role: "radiogroup", "aria-label": label }, buttons);
  const paint = () => {
    const tab = buttons.findIndex((_, i) => options[i].value === chosen);
    buttons.forEach((btn, i) => {
      const on = options[i].value === chosen;
      btn.setAttribute("aria-checked", String(on));
      btn.classList.toggle("on", on);
      btn.tabIndex = (tab < 0 ? i === 0 : i === tab) && !locked ? 0 : -1;
    });
  };
  const pick = (i, focus) => {
    if (locked) return;
    chosen = options[i].value;
    paint();
    if (focus) buttons[i].focus();
    if (onPick) onPick(chosen);
  };
  buttons.forEach((btn, i) => btn.addEventListener("click", () => pick(i, false)));
  node.addEventListener("keydown", (e) => {
    if (locked || e.altKey || e.ctrlKey || e.metaKey) return;
    const at = buttons.indexOf(document.activeElement);
    const last = buttons.length - 1;
    let to = -1;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") to = at < 0 ? 0 : Math.min(at + 1, last);
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") to = at < 0 ? 0 : Math.max(at - 1, 0);
    else if (e.key === "Home") to = 0;
    else if (e.key === "End") to = last;
    else to = options.findIndex((o) => o.value.length === 1 && o.value === e.key);
    if (to < 0) return;
    e.preventDefault();
    pick(to, true);
    if (e.key.length === 1 && node.onDigit) node.onDigit(); // a typed digit moves on to the next question
  });
  chosen = initial === undefined ? null : initial;
  paint();
  return {
    node, value: () => chosen,
    set(v) { chosen = v; paint(); },
    lock(on) { locked = on; buttons.forEach((btn) => { btn.disabled = on; }); node.classList.toggle("locked", on); paint(); },
  };
}

function drawBsrs5(body, sid, def, record) {
  const form = el("form", { class: "bsrs5-form", id: "bsrs5-form" });
  const groups = def.items.map((item, i) => {
    const seg = segmented(`${item.no}. ${item.text}`, def.levels.map((lv) => ({ value: String(lv.score), text: String(lv.score), name: `${lv.score} ${lv.label}` })),
      record ? String(pick(record.data, item.no)) : null);
    seg.node.onDigit = () => { const next = groups[i + 1]; if (next) next.seg.node.querySelector('[tabindex="0"]').focus(); };
    const row = el("div", { class: `bsrs5-item${item.scored ? "" : " apart"}` },
      el("span", { class: "bsrs5-q" }, `${item.no}. ${item.text}`, item.scored ? null : el("small", {}, "（另計，不加進總分）")), seg.node);
    return { item, seg, row };
  });
  const scale = el("div", { class: "bsrs5-scale", "aria-hidden": "true" }, def.levels.map((lv) => el("span", {}, `${lv.score} ${lv.label}`)));
  const result = el("p", { class: "bsrs5-result", id: "bsrs5-result", role: "status", "aria-live": "polite" });
  const save = el("button", { type: "submit", class: "primary", id: "bsrs5-save" }, record ? "儲存修改" : "儲存");
  add(form, el("p", { class: "muted" }, def.instructions), scale,
    groups.filter((g) => g.item.scored).map((g) => g.row),
    el("div", { class: "bsrs5-apart" }, groups.filter((g) => !g.item.scored).map((g) => g.row)),
    result, el("div", { class: "actions" }, save));
  let revision = record ? record.revision : 0;
  showBsrs5Result(result, record);
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const answers = groups.map((g) => (g.seg.value() === null ? null : Number(g.seg.value())));
    const first = answers.indexOf(null);
    if (first >= 0) { put(result, el("span", { class: "problem" }, `第 ${first + 1} 題還沒有選。`)); groups[first].seg.node.querySelector("button").focus(); reveal(result); return; }
    busy(save, "儲存中", async () => {
      try {
        const out = await post(`/api/sessions/${encodeURIComponent(sid)}/assessments`,
          { instrument: "BSRS5", data: { items: answers.slice(0, 5), suicide_item: answers[5] }, base_revision: revision });
        revision = out.assessment.revision;
        showBsrs5Result(result, out.assessment);
        scalesSaved("BSRS5", out.assessment);
        save.textContent = "儲存修改";
        toast("量表已儲存。");
      } catch (err) {
        put(result, el("span", { class: "problem" }, err.message));
        if (err.status === 409) put(result, el("span", { class: "problem" }, err.message, " "),
          el("button", { type: "button", onclick: () => decorateAssessments(session) }, "重新載入量表"));
        reveal(result);
      }
    });
  });
  put(body, form);
}

// An error under the questionnaire is shown in the drawer's own scroll area: bring it into view.
function reveal(node) {
  node.scrollIntoView({ block: "nearest" });
}

// 心理師評估: six items, each 1-7 or 未評估 (null, not 1), a basis once there is a score, and
// the 涉及 options. Questions, level texts, options and the CGI-S note all come from the server.
function drawClinician6(body, sid, def, record) {
  const form = el("form", { class: "clin6-form", id: "clin6-form" });
  const saved = record ? record.data.items : [];
  const result = el("p", { class: "bsrs5-result", id: "clin6-result", role: "status", "aria-live": "polite" });
  const save = el("button", { type: "submit", class: "primary", id: "clin6-save" }, record ? "儲存修改" : "儲存");
  let openCard = null; // one item open at a time, none at first
  const toggle = (card, on) => {
    if (on && openCard && openCard !== card) openCard.setOpen(false);
    card.setOpen(on);
    openCard = on ? card : (openCard === card ? null : openCard);
  };
  const cards = def.items.map((item) => clinItem(def, item, saved[item.no - 1], toggle));
  add(form, el("ul", { class: "muted clin6-instructions" }, def.instructions.map((t) => el("li", {}, t))),
    el("div", { class: "clin6-list" }, cards.map((c) => c.node)), result, el("div", { class: "actions" }, save));
  let revision = record ? record.revision : 0;
  showClinResult(result, record);
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const items = cards.map((c) => c.read());
    const first = items.indexOf(null);
    if (first >= 0) {
      put(result, el("span", { class: "problem" }, `第 ${first + 1} 題還沒有回答（選分數或「${def.unrated_label}」）。`));
      toggle(cards[first], true);
      reveal(result);
      return;
    }
    busy(save, "儲存中", async () => {
      try {
        const out = await post(`/api/sessions/${encodeURIComponent(sid)}/assessments`,
          { instrument: "CLINICIAN6", data: { items }, base_revision: revision });
        revision = out.assessment.revision;
        showClinResult(result, out.assessment);
        scalesSaved("CLINICIAN6", out.assessment);
        save.textContent = "儲存修改";
        toast("量表已儲存。");
      } catch (err) {
        put(result, el("span", { class: "problem" }, err.message, " "));
        if (err.status === 409) add(result, el("button", { type: "button", onclick: () => decorateAssessments(session) }, "重新載入量表"));
        reveal(result);
      }
    });
  });
  put(body, form);
}

// One question as an accordion row: a header button (title and a one-line summary) and a panel.
// read() gives the answer object, or null while nothing is chosen.
function clinItem(def, item, answer, toggle) {
  const id = `clin6-${item.no}`;
  const scoreOpts = item.levels.map((lv) => ({ value: String(lv.score), text: String(lv.score), name: `${lv.score} 分：${lv.text}` }))
    .concat([{ value: "", text: def.unrated_label, name: def.unrated_label }]);
  const score = segmented(`${item.no}. ${item.title}`, scoreOpts, answer ? (answer.score === null ? "" : String(answer.score)) : null, () => sync());
  const basis = segmented("依據", def.bases.map((b) => ({ value: b.id, text: b.label, title: b.hint, name: `${b.label}（${b.hint}）` })),
    answer && answer.basis ? answer.basis : null, () => sync());
  const levels = el("details", { class: "clin6-levels" }, el("summary", {}, "各級說明"),
    el("ol", {}, item.levels.map((lv) => el("li", { value: lv.score }, lv.text))));
  const inv = item.involves.map((o) => el("label", { class: "bsrs5-level" },
    el("input", { type: "checkbox", name: `${id}-inv`, value: o.id, checked: !!answer && answer.involves.includes(o.id) }), ` ${o.label}`));
  const involves = inv.length ? el("div", { class: "clin6-involves" }, el("span", {}, "涉及："), inv) : null;
  const other = item.other ? el("input", { type: "text", class: "clin6-other", name: `${id}-other`, maxlength: def.other_max,
    placeholder: "其他（短文字）", "aria-label": `第 ${item.no} 題其他`, value: (answer && answer.other) || "" }) : null;
  const summary = el("span", { class: "clin6-sum" });
  const head = el("button", { type: "button", class: "clin6-head", id: `${id}-head`, "aria-expanded": "false", "aria-controls": `${id}-panel` },
    el("span", { class: "clin6-title" }, `${item.no} ${item.title}`), summary);
  const panel = el("div", { class: "clin6-panel", id: `${id}-panel`, role: "group", "aria-labelledby": `${id}-head`, hidden: true },
    el("div", { class: "clin6-row" }, score.node), levels,
    el("div", { class: "clin6-basis" }, el("span", {}, "依據："), basis.node), involves, other,
    item.note ? el("small", { class: "clin6-note" }, item.note) : null);
  const node = el("div", { class: "clin6-item" }, head, panel);
  const boxes = () => [...node.querySelectorAll(`input[name="${id}-inv"]`)];
  const labelOf = (arr, key, v) => (arr.find((x) => x[key] === v) || {}).label;
  function sync() { // 未評估 takes no basis, involves or other: clear and grey them out; the other text needs 其他 ticked
    const off = score.value() === "";
    if (off) basis.set(null);
    basis.lock(off);
    for (const box of boxes()) { box.disabled = off; if (off) box.checked = false; }
    if (other) {
      const ticked = boxes().some((b) => b.value === "other" && b.checked);
      other.disabled = off || !ticked;
      if (other.disabled) other.value = "";
    }
    const v = score.value();
    put(summary, v === null ? "未填" : v === "" ? def.unrated_label
      : `${v} 分・${basis.value() ? labelOf(def.bases, "id", basis.value()) : "未選依據"}`);
    node.classList.toggle("unfilled", v === null);
  }
  node.addEventListener("change", sync);
  head.addEventListener("click", () => toggle(card, panel.hidden));
  const card = {
    node,
    setOpen(on) { panel.hidden = !on; head.setAttribute("aria-expanded", String(on)); node.classList.toggle("open", on); },
    read() {
      const v = score.value();
      if (v === null) return null;
      if (v === "") return { score: null, basis: null, involves: [] };
      const out = { score: Number(v), basis: basis.value(), involves: boxes().filter((i) => i.checked).map((i) => i.value) };
      if (other && other.value.trim()) out.other = other.value.trim();
      return out;
    },
  };
  sync();
  return card;
}

function showClinResult(node, record) {
  if (!record) { put(node, "尚未填寫。"); return; }
  put(node, "已儲存。", el("small", {}, `第 ${record.revision} 版・${fmtAudioTime(record.created_at)}${record.created_by ? "・" + record.created_by : ""}`));
}

function pick(data, no) {
  return no <= 5 ? data.items[no - 1] : data.suicide_item;
}

// The numbers shown are the server's: the total and the band come back with the record.
function showBsrs5Result(node, record) {
  if (!record) { put(node, "尚未填寫。"); return; }
  put(node, `前 5 題總分 ${record.data.total}（${record.band}）；第 6 題（自殺想法）${record.data.suicide_item} 分，另計。`,
    el("small", {}, `第 ${record.revision} 版・${fmtAudioTime(record.created_at)}${record.created_by ? "・" + record.created_by : ""}`));
}
