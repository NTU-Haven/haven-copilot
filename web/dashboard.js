"use strict";
// 個案 dashboard (ticket 07): one client's questionnaires over the session numbers. Loaded after
// app.js and uses its helpers (el, api, add, put, loading, failed, setPage, markActive, openClient,
// openSession, toast). Every chart is plain SVG built with createElementNS in the way chart() in
// app.js does; no chart library. All text goes in as text nodes.
//
// The server sends the numbers (GET /api/clients/<id>/dashboard). 未評估 is score === null: the line
// breaks there and a 「未」 stands in the place, never a 0 or a 1. Colour and the cut-off line appear
// only when the server says clinical_aids (it then also sends alerts and bands); otherwise every
// chart is the plain ink colour.

const SVG_NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs, text) {
  const n = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, v);
  if (text != null) n.textContent = text;
  return n;
}

// The client page's way in (called by openClient after the page is drawn).
function decorateClientDashboard(id) {
  const head = document.querySelector("#main .card-head");
  if (!head || head.querySelector(".dash-open")) return;
  head.append(el("button", { type: "button", class: "dash-open", onclick: () => openDashboard(id) }, "量表趨勢"));
}

async function openDashboard(id) {
  const my = ++nav;
  currentClient = id;
  markActive(id);
  setPage("client");
  const main = document.getElementById("main");
  main.replaceChildren(loading("載入量表趨勢…"));
  let d;
  try {
    d = await api(`/api/clients/${encodeURIComponent(id)}/dashboard`);
  } catch (err) {
    if (my !== nav) return;
    main.replaceChildren(failed(`無法載入量表趨勢：${err.message}`, () => openDashboard(id)),
      el("button", { type: "button", class: "back", onclick: () => openClient(id) }, "← 回個案"));
    return;
  }
  if (my !== nav) return;
  main.replaceChildren(drawDashboard(d));
  main.querySelector(".dash-title").focus({ preventScroll: true });
}

// Opens the session so its questionnaire can be filled in or changed, and brings the card into view.
async function openSessionScales(sid) {
  await openSession(sid, null, null);
  const card = document.getElementById("assessments-card");
  if (card) card.scrollIntoView({ block: "start" });
}

function drawDashboard(d) {
  const aids = !!d.clinical_aids;
  const nos = [...new Set([
    ...d.sessions.map((s) => s.session_no),
    ...d.bsrs5.points.map((p) => p.session_no),
    ...d.clinician6.items.flatMap((i) => i.points.map((p) => p.session_no)),
  ])].sort((a, b) => a - b);
  const detail = el("p", { class: "dash-detail", role: "status", "aria-live": "polite" }, "滑過或用 Tab 選取一個點，會在這裡看到日期、分數和依據；點一下可開啟那次會談的量表。");
  const show = (text) => { detail.textContent = text; };
  const basisName = (id) => (d.clinician6.bases.find((b) => b.id === id) || {}).label || "";
  const bsrsStatus = aids && d.outcome ? ((d.outcome.measures || [])[0] || {}).status : "";
  const bsrsTone = bsrsStatus === "deteriorated" ? "bad" : bsrsStatus === "not_on_track" ? "warn" : ["improved", "recovered"].includes(bsrsStatus) ? "good" : "accent";

  const bsrs = d.bsrs5;
  const totalLine = bsrs.points.map((p) => ({ ...p, value: p.total,
    text: `第 ${p.session_no} 次（${p.date}）：BSRS-5 總分 ${p.total} 分` }));
  const itemLine = bsrs.points.map((p) => ({ ...p, value: p.suicide_item,
    text: `第 ${p.session_no} 次（${p.date}）：第 6 題自殺想法 ${p.suicide_item} 分（不加進總分）`,
    tone: aids && p.suicide_item >= 1 ? "warn" : null }));
  const six = d.clinician6.items.map((item) => ({ item, node: dashChart({
    title: `${item.no}. ${item.title}`, nos, min: 1, max: 7, small: true, tone: "accent", show,
    points: item.points.map((p) => ({ ...p, value: p.score,
      text: p.score === null
        ? `第 ${p.session_no} 次（${p.date}）：${d.clinician6.unrated_label}`
        : `第 ${p.session_no} 次（${p.date}）：${p.score} 分，依據：${basisName(p.basis)}${p.involves.length ? `，涉及：${p.involves.map((v) => (item.involves.find((o) => o.id === v) || {}).label || v).join("、")}` : ""}` })),
  }) }));

  const sessionButtons = d.sessions.map((s) => {
    const has = (pts) => pts.some((p) => p.session_id === s.session_id);
    const filled = [has(bsrs.points) ? "BSRS-5" : "", d.clinician6.items.some((i) => has(i.points)) ? "心理師評估" : ""].filter(Boolean);
    return el("li", {}, el("button", { type: "button", class: "dash-session", onclick: () => openSessionScales(s.session_id) },
      el("span", { class: "s-date" }, `第 ${s.session_no} 次・${s.date}`),
      el("span", { class: "muted" }, filled.length ? `已填：${filled.join("、")}` : "尚未填量表")));
  });

  const alerts = aids ? d.alerts || [] : [];
  return el("div", { class: "dashboard" },
    el("div", { class: "card-head" },
      el("h1", { class: "dash-title", tabindex: "-1" }, `${d.alias || d.client_id}・量表趨勢`),
      el("button", { type: "button", class: "back", onclick: () => openClient(d.client_id) }, "← 回個案")),
    aids ? el("div", { class: "alerts" }, alerts.length
      ? alerts.map((a) => el("div", { class: `alert ${a.status}` }, el("b", {}, `${a.label || "提醒"}　`), `${a.name}：${a.message}`))
      : el("div", { class: "alert ok" }, "量表追蹤：目前沒有提醒")) : null,
    nos.length ? null : el("p", { class: "muted" }, "還沒有會談。上傳錄音後，量表會在這裡成一條線。"),
    el("section", { class: "card" },
      el("h2", {}, "BSRS-5 簡式健康量表"),
      dashChart({ title: "總分（0–20）", nos, min: 0, max: bsrs.max, tone: bsrsTone, show, points: totalLine,
        cutoff: aids ? bsrs.clinical_cutoff : null }),
      dashChart({ title: "第 6 題 自殺想法（0–4，另計）", nos, min: 0, max: bsrs.suicide_max, tone: "accent", show, points: itemLine }),
      aids && bsrs.note ? el("p", { class: "chart-note" }, bsrs.note) : null),
    el("section", { class: "card" },
      el("h2", {}, "心理師評估（1–7 分，六題分開看，不加總）"),
      el("p", { class: "chart-note" }, "斷線處是「未評估」，不是 0 分，也不是 1 分。"),
      el("div", { class: "dash-six" }, six.map((s) => s.node))),
    detail,
    issueGrid(d.issues),
    el("section", { class: "card" },
      el("h2", {}, "各次會談的量表"),
      d.sessions.length ? el("ul", { class: "dash-sessions" }, sessionButtons) : el("p", { class: "muted" }, "還沒有會談。")));
}

// 議題 × 會談次數 (ticket 08): a filled cell means the issue appeared in that signed note.
function issueGrid(g) {
  const head = el("h2", {}, "議題 × 會談次數");
  if (!g || !g.sessions.length || !g.rows.length) {
    return el("section", { class: "card" }, head,
      el("p", { class: "muted" }, "還沒有已確認簽署的議題式會談紀錄。簽署後，各次談到的議題會在這裡排成格子圖。"));
  }
  const table = el("table", { class: "issue-grid" },
    el("caption", { class: "chart-note" }, "有色的格子表示該次紀錄談到這個議題（只計已簽署的議題式紀錄；其他約定不列入）。"),
    el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "議題"),
      g.sessions.map((s) => el("th", { scope: "col", title: s.date }, `第${s.session_no}次`)))),
    el("tbody", {}, g.rows.map((r) => el("tr", {}, el("th", { scope: "row" }, r.name),
      g.sessions.map((s) => {
        const on = r.session_nos.includes(s.session_no);
        return el("td", { class: on ? "on" : "", "aria-label": `${r.name}，第${s.session_no}次：${on ? "有談到" : "沒有"}` }, on ? "●" : "");
      })))));
  return el("section", { class: "card" }, head, el("div", { class: "issue-grid-wrap" }, table));
}

// One chart: x is the position among all session numbers (so the charts line up), y is min..max.
// points: [{session_no, value | null, text, tone?, session_id}]. A null value breaks the line.
function dashChart({ title, nos, min, max, points, tone, cutoff, small, show }) {
  const w = small ? 220 : 420, h = small ? 110 : 140, padX = 24, padTop = 18, padBottom = 20;
  const xs = (no) => { const i = nos.indexOf(no); return padX + (nos.length <= 1 ? 0 : (i * (w - 2 * padX)) / (nos.length - 1)); };
  const ys = (v) => h - padBottom - ((v - min) / (max - min)) * (h - padTop - padBottom);
  const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, role: "img", class: `tone-${tone}`,
    "aria-label": `${title}：${points.map((p) => p.text).join("；") || "還沒有資料"}` });
  svg.append(svgEl("line", { x1: padX, x2: w - padX, y1: ys(min), y2: ys(min), class: "axis" }),
    svgEl("text", { x: 2, y: ys(min) + 3, class: "tick" }, String(min)),
    svgEl("text", { x: 2, y: ys(max) + 3, class: "tick" }, String(max)));
  if (cutoff != null) {
    svg.append(svgEl("line", { x1: padX, x2: w - padX, y1: ys(cutoff), y2: ys(cutoff), class: "cutoff" }),
      svgEl("text", { x: w - padX, y: ys(cutoff) - 3, "text-anchor": "end", class: "cutoff-label" }, `臨床切點 ${cutoff}`));
  }
  // Lines join neighbours that both have a score; 未評估 (null) ends one piece and starts the next.
  const pieces = [];
  let run = [];
  for (const p of points) {
    if (p.value === null) { if (run.length) pieces.push(run); run = []; } else run.push(p);
  }
  if (run.length) pieces.push(run);
  for (const piece of pieces) {
    if (piece.length > 1) svg.append(svgEl("polyline", { points: piece.map((p) => `${xs(p.session_no)},${ys(p.value)}`).join(" "), class: "trend" }));
  }
  for (const p of points) {
    const x = xs(p.session_no);
    const unrated = p.value === null; // score === null in the server's data: 未評估, kept apart from every score
    const mark = unrated
      ? svgEl("text", { x, y: padTop - 4, "text-anchor": "middle", class: "unrated" }, "未")
      : svgEl("circle", { cx: x, cy: ys(p.value), r: "4", class: `dot${p.tone ? ` tone-${p.tone}` : ""}` });
    const hit = svgEl("g", { class: "pt", tabindex: "0", role: "button", "aria-label": p.text });
    hit.append(svgEl("title", {}, p.text), svgEl("rect", { x: x - 10, y: 0, width: 20, height: h, class: "hit" }), mark);
    if (!unrated) hit.append(svgEl("text", { x, y: ys(p.value) - 7, "text-anchor": "middle", class: "score" }, String(p.value)));
    const reveal = () => show(p.text);
    hit.addEventListener("mouseenter", reveal);
    hit.addEventListener("focus", reveal);
    hit.addEventListener("click", () => openSessionScales(p.session_id));
    hit.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openSessionScales(p.session_id); } });
    svg.append(hit);
  }
  nos.forEach((no) => svg.append(svgEl("text", { x: xs(no), y: h - 5, "text-anchor": "middle", class: "tick" }, `第${no}次`)));
  return el("div", { class: "chart dash-chart" }, el("div", { class: "title" }, el("span", {}, title)), svg,
    points.length ? null : el("div", { class: "chart-note" }, "這幾次都還沒有填。"));
}
