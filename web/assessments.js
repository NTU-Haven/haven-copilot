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
      el("button", { type: "button", role: "tab", class: "assessment-tab", "aria-selected": "true", id: "tab-bsrs5" }, "BSRS-5")),
    el("div", { id: "assessment-body", role: "tabpanel", "aria-labelledby": "tab-bsrs5" }, el("p", { class: "muted" }, "載入中…")));
  main.append(card);
  const body = card.querySelector("#assessment-body");
  try {
    const [defs, current] = await Promise.all([loadAssessmentDefs(), api(`/api/sessions/${encodeURIComponent(sid)}/assessments`)]);
    if (!card.isConnected) return; // the therapist moved to another page meanwhile
    drawBsrs5(body, sid, defs.BSRS5, current.BSRS5);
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

function pick(data, no) {
  return no <= 5 ? data.items[no - 1] : data.suicide_item;
}

// The numbers shown are the server's: the total and the band come back with the record.
function showBsrs5Result(node, record) {
  if (!record) { put(node, "尚未填寫。"); return; }
  put(node, `前 5 題總分 ${record.data.total}（${record.band}）；第 6 題（自殺想法）${record.data.suicide_item} 分，另計。`,
    el("small", {}, `第 ${record.revision} 版・${fmtAudioTime(record.created_at)}${record.created_by ? "・" + record.created_by : ""}`));
}
