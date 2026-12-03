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

// ---------- the ⋯ menus (ticket 07, DESIGN.md §8) ----------
// One quiet ⋯ button per sentence and per issue head. It opens a role="menu"; the arrow keys
// move, Enter picks, Esc or a click outside closes it and the focus goes back to the ⋯.
// An item is { text, checked?, danger?, pick } (runs the action and closes), { text, sub } (opens a
// second list; ← goes back) or { text, ask } (opens a one-line text step).
let menuState = null; // { wrap, btn, root, close }

function closeMenu(refocus) {
  const m = menuState;
  if (!m) return;
  menuState = null;
  document.removeEventListener("pointerdown", m.outside, true);
  m.root.remove();
  m.btn.setAttribute("aria-expanded", "false");
  if (refocus) m.btn.focus({ preventScroll: true });
}

function menuItems(menu) {
  return [...menu.querySelectorAll("[role^=menuitem]")];
}

function showMenuItems(m, items, back) {
  const list = el("div", { class: "menu-list" });
  const all = back ? [{ text: "‹ 返回", pick: null, back: true }, ...items] : items;
  all.forEach((it) => {
    const radio = it.checked !== undefined;
    const b = el("button", { type: "button", role: radio ? "menuitemradio" : "menuitem", tabindex: "-1",
      "aria-checked": radio ? String(!!it.checked) : null, "aria-haspopup": it.sub || it.ask ? "menu" : null,
      class: "menu-item" + (it.danger ? " danger" : ""),
      onmousedown: (e) => e.preventDefault(),
      onclick: () => {
        if (it.back) return back();
        if (it.sub) return showMenuItems(m, it.sub(), () => showMenuItems(m, m.items, null));
        if (it.ask) return showMenuAsk(m, it.ask, () => showMenuItems(m, m.items, null));
        closeMenu(true); // the focus waits on the ⋯; renderNote() keeps it there through the redraw
        it.pick();
      } }, (radio ? (it.checked ? "✓ " : "　") : "") + it.text + (it.sub || it.ask ? " ▸" : ""));
    list.append(b);
  });
  m.menu.replaceChildren(list);
  const first = menuItems(m.menu).find((x) => x.getAttribute("aria-checked") === "true") || menuItems(m.menu)[0];
  if (first) first.focus({ preventScroll: true });
}

function showMenuAsk(m, ask, back) {
  const input = el("input", { type: "text", class: "menu-input", maxlength: String(issueLimits().maxOther), "aria-label": ask.label, value: ask.value || "",
    placeholder: "短名稱（例如：搬家）" });
  const done = () => { closeMenu(true); ask.done(input.value); };
  input.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (e.key === "Enter") { e.preventDefault(); done(); }
    if (e.key === "ArrowLeft" && input.selectionStart === 0 && input.selectionEnd === 0) { e.preventDefault(); back(); }
  });
  m.menu.replaceChildren(el("div", { class: "menu-ask" }, el("label", {}, ask.label, input),
    el("div", { class: "menu-ask-actions" },
      el("button", { type: "button", onclick: done }, "確定"),
      el("button", { type: "button", onclick: back }, "返回"))));
  input.focus({ preventScroll: true });
  input.select();
}

function openMenuFor(wrap, btn, buildItems) {
  closeMenu(false);
  const menu = el("div", { class: "menu", role: "menu", "aria-label": btn.getAttribute("aria-label") });
  const m = { wrap, btn, menu, root: menu, items: buildItems() };
  m.outside = (e) => { if (!wrap.contains(e.target)) closeMenu(true); };
  menu.addEventListener("keydown", (e) => {
    const items = menuItems(menu);
    const at = items.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
    else if (e.key === "Tab") closeMenu(false);
    else if (!items.length || e.target.tagName === "INPUT") return;
    else if (e.key === "ArrowDown") { e.preventDefault(); items[(at + 1) % items.length].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); items[(at - 1 + items.length) % items.length].focus(); }
    else if (e.key === "Home") { e.preventDefault(); items[0].focus(); }
    else if (e.key === "End") { e.preventDefault(); items[items.length - 1].focus(); }
    else if (e.key === "ArrowRight" && at >= 0 && items[at].getAttribute("aria-haspopup")) { e.preventDefault(); items[at].click(); }
    else if (e.key === "ArrowLeft" && menu.querySelector(".menu-item") && items[0].textContent.startsWith("‹")) { e.preventDefault(); items[0].click(); }
  });
  wrap.append(menu);
  btn.setAttribute("aria-expanded", "true");
  menuState = m;
  document.addEventListener("pointerdown", m.outside, true);
  showMenuItems(m, m.items, null);
}

function moreMenu(label, buildItems) {
  const btn = el("button", { type: "button", class: "more-btn", "aria-haspopup": "menu", "aria-expanded": "false", "aria-label": label, title: label,
    onmousedown: (e) => e.preventDefault(), // keep a sentence being edited from losing its focus first
    onclick: () => { if (btn.getAttribute("aria-expanded") === "true") closeMenu(true); else openMenuFor(wrap, btn, buildItems); },
    onkeydown: (e) => { if (e.key === "ArrowDown" && btn.getAttribute("aria-expanded") !== "true") { e.preventDefault(); openMenuFor(wrap, btn, buildItems); } } }, "⋯");
  const wrap = el("span", { class: "menu-wrap" }, btn);
  return wrap;
}

// After an edit the cards are drawn again (renderNote); this names the ⋯ that has the focus so it can be found again.
function moreSelector(btn) {
  const sentence = btn.closest(".issue-sentence[data-key]");
  if (sentence) return `.issue-sentence[data-key="${sentence.dataset.key}"] .more-btn`;
  const card = btn.closest(".issue-card[data-issue]");
  return card ? `.issue-card[data-issue="${card.dataset.issue}"] .issue-head .more-btn` : null;
}

// The sentence's menu: move it to another issue, give it another role, delete it. No dragging.
function sentenceMenu(key, s, editable) {
  return moreMenu("這一句的選項", () => {
    const inAgreements = noteIssues[s.issue] && noteIssues[s.issue].label === agreementsLabel();
    const items = [{ text: "移到議題", sub: () => noteIssues.map((issue, n) => ({ text: issueTitle(issue), checked: n === s.issue,
      pick: () => moveSentence(s, n, s.pie) })) }];
    if (!inAgreements) ["P", "I", "E"].forEach((r) => items.push({ text: "改成 " + PIE_TITLES[r], checked: s.pie === r,
      pick: () => moveSentence(s, s.issue, r) }));
    if (editable) items.push({ text: "刪除這一句", danger: true, pick: () => removeSentence(key, s) });
    return items;
  });
}

// The issue's menu: rename (from the list; 其他 asks for a short name), merge into another, delete.
// 其他約定 has none of these, so it has no menu.
function issueMenu(key, issue, n) {
  return moreMenu("這個議題的選項", () => {
    const { labels } = issueLimits();
    const others = noteIssues.map((i, m) => [m, issueTitle(i)]).filter(([m]) => m !== n && noteIssues[m].label !== agreementsLabel());
    const items = [{ text: "改名", sub: () => labels.map((l) => (l === "其他"
      ? { text: l, checked: issue.label === l, ask: { label: "其他議題的短名稱", value: issue.other_name || "", done: (v) => nameIssue(n, l, v) } }
      : { text: l, checked: issue.label === l, pick: () => renameIssue(n, l) })) }];
    if (others.length) items.push({ text: "合併到", sub: () => others.map(([m, t]) => ({ text: t, pick: () => mergeIssue(key, n, m) })) });
    items.push({ text: "刪除議題", danger: true, pick: () => deleteIssue(key, n) });
    return items;
  });
}

// Renames to a label of the list; 其他 also takes a short name (at most MAX_OTHER_NAME characters).
function nameIssue(n, label, name) {
  changeStructure(() => {
    const issue = { label };
    const v = (name || "").trim().slice(0, issueLimits().maxOther);
    if (label === "其他" && v) issue.other_name = v;
    noteIssues[n] = issue;
  });
}

function issueHead(key, issue, n) {
  if (issue.label === agreementsLabel()) return el("h5", { class: "issue-name" }, issueTitle(issue));
  return el("div", { class: "issue-head" }, el("h5", { class: "issue-name" }, issueTitle(issue)), issueMenu(key, issue, n));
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
          cell.length ? cell.map((s) => (locked ? sentenceRow(key, s) : el("div", { class: "issue-sentence", "data-key": String(s.key) }, sentenceRow(key, s), sentenceMenu(key, s, s.source !== "measure"))))
            : el("p", { class: "empty-section" }, locked ? "（無）" : "這一格目前沒有句子"),
          locked ? null : el("button", { type: "button", class: "add add-sentence", onclick: () => addIssueSentence(key, n, role) }, "＋ 新增句子"));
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
