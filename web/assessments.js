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

function drawBsrs5(body, sid, def, record) {
  const form = el("form", { class: "bsrs5-form", id: "bsrs5-form" });
  const rows = def.items.map((item) => el("fieldset", { class: `bsrs5-item${item.scored ? "" : " apart"}` },
    el("legend", {}, `${item.no}. ${item.text}`, item.scored ? null : el("small", {}, "（另計，不加進總分）")),
    def.levels.map((lv) => el("label", { class: "bsrs5-level" },
      el("input", { type: "radio", name: `bsrs5-${item.no}`, value: String(lv.score), checked: !!record && pick(record.data, item.no) === lv.score }),
      ` ${lv.score} ${lv.label}`))));
  const result = el("p", { class: "bsrs5-result", id: "bsrs5-result", role: "status", "aria-live": "polite" });
  const save = el("button", { type: "submit", class: "primary", id: "bsrs5-save" }, record ? "儲存修改" : "儲存");
  add(form, el("p", { class: "muted" }, def.instructions), rows, result, el("div", { class: "actions" }, save));
  let revision = record ? record.revision : 0;
  showBsrs5Result(result, record);
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const answers = def.items.map((item) => {
      const chosen = form.querySelector(`input[name="bsrs5-${item.no}"]:checked`);
      return chosen ? Number(chosen.value) : null;
    });
    const first = answers.indexOf(null);
    if (first >= 0) { put(result, el("span", { class: "problem" }, `第 ${first + 1} 題還沒有選。`)); reveal(result); return; }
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
  const cards = def.items.map((item) => clinItem(def, item, saved[item.no - 1]));
  add(form, el("ul", { class: "muted clin6-instructions" }, def.instructions.map((t) => el("li", {}, t))),
    cards.map((c) => c.node), result, el("div", { class: "actions" }, save));
  let revision = record ? record.revision : 0;
  showClinResult(result, record);
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const items = cards.map((c) => c.read());
    const first = items.indexOf(null);
    if (first >= 0) { put(result, el("span", { class: "problem" }, `第 ${first + 1} 題還沒有回答（選分數或「${def.unrated_label}」）。`)); reveal(result); return; }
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

// One question. read() gives the answer object, or null while nothing is chosen.
function clinItem(def, item, answer) {
  const name = `clin6-${item.no}`;
  const unrated = !!answer && answer.score === null;
  const radio = (value, label, checked) => el("label", { class: "bsrs5-level" },
    el("input", { type: "radio", name, value, checked }), ` ${label}`);
  const scores = el("div", { class: "clin6-scores" },
    item.levels.map((lv) => radio(String(lv.score), String(lv.score), !!answer && answer.score === lv.score)),
    radio("", def.unrated_label, unrated));
  const levels = el("details", { class: "clin6-levels" }, el("summary", {}, "各級說明"),
    el("ol", {}, item.levels.map((lv) => el("li", { value: lv.score }, lv.text))));
  const bases = el("div", { class: "clin6-basis" }, el("span", {}, "依據："),
    def.bases.map((b) => el("label", { class: "bsrs5-level", title: b.hint },
      el("input", { type: "radio", name: `${name}-basis`, value: b.id, checked: !!answer && answer.basis === b.id }), ` ${b.label}`)));
  const inv = item.involves.map((o) => el("label", { class: "bsrs5-level" },
    el("input", { type: "checkbox", name: `${name}-inv`, value: o.id, checked: !!answer && answer.involves.includes(o.id) }), ` ${o.label}`));
  const involves = inv.length ? el("div", { class: "clin6-involves" }, el("span", {}, "涉及："), inv) : null;
  const other = item.other ? el("input", { type: "text", class: "clin6-other", name: `${name}-other`, maxlength: def.other_max,
    placeholder: "其他（短文字）", "aria-label": `第 ${item.no} 題其他`, value: (answer && answer.other) || "" }) : null;
  const node = el("fieldset", { class: "bsrs5-item clin6-item" }, el("legend", {}, `${item.no}. ${item.title}`),
    scores, levels, bases, involves, other, item.note ? el("small", { class: "clin6-note" }, item.note) : null);
  const sync = () => { // 未評估 takes no basis, involves or other: grey them out and clear them
    const chosen = node.querySelector(`input[name="${name}"]:checked`);
    const off = !!chosen && chosen.value === "";
    for (const input of node.querySelectorAll(`input[name="${name}-basis"], input[name="${name}-inv"], .clin6-other`)) {
      input.disabled = off;
      if (off) { input.checked = false; if (input.type === "text") input.value = ""; }
    }
  };
  node.addEventListener("change", sync);
  sync();
  return {
    node,
    read() {
      const chosen = node.querySelector(`input[name="${name}"]:checked`);
      if (!chosen) return null;
      if (chosen.value === "") return { score: null, basis: null, involves: [] };
      const basis = node.querySelector(`input[name="${name}-basis"]:checked`);
      const out = { score: Number(chosen.value), basis: basis ? basis.value : null,
        involves: [...node.querySelectorAll(`input[name="${name}-inv"]:checked`)].map((i) => i.value) };
      if (other && other.value.trim()) out.other = other.value.trim();
      return out;
    },
  };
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
