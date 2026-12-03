"use strict";
// 量表（選填） card under the note (ticket 05): the therapist copies a paper BSRS-5 into the
// session. The server holds the questions, adds up the total and keeps every revision; this page
// only shows them. Loaded after app.js and uses its helpers (el, api, post, busy, toast, put).
// All text goes in as text nodes. The questionnaire is not part of the signed note.

let assessmentDefs = null; // GET /api/assessments/instruments, fetched once

async function loadAssessmentDefs() {
  if (!assessmentDefs) assessmentDefs = await api("/api/assessments/instruments");
  return assessmentDefs;
}

// Called by renderSession after the page is drawn; the card sits under the note, also on a signed one.
async function decorateAssessments(r) {
  const main = document.getElementById("main");
  const old = document.getElementById("assessments-card");
  if (old) old.remove();
  if (!r || !main) return;
  const sid = r.session_id;
  const card = el("section", { class: "paper assessments-card", id: "assessments-card", "aria-labelledby": "assessments-title" },
    el("h3", { id: "assessments-title" }, "量表（選填）"),
    el("p", { class: "draft-sub" }, "把紙本量表謄進來即可；不填也能完成紀錄。量表不會寫進簽署的紀錄或匯出檔，確認紀錄後仍可補填或修改。"),
    el("div", { class: "assessment-tabs", role: "tablist" },
      el("button", { type: "button", role: "tab", class: "assessment-tab", "aria-selected": "true", id: "tab-bsrs5" }, "BSRS-5"),
      el("button", { type: "button", role: "tab", class: "assessment-tab", "aria-selected": "false", id: "tab-clinician6" }, "心理師評估")),
    el("div", { id: "assessment-body", role: "tabpanel", "aria-labelledby": "tab-bsrs5" }, el("p", { class: "muted" }, "載入中…")));
  main.append(card);
  const body = card.querySelector("#assessment-body");
  try {
    const [defs, current] = await Promise.all([loadAssessmentDefs(), api(`/api/sessions/${encodeURIComponent(sid)}/assessments`)]);
    if (!card.isConnected) return; // the therapist moved to another page meanwhile
    const tabs = { bsrs5: document.getElementById("tab-bsrs5"), clinician6: document.getElementById("tab-clinician6") };
    const show = (which) => {
      for (const [name, tab] of Object.entries(tabs)) tab.setAttribute("aria-selected", name === which ? "true" : "false");
      body.setAttribute("aria-labelledby", `tab-${which}`);
      if (which === "bsrs5") drawBsrs5(body, sid, defs.BSRS5, current.BSRS5);
      else drawClinician6(body, sid, defs.CLINICIAN6, current.CLINICIAN6);
    };
    tabs.bsrs5.addEventListener("click", () => show("bsrs5"));
    tabs.clinician6.addEventListener("click", () => show("clinician6"));
    show("bsrs5");
  } catch (err) {
    put(body, el("p", { class: "muted", role: "alert" }, `量表載入失敗：${err.message}`));
  }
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
    if (first >= 0) { put(result, el("span", { class: "problem" }, `第 ${first + 1} 題還沒有選。`)); return; }
    busy(save, "儲存中", async () => {
      try {
        const out = await post(`/api/sessions/${encodeURIComponent(sid)}/assessments`,
          { instrument: "BSRS5", data: { items: answers.slice(0, 5), suicide_item: answers[5] }, base_revision: revision });
        revision = out.assessment.revision;
        showBsrs5Result(result, out.assessment);
        save.textContent = "儲存修改";
        toast("量表已儲存。");
      } catch (err) {
        put(result, el("span", { class: "problem" }, err.message));
        if (err.status === 409) put(result, el("span", { class: "problem" }, err.message, " "),
          el("button", { type: "button", onclick: () => decorateAssessments(session) }, "重新載入量表"));
      }
    });
  });
  put(body, form);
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
    if (first >= 0) { put(result, el("span", { class: "problem" }, `第 ${first + 1} 題還沒有回答（選分數或「${def.unrated_label}」）。`)); return; }
    busy(save, "儲存中", async () => {
      try {
        const out = await post(`/api/sessions/${encodeURIComponent(sid)}/assessments`,
          { instrument: "CLINICIAN6", data: { items }, base_revision: revision });
        revision = out.assessment.revision;
        showClinResult(result, out.assessment);
        save.textContent = "儲存修改";
        toast("量表已儲存。");
      } catch (err) {
        put(result, el("span", { class: "problem" }, err.message, " "));
        if (err.status === 409) add(result, el("button", { type: "button", onclick: () => decorateAssessments(session) }, "重新載入量表"));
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
