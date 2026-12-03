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

function issueLimits() {
  const t = (session && session.template) || {};
  return { labels: t.issue_labels || [], max: t.max_issues || 6, maxOther: 20 };
}

function ordinaryIssueCount() {
  return noteIssues.filter((i) => i.label !== agreementsLabel()).length;
}

// The therapist's edits of the structure. Each one syncs typed text first, changes noteIssues
// and the sentences' issue index, then redraws and re-checks. 其他約定 stays the last issue.
function changeStructure(fn) {
  syncFromDom();
  undoDelete = null;
  fn();
  markChanged();
  renderNote();
  reverify();
}

// Applies a map old index -> new index (null: the issue and its sentences go) to the issues and the sentences.
function reindexIssues(key, map) {
  const keep = noteIssues.map((_, n) => n).filter((n) => map(n) !== null);
  const next = [];
  keep.forEach((n) => { next[map(n)] = noteIssues[n]; });
  sentences[key] = sentences[key].filter((x) => map(x.issue) !== null).map((x) => { x.issue = map(x.issue); return x; });
  noteIssues = next;
}

function renameIssue(n, label) {
  changeStructure(() => {
    const issue = { label };
    if (label === "其他" && noteIssues[n].other_name) issue.other_name = noteIssues[n].other_name;
    noteIssues[n] = issue;
  });
}

function nameOtherIssue(n, name) {
  syncFromDom();
  const v = name.trim().slice(0, issueLimits().maxOther);
  if (v) noteIssues[n].other_name = v; else delete noteIssues[n].other_name;
  markChanged();
  renderNote();
  reverify();
}

function deleteIssue(key, n) {
  const count = (sentences[key] || []).filter((x) => x.issue === n && x.text.trim()).length;
  if (count && !confirm(`刪除這個議題，連同它的 ${count} 句？`)) return;
  changeStructure(() => reindexIssues(key, (i) => (i === n ? null : i > n ? i - 1 : i)));
}

function mergeIssue(key, from, to) {
  changeStructure(() => {
    sentences[key].forEach((x) => { if (x.issue === from) x.issue = to; });
    reindexIssues(key, (i) => (i === from ? null : i > from ? i - 1 : i));
  });
}

function addIssue(key) {
  changeStructure(() => {
    const at = noteIssues.length - 1; // before 其他約定
    sentences[key].forEach((x) => { if (x.issue >= at) x.issue += 1; });
    noteIssues.splice(at, 0, { label: issueLimits().labels.find((l) => !noteIssues.some((i) => i.label === l)) || "其他" });
    sentences[key].push({ key: nextKey++, text: "", verifiedText: "", evidence: [], status: "unchecked", source: "transcript", reason: "", pie: "P", issue: at });
  });
  const blank = document.querySelector(".sentence.blank .txt");
  if (blank) blank.focus();
}

function moveSentence(s, issue, pie) {
  changeStructure(() => {
    s.issue = issue;
    s.pie = noteIssues[issue].label === agreementsLabel() ? "I" : pie;
  });
}

function issueSelect(label, value, options, onchange) {
  const sel = el("select", { class: "issue-select", "aria-label": label, onchange: (e) => onchange(e.target.value) },
    options.map(([v, t]) => el("option", { value: String(v) }, t)));
  sel.value = String(value);
  return sel;
}

// Menus under a sentence: move it to another issue, or give it another role. No dragging.
function sentenceMoves(key, s) {
  const choices = noteIssues.map((issue, n) => [n, issueTitle(issue)]);
  const roles = ["P", "I", "E"].map((r) => [r, PIE_TITLES[r]]);
  const inAgreements = noteIssues[s.issue] && noteIssues[s.issue].label === agreementsLabel();
  return el("div", { class: "sentence-moves" },
    issueSelect("移到議題", s.issue, choices, (v) => moveSentence(s, Number(v), s.pie)),
    inAgreements ? null : issueSelect("改角色", s.pie, roles, (v) => moveSentence(s, s.issue, v)));
}

function issueHead(key, issue, n) {
  const { labels } = issueLimits();
  if (issue.label === agreementsLabel()) return el("h5", { class: "issue-name" }, issueTitle(issue));
  const others = noteIssues.map((i, m) => [m, issueTitle(i)]).filter(([m]) => m !== n && noteIssues[m].label !== agreementsLabel());
  return el("div", { class: "issue-head" },
    issueSelect("議題標籤", issue.label, labels.map((l) => [l, l]), (v) => renameIssue(n, v)),
    issue.label === "其他" ? el("input", { type: "text", class: "other-name", maxlength: String(issueLimits().maxOther), placeholder: "短名稱（例如：搬家）",
      "aria-label": "其他議題的短名稱", value: issue.other_name || "", onchange: (e) => nameOtherIssue(n, e.target.value) }) : null,
    others.length ? issueSelect("合併到", "", [["", "合併到…"], ...others], (v) => { if (v !== "") mergeIssue(key, n, Number(v)); }) : null,
    el("button", { type: "button", class: "link danger", onclick: () => deleteIssue(key, n) }, "刪除議題"));
}

// One card per issue, 其他約定 last: P, I and E cells for an issue, one I cell for 其他約定.
function issueCards(key, locked) {
  const list = sentences[key] || [];
  const cards = noteIssues.map((issue, n) => {
    const agreements = issue.label === agreementsLabel();
    return el("div", { class: "issue-card" + (agreements ? " agreements" : ""), "data-issue": String(n) },
      locked ? el("h5", { class: "issue-name" }, issueTitle(issue)) : issueHead(key, issue, n),
      (agreements ? ["I"] : ["P", "I", "E"]).map((role) => {
        const cell = list.filter((s) => s.issue === n && s.pie === role);
        return el("div", { class: "pie-cell", "data-role": role },
          agreements ? null : el("h6", { class: "pie-title" }, PIE_TITLES[role]),
          cell.length ? cell.map((s) => (locked ? sentenceRow(key, s) : el("div", { class: "issue-sentence" }, sentenceRow(key, s), sentenceMoves(key, s))))
            : el("p", { class: "empty-section" }, locked ? "（無）" : "這一格目前沒有句子"),
          locked ? null : el("button", { type: "button", class: "add", onclick: () => addIssueSentence(key, n, role) }, "＋ 新增句子"));
      }));
  });
  const u = undoDelete && undoDelete.sectionKey === key && !locked ? undoDelete : null;
  if (u) cards.push(deletedRow());
  if (!locked && ordinaryIssueCount() < issueLimits().max) cards.push(el("button", { type: "button", class: "add add-issue", onclick: () => addIssue(key) }, "＋ 新增議題"));
  return cards.length ? cards : el("p", { class: "empty-section" }, locked ? "（無）" : "這一段目前沒有句子");
}

function addIssueSentence(key, issue, pie) {
  syncFromDom();
  const s = { key: nextKey++, text: "", verifiedText: "", evidence: [], status: "unchecked", source: "transcript", reason: "", pie, issue };
  sentences[key].push(s);
  markChanged();
  startEdit(s);
}
