"use strict";
// Shown after an upload: the clinic needs the note, not the recording (interviewed psychologist, 2026-11-17).
const KEEP_NO_AUDIO = "逐字稿已產生；原始錄音依設定保留到確認或到期，也可以在會談頁手動刪除。錄音設備上的檔案請自行刪除。";

// Haven therapist UI. Talks only to the local Haven server (same origin).
// No inline styles or scripts and nothing from another origin: the server's
// Content-Security-Policy would block them.

// Section titles and hints come from the note's template definition (server Template
// Registry, sent as session.template). The hint is what the draft cannot contain.
function templateField(key) {
  const fields = (session && session.template && session.template.fields) || [];
  return fields.find((f) => f.key === key) || null;
}
function sectionName(key) {
  const f = templateField(key);
  return (f && f.label) || key;
}
function sectionHint(key) {
  const f = templateField(key);
  return (f && f.hint) || "";
}
// Describes the cues found in the transcript, not the client's risk level.
const RISK_NAMES = {
  none: "未偵測到風險線索", info: "有背景線索（非個案本人的意念）", review: "有需留意的線索", high: "有自殺或自傷等高關注線索",
  critical: "有需優先確認的線索（計畫或工具、自殺行為、傷害他人或通報義務）",
};
const LEVEL_ORDER = ["critical", "high", "review", "info", "none"];
const LEVEL_SHORT = { critical: "優先確認", high: "高關注", review: "需留意", info: "背景", none: "" };
// Every state has a mark and words, so it never depends on colour alone.
const STATES = {
  supported: { mark: "✓", name: "有逐字稿支持" },
  weak: { mark: "！", name: "來源不足" },
  unsupported: { mark: "✗", name: "找不到來源" },
  unchecked: { mark: "？", name: "尚未驗證" },
  dirty: { mark: "…", name: "修改中，尚未查核" },
  confirmed: { mark: "✓", name: "已由您確認保留" },
  measure: { mark: "＃", name: "量表分數（系統填入）" },
  therapist: { mark: "✎", name: "心理師自行撰寫（無逐字稿引用）" },
};
// The long form of a short status label, shown as its tooltip (UX round 1).
const STATE_TIPS = {
  weak: "逐字稿內容不足以支持此句",
  unsupported: "找不到對應的逐字稿來源",
};
// The verifier's reason when a sentence's only problem is a model-guessed speaker
// (haven/agents/verifier.py SPEAKER_GUESSED). Said once in a banner, not on every sentence.
const SPEAKER_GUESSED_REASON = "引用段落的說話者由本機模型推測，請確認是誰說的";
const AGENT_NAMES = { asr: "載入逐字稿", writer: "撰寫", verifier: "查核", risk: "風險", outcome: "成效" };
const SHOWN_PER_GROUP = 3;
const SESSION_ID = /^[A-Za-z0-9-]{1,40}$/;

// ---------- state ----------

let nav = 0;                 // goes up on every navigation; a late response compares and is dropped
let currentClient = null;    // client id shown or last shown
let session = null;          // the session result from the server, or null on the client page
let sentences = {};          // section key -> [sentence state]; the note as the therapist has it now
let nextKey = 1;             // each sentence gets a stable key; confirmations follow the key, not the words
let edited = false;          // something would be lost by leaving this session
let changeSeq = 0;           // goes up on every change; a save that covered the latest change clears `edited`
let verifying = false;
let verifyAgain = false;
let verifyTimer = null;
let serverStatus = null;
let me = { login_required: false, user: null, idle_minutes: 15, clinical_aids: false }; // who is signed in (GET /api/me)
let rec = null;              // the recording in progress, or null
let leaving = false;         // signing out on purpose: no "unsaved changes" prompt
const confirmed = new Set(); // keys of flagged sentences the therapist checked and kept
const keepReasons = new Map(); // key -> what a kept sentence with no citation is based on
const attested = new Set(); // keys of empty fields the therapist stated were not discussed (Design A ticket 10)
const dismissed = new Map(); // segment id -> reason, for high-level risk cues left out of the note

// ---------- small helpers ----------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

// replaceChildren would print "null" for an absent child; this drops them like el() does.
function put(node, ...children) {
  node.replaceChildren(...children.flat().filter((c) => c != null && c !== false));
}

// append() prints "null" the same way (the 會談前摘要 showed "nullnull" with no last plan).
function add(node, ...children) {
  node.append(...children.flat().filter((c) => c != null && c !== false));
}

const HTTP_MESSAGES = {
  400: "送出的資料格式不正確。",
  403: "伺服器拒絕了這個請求。",
  404: "找不到這筆資料。",
  408: "等待逾時，請再試一次。",
  409: "目前的狀態不允許這個操作。",
  413: "送出的內容太大。",
  500: "伺服器發生錯誤，請看終端機的訊息。",
};

// Server paths are written from the root ("/api/..."); they are requested relative to the
// page, so Haven also works under a path prefix (JupyterLab's /proxy/8765/ on the B70).
function appUrl(path) {
  return path.replace(/^\//, "");
}

async function api(path, opts = {}) {
  // The server refuses any API request without this header (cross-site request protection).
  opts.headers = { ...(opts.headers || {}), "X-Haven": "1" };
  let res, data = {};
  try {
    res = await fetch(appUrl(path), opts);
  } catch (err) {
    throw new Error("連不上本機的 Haven 伺服器，請確認程式還在執行。");
  }
  try { data = await res.json(); } catch (err) { /* not JSON */ }
  if (res.status === 401 && data.login && !path.startsWith("/api/login")) {
    showLogin("閒置太久或已在別處登出，請重新登入。");
  }
  if (res.status === 503 && data.error === "locked") showLocked();
  if (!res.ok) {
    // The server sends a Chinese message for the therapist; the English one stays in the console.
    const e = new Error(data.message_zh || HTTP_MESSAGES[res.status] || `操作沒有完成（代碼 ${res.status}）。`);
    e.status = res.status;
    e.data = data;
    if (data.error) console.warn(`Haven ${res.status}: ${data.error}`);
    throw e;
  }
  return data;
}

function post(path, body) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
}

let toastTimer = null;
function toast(message) {
  document.getElementById("toast-text").textContent = message;
  document.getElementById("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { document.getElementById("toast").hidden = true; }, 12000);
}
document.getElementById("toast-close").addEventListener("click", () => { document.getElementById("toast").hidden = true; });
window.addEventListener("unhandledrejection", (e) => toast((e.reason && e.reason.message) || "發生錯誤，操作沒有完成。"));

// Disables a button while its request runs and shows how long it has taken, so a
// slow local model is visibly working and a second click cannot start it twice.
async function busy(btn, label, fn) {
  if (!btn) return fn();
  if (btn.getAttribute("aria-busy") === "true") return undefined;
  const old = btn.textContent, wasDisabled = btn.disabled, t0 = Date.now();
  btn.disabled = true;
  btn.setAttribute("aria-busy", "true");
  btn.textContent = label;
  const tick = setInterval(() => { btn.textContent = `${label}（${Math.round((Date.now() - t0) / 1000)} 秒）`; }, 1000);
  try {
    return await fn();
  } finally {
    clearInterval(tick);
    btn.removeAttribute("aria-busy");
    if (btn.isConnected) { btn.textContent = old; btn.disabled = wasDisabled; }
  }
}

// Smooth scrolling only for 下一處 and the jumps the therapist asks for, and none with reduced
// motion (DESIGN.md §12, Design A ticket 16).
function scrollMotion() {
  return matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
}

function loading(text) {
  const t0 = Date.now();
  const secs = el("span", {}, "");
  const box = el("div", { class: "empty loading", role: "status" }, text, secs); // no loading animation (DESIGN.md §12)
  const tick = setInterval(() => {
    if (!box.isConnected) return clearInterval(tick);
    secs.textContent = `（已 ${Math.round((Date.now() - t0) / 1000)} 秒）`;
  }, 1000);
  return box;
}

function failed(text, retry) {
  return el("div", { class: "empty", role: "alert" }, el("p", { class: "problem" }, text), el("button", { type: "button", onclick: retry }, "重試"));
}

function fmtDateTime(iso) {
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString("zh-TW", { dateStyle: "long", timeStyle: "short", hour12: false });
}

function fmtTime(sec) {
  const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

// What the page says made a draft: the model's name stays in the system info (AC-12).
function engineLabel(engine) {
  if (!engine || engine === "rule-based demo" || engine.startsWith("規則引擎")) return engineName(engine);
  return "AI 本機處理";
}

function engineName(engine) {
  if (!engine || engine === "rule-based demo") return "規則引擎（未連接語言模型）";
  if (engine.startsWith("規則引擎")) return engine;
  return `本機模型 ${engine.replace(/^(ollama|openai-compat):/, "")}`;
}

function speakerName(s) {
  const name = s.speaker === "client" ? "個案" : s.speaker === "therapist" ? "心理師" : "說話者未標示";
  if (s.speaker_source === "recap") return `${name}（口述）`;
  return name + (s.speaker_source === "model" ? "（推測）" : s.speaker_source === "confirmed" ? " ✓" : "");
}

// Leaving a session with edits, confirmations or reasons loses them: the draft
// lives in this page until it is signed.
function leaveOk() {
  if (rec) { alert("正在錄音。請先按「結束並產生紀錄」或「放棄這段錄音」。"); return false; }
  if (!session || session.signed || !edited) return true;
  return confirm("有修改還沒驗證，所以還沒存檔。離開後這些修改會遺失（已驗證過的草稿已存檔）。確定離開？");
}
window.addEventListener("beforeunload", (e) => {
  if (leaving) return;
  if (rec || (session && !session.signed && edited)) { e.preventDefault(); e.returnValue = ""; }
});

// ---------- signing in and out ----------
// With accounts, nothing of a client is on screen until someone signs in, and an
// unattended device signs itself out: the page is reloaded, so what was shown is gone.

function showLogin(note) {
  document.body.classList.add("signed-out");
  document.getElementById("login").hidden = false;
  document.getElementById("account").hidden = true;
  document.getElementById("main").replaceChildren();
  document.getElementById("client-list").replaceChildren();
  session = null;
  setPage("login");
  renderSysInfo();
  edited = false;
  if (note) document.getElementById("login-note").textContent = note;
  document.querySelector("#login-form [name=username]").focus();
}

document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.currentTarget;
  const err = document.getElementById("login-error");
  err.textContent = "";
  await busy(form.querySelector("button"), "登入中", async () => {
    try {
      const r = await post("/api/login", { username: form.username.value, password: form.password.value });
      form.password.value = "";
      me = { ...me, login_required: true, user: r.user, idle_minutes: r.idle_minutes };
      history.replaceState(null, "", location.pathname + location.search.replace(/[?&]idle=1/, ""));
      signedIn();
    } catch (error) {
      err.textContent = error.message;
      form.password.value = "";
    }
  });
});

// Sign-out only saves the edits; the server verifies the draft when it is next opened.
async function saveDraftOnly() {
  for (let i = 0; verifying && i < 100; i++) await new Promise((r) => setTimeout(r, 100));
  if (!session || session.signed || session.conflict) return;
  clearTimeout(verifyTimer);
  syncFromDom();
  await post(`/api/sessions/${encodeURIComponent(session.session_id)}/verify`, { ...notePayload().payload, base_revision: session.revision || 0, verify: false });
}
async function signOut(why) {
  if (session && !session.signed && edited) { try { await saveDraftOnly(); } catch (err) { /* saved as far as it got */ } }
  try { await post("/api/logout"); } catch (err) { /* signed out on the server already */ }
  leaving = true;
  location.replace(location.pathname + (why === "idle" ? "?idle=1" : ""));
}
document.getElementById("logout-btn").addEventListener("click", () => { if (leaveOk()) signOut(); });
document.getElementById("admin-btn").addEventListener("click", () => { if (leaveOk()) openAdmin(); });

// ---------- accounts and client assignments (admin, on the main PC) ----------
// Who may open which client is decided here: a client belongs to one therapist's
// account. The page shows ids, aliases and counts, never clinical content.

const ROLE_NAMES = { therapist: "心理師", admin: "管理者" };

async function openAdmin(message) {
  const my = ++nav;
  session = null;
  renderSysInfo();
  edited = false;
  currentClient = null;
  markActive(null);
  setPage("admin");
  const main = document.getElementById("main");
  main.replaceChildren(loading("載入帳號與個案…"));
  let data;
  try {
    data = await api("/api/admin");
  } catch (err) {
    if (my !== nav) return;
    main.replaceChildren(failed(err.message, () => openAdmin()));
    return;
  }
  if (my !== nav) return;
  systemCard = null; // a fresh visit to the page asks for the system status again
  renderAdmin(data, message ? { card: "clients", text: message } : null);
}

// The 系統狀態 card is kept between redraws: it loads on its own, and rebuilding it would
// shrink the page for a moment and lose the scroll position.
let systemCard = null;

// Each card has its own result line at the top (role="status"), so the answer to an action
// appears where the action was. `notice` = {card, text, bad} says which card and what to say.
function renderAdmin(data, notice) {
  const main = document.getElementById("main");
  const msgs = {};
  const say = (key, text, bad) => {
    const m = msgs[key];
    if (!m) return;
    m.className = bad ? "admin-msg problem" : "admin-msg";
    m.textContent = text;
  };
  const adminCard = (key, ...kids) => {
    msgs[key] = el("p", { class: "admin-msg", role: "status", "aria-live": "polite" });
    return el("section", { class: "card", "data-card": key }, kids[0], msgs[key], ...kids.slice(1));
  };
  const act = async (key, path, body, done) => {
    const old = msgs[key] && msgs[key].closest(".card");
    const before = old ? old.getBoundingClientRect().top : null;
    let out;
    try {
      out = await post(path, body);
    } catch (err) {
      say(key, err.message, true);
      return;
    }
    renderAdmin(out, { card: key, text: done, before });
    await loadClients();
  };
  const therapists = data.users;
  const userOptions = (selected) => [el("option", { value: "" }, "（未指派：沒有人看得到）"),
    ...therapists.map((u) => el("option", { value: u.username, selected: u.username === selected }, `${u.display_name}（${u.username}）`))];

  // Accounts. The form under the table only adds; editing opens in place under the row.
  const field = (label, control, hint) => {
    const id = `f-${Math.random().toString(36).slice(2, 8)}`;
    control.id = id;
    const kids = [el("label", { for: id }, label), control];
    if (hint) { const h = el("p", { class: "field-hint", id: `${id}-h` }, hint); control.setAttribute("aria-describedby", h.id); kids.push(h); }
    return el("div", { class: "field" }, ...kids);
  };
  const roleSelect = () => el("select", { name: "role" }, el("option", { value: "therapist" }, "心理師"), el("option", { value: "admin" }, "管理者"));
  const pwHint = `至少 ${data.password_min} 字。`;
  const userForm = el("form", { class: "admin-form" },
    el("h3", {}, "新增帳號"),
    field("帳號", el("input", { name: "username", required: true, maxlength: "32", pattern: "[a-z0-9][a-z0-9._\\-]{1,31}", autocapitalize: "none", spellcheck: "false", placeholder: "例如 wang" }), "小寫英文字母、數字、點、底線或減號，建立後不能改。"),
    field("顯示名稱", el("input", { name: "display_name", required: true, maxlength: "40", placeholder: "例如 王心理師" }), "確認紀錄時會顯示這個名稱。"),
    field("角色", roleSelect()),
    field("密碼", el("input", { name: "password", type: "password", autocomplete: "new-password", maxlength: "256", required: true }), pwHint),
    el("div", { class: "form-actions" }, el("button", { type: "submit", class: "primary" }, "新增帳號")));
  userForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const f = userForm;
    const name = f.username.value.trim().toLowerCase();
    if (therapists.some((u) => u.username === name)) {
      say("users", `帳號 ${name} 已經存在，沒有新增。要改這個帳號，請在上表按它那一列的「修改」。`, true);
      f.username.focus();
      return;
    }
    act("users", "/api/admin/users", { username: f.username.value, display_name: f.display_name.value, role: f.role.value, password: f.password.value }, `已新增帳號 ${f.username.value}。`);
  });
  // One row open at a time; `open` = {row, button, dirty}.
  let open = null;
  const closeEdit = (refocus) => {
    if (!open) return;
    const { row, button } = open;
    row.remove();
    open = null;
    if (refocus) button.focus();
  };
  const leaveEdit = () => !open || !open.dirty || confirm("這一列改到一半，要放棄修改嗎？");
  const openEdit = (u, tr, button) => {
    if (open && open.row === tr.nextSibling) { open.row.querySelector("input").focus(); return; }
    if (!leaveEdit()) return;
    closeEdit(false);
    const f = el("form", { class: "admin-form edit-form" },
      el("h3", {}, `修改帳號 ${u.username}`),
      field("帳號", el("input", { name: "username", value: u.username, readonly: true }), "帳號建立後不能改。"),
      field("顯示名稱", el("input", { name: "display_name", value: u.display_name, required: true, maxlength: "40" })),
      field("角色", roleSelect()),
      field("新密碼", el("input", { name: "password", type: "password", autocomplete: "new-password", maxlength: "256" }), `${pwHint}留空就不改密碼；重設後這個帳號在所有設備上都會登出。`),
      el("div", { class: "form-actions" },
        el("button", { type: "button", onclick: () => { if (leaveEdit()) closeEdit(true); } }, "取消"),
        el("button", { type: "submit", class: "primary" }, "儲存修改")));
    f.role.value = u.role;
    f.addEventListener("input", () => { open.dirty = f.display_name.value !== u.display_name || f.role.value !== u.role || f.password.value !== ""; });
    f.addEventListener("keydown", (e) => { if (e.key === "Escape" && leaveEdit()) closeEdit(true); });
    f.addEventListener("submit", (e) => {
      e.preventDefault();
      open.dirty = false;
      act("users", "/api/admin/users", { username: u.username, display_name: f.display_name.value, role: f.role.value, password: f.password.value },
        `已更新帳號 ${u.username}${f.password.value ? "，密碼已重設，該帳號在所有設備上都已登出" : ""}。`);
    });
    const row = el("tr", { class: "edit-row" }, el("td", { colspan: "5" }, f));
    tr.after(row);
    open = { row, button, dirty: false };
    f.display_name.focus();
  };
  const aliasOf = new Map(data.clients.map((c) => [c.id, c.alias]));
  const userRows = therapists.map((u) => {
    const edit = el("button", { type: "button", "aria-label": `修改帳號 ${u.username}` }, "修改");
    const tr = el("tr", {},
      el("td", {}, u.username), el("td", {}, u.display_name), el("td", {}, ROLE_NAMES[u.role] || u.role),
      el("td", {}, u.clients.length ? u.clients.map((id) => aliasOf.has(id) ? `${id} ${aliasOf.get(id)}` : id).join("、") : "—"),
      el("td", { class: "row-actions" }, edit,
        u.username === (me.user && me.user.username) ? null : el("button", { type: "button", onclick: () => {
          if (confirm(`刪除帳號 ${u.username}（${u.display_name}）？`)) act("users", `/api/admin/users/${encodeURIComponent(u.username)}/remove`, {}, `已刪除帳號 ${u.username}。`);
        } }, "刪除")));
    edit.addEventListener("click", () => openEdit(u, tr, edit));
    return tr;
  });

  // Clients
  const clientRows = data.clients.map((c) => {
    const pick = el("select", { "aria-label": `${c.id} 的負責心理師` }, userOptions(c.therapist_user));
    pick.addEventListener("change", () => {
      const to = therapists.find((u) => u.username === pick.value);
      const text = to ? `把 ${c.id} 指派給 ${to.display_name}？${c.therapist_user ? "原本的心理師會立刻看不到這位個案。" : ""}` : `取消 ${c.id} 的指派？之後沒有人看得到這位個案。`;
      if (!confirm(text)) { pick.value = c.therapist_user; return; }
      act("clients", `/api/admin/clients/${encodeURIComponent(c.id)}/assign`, { username: pick.value }, to ? `已把 ${c.id} 指派給 ${to.display_name}。` : `已取消 ${c.id} 的指派。`);
    });
    return el("tr", {}, el("td", {}, c.id), el("td", {}, c.alias), el("td", {}, String(c.sessions)),
      el("td", { class: c.therapist_user ? "" : "unassigned" }, pick),
      el("td", { class: "row-actions" }, el("button", { type: "button", class: "quiet", onclick: () => askAccess(c) }, c.access_open ? "繼續調閱" : "調閱紀錄")));
  });
  // Opening a client's records is an exception: a reason, 30 minutes, read only, logged, shown to the therapist.
  const accessBox = el("div", { class: "access-box", hidden: true });
  msgs.access = el("p", { class: "admin-msg", role: "status", "aria-live": "polite" });
  function askAccess(c) {
    const form = el("form", { class: "admin-form" },
      el("p", { class: "lead" }, `調閱 ${c.id}（${c.alias}）的已確認紀錄。管理者平常不看紀錄內容；調閱要寫明事由，只能閱讀、不能修改，${data.access_minutes} 分鐘後失效。事由會寫進稽核紀錄，負責心理師也會在個案頁看到。草稿和逐字稿不會顯示。`),
      field("事由", el("select", { name: "reason", required: true },
        el("option", { value: "" }, "請選擇"), ...Object.entries(data.access_reasons).map(([k, v]) => el("option", { value: k }, v)))),
      field("說明", el("input", { name: "note", required: true, maxlength: "200" }), "200 字內，例如公文字號、申請日期；不要寫個案的個人資訊。"),
      el("div", { class: "form-actions" },
        el("button", { type: "submit", class: "primary" }, "確認調閱"),
        el("button", { type: "button", onclick: () => { accessBox.hidden = true; } }, "取消")));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const out = await post(`/api/admin/clients/${encodeURIComponent(c.id)}/access`, { reason: form.reason.value, note: form.note.value });
        renderRecords(out);
      } catch (err) {
        say("access", err.message, true);
      }
    });
    say("access", "");
    accessBox.replaceChildren(el("h3", {}, `調閱 ${c.id} 的紀錄`), msgs.access, form);
    accessBox.hidden = false;
    form.reason.focus();
  }
  const clientForm = el("form", { class: "admin-form" },
    el("h3", {}, "新增個案"),
    field("個案編號", el("input", { name: "id", required: true, maxlength: "16", pattern: "[A-Za-z][A-Za-z0-9]{1,15}", placeholder: "例如 C003" })),
    field("化名", el("input", { name: "alias", required: true, maxlength: "40", placeholder: "例如 小晴（化名）" })),
    field("年齡", el("input", { name: "age", type: "number", min: "1", max: "119" })),
    field("主訴", el("input", { name: "presenting_concern", maxlength: "200" })),
    field("負責心理師", el("select", { name: "username" }, userOptions("")), "沒有指派時，沒有人看得到這位個案。"),
    el("div", { class: "form-actions" }, el("button", { type: "submit", class: "primary" }, "新增個案")));
  clientForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const f = clientForm;
    act("clients", "/api/admin/clients", { id: f.id.value, alias: f.alias.value, age: f.age.value ? Number(f.age.value) : null,
      presenting_concern: f.presenting_concern.value, username: f.username.value }, `已新增個案 ${f.id.value.toUpperCase()}。`);
  });
  const unassigned = data.clients.filter((c) => !c.therapist_user).length;

  main.replaceChildren(el("div", { class: "admin" },
    systemSection(),
    adminCard("users",
      el("h2", { tabindex: "-1" }, "帳號"),
      el("p", { class: "lead" }, "每位心理師一個帳號。心理師只看得到指派給自己的個案；管理者管理帳號與指派，看不到紀錄內容。這一頁只能在主機上操作，所有變更都寫入稽核紀錄。"),
      el("div", { class: "tbl" }, el("table", {}, el("thead", {}, el("tr", {}, ["帳號", "顯示名稱", "角色", "負責個案", ""].map((h) => el("th", {}, h)))), el("tbody", {}, userRows))),
      userForm),
    adminCard("clients",
      el("h2", { tabindex: "-1" }, "個案與負責心理師"),
      el("p", { class: "lead" }, unassigned ? `有 ${unassigned} 位個案還沒有指派，登入後沒有人看得到他們。` : "每位個案都已指派。換人時，原本的心理師會立刻看不到這位個案，已確認的紀錄保留不變。"),
      el("div", { class: "tbl" }, el("table", {}, el("thead", {}, el("tr", {}, ["編號", "化名", "會談數", "負責心理師", ""].map((h) => el("th", {}, h)))), el("tbody", {}, clientRows))),
      accessBox,
      clientForm)));
  document.getElementById("sim-note").textContent = "";
  if (!notice) {
    const first = main.querySelector("h2");
    first.tabIndex = -1;
    first.focus();
    return;
  }
  // Put the page back where it was and move focus to the card that was acted on.
  const card = msgs[notice.card].closest(".card");
  if (notice.before != null) window.scrollBy(0, card.getBoundingClientRect().top - notice.before);
  card.querySelector("h2").focus({ preventScroll: true });
  setTimeout(() => { // after the focus move, so a screen reader reads the change in the region
    say(notice.card, notice.text, notice.bad);
    const r = msgs[notice.card].getBoundingClientRect();
    if (r.top < 0 || r.bottom > window.innerHeight) msgs[notice.card].scrollIntoView({ block: "center" });
  }, 0);
}

// A client's signed records, opened by an admin with a stated reason. Read only.
function renderRecords(data) {
  const main = document.getElementById("main");
  const c = data.client;
  const end = el("button", { type: "button", class: "primary", onclick: async () => {
    try { await post(`/api/admin/clients/${encodeURIComponent(c.id)}/access/end`, {}); } catch (err) { /* it lapses on its own */ }
    openAdmin(`已結束調閱 ${c.id}。`);
  } }, "結束調閱");
  const items = data.sessions.map((s) => s.signed
    ? el("section", { class: "card record" },
        el("h3", {}, `${s.session_id}（${s.template}）`),
        el("p", { class: "muted" }, `${s.signed_by} 確認於 ${fmtDateTime(s.signed_at)}`),
        ...Object.entries(s.sections).map(([k, lines]) => el("div", { class: "record-section" }, el("h4", {}, k), ...lines.map((t) => el("p", {}, t)))),
        s.addenda.length ? el("div", { class: "record-section" }, el("h4", {}, "補充說明"),
          ...s.addenda.map((a) => el("p", {}, `${fmtDateTime(a.created_at)} ${a.author}：${a.text}`))) : null)
    : el("section", { class: "card record" }, el("h3", {}, s.session_id), el("p", { class: "muted" }, "尚未確認：草稿屬於心理師的工作資料，不在調閱範圍內。")));
  main.replaceChildren(el("div", { class: "admin" },
    el("section", { class: "card" },
      el("h2", { tabindex: "-1" }, `調閱：${c.id}（${c.alias}）`),
      el("p", { class: "lead" }, `負責心理師：${c.therapist || "未指派"}。只能閱讀，${Math.round((data.until_seconds || 1800) / 60)} 分鐘內有效；每次開啟都寫入稽核紀錄，負責心理師會在個案頁看到這次調閱。`),
      el("div", { class: "row-actions" }, end, el("button", { type: "button", onclick: () => openAdmin() }, "回到帳號與個案指派"))),
    ...(items.length ? items : [el("p", { class: "muted" }, "這位個案還沒有會談紀錄。")])));
  main.querySelector("h2").focus();
}

let lastActive = Date.now(), lastPing = Date.now();
for (const ev of ["pointerdown", "keydown", "touchstart", "wheel", "scroll"]) {
  window.addEventListener(ev, () => {
    lastActive = Date.now();
    // Reading counts as activity on the server too, not only saving.
    if (me.user && Date.now() - lastPing > 120000) { lastPing = Date.now(); api("/api/me").catch(() => {}); }
  }, { passive: true, capture: true });
}
setInterval(() => {
  if (!me.user) return;
  if (rec) { lastActive = Date.now(); return; } // a session being recorded is not an unattended screen
  if (Date.now() - lastActive > me.idle_minutes * 60000) signOut("idle");
}, 15000);

// ---------- health banner (ticket 02) ----------
// Every page asks /api/health once a minute. Anything critical shows a band at the top with the
// message and who to call (HAVEN_SUPPORT_CONTACT); signed out, only the overall level is known.
const HEALTH_EVERY_MS = 60000;
let healthTimer = null;
let healthData = null;

async function loadHealth() {
  const box = document.getElementById("health-banner");
  try {
    healthData = await api("/api/health");
  } catch (err) {
    return; // a lost connection has its own message; the banner only reports what the server said
  }
  const h = healthData;
  renderChecks(h); // the admin page's list follows the same poll as the banner
  // Signed out, only the overall level is shown, even if this answer came from a sign-in that
  // was just ending (the page signs out on every open, racing this first request).
  const signedOut = me.login_required && !me.user;
  const critical = signedOut ? [] : (h.checks || []).filter((c) => c.level === "critical");
  if (h.level !== "critical") { box.hidden = true; box.replaceChildren(); return; }
  // One line (ticket UX3-03): the first impact and the contact once; with several problems the
  // line is a <details> summary, and 詳情 lists each. Hidden on the admin page by CSS (body.page-admin).
  const contact = h.support_contact ? `請聯絡：${h.support_contact}` : "請聯絡維護人員";
  const msgs = critical.map((c) => String(c.message_zh || "").replace(/[。.\s]+$/, "")).filter(Boolean);
  // Several health messages already say 「…聯絡維護人員」; with no named contact the line then
  // adds nothing, so the contact appears once (ticket UX3-11, audit H6).
  const first = msgs[0] || "系統發生嚴重問題";
  const tail = h.support_contact || !first.includes("聯絡維護人員") ? `${contact}。` : "";
  if (msgs.length > 1) {
    put(box, el("details", { class: "health-details" },
      el("summary", {}, `✕ 主機有 ${msgs.length} 項嚴重問題，${first}。${tail}`, el("span", { class: "health-more" }, "詳情")),
      el("ul", {}, msgs.map((t) => el("li", {}, t)))));
  } else {
    put(box, el("p", {}, `✕ ${first}。${tail}`));
  }
  box.hidden = false;
}

function watchHealth() {
  loadHealth();
  if (!healthTimer) healthTimer = setInterval(loadHealth, HEALTH_EVERY_MS);
}

// ---------- locked mode (ticket 06) ----------
// After a restart with encryption on and nobody to type the passphrase, the server answers every
// API but /api/health with 503 "locked". Laptops get an explanation; the main PC itself (h.local)
// also gets the passphrase box. The page checks health every 5 s and reloads once it is unlocked.
let lockedShown = false;

async function showLocked(h) {
  if (lockedShown) return;
  if (!h) {
    try { h = await api("/api/health"); } catch (err) { return; }
    if (!h.locked) return;
  }
  lockedShown = true;
  document.body.classList.add("signed-out");
  document.getElementById("login").hidden = true;
  document.getElementById("account").hidden = true;
  document.getElementById("main").replaceChildren();
  document.getElementById("client-list").replaceChildren();
  const contact = h.support_contact || "維護人員";
  const card = h.local ? lockedForm(contact) : el("div", { class: "card login-card locked-card" },
    el("h1", { id: "locked-title" }, "系統尚未解鎖"),
    el("p", {}, "主機剛啟動（例如停電後重新開機），需要先輸入通行碼，個案資料才讀得到。"),
    el("p", {}, "這一步只能在診所主機本身操作，這台裝置不能解鎖。請到放 Haven 的那台電腦開啟這個網頁，輸入通行碼。"),
    el("p", { class: "contact" }, `沒有通行碼或不知道怎麼做：請聯絡 ${contact}。`),
    el("button", { type: "button", onclick: () => location.reload() }, "重新檢查"));
  const box = document.getElementById("locked");
  put(box, card);
  box.hidden = false;
  const field = box.querySelector("input");
  if (field) field.focus();
  setInterval(async () => {
    try { if (!(await api("/api/health")).locked) location.reload(); } catch (err) { /* keep waiting */ }
  }, 5000);
}

function lockedForm(contact) {
  const input = el("input", { type: "password", name: "passphrase", autocomplete: "off", required: "", maxlength: "256" });
  const err = el("p", { class: "problem", id: "unlock-error", role: "alert" });
  const submit = el("button", { type: "submit", class: "primary" }, "解鎖");
  const form = el("form", { class: "card login-card locked-card", id: "unlock-form" },
    el("h1", { id: "locked-title" }, "系統尚未解鎖"),
    el("p", {}, "主機剛啟動（例如停電後重新開機），請輸入通行碼，個案資料才讀得到。"),
    el("label", { class: "field" }, el("span", {}, "通行碼"), input),
    err,
    submit,
    el("p", { class: "login-note" }, `忘記通行碼：請聯絡 ${contact}。連續輸入錯誤 5 次，會暫停 5 分鐘。`));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.textContent = "";
    await busy(submit, "解鎖中", async () => {
      try {
        await post("/api/unlock", { passphrase: input.value });
        input.value = "";
        location.reload();
      } catch (error) {
        err.textContent = error.message;
        input.value = "";
        input.focus();
      }
    });
  });
  return form;
}

const LIGHTS = { ok: "✓ 正常", warn: "! 注意", critical: "✕ 嚴重" };

// The numbers behind each check (admin only), in words a clinic can read. Every key a check in
// haven/health.py can return has an entry (a test checks this); null means "nothing to show".
const yesNo = (v) => (v ? "是" : "否");
const VALUE_LABELS = {
  free_pct: (v) => `剩餘 ${v}%`,
  free_gb: (v) => `約 ${v} GB`,
  reachable: (v) => (v === null ? "未使用" : v ? "連線正常" : "連不上"),
  failed: (v) => `失敗 ${v} 件`,
  rows: (v) => `稽核紀錄 ${v} 筆`,
  first_bad_id: (v) => `第一筆異常：#${v}`,
  stuck: (v) => `刪不掉的錄音 ${v} 份`,
  nftables_active: (v) => `防火牆服務啟用：${yesNo(v)}`,
  status_file: (v) => `規則紀錄檔：${v ? "有" : "沒有"}`,
  applied_at: (v) => `規則套用時間：${v}`,
  ruleset_sha256: (v) => `規則指紋：${String(v).slice(0, 12)}`,
  encrypted: (v) => `磁碟加密：${yesNo(v)}`,
  days_left: (v) => `剩 ${v} 天`,
  expires: (v) => `到期日 ${v}`,
  hours: (v) => `距上次成功備份 ${v} 小時`,
  drive: (v) => `備份硬碟 ${v}`,
  last_failure_code: (v) => `最近一次失敗：${v === "no_drive" ? "沒有插上備份硬碟" : v}`,
  days: (v) => `距上次還原驗證 ${v} 天`,
};
function valueText(value) {
  return Object.entries(value || {})
    .filter(([, v]) => v !== null && v !== undefined)
    .map(([k, v]) => (VALUE_LABELS[k] ? VALUE_LABELS[k](v) : null))
    .filter(Boolean).join("，");
}

// Fills the admin page's check area, when it is on screen, from one /api/health answer (ticket UX3-05):
// 需要處理 (critical) first, 注意 (warn) only when there is one, and the passing checks folded into a
// <details> (all passing: one line). The words and values of each check are unchanged.
function checkItem(c) {
  const val = valueText(c.value);
  return el("li", { class: c.level },
    el("span", { class: "light" }, LIGHTS[c.level] || c.level), el("span", {}, c.message_zh),
    val ? el("span", { class: "val" }, val) : null);
}

function renderChecks(h) {
  const box = document.getElementById("system-checks");
  if (!box || !h || !h.checks) return;
  const by = (level) => h.checks.filter((c) => c.level === level);
  const bad = by("critical");
  const warn = by("warn");
  const other = h.checks.filter((c) => c.level !== "critical" && c.level !== "warn");
  const open = box.querySelector("details.checks-ok");
  const parts = [];
  if (bad.length) {
    parts.push(el("section", { class: "check-tier critical" }, el("h3", {}, "需要處理"),
      el("ul", { class: "health-list" }, bad.map(checkItem))));
  }
  if (warn.length) {
    parts.push(el("section", { class: "check-tier warn" }, el("h3", {}, "注意"),
      el("ul", { class: "health-list" }, warn.map(checkItem))));
  }
  if (other.length && !bad.length && !warn.length) {
    parts.push(el("details", { class: "checks-ok", open: open && open.open },
      el("summary", {}, `✓ ${other.length} 項檢查都正常`),
      el("ul", { class: "health-list" }, other.map(checkItem))));
  } else if (other.length) {
    parts.push(el("details", { class: "checks-ok", open: open && open.open },
      el("summary", {}, `其他 ${other.length} 項正常`),
      el("ul", { class: "health-list" }, other.map(checkItem))));
  }
  put(box, parts);
}

// Host checks a test machine may leave out (health.SKIPPABLE), named for the 目前設定 list.
const SKIPPED_NAMES = {
  firewall: "防火牆", disk_encryption: "磁碟加密", cert_expiry: "HTTPS 憑證到期",
  backup_age: "備份", restore_verify_age: "備份還原驗證",
};

// The admin page's 系統狀態: every check with a light and its words, then what /api/status says.
function systemSection() {
  if (systemCard) return systemCard;
  const body = el("div", {}, el("p", { class: "lead" }, "讀取中…"));
  const card = el("section", { class: "card", id: "system-status" }, el("h2", {}, "系統狀態"), body);
  systemCard = card;
  Promise.all([api("/api/health"), api("/api/status")]).then(([h, s]) => {
    const checks = el("div", { class: "system-checks", id: "system-checks" });
    const info = [
      `模型：${engineName(s.engine)}`,
      `位址：${s.bind}${s.bind_loopback ? "（只有本機）" : ""}`,
      `登入：${s.login_required ? "需要" : "不需要"}；加密連線：${s.tls ? "是" : "否"}`,
      s.llm ? `模型伺服器：${s.llm.url}（${s.llm.model}）` : null,
      s.asr ? `轉寫伺服器：${s.asr.url}（${s.asr.model}）` : `轉寫：在 Haven 內執行（${s.asr_backend}）`,
      `已拒絕的非本機連線：${s.refused_connections} 次`,
      (s.health_skipped || []).length
        ? `未檢查（測試機設定 HAVEN_HEALTH_SKIP）：${s.health_skipped.map((id) => SKIPPED_NAMES[id] || id).join("、")}`
        : null,
    ].filter(Boolean);
    put(body, checks, el("details", { class: "system-config" }, el("summary", {}, "目前設定"),
      el("ul", { class: "health-list" }, info.map((t) => el("li", {}, t))),
      el("p", { class: "lead" }, "位址是此刻查詢的結果。拒絕次數是 Haven 自己的端點檢查從啟動到現在擋下的連線，不是封包紀錄；模型伺服器本身連到哪裡，Haven 看不到。")));
    renderChecks(h);
  }).catch((err) => put(body, el("p", { class: "problem" }, err.message)));
  return card;
}

// ---------- status & client list ----------

async function loadStatus() {
  const box = document.getElementById("status");
  let s;
  try {
    s = await api("/api/status");
  } catch (err) {
    box.replaceChildren(el("span", { class: "pill bad" }, err.message), el("button", { type: "button", onclick: loadStatus }, "重試"));
    return;
  }
  serverStatus = s;
  renderSysInfo();
}

// The header says only whether processing stays on this machine; the technical details
// (endpoints, refused connections, model name, step timings) open on a click.
function renderSysInfo() {
  const box = document.getElementById("status");
  const s = serverStatus;
  if (!box || !s) return;
  const where = (e) => !e.local ? "不是本機或區域網路位址" : e.loopback ? "本機" : "診所區域網路";
  const host = (e) => { try { return new URL(e.url).host; } catch (err) { return e.url; } };
  const ok = (!s.llm || s.llm.local) && (!s.asr || s.asr.local) && !s.refused_connections;
  const open = box.querySelector("details.sysinfo");
  const rows = [];
  // Each line states what the server looked up just now; none is a fixed number.
  if (s.llm) {
    rows.push(el("li", { class: s.llm.local ? "" : "bad", title: `目前解析到：${s.llm.addresses.join("、") || "無"}` },
      `模型端點 ${host(s.llm)}（${where(s.llm)}）`));
  }
  if (s.asr) {
    rows.push(el("li", { class: s.asr.local ? "" : "bad", title: `目前解析到：${s.asr.addresses.join("、") || "無"}` },
      `轉寫端點 ${host(s.asr)}（${where(s.asr)}）`));
  }
  rows.push(el("li", { class: s.refused_connections ? "bad" : "",
    title: "Haven 自己的端點檢查擋下的連線次數（啟動至今）。這不是封包側錄；模型伺服器本身連到哪裡，Haven 看不到。" },
  `已拒絕的非本機連線：${s.refused_connections} 次`));
  rows.push(el("li", {}, `目前設定的模型：${engineName(s.engine)}`));
  box.replaceChildren(el("details", { class: `sysinfo${ok ? "" : " warn"}`, open: open && open.open },
    el("summary", { title: "點開看系統資訊" }, !ok ? "本機處理 ⚠ 請點開查看" : "本機處理 ✓"),
    el("ul", { class: "sysinfo-list" }, rows)));
  renderSessionInfo();
}

// The session's id, how its draft was made and the step timings, in the 更多 menu
// (Design A ticket 03; before that, the header's system info).
function renderSessionInfo() {
  const box = document.getElementById("session-info");
  if (!box || !session) return;
  const s = serverStatus;
  const rows = [el("li", {}, `會談編號：${session.session_id}`)];
  const label = engineLabel(session.engine), name = engineName(session.engine);
  rows.push(el("li", {}, `這份${session.signed ? "紀錄的草稿" : "草稿"}由${label}產生${label === name ? "" : `（${name}）`}`));
  if (s && !session.signed && session.engine !== s.engine) {
    rows.push(el("li", { class: "bad" }, `先前產生的草稿；目前設定的引擎是${engineName(s.engine)}。`,
      el("button", { type: "button", class: "confirm", onclick: (e) => regenerate(e.currentTarget) }, "用目前的引擎重新產生")));
  }
  if (!session.signed && session.draft_saved_at) {
    rows.push(el("li", {}, el("button", { type: "button", class: "confirm", title: "修改會自動存檔；這顆按鈕捨棄修改",
      onclick: (e) => restoreDraft(e.currentTarget) }, "還原成 AI 原稿")));
  }
  const t = Object.entries(session.timings_ms || {});
  if (t.length) {
    rows.push(el("li", { class: "timings", title: "各步驟花的時間。「載入逐字稿」是讀取已存的逐字稿，不是語音轉寫的時間。" },
      t.map(([k, v]) => el("span", {}, `${AGENT_NAMES[k] || k} ${v >= 1000 ? `${(v / 1000).toFixed(1)} 秒` : `${v} 毫秒`}`))));
  }
  put(box, rows);
}

// ---------- page header (Design A ticket 03) ----------
// The session page has no client sidebar (DESIGN.md §4.2). Its header says where the
// therapist is (a breadcrumb back to the client list and the client), whether the data is
// simulated, and holds 逐字稿 and the 更多 menu of low-frequency tools (§5.1). Other pages
// keep the sidebar and an empty header.

function setPage(kind) {
  document.body.classList.toggle("page-session", kind === "session");
  document.body.classList.toggle("page-admin", kind === "admin");
  if (kind !== "session") {
    moreOpen(false);
    put(document.getElementById("page-head"));
    const drawer = drawerEl();
    if (drawer) drawer.remove();
    drawerOpen = false;
    drawerSid = null;
    drawerSpec = null;
    drawerSpecs = {};
    document.body.classList.remove("drawer-open");
    pendingAt = null;
    renderStatusLine();
  }
}

// Where the therapist was in each session (the page scroll), for this browser tab: opening the
// session again comes back there (Design A ticket 06). Only a number per session id is kept.
function savePlace() {
  if (!session || !document.body.classList.contains("page-session")) return;
  try { sessionStorage.setItem(`haven.place.${session.session_id}`, String(Math.round(window.scrollY))); } catch (err) { /* fine */ }
}
function lastPlace(sid) {
  try { return Number(sessionStorage.getItem(`haven.place.${sid}`)) || 0; } catch (err) { return 0; }
}
let placeTimer = null;
window.addEventListener("scroll", () => { clearTimeout(placeTimer); placeTimer = setTimeout(savePlace, 300); }, { passive: true });

function crumbName(r) {
  return r.title || `第 ${r.session_no} 次會談`;
}

// 模擬 is an ink outline, 真實 solid ink with its words (DESIGN.md §10.1); never red.
function caseTag(r) {
  const real = r.simulated === false;
  return el("span", { class: `case-tag${real ? " real" : ""}` }, real ? "真實個案資料" : "模擬會談");
}

// A link that the page follows itself, so a modifier-click still opens a new tab.
function navLink(label, href, go) {
  return el("a", { href, class: "crumb", onclick: (e) => {
    if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    if (leaveOk()) go();
  } }, label);
}

function renderPageHead(r) {
  const locked = !!r.signed;
  const panel = el("div", { class: "more-panel", id: "more-panel", hidden: true, role: "group", "aria-label": "更多工具" },
    locked ? null : el("section", { class: "more-sec" }, el("h2", {}, "紀錄模板"), templatePicker(r)),
    el("section", { class: "more-sec check-details" }, el("h2", {}, "查核明細"),
      el("ul", { id: "check-detail-list" }),
      locked ? el("div", { id: "check-detail-sentences" }) : null,
      el("div", { id: "versions-box" })),
    el("section", { class: "more-sec" }, el("h2", {}, "引擎與耗時"), el("ul", { class: "session-info", id: "session-info" })));
  put(document.getElementById("page-head"),
    el("nav", { class: "crumbs", "aria-label": "目前位置" },
      el("ol", {},
        el("li", {}, navLink("個案", "?home=1", showHome)),
        el("li", {}, navLink(r.client_alias || r.client_id, `?client=${encodeURIComponent(r.client_id)}`, () => openClient(r.client_id))),
        el("li", { "aria-current": "page" }, el("span", { id: "crumb-here" }, crumbName(r))))),
    caseTag(r),
    el("div", { class: "head-tools" },
      el("button", { type: "button", id: "transcript-btn", "data-drawer-kind": "transcript", "aria-controls": "drawer", "aria-expanded": String(drawerOpen),
        onclick: (e) => toggleDrawer("transcript", e.currentTarget) }, "逐字稿"),
      el("div", { class: "more" },
        el("button", { type: "button", id: "more-btn", "aria-expanded": "false", "aria-controls": "more-panel",
          onclick: () => moreOpen(document.getElementById("more-panel").hidden) }, "更多 ", el("span", { "aria-hidden": "true" }, "▾")),
        panel)));
  renderSessionInfo();
}

// 更多 is a disclosure: the button opens and closes it (Enter or Space), Esc closes it and
// gives the focus back to the button, a click elsewhere closes it. It holds form controls
// (the template select), so it is not an ARIA menu of menuitems.
function moreOpen(open) {
  const btn = document.getElementById("more-btn"), panel = document.getElementById("more-panel");
  if (!btn || !panel) return;
  panel.hidden = !open;
  btn.setAttribute("aria-expanded", String(!!open));
}
document.addEventListener("keydown", (e) => {
  const panel = document.getElementById("more-panel");
  if (e.key !== "Escape" || !panel || panel.hidden || document.querySelector("dialog[open]")) return;
  e.preventDefault(); // handled: the transcript drawer stays as it is
  moreOpen(false);
  document.getElementById("more-btn").focus();
});
document.addEventListener("click", (e) => {
  const box = document.querySelector(".head-tools .more");
  if (box && !box.contains(e.target) && !e.target.closest("dialog")) moreOpen(false);
});

// ---------- the drawer (Design A ticket 04, DESIGN.md §5.2; content-neutral since UX3 ticket 08) ----------
// The drawer is a panel on the right, about 480 px, that holds ONE kind of content at a time. What
// it holds is a spec: { kind, className, title, body: [nodes], focus: selector, closeLabel, pinTitle }.
// The mechanism below (open and close, Esc and ✕, the focus going back to what opened it, pinning
// from 1440 px, a click outside closing it, leaving with the page) knows nothing about the
// content. A trigger button carries data-drawer-kind (its spec's kind) and aria-controls="drawer".
// setDrawerContent(spec) swaps the whole content and title; openDrawer(trigger) then opens it.
// The transcript is the first content (transcriptSpec, in renderSession): opened from the header's
// 逐字稿 and from any #number, scrolled to that line and marked. Pinned, it becomes a column and the
// note moves left instead of being covered; pinning is kept for this browser tab (sessionStorage)
// and offered only at that width (CSS). A drawer that covers the page (not pinned) also closes on a
// click outside it (Design A ticket 17).

let drawerOpen = false;
let drawerSid = null;        // the session the drawer was open for (a redraw keeps it open)
let drawerTrigger = null;    // what opened it: the focus goes back there on close
let drawerSpec = null;       // the content it holds now (its kind says which trigger button is "expanded")
let drawerSpecs = {};        // every content this page can put in the drawer, by kind (transcript, assessments)
let drawerPinned = (() => { try { return sessionStorage.getItem("haven.drawerPinned") === "1"; } catch (err) { return false; } })();
const PIN_WIDTH = matchMedia("(min-width: 1440px)");
let drawerUses = 0;          // counts clicks that used the drawer (opened it, or a #number marked lines in it)

function pinnedNow() {
  return drawerPinned && PIN_WIDTH.matches;
}

function drawerEl() {
  return document.getElementById("drawer");
}

// The buttons that open a kind of content, and the one that opened what is showing now.
function drawerButtons() {
  return Array.from(document.querySelectorAll("[data-drawer-kind]"));
}
function drawerHome() {
  return drawerSpec ? drawerButtons().find((b) => b.getAttribute("data-drawer-kind") === drawerSpec.kind) || null : null;
}

// The title row (title, 釘住, ✕) and the body, in the order they sit in the drawer.
function drawerParts(spec) {
  return [
    el("div", { class: "drawer-head" },
      el("h2", { id: "drawer-title" }, spec.title),
      el("button", { type: "button", class: "drawer-pin", id: "drawer-pin", "aria-pressed": String(drawerPinned),
        title: spec.pinTitle, onclick: togglePin }, "釘住"),
      el("button", { type: "button", class: "drawer-close", "aria-label": spec.closeLabel, title: spec.closeLabel, "aria-keyshortcuts": "Escape", onclick: () => closeDrawer() }, "✕")),
    ...spec.body,
  ];
}

// A new drawer element holding spec (renderSession puts it beside main). It is not open yet.
function buildDrawer(spec) {
  drawerSpec = spec;
  return el("section", { class: `drawer ${spec.className || ""}`.trim(), id: "drawer", "aria-labelledby": "drawer-title" }, ...drawerParts(spec));
}

// Swap what the open or closed drawer holds: all of the content and the title at once. The focus
// stays where it was, unless it was inside the old content: then it goes to the new content.
function setDrawerContent(spec) {
  const drawer = drawerEl();
  if (!drawer) return;
  const inside = drawer.contains(document.activeElement);
  drawerSpec = spec;
  drawer.className = `drawer ${spec.className || ""}`.trim();
  drawer.replaceChildren(...drawerParts(spec));
  setDrawer(drawerOpen);
  if (inside) focusDrawerContent();
}

function focusDrawerContent() {
  const drawer = drawerEl();
  const target = drawer && drawerSpec && drawerSpec.focus ? drawer.querySelector(drawerSpec.focus) : null;
  if (target) target.focus({ preventScroll: true });
}

function setDrawer(open) {
  drawerOpen = !!open;
  drawerSid = open && session ? session.session_id : null;
  document.body.classList.toggle("drawer-open", drawerOpen);
  document.body.classList.toggle("drawer-pinned", drawerPinned);
  for (const btn of drawerButtons()) {
    btn.setAttribute("aria-expanded", String(drawerOpen && !!drawerSpec && btn.getAttribute("data-drawer-kind") === drawerSpec.kind));
  }
  const pin = document.getElementById("drawer-pin");
  if (pin) pin.setAttribute("aria-pressed", String(drawerPinned));
}

// focus: move the keyboard into the drawer (not when it is a pinned column the therapist reads beside the note).
function openDrawer(trigger, focus = true) {
  const drawer = drawerEl();
  if (!drawer) return;
  if (trigger && !drawer.contains(trigger)) drawerTrigger = trigger;
  drawerUses++;
  setDrawer(true);
  if (focus && !pinnedNow()) focusDrawerContent();
}

// returnFocus false: a click elsewhere closed it, and the focus goes where that click puts it.
function closeDrawer(returnFocus = true) {
  const inside = drawerEl()?.contains(document.activeElement);
  setDrawer(false);
  const back = drawerTrigger && drawerTrigger.isConnected ? drawerTrigger : drawerHome();
  drawerTrigger = null;
  if (!returnFocus) return;
  if (back && (inside || document.activeElement === document.body || document.activeElement === back)) back.focus({ preventScroll: true });
}

function togglePin() {
  drawerPinned = !drawerPinned;
  try { sessionStorage.setItem("haven.drawerPinned", drawerPinned ? "1" : "0"); } catch (err) { /* kept for this page only */ }
  setDrawer(true);
}

// Put the content of one kind in the drawer (it swaps at once, open or closed).
function showDrawerKind(kind) {
  const spec = drawerSpecs[kind];
  if (spec && (!drawerSpec || drawerSpec.kind !== kind)) setDrawerContent(spec);
}

// A trigger of a kind: it closes the drawer when that kind is showing, else shows it and opens.
function toggleDrawer(kind, trigger) {
  if (drawerOpen && drawerSpec && drawerSpec.kind === kind) { closeDrawer(); return; }
  showDrawerKind(kind);
  openDrawer(trigger);
}

// A #number: open the drawer at those lines.
function showSegments(ids, trigger) {
  showDrawerKind("transcript");
  openDrawer(trigger, !!trigger);
  highlight(ids);
}

// A click outside a drawer that covers the page closes it (Design A ticket 17), unless that click
// used the drawer: a #number, 在逐字稿中查看 or 見頂端說話者確認 opens it or marks lines in it, and
// 〔逐字稿〕 toggles it itself. The press decides (a drag that ends outside is not a click outside);
// a pinned column stays, a modal dialog's clicks are its own, and the keyboard closes with Esc.
let outsidePress = null;
document.addEventListener("pointerdown", (e) => {
  const drawer = drawerEl();
  outsidePress = drawerOpen && !pinnedNow() && e.button === 0 && drawer && !drawer.contains(e.target)
    && !document.querySelector("dialog[open]") ? { uses: drawerUses } : null;
}, true);
document.addEventListener("click", (e) => {
  const press = outsidePress;
  outsidePress = null;
  if (!press || !drawerOpen || pinnedNow() || drawerUses !== press.uses) return;
  closeDrawer(false);
});

document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || e.defaultPrevented || !drawerOpen || document.querySelector("dialog[open]")) return;
  const drawer = drawerEl();
  if (!drawer) return;
  // A pinned column stays while the therapist works on the note; Esc inside it still closes it.
  if (pinnedNow() && !drawer.contains(document.activeElement)) return;
  e.preventDefault();
  closeDrawer();
});

// The home page (the breadcrumb's 個案): the client list beside the sessions waiting to be
// signed (DESIGN.md §4.1, Design A ticket 13). Each one opens its paper directly.
function showHome() {
  const my = ++nav;
  session = null;
  edited = false;
  currentClient = null;
  markActive(null);
  setPage("home");
  renderSysInfo();
  setSimNote();
  const main = document.getElementById("main");
  put(main, toSignCard(knownClients));
  // One draw of the caseload, after the fresh list is in (a signing changes both); caseload.js
  loadClients().then((clients) => { if (my === nav) { put(main, toSignCard(clients)); decorateCaseload(main); } });
  const first = document.querySelector("#client-list button");
  if (first) first.focus();
}

// One waiting session: the client page's row (date, name, status) with the client's alias in front.
function toSignRow(m) {
  const d = /^\d{4}-(\d{2})-(\d{2})/.exec(m.date || "");
  const status = { processed: true, signed: false, pending: m.pending };
  return el("li", { class: "session-row", "data-id": m.session_id },
    el("button", { type: "button", class: "session-open", title: m.session_id,
      onclick: (e) => { if (leaveOk()) openSession(m.session_id, null, e.currentTarget); } },
      el("span", { class: "s-date" }, d ? `${d[1]}/${d[2]}` : ""),
      el("span", { class: "s-name" }, `${m.alias}・${sessionRowName(m)}`),
      el("span", { class: `s-status${m.pending ? " todo" : ""}` }, sessionStatus(status))));
}

function toSignCard(clients) {
  const items = (clients || []).flatMap((c) => (c.to_sign || []).map((m) => ({ ...m, alias: c.alias })));
  return el("section", { class: "card to-sign", "aria-labelledby": "to-sign-title" },
    el("h1", { id: "to-sign-title", tabindex: "-1" }, "待簽核的會談"),
    el("p", { class: "to-sign-count" }, items.length ? `${items.length} 份會談待簽核` : "目前沒有待簽核的會談。"),
    items.length ? el("ul", { class: "session-list to-sign-list" }, items.map(toSignRow)) : null);
}

let knownClients = [];        // the client list as last loaded (for the next free id)

async function loadClients() {
  const list = document.getElementById("client-list");
  let clients;
  try {
    clients = await api("/api/clients");
  } catch (err) {
    list.replaceChildren(el("li", {}, failed(err.message, () => loadClients().then(() => markActive(currentClient)))));
    return [];
  }
  list.replaceChildren(...clients.map((c) => el("li", { "data-id": c.id },
    el("button", { type: "button", class: "client-btn", onclick: () => { if (leaveOk()) openClient(c.id); } },
      el("span", { class: "who" }, c.alias, el("span", { class: "sub" }, c.presenting_concern)),
      c.alert_count ? el("span", { class: "badge" }, `${c.alert_count} 則提醒`) : null,
    ))));
  markActive(currentClient);
  knownClients = clients;
  document.getElementById("new-client-btn").hidden = !!(me.user && me.user.role === "admin");
  return clients;
}

// A therapist adds a client to their own list (UX round 1, ticket 06). The server makes
// the signed-in therapist the owner; the dialog only collects the id and the alias.
function openNewClient() {
  if (!leaveOk()) return;
  const dlg = document.getElementById("client-dialog");
  const form = document.getElementById("client-form");
  form.reset();
  document.getElementById("client-error").textContent = "";
  const used = knownClients.map((c) => Number((c.id.match(/^C(\d+)$/) || [])[1] || 0));
  form.id.value = `C${String(Math.max(0, ...used) + 1).padStart(3, "0")}`;
  dlg.showModal();
  form.alias.focus();
}

document.getElementById("new-client-btn").addEventListener("click", openNewClient);
document.getElementById("client-cancel").addEventListener("click", () => document.getElementById("client-dialog").close());
document.getElementById("client-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.currentTarget;
  const err = document.getElementById("client-error");
  const age = form.age.value.trim();
  if (age && !/^\d{1,3}$/.test(age)) { err.textContent = "年齡請填整數，或留空。"; return; }
  const body = { id: form.id.value.trim(), alias: form.alias.value, presenting_concern: form.presenting_concern.value,
    age: age ? Number(age) : null };
  await busy(form.querySelector("button[type=submit]"), "新增中", async () => {
    try {
      const r = await post("/api/clients", body);
      document.getElementById("client-dialog").close();
      await loadClients();
      openClient(r.client.id);
    } catch (error) {
      err.textContent = error.message;
    }
  });
});

function markActive(id) {
  document.querySelectorAll("#client-list li").forEach((li) => {
    const on = li.dataset.id === id;
    li.classList.toggle("active", on);
    const btn = li.querySelector("button");
    if (btn) { if (on) btn.setAttribute("aria-current", "true"); else btn.removeAttribute("aria-current"); }
  });
}

function setSimNote(kind) {
  const box = document.getElementById("sim-note");
  box.className = "sim-note"; // the privacy line at the bottom of every page says the rest
  box.textContent = kind === "real" ? "真實個案資料。"
    : kind === "simulated" ? "目前顯示的是模擬會談，非真實個案。"
      : "";
}

// ---------- client view ----------

function chart(m) {
  const w = 220, h = 104, padX = 16, padTop = 20, padBottom = 18;
  const pts = m.history;
  const xs = (i) => padX + (pts.length === 1 ? 0 : (i * (w - 2 * padX)) / (pts.length - 1));
  const ys = (v) => h - padBottom - (v / m.max) * (h - padTop - padBottom);
  const tone = m.status === "deteriorated" ? "bad" : m.status === "not_on_track" ? "warn" : ["improved", "recovered"].includes(m.status) ? "good" : "accent";
  const ns = "http://www.w3.org/2000/svg";
  const make = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text != null) n.textContent = text;
    return n;
  };
  const svg = make("svg", { viewBox: `0 0 ${w} ${h}`, role: "img", class: `tone-${tone}`,
    "aria-label": `${m.name}：${pts.map((p) => `第 ${p.session} 次 ${p.score} 分`).join("、")}；臨床切點 ${m.clinical_cutoff} 分` });
  if (m.clinical_cutoff != null) {
    const y = ys(m.clinical_cutoff);
    svg.append(make("line", { x1: padX, x2: w - padX, y1: y, y2: y, class: "cutoff" }),
      make("text", { x: w - padX, y: y - 3, "text-anchor": "end", class: "cutoff-label" }, `臨床切點 ${m.clinical_cutoff}`));
  }
  svg.append(make("polyline", { points: pts.map((p, i) => `${xs(i)},${ys(p.score)}`).join(" "), class: "trend" }));
  pts.forEach((p, i) => {
    const dot = make("circle", { cx: xs(i), cy: ys(p.score), r: "3.5", class: "dot" });
    dot.append(make("title", {}, `第 ${p.session} 次（${p.date || ""}）：${p.score} 分`));
    svg.append(dot,
      make("text", { x: xs(i), y: ys(p.score) - 7, "text-anchor": "middle", class: "score" }, p.score),
      make("text", { x: xs(i), y: h - 4, "text-anchor": "middle", class: "tick" }, `第${p.session}次`));
  });
  return el("div", { class: "chart" },
    el("div", { class: "title" }, el("span", {}, m.name), el("span", {}, `${m.latest}／${m.max}（${m.band}）`)),
    svg,
    m.note ? el("div", { class: "chart-note" }, m.note) : null,
  );
}

// A session's name: the therapist's own, or 「MM/DD 第 N 次」 (UX round 1, ticket 07).
function sessionName(m) {
  if (m.title) return m.title;
  const d = /^\d{4}-(\d{2})-(\d{2})/.exec(m.date || "");
  return `${d ? `${d[1]}/${d[2]} ` : ""}第 ${m.session_no} 次`;
}

function sessionLabel(m) {
  if (m.missing) return `${m.session_id}（找不到逐字稿）`;
  return `${sessionName(m)}・${sessionStatus(m)}`;
}

// The client page's status for a session, from the server's count (sessions_meta "pending",
// signing.pending_of_draft): the same number the session page's status line starts from.
function sessionStatus(m) {
  if (m.missing) return "找不到逐字稿";
  if (m.signed) {
    const d = /^\d{4}-(\d{2})-(\d{2})/.exec(m.signed_at || "");
    return `已由${m.signed_by || "心理師"}簽核${d ? ` ${d[1]}/${d[2]}` : ""}`;
  }
  if (!m.processed) return "尚未產生紀錄";
  return m.pending ? `${m.pending} 處需要處理` : "可以簽核";
}

// 「第 N 次」 or the therapist's own name, for the row whose date has a column of its own.
function sessionRowName(m) {
  return m.title || `第 ${m.session_no} 次`;
}

function sessionRow(m) {
  const d = /^\d{4}-(\d{2})-(\d{2})/.exec(m.date || "");
  const status = el("span", { class: `s-status${m.signed ? " signed" : m.processed && m.pending ? " todo" : ""}` }, sessionStatus(m));
  const name = el("span", { class: "s-name" }, m.missing ? m.session_id : sessionRowName(m));
  const open = el("button", { type: "button", class: "session-open", title: m.session_id, disabled: !!m.missing,
    onclick: (e) => openSession(m.session_id, null, e.currentTarget) },
    el("span", { class: "s-date" }, d ? `${d[1]}/${d[2]}` : ""), name, status);
  const rename = m.missing ? null : el("button", { type: "button", class: "rename", title: "替這次會談取名", "aria-label": `替 ${sessionName(m)} 改名`,
    onclick: (e) => renameInPlace(e.currentTarget, m, () => { name.textContent = sessionRowName(m); }) }, "改名");
  return el("li", { class: "session-row", "data-id": m.session_id }, open, rename);
}

// Renames a session in place: the name turns into a text box; Enter saves, Esc cancels.
// The id, the address and a confirmed note do not change.
function renameInPlace(target, m, onSaved) {
  const input = el("input", { type: "text", class: "rename-input", maxlength: "40", value: m.title || "",
    placeholder: sessionName({ ...m, title: "" }), "aria-label": "會談名稱（留空就用日期和次數）" });
  const restore = () => { input.replaceWith(target); target.focus(); };
  let done = false;
  const save = async () => {
    if (done) return;
    done = true;
    try {
      const r = await post(`/api/sessions/${encodeURIComponent(m.session_id)}/title`, { title: input.value });
      m.title = r.title;
      onSaved(r.title);
      toast(r.title ? `會談已改名為「${r.title}」。` : "已改回預設名稱。");
    } catch (err) {
      toast(`無法改名：${err.message}`);
    }
    restore();
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); save(); }
    if (e.key === "Escape") { done = true; restore(); }
  });
  input.addEventListener("blur", save);
  target.replaceWith(input);
  input.focus();
  input.select();
}

async function openClient(id) {
  const my = ++nav;
  session = null;
  renderSysInfo();
  edited = false;
  currentClient = id;
  markActive(id);
  setPage("client");
  const main = document.getElementById("main");
  main.replaceChildren(loading("載入個案資料…"));
  let brief;
  try {
    brief = await api(`/api/clients/${encodeURIComponent(id)}/brief`);
  } catch (err) {
    if (my !== nav) return;
    main.replaceChildren(failed(`無法載入個案：${err.message}`, () => openClient(id)));
    return;
  }
  if (my !== nav) return; // the therapist has moved on; this answer is for an old page
  const frag = document.getElementById("tpl-client").content.cloneNode(true);
  const c = brief.client;
  frag.querySelector(".client-name").textContent = c.age ? `${c.alias}・${c.age} 歲` : c.alias;
  frag.querySelector(".concern").textContent = c.presenting_concern ? `主訴：${c.presenting_concern}` : "";
  const meta = brief.sessions_meta || [];
  setSimNote(meta.some((m) => m.simulated === false) ? "real" : "simulated");

  // Outcome alerts and charts are clinical aids: off by default, and the server then sends none.
  // On, they sit under the last plan (DESIGN.md §4.3).
  frag.querySelector(".aids").hidden = !brief.outcome;
  if (brief.outcome) {
    const alerts = brief.outcome.alerts;
    frag.querySelector(".alerts").append(...(alerts.length
      ? alerts.map((a) => el("div", { class: `alert ${a.status}` }, el("b", {}, `${a.label || "提醒"}　`), `${a.name}：${a.message}`))
      : [el("div", { class: "alert ok" }, "量表追蹤：目前沒有提醒")]));
    // One prompt for all not-improving measures, so it is read rather than skimmed.
    const review = alerts.find((a) => a.review);
    if (review) frag.querySelector(".alerts").append(el("div", { class: "review" }, `建議：${review.review}`));
    frag.querySelector(".charts").append(...brief.outcome.measures.map(chart));
  }
  for (const r of [...(brief.record_access || [])].reverse()) { // newest ends up first, under the client's name
    frag.querySelector(".access-log").prepend(el("div", { class: "alert access" }, el("b", {}, "紀錄調閱　"),
      `${fmtDateTime(r.ts)}，管理者 ${r.by} 調閱了這位個案的已確認紀錄。事由：${r.reason}（${r.note}）`));
  }

  // 上次計畫 (DESIGN.md §4.3): the plan section of the latest signed note, quoted in the serif.
  // No signed note: the whole block stays hidden — no empty heading, never "nullnull".
  const plan = frag.querySelector(".last-plan");
  const lp = brief.last_plan;
  plan.hidden = !lp;
  if (lp) {
    add(plan.querySelector(".plan-body"),
      lp.sentences.length
        ? el("blockquote", { class: "plan-quote" }, lp.sentences.map((t) => el("p", {}, t)))
        : el("p", { class: "muted" }, `第 ${lp.session_no} 次的紀錄沒有寫${lp.label}。`),
      el("p", { class: "plan-source" }, `第 ${lp.session_no} 次會談（${lp.date}）・${lp.label}・已由${lp.signed_by}簽核`));
  }

  // The sessions, newest first; one still being processed is a row at the top with its progress
  // (DESIGN.md §4.3, §4.4). Leaving the page does not stop it; the row is back when the page is.
  const list = frag.querySelector(".session-list");
  const empty = frag.querySelector(".sessions-empty");
  const upForm = frag.querySelector(".upload-form");
  const recForm = frag.querySelector(".record-form");
  const upMsg = frag.querySelector(".upload-msg");
  const taken = new Set(); // session ids this client already has, or that are being processed
  const fill = (b) => {
    const jobs = (b.jobs || []).filter((j) => j.status !== "succeeded");
    const busyIds = new Set(jobs.map((j) => j.session_id));
    for (const m of b.sessions_meta || []) taken.add(m.session_id.toUpperCase());
    for (const j of b.jobs || []) taken.add(j.session_id.toUpperCase());
    put(list, jobs.map((j) => jobRow(j, done)), [...(b.sessions_meta || [])].reverse().filter((m) => !busyIds.has(m.session_id)).map(sessionRow));
    empty.hidden = list.children.length > 0;
  };
  // A job that finished becomes the session's own row (its status from the server's count).
  const done = async (j) => {
    toast(`${j.session_id} 已轉寫並產生紀錄草稿。`);
    loadClients(); // the home page's to-sign count
    try {
      const b = await api(`/api/clients/${encodeURIComponent(id)}/brief`);
      if (list.isConnected) fill(b);
    } catch (err) { /* the row stays; opening the client page again shows it */ }
  };
  fill(brief);
  // The next number after every one this client has (DESIGN.md §4.4: C001-S05, and it may be changed).
  const nextId = () => {
    const nos = [...taken].map((s) => Number((s.match(/-S(\d+)$/) || [])[1] || 0));
    return `${id}-S${String(Math.max(0, ...meta.map((m) => m.session_no || 0), ...nos) + 1).padStart(2, "0")}`;
  };
  upForm.session_id.value = nextId();
  setUpRecording(recForm, id, upForm.session_id.value);
  for (const form of [upForm, recForm]) {
    bindInputMode(form);
    const input = form.session_id;
    input.addEventListener("input", () => input.setCustomValidity(sessionIdProblem(input.value, id, taken)));
  }
  const zone = setUpDropzone(frag.querySelector(".dropzone"), upForm, recForm, nextId);
  // After a send, the form folds away and the new session is the first row of the list.
  const started = (job) => {
    taken.add(job.session_id.toUpperCase());
    if (!list.isConnected) return;
    list.prepend(jobRow(job, done));
    empty.hidden = true;
    zone.close();
  };
  recForm.addEventListener("recording-finished", (e) => started(e.detail));
  upForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = upForm.audio.files[0];
    const problem = !file ? "請先選擇錄音檔。" : sessionIdProblem(upForm.session_id.value, id, taken) || (!upForm.consent.checked ? "請先勾選「已取得個案書面同意」。" : "");
    if (problem) {
      upMsg.className = "upload-msg problem";
      upMsg.textContent = problem;
      (!file ? upForm.querySelector(".dz-change") : upForm.consent.checked ? upForm.session_id : upForm.consent).focus();
      return;
    }
    const btn = upForm.querySelector("button[type=submit]");
    upMsg.className = "upload-msg";
    upMsg.textContent = "正在送出錄音…";
    await busy(btn, "送出中", async () => {
      try {
        const q = new URLSearchParams({ client: id, session_id: upForm.session_id.value.trim().toUpperCase(), consent: "1", simulated: upForm.simulated.checked ? "1" : "0", input_mode: inputMode(upForm) });
        const r = await api(`/api/upload?${q}`, { method: "POST", headers: { "X-Filename": encodeURIComponent(file.name) }, body: file });
        markActive(id);
        if (my !== nav) { // the therapist went elsewhere: the job runs on; it is listed on the client page
          toast(`${r.session_id} 已開始在主機上處理，完成後可從個案頁開啟。`);
          return;
        }
        upMsg.textContent = `${r.session_id} 的錄音已送到主機，正在轉寫；可以離開這個頁面，完成後會出現在會談列表。`;
        started(r);
      } catch (err) {
        upMsg.className = "upload-msg problem";
        upMsg.textContent = `沒有完成：${err.message}`;
      }
    });
  });

  const askForm = frag.querySelector(".ask-form");
  const askOut = frag.querySelector(".ask-result");
  askForm.closest("section").hidden = !me.clinical_aids; // Case Memory is a clinical aid, off by default
  askForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    await busy(askForm.querySelector("button"), "查詢中", async () => {
      let r;
      try {
        // POST: the question is not put in the URL, and asking the model is not a read.
        r = await post(`/api/clients/${encodeURIComponent(id)}/ask`, { q: askForm.q.value });
      } catch (err) {
        askOut.replaceChildren(el("p", { class: "problem" }, `查詢沒有完成：${err.message}`));
        return;
      }
      if (my !== nav) return;
      put(askOut, askResult(r));
    });
  });
  main.replaceChildren(frag);
  decorateClientDashboard(id); // 量表趨勢 (web/dashboard.js)
  main.querySelector(".client-name").focus({ preventScroll: true });
}

// The client page's upload area (UX round 1, ticket 05; Design A ticket 14, DESIGN.md §4.4).
// Before a file is chosen the zone holds only 〔上傳晤談錄音〕〔開始錄音〕; a chosen (or dropped)
// file opens the upload form in place, 開始錄音 opens the recording form the same way, and 取消
// folds either back. Returns close() for after a send.
function setUpDropzone(zone, upForm, recForm, nextId) {
  const start = zone.querySelector(".dz-start");
  const show = (form) => {
    start.hidden = !!form;
    upForm.hidden = form !== upForm;
    recForm.hidden = form !== recForm;
    zone.classList.toggle("open", !!form);
  };
  const close = () => {
    if (rec) return; // a recording in progress keeps its form
    upForm.reset();
    upForm.audio.value = "";
    upForm.session_id.value = nextId();
    upForm.session_id.setCustomValidity("");
    recForm.session_id.value = nextId();
    show(null);
    zone.querySelector(".dz-pick").focus();
  };
  const chosen = () => {
    const file = upForm.audio.files[0];
    if (!file) return;
    upForm.querySelector(".dz-file-name").textContent = file.name;
    show(upForm);
    upForm.session_id.focus();
  };
  zone.querySelector(".dz-pick").addEventListener("click", () => upForm.audio.click());
  upForm.querySelector(".dz-change").addEventListener("click", () => upForm.audio.click());
  zone.querySelector(".dz-record").addEventListener("click", () => {
    recForm.session_id.value = upForm.session_id.value || nextId();
    show(recForm);
    recForm.session_id.focus();
  });
  zone.querySelectorAll(".dz-cancel").forEach((b) => b.addEventListener("click", close));
  upForm.audio.addEventListener("change", chosen);
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault();
    zone.classList.remove("over");
    if (!e.dataTransfer || !e.dataTransfer.files.length || rec) return;
    upForm.audio.files = e.dataTransfer.files;
    chosen();
  });
  return { close };
}

// Why a session id cannot be sent, or "" (the server checks the same, and upper-cases it).
function sessionIdProblem(value, clientId, taken) {
  const v = value.trim().toUpperCase();
  if (!/^[A-Z0-9-]{1,40}$/.test(v)) return "會談編號只能用英文字母、數字和「-」。";
  if (!v.startsWith(`${clientId.toUpperCase()}-`)) return `會談編號要以「${clientId}-」開頭。`;
  if (taken.has(v)) return `${v} 已經有了，請換一個編號。`;
  return "";
}

function askResult(r) {
  const out = [];
  if (r.answer) out.push(el("p", {}, r.answer));
  if (!r.hits.length) {
    // Keyword search: finding nothing is not evidence that it was never discussed.
    out.push(el("p", {}, "關鍵詞沒有比對到片段。這不代表會談中沒有談過，請換個說法再查，或直接看逐字稿。"));
    return out;
  }
  const groups = r.sessions || [];
  if (groups.length) {
    out.push(el("p", { class: "ask-summary" },
      `共 ${r.total} 段，出現在 ${groups.length} 次會談：` + groups.map((g) => `第 ${g.session_no} 次（${g.count} 段）`).join("、") +
      (r.total > r.hits.length ? `。以下每次會談各列出最相關的幾段。` : "。")));
    if (r.expanded && r.expanded.length) out.push(el("p", { class: "flag-note" }, `同時查了這些說法：${r.expanded.join("、")}`));
  }
  const bySession = new Map();
  for (const h of r.hits) {
    if (!bySession.has(h.session_id)) bySession.set(h.session_id, []);
    bySession.get(h.session_id).push(h);
  }
  for (const [sid, hits] of bySession) {
    const g = groups.find((x) => x.session_id === sid);
    out.push(el("div", { class: "hit-group" },
      el("div", { class: "hit-head" }, `第 ${hits[0].session_no} 次會談` + (g && g.count > hits.length ? `（共 ${g.count} 段，顯示 ${hits.length} 段）` : "")),
      hits.map((h) => el("div", { class: "hit" },
        el("div", { class: "meta" }, `${fmtTime(h.start)}・${speakerName(h)}`),
        el("button", { type: "button", class: "link", onclick: (e) => openSession(h.session_id, h.segment_id, e.currentTarget) }, h.text)))));
  }
  return out;
}

// ---------- session workspace ----------

async function openSession(sid, focusSeg, btn) {
  if (rec) { alert("正在錄音。請先按「結束並產生紀錄」或「放棄這段錄音」。"); return; }
  if (!SESSION_ID.test(sid)) {
    document.getElementById("main").replaceChildren(el("div", { class: "empty", role: "alert" }, "會談編號的格式不正確。"));
    return;
  }
  const my = ++nav;
  const main = document.getElementById("main");
  const work = async () => {
    // POST: opening a session may draft its note, which a GET must never do.
    const r = await post(`/api/sessions/${encodeURIComponent(sid)}/open`);
    if (my !== nav) return; // a slower answer for a session the therapist has left
    renderSession(r, focusSeg);
  };
  try {
    if (btn && btn.isConnected) {
      await busy(btn, "開啟中，未處理過的會談要等本機模型產生紀錄", work);
    } else {
      main.replaceChildren(loading("開啟會談；沒處理過的會談要等本機模型產生紀錄…"));
      await work();
    }
  } catch (err) {
    if (my !== nav) return;
    main.replaceChildren(failed(`無法開啟會談：${err.message}`, () => openSession(sid, focusSeg)),
      el("button", { type: "button", class: "back", onclick: () => openClient(currentClient || sid.split("-")[0]) }, "← 回個案"));
  }
}

// Scrolls the transcript column only. scrollIntoView would move the whole page
// and carry the sentence being edited off the screen.
function highlight(ids, scroll = true) {
  document.querySelectorAll(".seg.hl").forEach((s) => s.classList.remove("hl"));
  const box = document.querySelector(".transcript-lines");
  ids.forEach((id, i) => {
    const seg = document.getElementById(`seg-${id}`);
    if (!seg) return;
    seg.classList.add("hl");
    if (i === 0 && scroll && box) {
      const top = seg.offsetTop - box.offsetTop - box.clientHeight / 2 + seg.clientHeight / 2;
      box.scrollTo({ top: Math.max(0, top), behavior: scrollMotion() });
    }
  });
}

// ----- the note as state -----

function markChanged() {
  edited = true;
  changeSeq++;
}

function adoptNote(note) {
  sentences = {};
  adoptIssues(note);
  for (const [key, items] of Object.entries(note.sections)) {
    const f = templateField(key);
    const keepIt = (s) => !(f && f.optional && !session.signed && isPlaceholder(s.text)); // the server drops it too
    sentences[key] = items.filter(keepIt).map((s) => ({ ...s, key: nextKey++, verifiedText: s.text }));
  }
}

function allSentences() {
  return Object.values(sentences).flat();
}

function isDirty(s) {
  return s.text.trim() !== (s.verifiedText || "").trim();
}

function isBlocking(s) {
  if (s.source === "measure" || !s.text.trim() || isDirty(s)) return false;
  return (s.status === "unsupported" || s.must_confirm || !["supported", "weak", "unsupported"].includes(s.status)) && !confirmed.has(s.key);
}

// A sentence that needs the therapist: what stops 確認紀錄 (isBlocking, the browser's copy of
// the server's signing.needs_therapist) plus sentences edited since the last check. A 來源不足
// or guessed-speaker sentence that does not block is not in it.
function needsPriority(s) {
  if (s.source === "measure" || !s.text.trim()) return false;
  return isDirty(s) || isBlocking(s);
}

function prioritySentences() {
  return allSentences().filter(needsPriority);
}

// ---------- what needs the therapist, counted once (Design A ticket 06, DESIGN.md §7) ----------
// The status line, the 下一處 order and the confirm button all read this list; the server
// counts the same on the saved draft (signing.pending, the session's "pending"), apart from
// sentences edited here since the last check. Its order is the page's: the risk cues and the
// transcript review sit above the note, then the sentences top to bottom.
function pendingItems() {
  if (!session || session.signed) return [];
  const items = openRiskCues().map((u) => ({ kind: "risk", key: `r${u.segment_id}` }));
  if (session.review_status === "needs_review") items.push({ kind: "review", key: "review" });
  // The guessed speakers are one place, at the top of the paper (Design A ticket 09).
  if (speakerHeldSentences().length) items.push({ kind: "speakers", key: "speakers" });
  for (const [key, list] of Object.entries(sentences)) {
    if (needsAttestation(key)) items.push({ kind: "attest", key: `a${key}`, field: key });
    for (const s of list) if (needsPriority(s) && !speakerHeld(s)) items.push({ kind: "sentence", key: `s${s.key}`, s });
  }
  return items;
}

// A field whose emptiness the therapist must state (QUAL 安全相關敘述; DESIGN.md §6.4,
// haven/attestation.py). The system never says "not discussed" by itself: the field stays
// one place to handle until the therapist writes in it or chooses 本次會談未談及.
function attestField(key) {
  const f = templateField(key);
  return !!(f && f.attest_empty);
}
function fieldEmpty(key) {
  return !(sentences[key] || []).some((s) => s.text.trim());
}
function needsAttestation(key) {
  return !!session && !session.signed && attestField(key) && fieldEmpty(key) && !attested.has(key);
}
const NOT_DISCUSSED = { SAFETY: "心理師確認本次會談未談及安全相關內容" };
function notDiscussedText(key) {
  return NOT_DISCUSSED[key] || "心理師確認本次會談未談及此項內容";
}

// A sentence held only because a cited line's speaker was guessed by the model, and not kept:
// the page's copy of the server's bulk_keep.eligible (DESIGN.md §6.3). They get no note of their
// own; the one note at the top of the paper speaks for them all. Never in a dictation.
function speakerHeld(s) {
  return !!session && session.input_mode !== "recap" && s.status === "weak" && s.reason === SPEAKER_GUESSED_REASON
    && (s.evidence || []).length > 0 && !confirmed.has(s.key) && s.source !== "measure" && s.source !== "therapist"
    && !!s.text.trim() && !isDirty(s);
}

function speakerHeldSentences() {
  return allSentences().filter(speakerHeld);
}

function guessedSegments() {
  return ((session && session.transcript) || []).filter((t) => t.speaker_source === "model" || t.speaker_source === "none");
}

let pendingAt = null;        // the key of the item the therapist is at (第 N 處), or null
// A save that failed (or a conflict): said in the status line's save place until a save works,
// with the way to retry (DESIGN.md §12, Design A ticket 16). { text, label, run } or null.
let saveProblem = null;

function focusPending(item) {
  pendingAt = item.key;
  const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  let target = null;
  if (item.kind === "sentence") {
    const row = document.querySelector(`.sentence[data-key="${item.s.key}"]`);
    if (row) {
      row.scrollIntoView({ block: "center", behavior: smooth ? "smooth" : "auto" });
      target = row.querySelector(".txt"); // read with its margin note (aria-describedby)
      if (target && !target.isContentEditable) target.setAttribute("tabindex", "-1");
    }
  } else if (item.kind === "review") {
    target = document.querySelector(".review-banner button");
  } else if (item.kind === "speakers") {
    target = document.querySelector("#speaker-note button");
  } else if (item.kind === "attest") {
    target = document.querySelector(`#attest-${item.field} button`);
  } else {
    const n = Number(item.key.slice(1));
    target = [...document.querySelectorAll("#risk-gate .gate-item")].find((g) => g.textContent.includes(`#${n} `))?.querySelector("button.confirm")
      || document.querySelector("#risk-gate button");
  }
  if (target) {
    if (item.kind !== "sentence") target.scrollIntoView({ block: "center", behavior: smooth ? "smooth" : "auto" });
    target.focus({ preventScroll: true });
  }
  renderStatusLine();
}

// step +1: 下一處 (Alt+↓); -1: 上一處 (Alt+↑). Wraps around.
function goPending(step) {
  const items = pendingItems();
  if (!items.length) { focusSignArea(); return; }
  // The sentence the keyboard is in counts as where the therapist is (it may have become a
  // place only while being edited); 下一處 then leaves it, which keeps its words as a draft.
  const row = document.activeElement && document.activeElement.closest ? document.activeElement.closest(".sentence[data-key]") : null;
  const here = row ? items.findIndex((i) => i.kind === "sentence" && String(i.s.key) === row.dataset.key) : -1;
  const at = here >= 0 ? here : items.findIndex((i) => i.key === pendingAt);
  const next = at < 0 ? (step > 0 ? 0 : items.length - 1) : (at + step + items.length) % items.length;
  focusPending(items[next]);
}

function focusSignArea() {
  const area = document.getElementById("sign-area");
  if (!area) return;
  area.scrollIntoView({ block: "start", behavior: scrollMotion() });
  const form = document.getElementById("sign-form");
  // the first thing left to do there: the name (without accounts), the statement, then the button
  const target = form && (!form.signed_by.readOnly && !form.signed_by.value.trim() ? form.signed_by
    : !form.checked.checked ? form.checked : document.getElementById("sign-btn"));
  if (target) target.focus({ preventScroll: true });
}

// Only with a modifier (DESIGN.md §6.7): plain arrows belong to the Chinese input methods.
document.addEventListener("keydown", (e) => {
  if (!e.altKey || e.ctrlKey || e.metaKey || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
  if (!session || session.signed || !document.body.classList.contains("page-session")) return;
  if (e.target && e.target.tagName === "SELECT") return; // Alt+↓ opens a select
  e.preventDefault();
  goPending(e.key === "ArrowDown" ? 1 : -1);
});
// Moving to a sentence by hand moves 第 N 處 with it.
document.addEventListener("focusin", (e) => {
  const row = e.target.closest && e.target.closest(".sentence[data-key]");
  if (!row || !session) return;
  const item = pendingItems().find((i) => i.kind === "sentence" && String(i.s.key) === row.dataset.key);
  if (item && item.key !== pendingAt) { pendingAt = item.key; renderStatusLine(); }
});

// The status line (DESIGN.md §5.1, §7): one sentence about what is left, 下一處, and the save state.
function renderStatusLine() {
  const bar = document.getElementById("status-line");
  if (!bar) return;
  if (!session || !document.body.classList.contains("page-session")) { bar.hidden = true; put(bar); return; }
  bar.hidden = false;
  let left, action = null;
  if (session.signed) {
    const sig = session.signature || {};
    left = `已由 ${sig.signed_by || "心理師"} 於 ${fmtDateTime(sig.signed_at)} 簽核`;
  } else {
    const items = pendingItems();
    const at = items.findIndex((i) => i.key === pendingAt);
    if (items.length) {
      left = at >= 0 ? `第 ${at + 1} 處，共 ${items.length} 處需要您處理` : `共 ${items.length} 處需要您處理`;
      action = el("button", { type: "button", id: "next-pending", title: "下一處（Alt+↓；上一處 Alt+↑）", onclick: () => goPending(1) },
        "下一處 ", el("kbd", {}, "Alt+↓"));
    } else {
      const other = signTodo()[0]; // nothing to handle, but the note is being checked or is empty
      if (other) left = other.text;
      else {
        const flagged = flaggedSentences();
        const kept = flagged.filter((s) => confirmed.has(s.key)).length;
        left = flagged.length
          ? `可以簽核。仍有 ${flagged.length} 句帶查核標示（${flagSummary(flagged)}${kept ? `；其中 ${kept} 句由您確認保留` : ""}），簽核時會再列出。`
          : "可以簽核：每一句都通過查核。";
        action = el("button", { type: "button", id: "next-pending", onclick: focusSignArea }, "前往簽核");
      }
    }
  }
  const problem = !session.signed && saveProblem && !verifying && !savingUnchecked ? saveProblem : null;
  const save = session.signed ? "" : verifying || savingUnchecked ? "儲存中…"
    : problem ? problem.text
      : edited ? "有修改，尚未存檔"
        : session.draft_saved_at ? `已存檔 ${session.draft_saved_at.slice(11, 16)}` : "";
  const scaleText = scaleEntryText(); // web/assessments.js: null until the questionnaires are known
  const sig = `${left}|${action ? action.textContent : ""}|${save}|${problem ? problem.label : ""}|${scaleText || ""}`;
  if (bar.getAttribute("data-sig") === sig) return; // redrawn only when it changes: keeps focus on 下一處
  const focusedId = document.activeElement && ["next-pending", "scales-btn"].includes(document.activeElement.id) ? document.activeElement.id : null;
  bar.setAttribute("data-sig", sig);
  put(bar, el("span", { class: "status-left" }, el("span", { class: "status-text" }, left), action),
    el("span", { class: "status-right" },
      scaleEntry(), // web/assessments.js
      problem
        ? el("span", { class: "save-state problem", role: "alert" }, el("span", {}, save),
          el("button", { type: "button", id: "save-retry", onclick: problem.run }, problem.label))
        : el("span", { class: "save-state" }, save)));
  if (focusedId) { const b = document.getElementById(focusedId); if (b) b.focus({ preventScroll: true }); }
}

function counts() {
  const claims = allSentences().filter((s) => s.source !== "measure" && !(s.source === "therapist" && !isDirty(s)) && s.text.trim());
  const clean = claims.filter((s) => !isDirty(s));
  return {
    total: claims.length,
    dirty: claims.length - clean.length,
    supported: clean.filter((s) => s.status === "supported").length,
    weak: clean.filter((s) => s.status === "weak").length,
    speaker: clean.filter((s) => s.status === "weak" && s.reason === SPEAKER_GUESSED_REASON).length,
    unsupported: clean.filter((s) => s.status === "unsupported").length,
    blocking: clean.filter(isBlocking).length,
    kept: clean.filter((s) => confirmed.has(s.key) && (s.status === "weak" || s.status === "unsupported")).length,
  };
}

// Sentences that still carry a check mark (來源不足, 說話者待確認, 找不到來源), whether or not
// they block confirming and whether or not the therapist kept them. While there is one, the
// page never says every sentence passed (DESIGN.md §2.2), and the sign dialog lists them.
function flaggedSentences() {
  return allSentences().filter((s) => s.source !== "measure" && s.text.trim() && !isDirty(s)
    && !(s.source === "therapist") && (s.status === "weak" || s.status === "unsupported"));
}

function flagName(s) {
  if (s.status === "unsupported") return "找不到來源";
  return s.reason === SPEAKER_GUESSED_REASON ? "說話者待確認" : "來源不足";
}

// 「來源不足 2 句、找不到來源 1 句」, in a fixed order.
function flagSummary(list) {
  return ["來源不足", "說話者待確認", "找不到來源"]
    .map((name) => [name, list.filter((s) => flagName(s) === name).length])
    .filter(([, n]) => n).map(([name, n]) => `${name} ${n} 句`).join("、");
}

// Reads what is typed into the page back into the state, so a redraw never loses it.
function syncFromDom() {
  document.querySelectorAll(".note-section .sentence[data-key]").forEach((row) => {
    const s = allSentences().find((x) => String(x.key) === row.dataset.key);
    const txt = row.querySelector(".txt");
    if (s && txt && txt.isContentEditable) s.text = txt.textContent;
  });
}

function notePayload() {
  // Only the words, the citations and the therapist's confirmation are sent.
  // The server works out every status itself and ignores one sent from here.
  const sections = {}, keys = {}, texts = new Map();
  for (const [key, items] of Object.entries(sentences)) {
    const sent = items.filter((s) => s.text.trim());
    keys[key] = sent.map((s) => s.key);
    sections[key] = sent.map((s) => {
      texts.set(s.key, s.text.trim());
      return {
        text: s.text.trim(), evidence: s.evidence,
        source: isDirty(s) ? "transcript" : (s.source || "transcript"),
        confirmed_by_therapist: confirmed.has(s.key) && !isDirty(s),
        keep_reason: confirmed.has(s.key) && !isDirty(s) ? (keepReasons.get(s.key) || "") : "",
        ...(key === issuesFieldKey() ? { pie: s.pie, issue: s.issue } : {}),
      };
    });
  }
  const risk_dismissals = [...dismissed].map(([segment_id, reason]) => ({ segment_id, reason }));
  const not_discussed = [...attested].filter((key) => !(sections[key] || []).length);
  const payload = { template: session.note.template, sections, risk_dismissals, not_discussed };
  if (issuesFieldKey()) payload.issues = noteIssues.map((i) => ({ label: i.label, ...(i.other_name ? { other_name: i.other_name } : {}) }));
  return { payload, keys, texts };
}

function openRiskCues() {
  return (session.risk_uncovered || []).filter((u) => !dismissed.has(u.segment_id));
}

function signBlocked() {
  return signTodo().length > 0;
}

// What is left before 確認紀錄, each in words and, where there is one, with a way to get
// there (developer feedback 2026-11-29: a greyed-out button does not say what is missing).
// The server checks everything again on signing; this only explains.
function signTodo() {
  if (!session || session.signed) return [];
  const c = counts();
  const out = [];
  // A draft of a template no longer open is never signed in that format (the server refuses
  // it too): it is drafted again first, with the button above the note (web/templates.js).
  if (session.template && session.template.enabled === false) {
    const d = defaultTemplate();
    out.push({ closed: true, text: `這份草稿的模板已停用，不能用舊格式確認：請先按上方的「改用 ${d ? d.name : "目前的模板"} 重新產生」。`,
      label: "前往", run: () => focusFirst("#legacy-convert") });
  }
  if (verifying) out.push({ text: "正在重新查核，請稍候。" });
  if (c.total === 0) out.push({ text: "紀錄是空的：請至少寫一句引用逐字稿的紀錄。" });
  // Everything else that stops it is one count, said by the status line (Design A ticket 06):
  // the sentences to handle (the 待心理師填寫 placeholders and edits among them), the transcript
  // review and the risk cues. PLACEHOLDER fields are in it; their margin note says what to do.
  const n = pendingItems().length;
  if (n) out.push({ text: `還有 ${n} 處需要您處理，處理完才能確認紀錄。`, label: "前往第一處", run: () => goPending(1) });
  return out;
}

function focusFirst(selector) {
  const target = document.querySelector(selector);
  if (!target) return;
  target.scrollIntoView({ block: "center", behavior: scrollMotion() });
  target.focus({ preventScroll: true });
}

// The confirm button stays focusable while something is missing (aria-disabled, not
// disabled), so a click or Enter explains instead of doing nothing.
function setSignButton(btn) {
  if (!btn || btn.getAttribute("aria-busy") === "true") return;
  btn.disabled = false;
  const todo = signTodo();
  if (todo.length) btn.setAttribute("aria-disabled", "true");
  else btn.removeAttribute("aria-disabled");
  btn.title = todo.length ? todo[0].text : "";
}

// ----- drawing the note -----

// Note sentences are plain text. "plaintext-only" keeps pasted markup out of the
// page where the browser supports it; the paste handler does the same everywhere.
const EDITABLE = (() => {
  const probe = document.createElement("span");
  try { probe.contentEditable = "plaintext-only"; } catch (err) { return "true"; }
  return probe.contentEditable === "plaintext-only" ? "plaintext-only" : "true";
})();

function pastePlain(e) {
  e.preventDefault();
  const text = (e.clipboardData || window.clipboardData).getData("text/plain").replace(/\s*\n\s*/g, " ");
  const sel = window.getSelection();
  if (!sel.rangeCount) return;
  sel.deleteFromDocument();
  sel.getRangeAt(0).insertNode(document.createTextNode(text));
  sel.collapseToEnd();
  e.target.dispatchEvent(new Event("input", { bubbles: true }));
}

function rowState(s) {
  const locked = !!session.signed;
  if (s.source === "measure") return "measure";
  if (!locked && isDirty(s)) return "dirty";
  if (s.source === "therapist" && s.status === "supported") return "therapist";
  const flagged = s.status === "weak" || s.status === "unsupported";
  if (flagged && (locked ? !!s.confirmed_by_therapist : confirmed.has(s.key))) return "confirmed";
  return STATES[s.status] ? s.status : "unchecked";
}

function stateName(s, state) {
  if (state === "unsupported" && !(s.evidence || []).length) return "沒有引用逐字稿";
  if (state === "weak" && s.reason === SPEAKER_GUESSED_REASON) return "說話者待確認";
  return STATES[state].name;
}

// The tag at the top right says only what the AI source check found (UX round 2, ticket 05);
// what the therapist did is a separate small line under the sentence.
function aiTag(s) {
  if (s.source === "measure") return { mark: "＃", name: "量表分數（系統填入）", cls: "muted", tip: "由系統依量表資料填入" };
  if (!session.signed && isDirty(s)) return { mark: "…", name: "修改中，尚未查核", cls: "muted", tip: "按「完成」後重新查核" };
  if (s.source === "therapist" && s.status === "supported") return { mark: "✎", name: "心理師自行撰寫", cls: "muted", tip: STATES.therapist.name };
  if (s.status === "supported") return { mark: "✓", name: "有來源支持", cls: "good", tip: "有來源支持：只表示逐字稿有對應內容，不代表臨床判斷正確" };
  if (s.status === "weak" && s.reason === SPEAKER_GUESSED_REASON) return { mark: "！", name: "說話者待確認", cls: "warn", tip: s.reason };
  if (s.status === "weak") return { mark: "！", name: "來源不足", cls: "warn", tip: `來源不足：${STATE_TIPS.weak}` };
  if (s.status === "unsupported" && !(s.evidence || []).length) return { mark: "✗", name: "沒有引用逐字稿", cls: "bad", tip: "這句沒有引用任何逐字稿段落" };
  if (s.status === "unsupported") return { mark: "✗", name: "找不到來源", cls: "bad", tip: `找不到來源：${STATE_TIPS.unsupported}` };
  return { mark: "？", name: "尚未查核", cls: "muted", tip: STATES.unchecked.name };
}

function tagEl(s) {
  const t = aiTag(s);
  return el("span", { class: `ai-tag ${t.cls}`, title: t.tip }, el("span", { "aria-hidden": "true" }, `${t.mark} `), t.name);
}

function speakerConfirmed(s) {
  const segs = new Map(((session && session.transcript) || []).map((t) => [Number(t.id), t]));
  const cited = (s.evidence || []).map((id) => segs.get(Number(id))).filter(Boolean);
  return cited.length > 0 && cited.every((t) => t.speaker_source === "confirmed");
}

function humanLine(s) {
  const locked = !!session.signed;
  const flagged = s.status === "weak" || s.status === "unsupported";
  const kept = flagged && (locked ? !!s.confirmed_by_therapist : confirmed.has(s.key));
  const basis = kept ? (locked ? s.keep_reason : keepReasons.get(s.key)) : "";
  const parts = [];
  if (!locked && isDirty(s)) parts.push("修改中，尚未查核");
  else if (kept) parts.push(basis ? `已由您保留（依據：${basis}）` : "已由您保留");
  else if (s.status === "supported" && (s.origin === "ai_edited" || s.origin === "human") && s.source !== "therapist") parts.push("已修改");
  if (speakerConfirmed(s)) parts.push("已確認說話者");
  return parts.length ? el("div", { class: "human-line" }, parts.join("・")) : null;
}

// Consecutive citations read as one range (#69–#78); a gap starts a new one (#3、#5).
function evidenceRanges(ids) {
  const sorted = [...new Set((ids || []).map(Number))].filter(Number.isFinite).sort((a, b) => a - b);
  const out = [];
  for (const id of sorted) {
    const last = out[out.length - 1];
    if (last && id === last[last.length - 1] + 1) last.push(id);
    else out.push([id]);
  }
  return out;
}

function rangeLabel(ids) {
  return ids.length > 1 ? `#${ids[0]}–#${ids[ids.length - 1]}` : `#${ids[0]}`;
}

// A #number opens the cited lines in the margin (DESIGN.md §8); a second click on the same
// number opens the transcript drawer at them (Design A ticket 05). With the drawer already
// open, the first click also marks the lines there.
function citationPeek(row, ids, btn) {
  const open = row.querySelector(".ev-peek");
  if (open && open.getAttribute("data-ids") === ids.join(",")) { showSegments(ids, btn); return; }
  if (open) open.remove();
  row.querySelectorAll("button.ev").forEach((b) => b.setAttribute("aria-expanded", "false"));
  if (drawerOpen && drawerSpec && drawerSpec.kind === "transcript") { drawerUses++; highlight(ids); } // a #number marks its lines in the open drawer: it stays
  btn.setAttribute("aria-expanded", "true");
  row.querySelector(".margin").append(el("div", { class: "ev-peek", "data-ids": ids.join(","), role: "group", "aria-label": `引用的逐字稿 ${rangeLabel(ids)}` },
    quoteLines(ids),
    el("button", { type: "button", class: "link", onclick: (e) => showSegments(ids, e.currentTarget) }, "在逐字稿中查看")));
}

function citedLines(ids) {
  const want = new Set((ids || []).map(Number));
  return ((session && session.transcript) || []).filter((t) => want.has(Number(t.id)));
}

// The words of a quoted line, with the ones that do not agree with the sentence marked.
function markedText(text, words) {
  const found = (words || []).filter((w) => w && text.includes(w));
  if (!found.length) return text;
  const pattern = new RegExp(found.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"), "g");
  const out = [];
  let last = 0;
  for (const m of text.matchAll(pattern)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(el("mark", { class: "miss" }, m[0]));
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

// link: each line's #number opens the drawer there (a margin note shows its quote at once).
// marks: words to mark in the lines (the verifier's mismatch).
function quoteLines(ids, max = 0, link = false, marks = []) {
  const lines = citedLines(ids);
  const shown = max ? lines.slice(0, max) : lines;
  if (!lines.length) return el("div", { class: "ev-line" }, "逐字稿裡找不到這幾段。");
  return [...shown.map((t) => el("div", { class: "ev-line" },
    link ? el("button", { type: "button", class: "ev t", "aria-label": `在逐字稿中查看 #${t.id}`, title: "在逐字稿中查看",
      onclick: (e) => showSegments([Number(t.id)], e.currentTarget) }, `#${t.id}`) : el("span", { class: "t" }, `#${t.id}`),
    el("span", { class: "who" }, speakerName(t)), el("span", { class: "said" }, markedText(t.text, marks)))),
  lines.length > shown.length ? el("button", { type: "button", class: "link ev-more", onclick: (e) => showSegments(ids, e.currentTarget) },
    `另有 ${lines.length - shown.length} 段，在逐字稿中查看`) : null];
}

// Sentences are read-only until the pen or 修改內容 is pressed; one sentence is edited at a time.
let editingKey = null;       // key of the sentence being edited, or null
let editingBefore = "";      // its words when editing started (Esc goes back to them)

// Design A ticket 08 (DESIGN.md §6.1). 修改 (or a click on the sentence) turns the sentence into
// an edit box with 〔完成〕〔取消〕 under it (Ctrl+Enter / Esc). 完成 checks it again in place:
// the margin says 重新查核中… and then the result, and the focus stays on the sentence. Leaving
// the box any other way keeps the words as a draft (saved without checking), marked
// 修改中，尚未查核, one of the places the status line counts. 取消 goes back to the words as last
// checked. The one verb for all of it is 修改.
let checkingKey = null;      // the sentence being checked after 完成, for the margin's 重新查核中…

function startEdit(s) {
  if (!session || session.signed || s.source === "measure") return;
  if (editingKey === s.key) return;
  const open = editingKey != null ? document.querySelector(`.sentence[data-key="${editingKey}"] .txt`) : null;
  if (open) open.blur(); // ends the other one the normal way
  syncFromDom();
  editingKey = s.key;
  editingBefore = s.verifiedText != null ? s.verifiedText : s.text;
  renderNote();
  const txt = document.querySelector(`.sentence[data-key="${s.key}"] .txt`);
  if (!txt) return;
  txt.focus();
  const sel = window.getSelection(); // the caret at the end of the sentence
  sel.selectAllChildren(txt);
  sel.collapseToEnd();
}

// how: "done" (完成: check it now), "cancel" (取消: back to the checked words) or "leave"
// (the focus went elsewhere: keep the words as a draft, unchecked).
function endEdit(s, row, how) {
  if (editingKey !== s.key) return;
  editingKey = null;
  syncFromDom();
  if (how === "cancel") {
    s.text = editingBefore;
    clearTimeout(verifyTimer);
    if (!s.text.trim() && !(s.evidence || []).length) { // a new sentence never written: it goes
      const key = row.dataset.section;
      sentences[key] = (sentences[key] || []).filter((x) => x.key !== s.key);
    }
    renderNote();
    focusSentence(s);
    return;
  }
  if (how === "done") {
    if (isDirty(s)) { checkingKey = s.key; renderNote(); focusSentence(s); reverify(); }
    else { renderNote(); focusSentence(s); }
    return;
  }
  // leave: in place (a click on another row's button must not be lost to a redraw)
  const txt = row.querySelector(".txt");
  txt.contentEditable = "false";
  txt.removeAttribute("role");
  row.classList.remove("editing");
  const bar = row.querySelector(".edit-bar");
  if (bar) bar.remove();
  if (isDirty(s)) { row.querySelector(".margin").replaceWith(marginCell(row.dataset.section, s, row)); saveUnchecked(); }
  renderSummary();
}

// The sentence's words, focusable for the keyboard after an edit (DESIGN.md §6.1: the focus stays on the sentence).
function focusSentence(s) {
  const txt = document.querySelector(`.sentence[data-key="${s.key}"] .txt`);
  if (!txt) return;
  if (!txt.isContentEditable) txt.setAttribute("tabindex", "-1");
  txt.focus({ preventScroll: true });
}

// Saves the draft as it is, without checking it (the server re-checks it at the next open).
let savingUnchecked = false;
async function saveUnchecked() {
  if (!session || session.signed || session.conflict || verifying || savingUnchecked) return;
  const my = nav, sid = session.session_id, seqAtSend = changeSeq;
  syncFromDom();
  savingUnchecked = true;
  renderStatusLine();
  try {
    const r = await post(`/api/sessions/${encodeURIComponent(sid)}/verify`, { ...notePayload().payload, base_revision: session.revision || 0, verify: false });
    if (my !== nav || !session || session.session_id !== sid) return;
    session.revision = r.revision;
    session.draft_saved_at = r.draft_saved_at;
    saveProblem = null;
    if (seqAtSend === changeSeq) edited = false; // the words are kept; only their check waits
  } catch (err) {
    if (my !== nav) return;
    if (err.data && err.data.conflict) { showConflict(err.message); return; }
    saveProblem = { text: `草稿沒有存檔：${err.message}`, label: "重試", run: () => saveUnchecked() };
  } finally {
    savingUnchecked = false;
    if (my === nav) renderStatusLine();
  }
}

// Design A ticket 05 (DESIGN.md §5.4, §6.2, §8). One sentence is one paragraph on the paper,
// with no number. Beside it, level with its first line, is a margin cell (below 1100 px it sits
// under the sentence; CSS). A passed sentence shows only ✓ and its #numbers; the first quoted
// line fades in on hover or focus, a #number opens the quote in the margin and a second click
// opens the drawer. A flagged sentence has a pale amber ground and a margin note: a title, the
// reason, the quoted lines and its actions. A demo notice is a grey note beside its sentence.
function sentenceRow(sectionKey, s) {
  const locked = !!session.signed;
  const state = rowState(s);
  const editing = !locked && s.source !== "measure" && editingKey === s.key;
  const kind = rowKind(s, state);
  const noteId = `note-${s.key}`;
  const row = el("div", { class: `sentence ${state} ${kind}${editing ? " editing" : ""}${s.text.trim() ? "" : " blank"}`,
    "data-key": s.key, "data-section": sectionKey });
  const editable = !locked && s.source !== "measure";
  const margin = marginCell(sectionKey, s, row);
  const described = !!margin.querySelector(".margin-note");
  const byTop = kind === "speaker";
  const txt = el("span", {
    class: "txt", contenteditable: editing ? EDITABLE : "false",
    role: editing ? "textbox" : null, "aria-multiline": editing ? "false" : null,
    "aria-label": editing ? `${sectionName(sectionKey)} 的紀錄句子，正在修改` : null,
    "aria-describedby": described ? noteId : byTop ? "speaker-note" : null,
    "data-placeholder": editing ? "（輸入句子；新句子沒有引用逐字稿，需要按「保留此句」）" : null,
    onpaste: editing ? pastePlain : null,
    // A click on a sentence opens it for 修改 (DESIGN.md §6.1); its cited lines are marked as before.
    onclick: () => { highlight(s.evidence); if (editable && !editing) startEdit(s); },
    oninput: () => onEdit(s, row),
    onblur: (e) => { if (!(e.relatedTarget && row.contains(e.relatedTarget))) endEdit(s, row, "leave"); },
    onkeydown: (e) => {
      if (e.isComposing) return; // the input method's Enter picks a word
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); endEdit(s, row, "done"); }
      else if (e.key === "Enter") e.preventDefault(); // one sentence, one line
      if (e.key === "Escape") { e.preventDefault(); endEdit(s, row, "cancel"); }
    },
  }, s.text);
  const bar = editing ? el("div", { class: "edit-bar" },
    el("button", { type: "button", class: "primary", onclick: () => endEdit(s, row, "done") }, "完成"),
    el("button", { type: "button", onclick: () => endEdit(s, row, "cancel") }, "取消"),
    el("span", { class: "edit-keys" }, "Ctrl+Enter 完成，Esc 取消")) : null;
  row.append(
    el("div", { class: "body" }, txt, bar, sourceChangedNote(s)), // web/transcript_edit.js
    margin,
  );
  return row;
}

// The title of a margin note (DESIGN.md §6.2): a rule verdict names the problem; a similarity
// verdict asks to confirm. A verdict from before the verifier said how (2026.11-8 and older)
// keeps its old title.
const RULE_TITLES = {
  time: "時間對不上", number: "數字對不上", pronoun: "代名詞對不上", negation: "否定語對不上",
  as_fact: "感受被寫成事實", no_citation: "沒有引用逐字稿", bad_citation: "引用的段落不存在",
  speaker_mismatch: "說話者對不上", measure: "量表句與資料不符", recap_client: "口述被寫成個案說的",
  placeholder: "待心理師填寫",
};
function noteTitle(s, state) {
  if (s.check === "rule") return RULE_TITLES[s.rule] || stateName(s, state);
  if (s.check === "similarity") return "請確認";
  return stateName(s, state);
}

// priority: blocks confirming or edited since the last check; attention: a flag left open; normal: the rest.
function rowKind(s, state) {
  if (!session.signed && speakerHeld(s)) return "speaker";
  if (!session.signed && needsPriority(s)) return "priority";
  const flagged = (s.status === "weak" || s.status === "unsupported") && state !== "dirty";
  return flagged && state !== "confirmed" ? "attention" : "normal";
}

function evButtons(row, s) {
  return evidenceRanges(s.evidence).map((ids) => el("button", {
    type: "button", class: "ev", "aria-expanded": "false", title: "展開引用的逐字稿段落；再點一次開啟逐字稿", "aria-label": `查看來源 ${rangeLabel(ids)}`,
    onclick: (e) => citationPeek(row, ids, e.currentTarget),
  }, rangeLabel(ids)));
}

// The margin cell of one sentence: a note when something needs the therapist, else the quiet ✓ line.
// Signed (DESIGN.md §6.6): no ✓ for a passed sentence; the margin keeps only what the therapist
// answers for, in small grey words — the same kept sentences the sign-off summary listed.
function signedMargin(s) {
  const cell = el("div", { class: "margin pass", id: `note-${s.key}` });
  if (!flaggedSentences().includes(s)) return cell;
  const kept = keptFlagged().includes(s);
  const basis = (keepReasons.get(s.key) || "").trim();
  cell.className = "margin has-note";
  cell.append(el("div", { class: "margin-note signed-exception", role: "note" },
    el("p", {}, kept ? `您保留此句：${basis ? `依據：${basis}` : "未寫依據"}` : "簽核時仍帶查核標示"),
    el("p", { class: "flag-kind" }, `查核結果：${flagName(s)}`)));
  return cell;
}

function marginCell(sectionKey, s, row) {
  const locked = !!session.signed;
  if (locked) return signedMargin(s);
  const state = rowState(s);
  const isMeasure = s.source === "measure";
  const editable = !locked && !isMeasure;
  const editing = editable && editingKey === s.key;
  const kind = rowKind(s, state);
  if (kind === "speaker") { // one note at the top of the paper speaks for it (DESIGN.md §6.3)
    const cell = el("div", { class: "margin pass", id: `note-${s.key}` });
    cell.append(el("div", { class: "pass-line" }, isMeasure ? null : evButtons(row, s),
      el("button", { type: "button", class: "link speaker-mark", onclick: () => focusPending({ kind: "speakers", key: "speakers" }) }, "見頂端說話者確認")));
    return cell;
  }
  const open = kind !== "normal" && state !== "dirty";
  const cell = el("div", { class: `margin ${open || state === "dirty" ? "has-note" : "pass"}`, id: `note-${s.key}` });
  const del = editable ? el("button", { type: "button", class: "del", "aria-label": "刪除這一句", title: "刪除這一句", onclick: () => removeSentence(sectionKey, s) }, "刪除") : null;
  const pen = editable && !editing ? el("button", { type: "button", class: "pen", "aria-label": "修改這一句", onclick: () => startEdit(s) }, "修改") : null;
  const demo = demoNotes(s);
  if (demo.length) cell.append(...demo.map((w) => el("div", { class: "margin-note demo", role: "note" }, w)));
  if (!locked && checkingKey === s.key) { // from 完成 until the check comes back
    cell.append(el("p", { class: "checking", role: "status" }, "重新查核中…"));
    return cell;
  }
  if (!locked && (state === "dirty" || s.status === "unchecked")) {
    cell.append(el("div", { class: "margin-note dirty" },
      el("p", { class: "note-title" }, "修改中，尚未查核"),
      el("p", { class: "note-body" }, editing ? "按「完成」後重新查核；「取消」回到原本的句子。" : "這句的修改已存成草稿，還沒有查核。按「修改」再按「完成」就會查核。"),
      editing ? null : el("div", { class: "note-actions" },
        el("button", { type: "button", class: "fix", onclick: () => startEdit(s) }, "修改"), del)));
    return cell;
  }
  if (open) {
    // Design A ticket 07 (DESIGN.md §6.2): a rule verdict (a time, a number, a pronoun, a
    // negation, a citation) says the problem in its title, marks the words in the quote and
    // makes 修改 the main action; a similarity verdict says 請確認 and why, and its three
    // actions weigh the same. The two are told apart by their words, not by colour.
    const rule = s.check === "rule";
    const uncited = !(s.evidence || []).length;
    const fix = editable && !editing
      ? el("button", { type: "button", class: rule ? "primary fix" : "fix", onclick: () => startEdit(s) }, "修改") : null;
    const basis = !locked && uncited && !isPlaceholder(s.text)
      ? el("details", { class: "keep-basis" }, el("summary", {}, "補充依據（選填）"),
        el("textarea", { rows: "2", maxlength: "500", "aria-label": "這句的依據（選填）",
          placeholder: "例如：會談中觀察到的非語言行為、會談外取得的資訊。有填寫就會存進確認紀錄和稽核紀錄。" }))
      : null;
    const keepBtn = !locked && !isPlaceholder(s.text)
      ? el("button", { type: "button", class: "confirm", onclick: () => keep(s, basis ? basis.querySelector("textarea").value : "") }, "保留此句") : null;
    cell.append(el("div", { class: `margin-note ${kind} ${rule ? "by-rule" : "by-similarity"}`, role: "note" },
      el("p", { class: "note-title" }, noteTitle(s, state)),
      el("p", { class: "note-body" }, s.reason === SPEAKER_GUESSED_REASON ? el("span", { class: "spk-icon", "aria-hidden": "true" }, "🗣 ") : null, s.reason),
      uncited ? (s.rule === "no_citation" ? null : el("p", { class: "note-quote ev-none" }, "沒有引用逐字稿"))
        : el("div", { class: "note-quote", role: "group", "aria-label": "引用的逐字稿" },
          quoteLines(s.evidence, 3, true, (s.mismatch && s.mismatch.source) || [])),
      basis,
      el("div", { class: "note-actions" }, fix, keepBtn, del)));
    return cell;
  }
  // The quiet line: ✓ #numbers for a passed sentence, the state's words for anything else.
  const t = aiTag(s);
  const mark = s.status === "supported" && !isDirty(s) && s.source !== "therapist"
    ? el("span", { class: "ai-tag good", title: t.tip }, el("span", { "aria-hidden": "true" }, "✓"), el("span", { class: "sr-only" }, t.name))
    : tagEl(s);
  const first = citedLines(s.evidence)[0];
  // The first quoted line shares the ✓ line (cut short), so it adds no height to the row.
  cell.append(el("div", { class: "pass-line" }, mark, isMeasure ? null : evButtons(row, s), humanLine(s), pen, editing ? del : null,
    first ? el("span", { class: "quote-first", "aria-hidden": "true" }, first.text) : null));
  return cell;
}

// Typing changes one row in place (the caret must not move); nothing is rebuilt.
function onEdit(s, row) {
  const txt = row.querySelector(".txt");
  s.text = txt.textContent;
  markChanged();
  confirmed.delete(s.key); // a confirmation was for the words as they were
  keepReasons.delete(s.key);
  const dirty = isDirty(s);
  if (dirty && !row.classList.contains("dirty")) {
    row.className = `sentence dirty priority${editingKey === s.key ? " editing" : ""}`;
    row.querySelector(".margin").replaceWith(marginCell(row.dataset.section, s, row));
    const txt2 = row.querySelector(".txt");
    if (txt2) txt2.setAttribute("aria-describedby", `note-${s.key}`);
  }
  row.classList.toggle("blank", !s.text.trim());
  renderSummary();
  clearTimeout(verifyTimer); // checked on 完成, not while typing (Design A ticket 08)
}

// Keeping never asks for a reason (DESIGN.md §6.2). A sentence with no citation may carry the
// basis typed in its note's 補充依據（選填）; the server keeps it only for such sentences and
// records an empty one as 未寫依據.
function keep(s, basis = "") {
  syncFromDom();
  if (isDirty(s)) { // confirm what was checked, not what is half typed
    showMessage("這句剛修改過，先重新驗證；如果仍被標示，再按一次「保留此句」。", true);
    reverify();
    return;
  }
  const reason = String(basis || "").trim();
  if (!(s.evidence || []).length && reason) keepReasons.set(s.key, reason);
  else keepReasons.delete(s.key);
  confirmed.add(s.key);
  markChanged();
  renderNote();
  focusNextBlocking();
  scheduleVerify(); // saves the working draft
}

function addSentence(sectionKey) {
  attested.delete(sectionKey); // writing in it is the other answer
  syncFromDom();
  const s = { key: nextKey++, text: "", verifiedText: "", evidence: [], status: "unchecked", source: "transcript", reason: "" };
  sentences[sectionKey].push(s);
  markChanged();
  startEdit(s); // a new sentence opens for typing
}

// Deleting asks nothing (DESIGN.md §6.2): the sentence goes at once and the saved draft follows;
// for 10 seconds its place says 已刪除這一句〔復原〕, and 復原 puts back the same sentence (its
// words, citations, check result and a keep) where it was and saves again.
const UNDO_MS = 10000;
let undoDelete = null;       // { sectionKey, index, s, kept, reason, timer } for the last deleted sentence

function removeSentence(sectionKey, s) {
  syncFromDom();
  const list = sentences[sectionKey] || [];
  const index = list.findIndex((x) => x.key === s.key);
  if (index < 0) return;
  if (undoDelete) clearTimeout(undoDelete.timer);
  const entry = { sectionKey, index, s, kept: confirmed.has(s.key), reason: keepReasons.get(s.key) };
  entry.timer = setTimeout(() => { if (undoDelete === entry) { undoDelete = null; renderNote(); } }, UNDO_MS);
  undoDelete = entry;
  sentences[sectionKey] = list.filter((x) => x.key !== s.key);
  confirmed.delete(s.key);
  keepReasons.delete(s.key);
  if (editingKey === s.key) editingKey = null;
  markChanged();
  renderNote();
  const undo = document.getElementById("undo-delete");
  if (undo) undo.focus({ preventScroll: true });
  // A deleted sentence may have been the only one citing a risk line: ask the server again.
  reverify();
}

function undoRemove() {
  const u = undoDelete;
  if (!u || !session || session.signed) return;
  clearTimeout(u.timer);
  undoDelete = null;
  const list = sentences[u.sectionKey] || (sentences[u.sectionKey] = []);
  list.splice(Math.min(u.index, list.length), 0, u.s);
  if (u.kept) confirmed.add(u.s.key);
  if (u.reason) keepReasons.set(u.s.key, u.reason);
  markChanged();
  renderNote();
  const txt = document.querySelector(`.sentence[data-key="${u.s.key}"] .txt`);
  if (txt) { txt.setAttribute("tabindex", "-1"); txt.focus({ preventScroll: true }); }
  reverify();
}

function deletedRow() {
  return el("div", { class: "deleted-row", role: "status" }, "已刪除這一句",
    el("button", { type: "button", class: "link", id: "undo-delete", onclick: undoRemove }, "復原"));
}

function addTestSentence() {
  syncFromDom();
  const first = Object.keys(sentences)[0];
  sentences[first].push({ key: nextKey++, text: "個案表示與母親關係良好，最近常一起出遊。", verifiedText: "", evidence: [], status: "unchecked", source: "transcript", reason: "",
    ...(first === issuesFieldKey() ? { pie: "P", issue: 0 } : {}) });
  markChanged();
  renderNote();
  reverify();
}

// After keeping a sentence: on to the next place that needs the therapist, if there is one.
function focusNextBlocking() {
  const items = pendingItems();
  if (items.length) focusPending(items.find((i) => i.kind === "sentence") || items[0]);
  else renderStatusLine();
}

function caretOffset(node) {
  const sel = window.getSelection();
  if (!sel.rangeCount || !node.contains(sel.anchorNode)) return null;
  const range = document.createRange();
  range.selectNodeContents(node);
  range.setEnd(sel.anchorNode, sel.anchorOffset);
  return range.toString().length;
}

function renderNote() {
  const box = document.getElementById("note-box");
  if (!box || !session) return;
  // Keep the keyboard where it was: a redraw must not drop focus or the caret.
  const active = document.activeElement && document.activeElement.closest ? document.activeElement.closest(".sentence[data-key]") : null;
  const activeKey = active ? active.dataset.key : null;
  const offset = active ? caretOffset(active.querySelector(".txt")) : null;
  const onText = !!(active && document.activeElement.classList.contains("txt")); // put there by 下一處 or 復原
  const onUndo = document.activeElement && document.activeElement.id === "undo-delete";
  // A button in a row with an id of its own (表態, the speakers' note): found again by its row and
  // its words, so a redraw after a save does not drop the keyboard (Design A ticket 16).
  const idRow = !active && document.activeElement && box.contains(document.activeElement) && document.activeElement.tagName === "BUTTON"
    ? document.activeElement.closest("[id]") : null;
  const keepButton = idRow && idRow !== box ? { id: idRow.id, text: document.activeElement.textContent } : null;
  const moreAt = document.activeElement && document.activeElement.classList.contains("more-btn") && typeof moreSelector === "function" ? moreSelector(document.activeElement) : null; // ticket 07
  const locked = !!session.signed;
  box.replaceChildren(
    legacyDraftRow() || "",
    speakerNoteRow() || "",
    ...Object.entries(sentences).map(([key, items]) => {
      const shown = items;
      return el("div", { class: "note-section", "data-key": key },
        el("div", { class: "section-head" },
          el("h4", {}, sectionName(key)),
          key === issuesFieldKey() ? null : locked ? null : el("button", { type: "button", class: "add", onclick: () => addSentence(key) }, "＋ 新增句子")),
        sectionHint(key) && !locked ? el("div", { class: "section-hint" }, sectionHint(key)) : null,
        key === issuesFieldKey() ? issueCards(key, locked) : sectionRows(key, shown, locked),
      );
    }),
  );
  if (activeKey) {
    const txt = document.querySelector(`.sentence[data-key="${activeKey}"] .txt`);
    if (txt && txt.isContentEditable) {
      txt.focus({ preventScroll: true });
      if (offset != null && txt.firstChild) {
        const sel = window.getSelection();
        sel.collapse(txt.firstChild, Math.min(offset, txt.firstChild.length));
      }
    } else if (txt && onText) {
      txt.setAttribute("tabindex", "-1");
      txt.focus({ preventScroll: true });
    }
  }
  if (moreAt) { const more = document.querySelector(moreAt); if (more) more.focus({ preventScroll: true }); }
  if (onUndo) { const undo = document.getElementById("undo-delete"); if (undo) undo.focus({ preventScroll: true }); }
  if (keepButton) {
    const row = document.getElementById(keepButton.id);
    const again = row && [...row.querySelectorAll("button")].find((b) => b.textContent === keepButton.text);
    if (again) again.focus({ preventScroll: true });
  }
  renderSummary();
}

// 「安全相關敘述」 without the parenthesis the template adds to the title.
function shortSectionName(key) {
  return sectionName(key).replace(/（[^）]*）$/, "");
}

// An empty 安全相關敘述 (DESIGN.md §6.4): the margin offers 〔寫入安全相關內容〕〔本次會談未談及〕;
// once stated, the paper says 「心理師確認本次會談未談及安全相關內容」 and the statement can be
// taken back. Signed, it shows what the signed note carries.
function attestRow(key, locked) {
  const signedStatement = locked && session.attestations && session.attestations[key];
  if (locked) {
    return signedStatement
      ? el("div", { class: "sentence normal attest-row" }, el("div", { class: "body" }, el("span", { class: "txt" }, signedStatement.statement || notDiscussedText(key))),
        el("div", { class: "margin has-note" }, el("div", { class: "margin-note signed-exception", role: "note" },
          el("p", {}, `${shortSectionName(key)}：心理師確認未談及`),
          el("p", { class: "flag-kind" }, [signedStatement.by, signedStatement.at ? fmtDateTime(signedStatement.at) : ""].filter(Boolean).join("・")))))
      : el("p", { class: "empty-section" }, emptyText(key, locked));
  }
  if (attested.has(key)) {
    return el("div", { class: "sentence normal attest-row", id: `attest-${key}` },
      el("div", { class: "body" }, el("span", { class: "txt" }, notDiscussedText(key))),
      el("div", { class: "margin pass" }, el("div", { class: "pass-line" },
        el("span", { class: "human-line" }, "您已表態"),
        el("button", { type: "button", class: "link", onclick: () => setAttested(key, false) }, "取消表態"))));
  }
  return el("div", { class: "sentence attention attest-row", id: `attest-${key}` },
    el("div", { class: "body" }, el("p", { class: "empty-section" }, EMPTY_SECTION)),
    el("div", { class: "margin has-note" },
      el("div", { class: "margin-note attention", role: "note" },
        el("p", { class: "note-title" }, "請表態"),
        el("p", { class: "note-body" }, "這一段目前沒有句子。系統不會替您判斷有沒有談到；請寫入，或確認本次會談未談及。"),
        el("div", { class: "note-actions" },
          el("button", { type: "button", onclick: () => addSentence(key) }, "寫入安全相關內容"),
          el("button", { type: "button", onclick: () => setAttested(key, true) }, "本次會談未談及")))));
}

function setAttested(key, on) {
  if (!session || session.signed) return;
  if (on) attested.add(key); else attested.delete(key);
  markChanged();
  renderNote();
  const target = document.querySelector(`#attest-${key} button`);
  if (target) target.focus({ preventScroll: true });
  scheduleVerify(); // saves the draft with the statement
}

// With the clinical aids on only: a grey 提示（臨床輔助） beside the safety field pointing at the
// lines the lexicon found (DESIGN.md §12). It is never a place to handle. Off (the default),
// the page has no risk data at all to show.
function aidHintRow(key) {
  if (!attestField(key) || !me.clinical_aids || !session || session.signed || !session.risk) return null;
  const ids = [...new Set((session.risk.flags || []).map((f) => f.segment_id))].sort((a, b) => a - b);
  if (!ids.length) return null;
  return el("div", { class: "sentence aid-row" },
    el("div", { class: "body" }),
    el("div", { class: "margin has-note" },
      el("div", { class: "margin-note aid", role: "note" },
        el("p", { class: "note-title" }, "提示（臨床輔助）"),
        el("p", { class: "note-body" }, "關鍵詞比對找到可能相關的段落；是否寫入、怎麼寫由您決定。"),
        el("div", { class: "cites" }, ids.map((id) => el("button", { type: "button", class: "ev", onclick: (e) => showSegments([id], e.currentTarget) }, `#${id}`))))));
}

// The one note for the guessed speakers, at the top of the paper's margin (DESIGN.md §6.3):
// 「12 段的說話者由模型推測，8 句因此待確認〔對照逐字稿確認〕」. Not in a dictation (recap).
function speakerNoteRow() {
  const held = speakerHeldSentences();
  if (!held.length || !session || session.signed) return null;
  const segs = guessedSegments().length;
  const confirmBtn = segs && document.querySelector("#drawer .who-pick")
    ? el("button", { type: "button", class: "primary", onclick: (e) => openSpeakerConfirm(e.currentTarget) }, "對照逐字稿確認") : null;
  const keepAll = el("button", { type: "button", class: "confirm", id: "bulk-keep-btn", onclick: (e) => bulkKeep(e.currentTarget, held.length) },
    `已聽過錄音，一次保留這 ${held.length} 句`);
  return el("div", { class: "sentence session-note" },
    el("div", { class: "body" }),
    el("div", { class: "margin has-note" },
      el("div", { class: "margin-note attention by-similarity", id: "speaker-note", role: "note" },
        el("p", { class: "note-title" }, "說話者待確認"),
        el("p", { class: "note-body" }, segs
          ? `${segs} 段的說話者由模型推測，${held.length} 句因此待確認。確認後重新查核，這些標示會一起消失。`
          : `${held.length} 句引用的段落，說話者是推測的。`),
        el("div", { class: "note-actions" }, confirmBtn, keepAll))));
}

// The drawer in its speaker mode: every guessed line has its picker, 〔全部確認〕 at the foot.
function openSpeakerConfirm(trigger) {
  const drawer = drawerEl();
  if (!drawer) return;
  showDrawerKind("transcript");
  drawer.classList.add("confirm-mode");
  openDrawer(trigger, false);
  const pick = drawer.querySelector("select.who-pick");
  if (pick) {
    const box = drawer.querySelector(".transcript-lines");
    if (box) box.scrollTo({ top: Math.max(0, pick.closest(".seg").offsetTop - box.offsetTop - 16) });
    pick.focus({ preventScroll: true });
  }
}

function sectionRows(key, shown, locked) {
  const aid = aidHintRow(key);
  if (attestField(key) && !(sentences[key] || []).length && !(undoDelete && undoDelete.sectionKey === key)) {
    return [aid, attestRow(key, locked)].filter(Boolean);
  }
  const rows = shown.map((s) => sentenceRow(key, s));
  if (aid) rows.unshift(aid);
  const u = undoDelete && undoDelete.sectionKey === key && !locked ? undoDelete : null;
  if (u) rows.splice(Math.min(u.index, rows.length), 0, deletedRow());
  return rows.length ? rows : el("p", { class: "empty-section" }, emptyText(key, locked));
}

// A demo notice names the planted sentence in 「」; once it is fixed or deleted the notice goes.
function demoQuote(w) {
  const m = w.startsWith("示範用：") ? w.match(/「([^」]+)」/) : null;
  return m ? m[1] : null;
}

// The demo notices of a sentence (Design A ticket 05): grey margin notes beside it. Once the
// sentence is fixed or deleted its words no longer match and the notice goes with it.
function demoNotes(s) {
  if (!session || session.signed) return [];
  return (session.warnings || []).filter((w) => demoQuote(w) && demoQuote(w) === s.text.trim());
}

// ----- keeping the guessed-speaker sentences in one step (UX round 1; offered by the speaker note) -----

async function bulkKeep(btn, n) {
  syncFromDom();
  const others = allSentences().filter((s) => (s.status === "weak" || s.status === "unsupported") && s.reason !== SPEAKER_GUESSED_REASON
    && s.text.trim() && !isDirty(s) && !confirmed.has(s.key)).length;
  if (!confirm(`一次保留 ${n} 句「唯一問題是說話者待確認」的句子？\n\n請先對照錄音確認這些段落是誰說的。`
    + (others ? `\n不包括另外 ${others} 句（來源不足、找不到來源或其他原因），那些仍要一句一句處理。` : ""))) return;
  if (edited) await reverify(); // the page's own edits first; a conflict stops here
  if (!session || session.conflict) return;
  const my = nav, sid = session.session_id;
  await busy(btn, "保留中", async () => {
    try {
      const r = await post(`/api/sessions/${encodeURIComponent(sid)}/keep-speaker-guessed`, { base_revision: session.revision || 0 });
      if (my !== nav || !session || session.session_id !== sid) return;
      session.revision = r.revision;
      for (const [key, items] of Object.entries(r.note.sections)) {
        (sentences[key] || []).filter((s) => s.text.trim()).forEach((s, i) => {
          const v = items[i];
          if (v && v.confirmed_by_therapist && v.text.trim() === s.text.trim()) confirmed.add(s.key);
        });
      }
      renderNote();
      focusNextBlocking();
      showMessage(r.kept ? `已保留 ${r.kept} 句。` : "沒有可以一次保留的句子。");
    } catch (err) {
      if (my !== nav) return;
      if (err.data && err.data.conflict) { showConflict(err.message); return; }
      showMessage(`無法一次保留：${err.message}`, true);
    }
  });
}

function renderSummary() {
  if (!session) return;
  renderCheckDetails();
  renderStatusLine();
  renderSignArea();
}

// The per-state counts in 更多 › 查核明細 (UX round 2, ticket 03). The metrics, the proportion
// bar, the exception box and the 全部／需優先核對 filter are gone (Design A ticket 06): the
// status line is the one place that counts what is left.
function renderCheckDetails() {
  const list = document.getElementById("check-detail-list");
  if (!list) return;
  const all = allSentences().filter((s) => s.source !== "measure" && s.text.trim());
  const clean = all.filter((s) => !isDirty(s));
  const rows = [
    ["有來源支持", clean.filter((s) => s.status === "supported").length],
    ["來源不足", clean.filter((s) => s.status === "weak" && s.reason !== SPEAKER_GUESSED_REASON).length],
    ["找不到來源", clean.filter((s) => s.status === "unsupported").length],
    ["說話者待確認", clean.filter((s) => s.status === "weak" && s.reason === SPEAKER_GUESSED_REASON).length],
    ["已修改，待重新查核", all.filter(isDirty).length],
    ["已由您保留", clean.filter((s) => (s.status === "weak" || s.status === "unsupported")
      && (session.signed ? s.confirmed_by_therapist : confirmed.has(s.key))).length],
  ];
  put(list, rows.map(([label, n]) => el("li", {}, el("span", {}, label), el("span", { class: "n" }, `${n} 句`))));
  // Signed (DESIGN.md §6.6): the paper's margin keeps only the exceptions; each sentence's full
  // result, with its citations, is here.
  const each = document.getElementById("check-detail-sentences");
  if (!each || !session.signed) return;
  put(each, el("h3", {}, "逐句查核結果"),
    Object.entries(sentences).filter(([, items]) => items.some((s) => s.text.trim())).map(([key, items]) =>
      el("div", { class: "detail-section" }, el("h4", {}, sectionName(key)),
        el("ol", {}, items.filter((s) => s.text.trim()).map((s) => {
          const t = aiTag(s);
          return el("li", {},
            el("p", { class: "detail-text" }, s.text.trim()),
            el("p", { class: "detail-result" }, el("span", { class: `ai-tag ${t.cls}` }, `${t.mark} ${t.name}`),
              s.reason && s.status !== "supported" ? el("span", {}, s.reason) : null,
              s.confirmed_by_therapist && s.status !== "supported" ? el("span", {}, `您保留${s.keep_reason ? `（依據：${s.keep_reason}）` : "（未寫依據）"}`) : null,
              evidenceRanges(s.evidence).map((ids) => el("button", { type: "button", class: "ev",
                onclick: (e) => showSegments(ids, e.currentTarget) }, rangeLabel(ids)))));
        })))));
}

// Previous versions of the draft, read only (UX round 2, ticket 06): listed in the check
// details; each opens to its sentences. There is no restore.
async function loadVersions(sid) {
  const box = document.getElementById("versions-box");
  if (!box) return;
  let r;
  try {
    r = await api(`/api/sessions/${encodeURIComponent(sid)}/versions`);
  } catch (err) {
    put(box, el("p", { class: "muted" }, `無法載入先前版本：${err.message}`));
    return;
  }
  if (!session || session.session_id !== sid || !box.isConnected) return;
  const versions = r.versions || [];
  put(box,
    el("h3", {}, "先前版本"),
    versions.length ? versions.map((v) => el("details", { class: "version" },
      el("summary", {}, `${fmtDateTime(v.superseded_at)} 被取代・${templateTitle(v.template)}・${v.sentences} 句`),
      el("div", { class: "version-body", "aria-label": "先前版本（唯讀）" },
        Object.entries((v.note && v.note.sections) || {}).map(([key, items]) => el("div", { class: "version-section" },
          el("h6", {}, sectionName(key)),
          items.filter((s) => (s.text || "").trim()).length
            ? el("ol", {}, items.filter((s) => (s.text || "").trim()).map((s) => el("li", {}, s.text)))
            : el("p", { class: "muted" }, "（空白）")))))) : el("p", { class: "muted" }, "沒有先前版本。重新產生後，被取代的草稿會列在這裡。"));
}

function templateTitle(id) {
  const t = (typeof templateList !== "undefined" && templateList || []).find((x) => x.id === id);
  return t ? t.name : id;
}

// ----- risk panel -----

// optional: the text may be left empty (keeping an uncited sentence); a risk cue left out
// still needs a reason.
function askReason(title, quote, label, done, optional = false) {
  const dlg = document.getElementById("reason-dialog");
  const form = document.getElementById("reason-form");
  document.getElementById("reason-title").textContent = title;
  document.getElementById("reason-quote").textContent = quote;
  document.getElementById("reason-label").textContent = label;
  form.reason.value = "";
  form.reason.required = !optional;
  form.reason.minLength = optional ? 0 : 2;
  form.onsubmit = (e) => {
    e.preventDefault();
    const reason = form.reason.value.trim();
    if (!optional && reason.length < 2) return;
    dlg.close();
    done(reason);
  };
  document.getElementById("reason-cancel").onclick = () => dlg.close();
  dlg.showModal();
}

function dismissCue(u) {
  askReason("不納入紀錄的理由", `#${u.segment_id}（${u.category}）「${u.quote}」`, "理由（會寫入稽核紀錄）", (reason) => {
    dismissed.set(u.segment_id, reason);
    markChanged();
    renderRiskGate();
    renderSummary();
    scheduleVerify(); // saves the working draft
  });
}

function renderRiskGate() {
  const box = document.getElementById("risk-gate");
  if (!box || !session) return;
  const locked = !!session.signed;
  const open = locked ? [] : openRiskCues();
  const left = locked ? (session.risk_dismissals || []) : [...dismissed].map(([segment_id, reason]) => ({ segment_id, reason }));
  put(box,
    ...open.map((u) => el("div", { class: "gate-item" },
      el("span", {}, `✗ #${u.segment_id} 的風險線索（${u.category}）還沒有寫進紀錄：請補寫並引用該段，或註明不寫的理由。`),
      el("button", { type: "button", class: "ev", onclick: (e) => showSegments([u.segment_id], e.currentTarget) }, `看 #${u.segment_id}`),
      el("button", { type: "button", class: "confirm", onclick: () => dismissCue(u) }, "不納入紀錄（填理由）"))),
    ...left.map((d) => el("div", { class: "gate-item done" }, `#${d.segment_id} 未納入紀錄，理由：${d.reason}`)),
  );
}

function shorten(text, n = 60) {
  return text.length > n ? `${text.slice(0, n)}…` : text;
}

function flagLine(f) {
  return el("div", { class: "flag" },
    el("button", { type: "button", class: "ev", onclick: (e) => showSegments([f.segment_id], e.currentTarget) }, `#${f.segment_id}`),
    el("span", { title: f.quote }, `「${shorten(f.quote)}」`),
    f.negated ? el("span", { class: "flag-tag" }, "含否定語，請確認") : null,
    // Only a question with 你 from an unconfirmed speaker is likely the therapist asking.
    f.maybe_therapist ? el("span", { class: "flag-tag" }, "說話者未確認，可能是心理師的提問")
      : f.speaker_unconfirmed ? el("span", { class: "flag-tag" }, session && session.input_mode === "recap" ? "會後口述內容，請對照個案實際情況" : "說話者由模型推測，請對照錄音") : null,
    f.note ? el("div", { class: "flag-note" }, f.note) : null);
}

// A long session can raise dozens of cues. They are grouped by category, the
// most serious first, each showing a few lines, so the note stays on screen.
function riskGroups(flags) {
  const groups = new Map();
  for (const f of flags) {
    if (!groups.has(f.category)) groups.set(f.category, []);
    groups.get(f.category).push(f);
  }
  const rank = (items) => Math.min(...items.map((f) => { const i = LEVEL_ORDER.indexOf(f.level); return i < 0 ? 9 : i; }));
  return [...groups].sort((a, b) => rank(a[1]) - rank(b[1])).map(([category, items]) => {
    const level = LEVEL_ORDER[rank(items)] || "review";
    const shown = items.slice(0, SHOWN_PER_GROUP), rest = items.slice(SHOWN_PER_GROUP);
    return el("details", { class: `flag-group lvl-${level}`, open: level === "critical" || level === "high" },
      el("summary", {}, el("b", {}, category), ` ×${items.length}`, LEVEL_SHORT[level] ? el("span", { class: "flag-tag" }, LEVEL_SHORT[level]) : null),
      shown.map(flagLine),
      rest.length ? el("details", { class: "flag-more" }, el("summary", {}, `顯示其餘 ${rest.length} 筆`), rest.map(flagLine)) : null);
  });
}

function segList(ids) {
  const shown = ids.slice(0, 3).map((i) => `#${i}`).join("、");
  return ids.length > 3 ? `${shown} 等 ${ids.length} 處` : shown;
}

function riskPanel(risk) {
  const unknown = risk.speakers_confirmed === false;
  return el("div", { class: `risk-panel lvl-${risk.level}` },
    el("h4", {}, `風險線索：${RISK_NAMES[risk.level] ?? risk.level}`, risk.flags.length ? `（共 ${risk.flags.length} 筆）` : ""),
    riskGroups(risk.flags),
    risk.protective.length ? el("details", { class: "flag-group" },
      el("summary", {}, el("b", {}, "保護因子"), ` ×${risk.protective.length}`),
      risk.protective.map((p) => el("div", { class: "flag" },
        el("button", { type: "button", class: "ev", onclick: (e) => showSegments([p.segment_id], e.currentTarget) }, `#${p.segment_id}`), `「${shorten(p.quote)}」`))) : null,
    risk.flags.length ? el("div", { class: "checks" },
      // With uploaded audio nobody is confirmed as the therapist, so "not asked" cannot be claimed.
      el("span", {}, risk.screening_asked.length ? `✓ 心理師有詢問自殺意念的用語（${segList(risk.screening_asked)}）`
        : unknown ? "— 說話者未確認，無法判斷心理師是否詢問過自殺意念（請自行核對）" : "✗ 未見心理師詢問自殺意念"),
      el("span", {}, risk.safety_actions.length ? `✓ 心理師有提到安全計畫或轉介的用語（${segList(risk.safety_actions)}）`
        : unknown ? "— 說話者未確認，無法判斷心理師是否談到安全計畫或轉介（請自行核對）" : "✗ 未見心理師談到安全計畫或轉介"),
    ) : null,
    risk.checklist.length ? el("div", { class: "checklist" },
      el("div", { class: "checklist-title" }, "自殺風險評估要素（依關鍵詞判斷是否談到，不代表評估品質）"),
      risk.checklist.map((c) => el("span", { class: c.covered.length ? "done" : "missing" },
        c.covered.length ? `✓ ${c.item}（${segList(c.covered)}）` : `○ ${c.item}：可考慮補問或補記`)),
    ) : null,
    el("div", { class: "disclaimer" }, "提示僅供參考，不取代心理師的臨床判斷；未標示不代表沒有風險。線索來自關鍵詞比對，詞表尚待心理師確認，間接的說法仍可能漏掉。通報義務線索只提醒依法評估，系統不會自動通報。上傳錄音的說話者由模型推測，只有逐字稿標示的心理師用語才計入詢問與安全措施。"),
  );
}

// ----- session page -----

let renderedSid = null;       // the session the page shows, for coming back to the same place
function oldSessionIs(sid) {
  return renderedSid === sid && !!document.getElementById("note-box");
}

function renderSession(r, focusSeg) {
  savePlace();
  session = r;
  renderSysInfo();
  currentClient = r.client_id;
  markActive(r.client_id);
  saveProblem = null;
  confirmed.clear(); // confirmations belong to one note
  keepReasons.clear();
  attested.clear();
  for (const key of Object.keys(r.attestations || {})) attested.add(key);
  dismissed.clear();
  edited = false;
  verifying = false;
  adoptNote(r.note);
  // A saved working draft brings back what the therapist had already confirmed; a signed note,
  // what was kept at signing (its margin reads keptFlagged, as the sign-off summary did).
  for (const s of allSentences()) {
    if (s.confirmed_by_therapist) confirmed.add(s.key);
    if (s.keep_reason) keepReasons.set(s.key, s.keep_reason);
  }
  if (!r.signed) for (const d of r.draft_dismissals || []) dismissed.set(d.segment_id, d.reason);
  const locked = !!r.signed;
  setSimNote(r.simulated === false ? "real" : "simulated");
  const main = document.getElementById("main");
  const riskSegs = new Set(r.risk ? r.risk.flags.map((f) => f.segment_id) : []); // no risk report with the clinical aids off

  const unconfirmed = locked ? [] : r.transcript.filter((s) => s.speaker_source === "model" || s.speaker_source === "none");
  const reopenScales = drawerOpen && drawerSid === r.session_id && !!drawerSpec && drawerSpec.kind === "assessments";
  const transcriptSpec = {
    kind: "transcript", className: "transcript", focus: ".transcript-lines",
    title: ["逐字稿", r.input_mode === "recap" ? el("span", { class: "recap-tag" }, " 會後口述紀錄") : null],
    pinTitle: "釘住：逐字稿留在右側，紀錄往左移（視窗 1440 px 以上）",
    closeLabel: "關閉逐字稿（Esc）",
    body: [
      r.input_mode === "recap" ? el("p", { class: "muted" }, "會後口述：只有心理師一人的聲音，不需要確認說話者。") : null,
      unconfirmed.length ? el("div", { class: "speaker-bar" },
        el("span", {}, `${unconfirmed.length} 段的說話者是推測的。請對照錄音逐段更正，再按「全部確認」；確認後${r.risk ? "風險判讀和" : ""}查核會重算。`)) : null,
      el("div", { class: "transcript-lines", tabindex: "0" },
        r.transcript.map((s) => el("div", { class: `seg${riskSegs.has(s.id) ? " risk" : ""}`, id: `seg-${s.id}` },
          el("span", { class: "t" }, `#${s.id} ${fmtTime(s.start)}`),
          unconfirmed.includes(s)
            ? el("select", { class: "who-pick", id: `who-${s.id}`, "data-seg": s.id, "aria-label": `#${s.id} 的說話者` },
              [["", "未確認"], ["therapist", "心理師"], ["client", "個案"]].map(([v, label]) =>
                el("option", { value: v, selected: s.speaker === v || (!v && s.speaker === "unknown") }, label + (v && s.speaker === v ? "（推測）" : ""))))
            : el("span", { class: `who ${s.speaker}`, title: s.speaker_source === "confirmed" ? "心理師已對照錄音確認" : "" }, speakerName(s)),
          el("span", { class: "said" }, riskSegs.has(s.id) ? el("span", { class: "risk-tag" }, "風險線索") : null, s.text),
        ))),
      unconfirmed.length ? el("div", { class: "drawer-foot" },
        el("button", { type: "button", class: "primary", id: "speakers-btn", onclick: (e) => confirmSpeakers(e.currentTarget) }, "全部確認"),
        el("span", { class: "muted" }, `${unconfirmed.length} 段待確認`)) : null,
    ],
  };
  const transcript = buildDrawer(transcriptSpec);
  drawerSpecs = { transcript: transcriptSpec };

  const notePanel = el("section", { class: `paper note-card${locked ? " locked" : ""}`, "aria-label": "會談紀錄" },
    el("div", { class: "draft-head" },
      el("h3", {}, locked ? "已確認的會談紀錄" : "會談紀錄草稿"),
      el("span", { class: `state-tag${locked ? " done" : ""}` }, locked ? "已確認" : "待確認")),
    el("p", { class: "draft-sub" }, locked ? "唯讀；需要更正時請新增補充紀錄。" : "AI 輔助整理，請核對內容後確認紀錄。"),
    r.risk ? riskPanel(r.risk) : null,
    el("div", { id: "risk-gate" }),
    el("div", { id: "note-box" }),
    el("div", { class: "verify-bar" },
      locked ? null : el("div", { class: "actions" },
        el("button", { type: "button", onclick: addTestSentence, title: "加入一句逐字稿中沒有的內容，示範查核會把它攔下" }, "示範：插入捏造句"),
        el("button", { type: "button", id: "verify-btn", onclick: () => reverify() }, "重新驗證"),
      ),
    ),
    el("div", { id: "sign-status", role: "status", "aria-live": "polite" }),
    // The sign-off at the end of the paper (Design A ticket 11, DESIGN.md §6.5): no dialog.
    locked ? signedBox(r) : signArea(),
  );

  // The breadcrumb and the case tag are in the header (Design A ticket 03); the page's one h1
  // (DESIGN.md §12) is the session's title and date.
  const head = el("div", { class: "session-head" },
    el("h1", { tabindex: "-1", id: "session-title" },
      el("span", { class: "session-name" }, sessionName(r)),
      el("button", { type: "button", class: "rename", title: "替這次會談取名", "aria-label": "替這次會談改名",
        onclick: (e) => renameInPlace(e.currentTarget, r, () => {
          const n = document.querySelector("#session-title .session-name");
          if (n) n.textContent = sessionName(r);
          const here = document.getElementById("crumb-here");
          if (here) here.textContent = crumbName(r);
        }) }, "改名"),
      `・${r.date}`),
  );

  // How the draft was made, when it matters: the model did not answer and the rule engine wrote it.
  // Demo notices are margin notes beside their sentence (ticket 05); only the engine's own warnings stay up here.
  const engineWarnings = (r.warnings || []).filter((w) => !demoQuote(w));
  const warnings = engineWarnings.length && !locked
    ? el("div", { class: "warnings", id: "warnings", role: "alert" }, engineWarnings.map((w) => el("div", {}, w))) : null;
  const keepOpen = (drawerOpen && drawerSid === r.session_id) || pinnedNow(); // before setPage clears it
  const reopened = !document.body.classList.contains("page-session") || !oldSessionIs(r.session_id);
  const oldDrawer = drawerEl();
  const linesTop = oldDrawer && drawerSid === r.session_id ? (oldDrawer.querySelector(".transcript-lines") || {}).scrollTop || 0 : 0;
  setPage("session");
  renderPageHead(r); // before the note: the check details it fills are in the 更多 menu
  main.replaceChildren(head, warnings || "", el("div", { class: "workspace" }, notePanel));
  if (oldDrawer) oldDrawer.remove();
  main.after(transcript); // beside main in the layout grid: a pinned drawer is a column there
  transcript.querySelector(".transcript-lines").scrollTop = linesTop;
  setDrawer(keepOpen);
  loadVersions(r.session_id); // the check details' 先前版本 (ticket 06)
  decorateTranscript(r); // web/transcript_edit.js: line editing, confirmed speakers, review banner
  decorateAudio(r); // web/audio.js: original audio notice and delete button
  decoratePlayback(r); // web/playback.js: mini player and a play button per line
  decorateAssessments(r, reopenScales); // web/assessments.js: the status-bar entry and the questionnaires in the drawer
  renderRiskGate();
  renderNote();
  if (focusSeg) showSegments([focusSeg], null);
  head.querySelector("h1").focus({ preventScroll: true });
  if (reopened && !focusSeg) window.scrollTo(0, lastPlace(r.session_id)); // back where the therapist was
  renderedSid = r.session_id;
}

async function regenerate(btn, chosen) {
  if (!(await confirmRegenerate())) return; // web/regenerate.js: the old draft is kept; see 先前版本 in the check details
  const my = nav, sid = session.session_id, template = chosen || regenerateTemplate();
  const query = template ? "?template=" + encodeURIComponent(template) : "";
  await busy(btn, "重新產生中", async () => {
    try {
      const r = await post(`/api/sessions/${encodeURIComponent(sid)}/process` + query,
        { base_revision: session.revision || 0, discard_edits: true });
      if (my !== nav) return;
      if (r.job_id) showJob(r); // 202: drafted in the background (web/jobs.js), opens the draft when done
      else renderSession(r);
    } catch (err) {
      if (my === nav && err.data && err.data.conflict) showConflict(err.message);
      else if (my === nav) showMessage(`沒有重新產生：${err.message}`, true);
    }
  });
}

async function confirmSpeakers(btn) {
  const speakers = {};
  document.querySelectorAll("select.who-pick").forEach((sel) => { if (sel.value) speakers[sel.dataset.seg] = sel.value; });
  const left = document.querySelectorAll("select.who-pick").length - Object.keys(speakers).length;
  if (!Object.keys(speakers).length) { showMessage("每一段都還是「未確認」，沒有可以送出的說話者。", true); return; }
  if (edited && !confirm("先存檔目前的草稿修改？確認說話者後整份紀錄會重新查核。")) return;
  if (edited) await reverify();
  const my = nav, sid = session.session_id;
  await busy(btn, "重新查核中", async () => {
    try {
      const r = await post(`/api/sessions/${encodeURIComponent(sid)}/speakers`, { speakers, base_revision: session.revision || 0 });
      if (my !== nav) return;
      renderSession(r);
      showMessage(left ? `已確認 ${Object.keys(speakers).length} 段；還有 ${left} 段未確認。` : `說話者已全部確認，${session && session.risk ? "風險判讀和" : ""}查核已重算。`);
    } catch (err) {
      if (my === nav && err.data && err.data.conflict) showConflict(err.message);
      else if (my === nav) showMessage(`沒有更新說話者：${err.message}`, true);
    }
  });
}

async function restoreDraft(btn) {
  if (!confirm("捨棄您在這份草稿上的所有修改、確認和理由，回到 AI 寫的原稿？")) return;
  const my = nav, sid = session.session_id;
  await busy(btn, "還原中", async () => {
    try {
      const r = await post(`/api/sessions/${encodeURIComponent(sid)}/restore`, { base_revision: session.revision || 0 });
      if (my !== nav) return;
      renderSession(r);
    } catch (err) {
      if (my === nav && err.data && err.data.conflict) showConflict(err.message);
      else if (my === nav) showMessage(`沒有還原：${err.message}`, true);
    }
  });
}

// Another screen saved this draft after this page loaded. Nothing more is saved from
// here (it would overwrite theirs) until the therapist reloads.
function showConflict(text) {
  if (!session) return;
  session.conflict = true;
  clearTimeout(verifyTimer);
  const sid = session.session_id;
  const box = document.getElementById("sign-status");
  if (box) {
    box.replaceChildren(el("div", { class: "conflict problem" }, text,
      el("button", { type: "button", onclick: () => { edited = false; openSession(sid); } }, "重新載入（這個畫面還沒存的修改會捨棄）")));
  }
  saveProblem = { text, label: "重新載入", run: () => { edited = false; openSession(sid); } };
  renderStatusLine(); // in the status line's place until resolved, not a pop-up (DESIGN.md §12)
}

function showMessage(text, bad) {
  const box = document.getElementById("sign-status");
  if (box) box.replaceChildren(el("span", { class: bad ? "problem" : "" }, text));
}

// The end of a signed paper (DESIGN.md §6.6), in this order: the signature record (with its
// details), the export, the addenda (author and time, oldest first, as the server lists them)
// and the box for a new one. The note above stays as signed.
function signedBox(r) {
  const sig = r.signature;
  const list = el("ol", { class: "addenda", "aria-label": "補充紀錄" });
  const none = el("p", { class: "muted no-addenda" }, "還沒有補充紀錄。");
  const draw = (items) => {
    put(list, items.map((a) => el("li", { class: "addendum" },
      el("div", { class: "meta" }, `${a.author}・${fmtDateTime(a.created_at)}`), el("div", {}, a.text))));
    list.hidden = !items.length;
    none.hidden = !!items.length;
  };
  draw(r.addenda || []);
  const form = el("form", { class: "addendum-form" },
    el("textarea", { name: "text", rows: "2", required: true, maxlength: "4000", placeholder: "補充紀錄（只能新增，不會改動已簽核的紀錄）", "aria-label": "新增補充紀錄" }),
    el("input", { type: "text", name: "author", required: true, maxlength: "80", value: me.user ? me.user.display_name : "",
      readOnly: !!me.user, "aria-label": "您的姓名", placeholder: "您的姓名" }),
    el("button", { type: "submit" }, "新增補充紀錄"),
  );
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    await busy(form.querySelector("button"), "新增中", async () => {
      try {
        const out = await post(`/api/sessions/${encodeURIComponent(r.session_id)}/addendum`, { text: form.text.value, author: form.author.value });
        draw(out.addenda);
        form.text.value = "";
        showMessage("已新增補充紀錄。");
      } catch (err) {
        showMessage(`無法新增補充紀錄：${err.message}`, true);
      }
    });
  });
  // the hashes, the rules version and the archive number stay inside 詳細資訊 (UX round 2, ticket 02)
  const details = el("details", { class: "signed-details" }, el("summary", {}, "詳細資訊"),
    sig.note_sha256 ? el("div", { class: "hashes", title: "確認時由伺服器計算，用來比對紀錄與逐字稿之後有沒有被改動；不是電子簽章" },
      el("div", {}, `紀錄雜湊 ${sig.note_sha256}`), el("div", {}, `逐字稿雜湊 ${sig.transcript_sha256}`),
      el("div", {}, `查核規則版本 ${sig.verifier_version}`)) : null);
  const exportPart = exportBox(r, details); // web/export.js; puts the archive number into details
  return el("section", { class: "signed-box", "aria-labelledby": "signed-title" },
    el("div", { class: "signature-record" },
      el("h3", { id: "signed-title" }, "簽核紀錄"),
      el("p", { class: "signed" }, `已由 ${sig.signed_by} 於 ${fmtDateTime(sig.signed_at)} 簽核`),
      el("p", { class: "signed-note" }, "已簽核的紀錄不能修改，如需更正請新增補充紀錄。")),
    exportPart,
    details, // the hashes and the archive number: after the export they belong to
    el("div", { class: "addenda-part" }, el("h3", {}, "補充紀錄"), list,
      none,
      form));
}

// ----- verifying and signing -----

function scheduleVerify() {
  clearTimeout(verifyTimer);
  verifyTimer = setTimeout(() => reverify(), 200);
}

async function reverify() {
  if (!session || session.signed || session.conflict) return false;
  if (verifying) { verifyAgain = true; return false; }
  clearTimeout(verifyTimer);
  const my = nav, sid = session.session_id;
  syncFromDom();
  const sent = notePayload();
  const seqAtSend = changeSeq;
  verifying = true;
  verifyAgain = false;
  const btn = document.getElementById("verify-btn");
  if (btn) { btn.disabled = true; btn.setAttribute("aria-busy", "true"); }
  renderSummary();
  let r = null, error = null;
  try {
    r = await post(`/api/sessions/${encodeURIComponent(sid)}/verify`, { ...sent.payload, base_revision: session.revision || 0 });
  } catch (err) {
    error = err;
  }
  // The answer belongs to the session it was asked for. If the therapist has
  // opened another one, it must not be drawn there (and then signed there).
  if (my !== nav || !session || session.session_id !== sid) return false;
  verifying = false;
  if (btn && btn.isConnected) { btn.disabled = false; btn.removeAttribute("aria-busy"); }
  if (error) {
    if (checkingKey != null) { checkingKey = null; renderNote(); }
    renderSummary();
    if (error.data && error.data.conflict) { showConflict(error.message); return false; }
    saveProblem = { text: `沒有存檔：${error.message}`, label: "重試", run: () => reverify() };
    renderStatusLine();
    if (error.status === 409) openSession(sid); // signed elsewhere: show the record
    return false;
  }
  session.revision = r.revision;
  saveProblem = null; // saved: the failure line goes
  syncFromDom();
  for (const [key, keys] of Object.entries(sent.keys)) {
    const answer = (r.note.sections[key] || []);
    keys.forEach((k, i) => {
      const s = (sentences[key] || []).find((x) => x.key === k);
      const v = answer[i];
      if (!s || !v || s.text.trim() !== sent.texts.get(k)) return; // deleted or typed in since: stays "已修改"
      Object.assign(s, { status: v.status, support: v.support, reason: v.reason, must_confirm: v.must_confirm,
        model_rejected: v.model_rejected, source: v.source, evidence: v.evidence, verifiedText: v.text,
        check: v.check, rule: v.rule, mismatch: v.mismatch, origin: v.origin });
      if (document.activeElement && document.activeElement.closest && document.activeElement.closest(`.sentence[data-key="${k}"]`)) return;
      s.text = v.text;
    });
  }
  session.verification = r.verification;
  session.risk_uncovered = r.risk_uncovered;
  if (r.attestations) { // the server keeps a statement only for a field that is still empty
    attested.clear();
    for (const key of Object.keys(r.attestations)) attested.add(key);
  }
  // Saved on the server: nothing is lost by leaving, unless something changed while the request was out.
  if (seqAtSend === changeSeq && !allSentences().some(isDirty)) edited = false;
  const firstSave = !session.draft_saved_at;
  session.draft_saved_at = r.draft_saved_at;
  if (firstSave) renderSysInfo(); // 還原成 AI 原稿 appears in the system info once there is a saved draft
  showMessage("");
  checkingKey = null;
  renderRiskGate();
  renderNote();
  if (verifyAgain) scheduleVerify();
  return true;
}

let signing = false;

// Flagged sentences the therapist kept anyway: what the sign-off summary says they answer for.
// The server counts the same on the saved draft (signing.exceptions, the session's "exceptions").
function keptFlagged() {
  return flaggedSentences().filter((s) => confirmed.has(s.key));
}

function sectionOf(s) {
  return Object.keys(sentences).find((key) => (sentences[key] || []).includes(s));
}

// One line per place left, in the status line's words and order; 前往 goes there.
function pendingLabel(item) {
  if (item.kind === "risk") return `風險線索 #${item.key.slice(1)}：尚未寫入紀錄，也還沒填不納入的理由`;
  if (item.kind === "review") return "逐字稿改過之後，還沒標記已檢查";
  if (item.kind === "speakers") return `說話者：${speakerHeldSentences().length} 句只因說話者由模型推測而待確認`;
  if (item.kind === "attest") return `${sectionName(item.field)}：請表態（寫入內容，或選「本次會談未談及」）`;
  const s = item.s;
  const what = isDirty(s) ? "已修改，尚未查核" : noteTitle(s, rowState(s));
  return `${sectionName(sectionOf(s))}・${what}：「${shorten(s.text.trim(), 24)}」`;
}

// Where a place is, in a few words, for the reason under 確認並簽核.
function pendingPlace(item) {
  if (item.kind === "risk") return `風險線索 #${item.key.slice(1)}`;
  if (item.kind === "review") return "逐字稿檢查";
  if (item.kind === "speakers") return "說話者";
  if (item.kind === "attest") return `「${sectionName(item.field)}」`;
  return `「${sectionName(sectionOf(item.s))}」`;
}

function goTo(s) {
  return el("button", { type: "button", class: "go", onclick: () => focusPending({ kind: "sentence", key: `s${s.key}`, s }) }, "前往");
}

function goToSection(key) {
  return el("button", { type: "button", class: "go", onclick: () => {
    const sec = document.querySelector(`.note-section[data-key="${key}"]`);
    if (!sec) return;
    sec.scrollIntoView({ block: "start", behavior: scrollMotion() });
    const target = sec.querySelector(".attest-row button, .txt") || sec.querySelector("h4");
    if (target && !target.matches("button, [contenteditable]")) target.setAttribute("tabindex", "-1");
    if (target) target.focus({ preventScroll: true });
  } }, "前往");
}

// The summary above the signature (DESIGN.md §6.5). Read from the same state as the margin notes
// and the status line: pendingItems while something is left, then the exceptions the therapist
// answers for — the kept flagged sentences, the stated empty fields, the speakers.
function signSummary() {
  const todo = signTodo();
  const items = pendingItems();
  if (items.length) {
    return [el("p", { class: "sign-lead" }, `還有 ${items.length} 處需要您處理，處理完才能簽核：`),
      el("ul", { class: "sign-list" }, items.map((item) => el("li", {},
        el("span", {}, pendingLabel(item)),
        el("button", { type: "button", class: "go", onclick: () => focusPending(item) }, "前往"))))];
  }
  if (todo.length) return [el("p", { class: "sign-lead" }, todo[0].text)];
  const out = [];
  const kept = keptFlagged();
  if (kept.length) {
    const noBasis = kept.filter((s) => !(keepReasons.get(s.key) || "").trim()).length;
    out.push(el("li", {}, el("span", {}, `您保留了 ${kept.length} 句被標出的句子${noBasis ? `（${noBasis} 句未寫依據）` : ""}`),
      el("ul", {}, kept.map((s) => el("li", {}, el("span", { class: "muted" }, `${flagName(s)}：「${shorten(s.text.trim(), 24)}」`), goTo(s))))));
  }
  const open = flaggedSentences().filter((s) => !confirmed.has(s.key));
  if (open.length) {
    out.push(el("li", {}, el("span", {}, `${open.length} 句仍帶查核標示（${flagSummary(open)}），會照原樣簽入紀錄`),
      el("ul", {}, open.map((s) => el("li", {}, el("span", { class: "muted" }, `「${shorten(s.text.trim(), 24)}」`), goTo(s))))));
  }
  for (const key of Object.keys(sentences).filter(attestField)) {
    const n = (sentences[key] || []).filter((s) => s.text.trim()).length;
    out.push(el("li", {}, el("span", {}, attested.has(key) ? `${sectionName(key)}：已確認未談及` : `${sectionName(key)}：已寫入 ${n} 句`), goToSection(key)));
  }
  if (session.input_mode !== "recap" && (session.transcript || []).length) {
    const guessed = guessedSegments().length;
    out.push(el("li", {}, guessed
      ? [el("span", {}, `說話者：${guessed} 段仍由模型推測（引用到的句子已由您保留）`),
        el("button", { type: "button", class: "go", onclick: (e) => openSpeakerConfirm(e.currentTarget) }, "對照逐字稿確認")]
      : el("span", {}, "說話者：已確認")));
  }
  if (me.clinical_aids && dismissed.size) out.push(el("li", {}, el("span", {}, `${dismissed.size} 則風險線索未納入紀錄（已填理由）`)));
  const lead = kept.length || open.length ? "簽核前請再看一次您要負責的例外：" : "每一句都通過查核。簽核前請再看一次：";
  return [el("p", { class: "sign-lead" }, lead), el("ul", { class: "sign-list" }, out)];
}

// The block is built once per session and only its summary and button state change after
// that, so the name typed and the box ticked are never lost to a redraw.
function signArea() {
  const form = el("form", { id: "sign-form", novalidate: true },
    el("label", { class: "field" }, el("span", {}, "簽核者姓名"),
      // Never someone else's name (DESIGN.md §6.5): the signed-in account, or empty for the therapist to type.
      el("input", { type: "text", name: "signed_by", maxlength: "80", autocomplete: "off", value: me.user ? me.user.display_name : "",
        readOnly: !!me.user, "aria-describedby": me.user ? "signer-note" : null })),
    me.user ? el("p", { class: "sign-note", id: "signer-note" }, "以登入的帳號簽核，不能改成其他人。") : null,
    el("label", { class: "check" }, el("input", { type: "checkbox", name: "checked" }), " 我已逐句核對這份紀錄與逐字稿，內容由我負責。"),
    el("div", { class: "sign-actions" },
      el("button", { type: "submit", class: "primary", id: "sign-btn", "aria-describedby": "sign-why" }, "確認並簽核")),
    el("div", { id: "sign-why", class: "sign-why" }),
    el("p", { class: "sign-note" }, "簽核後紀錄不能再修改，只能新增補充紀錄。"),
    el("p", { class: "problem", id: "sign-error", role: "alert" }),
  );
  form.addEventListener("submit", (e) => { e.preventDefault(); sign(); });
  return el("section", { id: "sign-area", class: "sign-area", "aria-labelledby": "sign-area-title" },
    el("h3", { id: "sign-area-title" }, "簽核"),
    el("div", { id: "sign-summary" }),
    el("p", { class: "sign-note scales-reminder", id: "sign-scales", hidden: true }), // web/assessments.js; not a pending item
    form);
}

function renderSignArea() {
  const box = document.getElementById("sign-summary");
  if (!box || !session || session.signed) return;
  renderScaleReminder(); // web/assessments.js: a reminder only, never in signTodo
  const keep = document.activeElement && box.contains(document.activeElement) ? document.activeElement.textContent : null;
  const parts = signSummary();
  const sig = parts.map((n) => n.textContent).join("|");
  if (box.getAttribute("data-sig") !== sig) {
    box.setAttribute("data-sig", sig);
    put(box, parts);
    if (keep) { const b = [...box.querySelectorAll("button")].find((x) => x.textContent === keep); if (b) b.focus({ preventScroll: true }); }
  }
  const btn = document.getElementById("sign-btn");
  setSignButton(btn);
  const why = document.getElementById("sign-why");
  if (!why) return;
  const todo = signTodo();
  const items = pendingItems();
  // Everything left is above this block, at the end of the paper: the first place is 上方.
  const closed = todo.length && todo[0].closed;
  const text = !todo.length ? "" : closed ? `還不能簽核：${todo[0].text}`
    : items.length ? `還不能簽核：還有 ${items.length} 處需要您處理，第一處在上方的${pendingPlace(items[0])}。`
    : `還不能簽核：${todo[0].text}`;
  const wsig = `${text}|${items.length ? items[0].key : ""}`;
  if (why.getAttribute("data-sig") === wsig) return;
  why.setAttribute("data-sig", wsig);
  const focused = document.activeElement && why.contains(document.activeElement);
  put(why, text ? el("span", {}, text) : null,
    closed ? el("button", { type: "button", id: "sign-first", onclick: todo[0].run }, todo[0].label)
      : items.length ? el("button", { type: "button", id: "sign-first", onclick: () => { pendingAt = null; goPending(1); } }, "前往第一處") : null);
  if (focused) { const b = document.getElementById("sign-first"); if (b) b.focus({ preventScroll: true }); else if (btn) btn.focus({ preventScroll: true }); }
}

async function sign() {
  if (signing || !session || session.signed) return;
  const btn = document.getElementById("sign-btn");
  const form = document.getElementById("sign-form");
  const error = document.getElementById("sign-error");
  if (!form) return;
  error.textContent = "";
  // The server checks the note again whatever is sent; verifying first shows the
  // therapist the same result before signing.
  syncFromDom();
  if (counts().dirty && !(await reverify())) return;
  const todo = signTodo();
  if (todo.length) {
    renderSignArea(); // says why, under the button
    if (todo[0].closed) todo[0].run(); // a closed template: the 改用 … 重新產生 button above the note
    else if (pendingItems().length) { pendingAt = null; goPending(1); } // the first place, above this block
    return;
  }
  const by = form.signed_by.value.trim();
  if (!by) { error.textContent = "請填寫簽核者姓名。"; form.signed_by.focus(); return; }
  if (!form.checked.checked) { error.textContent = "請先勾選「我已逐句核對這份紀錄與逐字稿，內容由我負責。」"; form.checked.focus(); return; }
  signing = true;
  const my = nav, sid = session.session_id;
  try {
    await busy(btn, "簽核中", () => post(`/api/sessions/${encodeURIComponent(sid)}/sign`, {
      signed_by: by, note: notePayload().payload, base_revision: session.revision || 0,
      risk_dismissals: [...dismissed].map(([segment_id, reason]) => ({ segment_id, reason })),
    }));
    edited = false;
    // Show what the server filed, read-only, rather than what this page had.
    if (my === nav) await openSession(sid);
  } catch (err) {
    if (err.status === 409 && err.data && /already signed/.test(err.data.error || "")) {
      edited = false; // signed a moment ago (a double submit, or another window): show the record, not an error
      if (my === nav) await openSession(sid);
      return;
    }
    if (err.data && err.data.conflict) { showConflict(err.message); return; }
    if (my !== nav) return;
    error.textContent = `沒有簽核：${err.message}`;
    if (err.data && err.data.risk_uncovered) {
      session.risk_uncovered = err.data.risk_uncovered;
      renderRiskGate();
      renderSummary();
    }
  } finally {
    signing = false;
    if (btn && btn.isConnected) setSignButton(btn);
  }
}

// ---------- recording in the browser ----------
// The microphone is recorded in pieces of a few seconds. Each piece is sent to the
// main PC as soon as it exists and dropped from memory once the PC has it; nothing
// is written to this device. If the network drops, unsent pieces wait in memory and
// are sent again in order.

const PIECE_MS = 5000;

function setUpRecording(form, clientId, defaultId) {
  form.session_id.value = defaultId;
  const msg = form.querySelector(".record-msg");
  if (!window.isSecureContext || !navigator.mediaDevices || !window.MediaRecorder) {
    form.querySelector(".record-start").disabled = true;
    msg.className = "record-msg problem";
    msg.textContent = "這個連線不能使用麥克風：瀏覽器只在 HTTPS（或主機自己的 localhost）允許錄音。請用主機的 https 網址開啟，或改用下方上傳錄音檔。";
    return;
  }
  form.addEventListener("submit", (e) => { e.preventDefault(); startRecording(form, clientId); });
  form.querySelector(".record-stop").addEventListener("click", () => finishRecording(form));
  form.querySelector(".record-cancel").addEventListener("click", () => cancelRecording(form));
}

function recordingUi(form, on) {
  form.querySelector(".record-start").hidden = on;
  form.querySelector(".record-stop").hidden = !on;
  form.querySelector(".record-cancel").hidden = !on;
  for (const name of ["session_id", "consent", "simulated"]) form[name].disabled = on;
  form.querySelector(".dz-cancel").hidden = on; // 放棄這段錄音 is the way out while recording
  lockInputMode(form, on);
  const t = form.querySelector(".record-time");
  t.classList.toggle("live", on);
  if (!on) t.textContent = "";
}

function recordingStatus(form, text, bad) {
  const msg = form.querySelector(".record-msg");
  msg.className = bad ? "record-msg problem" : "record-msg";
  msg.textContent = text;
}

async function startRecording(form, clientId) {
  if (rec) return;
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (err) {
    recordingStatus(form, "無法使用麥克風：請允許這個網頁使用麥克風，或確認設備有麥克風。", true);
    return;
  }
  const mime = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"].find((m) => MediaRecorder.isTypeSupported(m)) || "";
  let started;
  try {
    started = await post("/api/recordings", { client: clientId, session_id: form.session_id.value, consent: form.consent.checked,
      simulated: form.simulated.checked, mime, input_mode: inputMode(form) });
  } catch (err) {
    stream.getTracks().forEach((t) => t.stop());
    recordingStatus(form, `沒有開始錄音：${err.message}`, true);
    return;
  }
  const mr = new MediaRecorder(stream, mime ? { mimeType: mime } : {});
  rec = { id: started.recording_id, sid: started.session_id, clientId, mr, stream, next: 0, queue: [], sending: false, sent: 0,
          retries: 0, failed: null, t0: Date.now(), timer: null, wake: null, stopped: null };
  rec.stopped = new Promise((resolve) => { mr.onstop = resolve; });
  mr.ondataavailable = (e) => {
    if (!rec || !e.data || !e.data.size) return;
    rec.queue.push({ seq: rec.next++, blob: e.data });
    pump(form);
  };
  mr.start(PIECE_MS);
  try { rec.wake = await navigator.wakeLock.request("screen"); } catch (err) { /* the screen may dim; recording goes on */ }
  recordingUi(form, true);
  recordingStatus(form, `錄音中（${rec.sid}）。錄到的聲音每 ${PIECE_MS / 1000} 秒送到主機一次。`);
  const t = form.querySelector(".record-time");
  rec.timer = setInterval(() => { if (rec) t.textContent = fmtTime((Date.now() - rec.t0) / 1000); }, 1000);
}

async function pump(form) {
  const r = rec;
  if (!r || r.sending) return;
  r.sending = true;
  while (rec === r && r.queue.length && !r.failed) {
    const item = r.queue[0];
    try {
      const out = await api(`/api/recordings/${encodeURIComponent(r.id)}/chunk?seq=${encodeURIComponent(item.seq)}`,
        { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: item.blob });
      r.queue.shift();
      r.sent = out.received;
      r.retries = 0;
      if (r.mr.state === "recording") recordingStatus(form, `錄音中（${r.sid}）。已送到主機 ${out.received} 段，這台設備沒有存檔。`);
    } catch (err) {
      if (err.status === 409 && err.data && Number.isInteger(err.data.expected)) {
        // The PC has everything before `expected`: drop what it already holds.
        while (r.queue.length && r.queue[0].seq < err.data.expected) r.queue.shift();
        if (r.queue.length && r.queue[0].seq > err.data.expected) { r.failed = err; break; }
        continue;
      }
      if (err.status && err.status !== 502 && err.status !== 503 && err.status !== 408) { r.failed = err; break; }
      recordingStatus(form, `和主機的連線中斷，錄音還在進行；恢復連線後會補送（尚未送出 ${r.queue.length} 段，只暫存在記憶體）。`, true);
      await new Promise((ok) => setTimeout(ok, Math.min(10000, 1000 * 2 ** r.retries++)));
    }
  }
  r.sending = false;
  if (r.failed && rec === r) recordingStatus(form, `錄音無法再送到主機：${r.failed.message}`, true);
}

function stopDevice(r) {
  clearInterval(r.timer);
  r.stream.getTracks().forEach((t) => t.stop());
  if (r.wake) r.wake.release().catch(() => {});
}

async function finishRecording(form) {
  const r = rec;
  if (!r) return;
  const btn = form.querySelector(".record-stop");
  form.querySelector(".record-cancel").disabled = true;
  await busy(btn, "送出並轉寫中", async () => {
    if (r.mr.state !== "inactive") { r.mr.stop(); await r.stopped; }
    stopDevice(r);
    // Wait until every piece is on the PC.
    while ((r.queue.length || r.sending) && !r.failed) {
      if (!r.sending) pump(form);
      await new Promise((ok) => setTimeout(ok, 300));
    }
    if (r.failed) {
      recordingStatus(form, `有部分錄音沒有送到主機（${r.failed.message}）。這段錄音無法完成，請改用上傳錄音檔或重新錄音。`, true);
      try { await post(`/api/recordings/${encodeURIComponent(r.id)}/cancel`); } catch (err) { /* removed on the PC after 30 minutes anyway */ }
      rec = null;
      recordingUi(form, false);
      return;
    }
    recordingStatus(form, "錄音已全部送到主機，開始處理。");
    try {
      const out = await post(`/api/recordings/${encodeURIComponent(r.id)}/finish`);
      rec = null;
      recordingUi(form, false);
      markActive(r.clientId);
      if (form.isConnected) { // the client page: the row at the top of the list shows the progress
        recordingStatus(form, "");
        form.dispatchEvent(new CustomEvent("recording-finished", { detail: out }));
      } else {
        toast(`${out.session_id} 已開始在主機上處理，完成後可從個案頁開啟。`);
      }
    } catch (err) {
      rec = null;
      recordingUi(form, false);
      recordingStatus(form, `沒有完成：${err.message}`, true);
    }
  });
  form.querySelector(".record-cancel").disabled = false;
}

async function cancelRecording(form) {
  const r = rec;
  if (!r || !confirm("放棄這段錄音？已送到主機的部分會刪除，不會產生紀錄。")) return;
  rec = null;
  r.queue = [];
  if (r.mr.state !== "inactive") r.mr.stop();
  stopDevice(r);
  try { await post(`/api/recordings/${encodeURIComponent(r.id)}/cancel`); } catch (err) { /* removed on the PC after 30 minutes anyway */ }
  recordingUi(form, false);
  recordingStatus(form, "已放棄這段錄音，主機上的部分已刪除。");
}

// ---------- start ----------

async function start() {
  try {
    const h = await api("/api/health");
    if (h.locked) { showLocked(h); return; }
  } catch (err) { /* /api/me below reports a lost connection */ }
  try {
    me = await api("/api/me");
  } catch (err) {
    document.getElementById("status").replaceChildren(el("span", { class: "pill bad" }, err.message),
      el("button", { type: "button", onclick: start }, "重試"));
    return;
  }
  if (me.login_required && me.user) {
    // Opening Haven always asks for the password, even if this browser is still
    // signed in (a laptop shared by the rooms, a browser that restores its tabs).
    try { await post("/api/logout", {}); } catch (err) { /* the sign-in screen follows anyway */ }
    me = Object.assign({}, me, { user: null });
  }
  watchHealth(); // only now: the sign-out above has finished, so the banner asks as who is really here
  if (me.login_required && !me.user) {
    const idle = new URLSearchParams(location.search).get("idle") === "1";
    showLogin(idle ? `閒置超過 ${me.idle_minutes} 分鐘，已自動登出，畫面上的資料已清除。` : null);
    return;
  }
  signedIn();
}

function signedIn() {
  document.body.classList.remove("signed-out");
  document.getElementById("login").hidden = true;
  if (me.user) {
    document.getElementById("account").hidden = false;
    const who = `${me.user.display_name}（${me.user.username}）`;
    document.getElementById("account-name").textContent = who;
    // Below 1100 px the name is hidden to make room in the header; 登出 still says who is signed in.
    document.getElementById("logout-btn").title = `登出 ${who}`;
    document.getElementById("logout-btn").setAttribute("aria-label", `登出 ${who}`);
    document.getElementById("admin-btn").hidden = me.user.role !== "admin";
  }
  lastActive = Date.now();
  boot();
}

start(); // starts the health banner too, also on the sign-in page: it is for whoever is looking

function boot() {
loadStatus();
watchHealth();
loadClients().then((clients) => {
  // ?session=C001-S04 opens a session directly (handy for demos and screenshots).
  const params = new URLSearchParams(location.search);
  const sid = params.get("session");
  if (sid && SESSION_ID.test(sid)) {
    currentClient = sid.split("-")[0];
    markActive(currentClient);
    openSession(sid);
  } else if (params.get("home") === "1") {
    showHome();
  } else if (clients.length && clients.some((c) => c.id === params.get("client"))) {
    openClient(params.get("client"));
  } else if (clients.length) {
    showHome(); // the home page: the client list and what waits to be signed (DESIGN.md §4.1)
  } else if (me.user && me.user.role === "admin") {
    openAdmin();
  } else if (me.user) {
    document.getElementById("main").replaceChildren(el("div", { class: "empty", id: "no-clients" },
      el("p", {}, "您目前還沒有個案。先新增一位個案，再上傳會談錄音。"),
      el("button", { type: "button", class: "primary", onclick: openNewClient }, "＋ 新增個案"),
      el("p", { class: "muted" }, "也可以請管理者在主機的「帳號與個案指派」頁指派現有個案給您。")));
  }
});
}
