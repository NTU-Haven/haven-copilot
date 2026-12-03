"use strict";
// Issue cards of an issue-based note (PIE3, 議題式會談紀錄). Loaded before app.js; uses el(),
// sentenceRow(), deletedRow(), startEdit() and the note state from it when called.
//
// The note keeps its issue sentences in one flat list per field (sentences[key]); each sentence
// carries its role (pie: P, I or E) and the index of its issue in noteIssues. The server
// (haven/signing.py) checks the labels, the roles and the limit of six when the draft is
// saved or signed; this file only draws the cards and adds sentences to a cell.

let noteIssues = []; // [{label, other_name?}] in note order, 其他約定 last

const PIE_TITLES = { P: "P 個案陳述", I: "I 心理師處遇", E: "E 個案回應" };

// The key of the issue field of the open note's template, or null for any other template.
function issuesFieldKey() {
  const fields = (session && session.template && session.template.fields) || [];
  const f = fields.find((x) => x.issues);
  return f ? f.key : null;
}

function agreementsLabel() {
  return (session && session.template && session.template.other_agreements) || "其他約定";
}

function issueTitle(issue) {
  if (issue.label === agreementsLabel()) return issue.label;
  return "議題：" + (issue.label === "其他" && issue.other_name ? `其他（${issue.other_name}）` : issue.label);
}

function adoptIssues(note) {
  noteIssues = (note.issues || []).map((i) => ({ ...i }));
}

// One card per issue, 其他約定 last: P, I and E cells for an issue, one I cell for 其他約定.
function issueCards(key, locked) {
  const list = sentences[key] || [];
  const cards = noteIssues.map((issue, n) => {
    const agreements = issue.label === agreementsLabel();
    return el("div", { class: "issue-card" + (agreements ? " agreements" : ""), "data-issue": String(n) },
      el("h5", { class: "issue-name" }, issueTitle(issue)),
      (agreements ? ["I"] : ["P", "I", "E"]).map((role) => {
        const cell = list.filter((s) => s.issue === n && s.pie === role);
        return el("div", { class: "pie-cell", "data-role": role },
          agreements ? null : el("h6", { class: "pie-title" }, PIE_TITLES[role]),
          cell.length ? cell.map((s) => sentenceRow(key, s)) : el("p", { class: "empty-section" }, locked ? "（無）" : "這一格目前沒有句子"),
          locked ? null : el("button", { type: "button", class: "add", onclick: () => addIssueSentence(key, n, role) }, "＋ 新增句子"));
      }));
  });
  const u = undoDelete && undoDelete.sectionKey === key && !locked ? undoDelete : null;
  if (u) cards.push(deletedRow());
  return cards.length ? cards : el("p", { class: "empty-section" }, locked ? "（無）" : "這一段目前沒有句子");
}

function addIssueSentence(key, issue, pie) {
  syncFromDom();
  const s = { key: nextKey++, text: "", verifiedText: "", evidence: [], status: "unchecked", source: "transcript", reason: "", pie, issue };
  sentences[key].push(s);
  markChanged();
  startEdit(s);
}
