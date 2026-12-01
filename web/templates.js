"use strict";
// Template picker and the placeholder for human_only fields. Loaded before app.js;
// uses el(), api() and regenerate() from it when called.

// Same text as haven/human_fields.py PLACEHOLDER. The server decides what blocks signing;
// the page only hides the "keep this sentence" button for it.
const PLACEHOLDER = "待心理師填寫";

function isPlaceholder(text) {
  return String(text).trim().replace(/[。.]$/, "").trim() === PLACEHOLDER;
}

// What an empty section says. It never says 未提及 (DESIGN.md §5.4): an empty section is
// only empty, and "not discussed" is the therapist's statement, not the system's. An
// optional human field (QUAL 心理師評估與概念化) says it may stay empty.
const EMPTY_SECTION = "這一段目前沒有句子";
function emptyText(key, locked) {
  const f = templateField(key);
  if (f && f.optional && f.empty) return locked ? f.empty : `${f.empty}（可留空）`;
  return locked ? "（無）" : EMPTY_SECTION;
}

let templateList = null;

// A select built from GET /api/templates, and a button that drafts the note again
// with the chosen template (the existing draft is discarded after a confirmation).
function templatePicker(r) {
  const box = el("div", { class: "template-picker" }); // titled 紀錄模板 by the 更多 menu section
  const fill = (list) => {
    if (list.length < 2) { // one open template: nothing to choose, so no select; 重新產生 stays
      const head = box.closest(".more-sec") && box.closest(".more-sec").querySelector("h2");
      if (head) head.textContent = "紀錄草稿";
      box.append(el("button", { type: "button", id: "template-go", class: "link",
        title: "重新產生草稿；目前的草稿會留在「更多 › 查核明細」的「先前版本」",
        onclick: (e) => regenerate(e.currentTarget, list.length ? list[0].id : undefined) }, "重新產生"));
      return;
    }
    const select = el("select", { id: "template-pick", "aria-label": "紀錄模板" },
      list.map((t) => el("option", { value: t.id, selected: t.id === r.note.template }, t.name)));
    // A quiet text link, not a button competing with 確認紀錄 (UX round 2, ticket 06).
    const go = el("button", { type: "button", id: "template-go", class: "link",
      title: "用選擇的模板重新產生草稿；目前的草稿會留在「更多 › 查核明細」的「先前版本」",
      onclick: (e) => regenerate(e.currentTarget, select.value) }, "重新產生");
    box.append(select, go);
  };
  if (templateList) fill(templateList);
  else api("/api/templates").then((list) => { templateList = list; if (box.isConnected) fill(list); }).catch(() => { box.remove(); });
  return box;
}
