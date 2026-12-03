"use strict";
// 個案總覽 on the home page (ticket 09): one row per client the signed-in user may open, with
// the latest BSRS-5 and CGI-S and their direction. The server computes everything (GET
// /api/caseload); this page only sorts and draws. Loaded after app.js (uses el, api, failed, openClient,
// leaveOk). All text goes in as text nodes; no inline script or style. A missing value is null and shows 「—」.

const CASELOAD_COLUMNS = [
  { key: "alias", label: "個案", text: (r) => r.alias },
  { key: "last_session_date", label: "最近會談", text: (r) => r.last_session_date },
  { key: "bsrs5_total", label: "總分", group: "BSRS-5", text: (r) => r.bsrs5_total, dir: "bsrs5_direction" },
  { key: "bsrs5_item6", label: "第 6 題", group: "BSRS-5", text: (r) => r.bsrs5_item6 },
  { key: "cgi_s", label: "CGI-S", group: "心理師評估", text: (r) => r.cgi_s, dir: "cgi_s_direction" },
];
const DIRECTION_MARK = { up: "↑", down: "↓", same: "→" };
const DIRECTION_NAME = { up: "上升", down: "下降", same: "持平" };

let caseloadSort = { key: "cgi_s", desc: true }; // the server's own default order

// Null always goes last, whichever way the column is sorted.
function sortCaseload(rows, sort) {
  const sign = sort.desc ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = a[sort.key], y = b[sort.key];
    if (x == null || y == null) return (x == null) - (y == null) || String(a.client_id).localeCompare(b.client_id);
    const c = typeof x === "number" ? x - y : String(x).localeCompare(String(y), "zh-TW");
    return c * sign || String(a.client_id).localeCompare(b.client_id);
  });
}

function caseloadCell(col, row, aids) {
  const v = col.text(row);
  const cell = el("td", { class: "num" }, v == null ? "—" : String(v));
  if (col.dir && row[col.dir]) {
    cell.append(el("span", { class: "dir", "aria-label": DIRECTION_NAME[row[col.dir]], title: DIRECTION_NAME[row[col.dir]] }, ` ${DIRECTION_MARK[row[col.dir]]}`));
  }
  // Colour only when the clinical aids are on (HAVEN_CLINICAL_AIDS); the mark itself carries the meaning.
  if (aids && ((col.key === "cgi_s" && v >= 5) || (col.key === "bsrs5_item6" && v >= 1))) cell.classList.add("high");
  return cell;
}

function drawCaseload(card, data) {
  const body = card.querySelector(".caseload-body");
  const rows = sortCaseload(data.clients, caseloadSort);
  if (!rows.length) return put(body, el("p", { class: "muted" }, "目前沒有可以開啟的個案。"));
  // Two header rows: the group names above BSRS-5 (總分, 第 6 題) and 心理師評估 (CGI-S).
  const groups = el("tr", {}, [
    el("td", { colspan: "2" }),
    el("th", { scope: "colgroup", colspan: "2", class: "group" }, "BSRS-5"),
    el("th", { scope: "colgroup", colspan: "1", class: "group" }, "心理師評估")]);
  const head = el("tr", {}, CASELOAD_COLUMNS.map((col) => {
    const active = caseloadSort.key === col.key;
    return el("th", { scope: "col", "aria-sort": active ? (caseloadSort.desc ? "descending" : "ascending") : "none" },
      el("button", { type: "button", class: "sort-btn", onclick: () => {
        caseloadSort = { key: col.key, desc: active ? !caseloadSort.desc : col.key !== "alias" && col.key !== "last_session_date" ? true : false };
        drawCaseload(card, data);
      } }, col.label, active ? (caseloadSort.desc ? " ▼" : " ▲") : ""));
  }));
  const trs = rows.map((r) => el("tr", {}, CASELOAD_COLUMNS.map((col) => col.key === "alias"
    ? el("th", { scope: "row" }, el("button", { type: "button", class: "link-btn", onclick: () => { if (leaveOk()) openClient(r.client_id); } }, r.alias))
    : caseloadCell(col, r, data.clinical_aids))));
  put(body, el("table", { class: "caseload-table" }, el("thead", {}, groups, head), el("tbody", {}, trs)));
}

// Called by showHome after the to-sign card is drawn; adds the table under it.
async function decorateCaseload(main) {
  const card = el("section", { class: "card caseload", "aria-labelledby": "caseload-title" },
    el("h2", { id: "caseload-title" }, "個案總覽"),
    el("p", { class: "muted" }, "量表由心理師自行填寫；— 表示還沒有資料。"),
    el("div", { class: "caseload-body" }, el("p", { class: "muted" }, "載入中…")));
  main.append(card);
  try {
    drawCaseload(card, await api("/api/caseload"));
  } catch (err) {
    put(card.querySelector(".caseload-body"), failed(err.message, () => { card.remove(); decorateCaseload(main); }));
  }
}
