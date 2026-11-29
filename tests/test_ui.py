"""The therapist UI and the demo reset (backlog batch 6 of the 2026-11-12 review).

The page itself was exercised in a browser against a running server; what can be
checked without one is checked here: colour contrast, the things the review
found in the source, and the README demo walked through the API.
"""

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import IsolatedData, ServerCase

from haven import config, store  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
CSS = (REPO / "web" / "style.css").read_text(encoding="utf-8")
JS = (REPO / "web" / "app.js").read_text(encoding="utf-8")
HTML = (REPO / "web" / "index.html").read_text(encoding="utf-8")


def palette(block: str) -> dict:
    return {k: v for k, v in re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})", block)}


def luminance(colour: str) -> float:
    def channel(v):
        v = int(v, 16) / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(colour[1:3]) + 0.7152 * channel(colour[3:5]) + 0.0722 * channel(colour[5:7])


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class ContrastTest(unittest.TestCase):
    """6.7: UX-19. Text on its background, 4.5:1 or better, in both themes."""

    PAIRS = [("ink", "bg"), ("ink", "panel"), ("muted", "panel"), ("muted", "bg"), ("accent", "panel"), ("accent", "accent-soft"),
             ("on-accent", "accent"), ("good", "good-soft"), ("good", "panel"), ("warn", "warn-soft"), ("warn", "panel"),
             ("bad", "bad-soft"), ("bad", "panel"), ("ink", "warn-soft"), ("ink", "bad-soft"), ("ink", "accent-soft"), ("ink", "hl"),
             ("muted", "accent-soft"), ("muted", "warn-soft"), ("muted", "bad-soft"), ("muted", "good-soft")]

    def test_light_and_dark(self):
        light, dark = CSS.split("@media (prefers-color-scheme: dark)")[0], CSS.split("@media (prefers-color-scheme: dark)")[1].split("}\n}")[0]
        for name, colours in (("light", palette(light)), ("dark", palette(dark))):
            self.assertEqual(len(colours), 15, name)
            for fg, bg in self.PAIRS:
                ratio = contrast(colours[fg], colours[bg])
                self.assertGreaterEqual(ratio, 4.5, f"{name}: --{fg} on --{bg} is {ratio:.2f}")

    def test_borders_are_visible(self):
        # The card border was 1.32:1 on white and vanished on a projector.
        light = palette(CSS.split("@media (prefers-color-scheme: dark)")[0])
        self.assertGreaterEqual(contrast(light["line"], light["panel"]), 1.9)


class SourceTest(unittest.TestCase):
    """What the front-end review found by reading the source."""

    def test_no_native_prompt_and_a_signing_dialog(self):  # UX-16
        self.assertNotRegex(JS, r"(?<![A-Za-z_.])prompt\(")
        self.assertIn('<dialog id="sign-dialog"', HTML)
        self.assertIn("我已逐句核對", HTML)
        self.assertRegex(HTML, r'name="checked" required')
        self.assertIn('dateStyle: "long"', JS)

    def test_sign_out_only_saves_the_draft(self):  # ticket 09
        body = JS[JS.index("async function signOut"):]
        body = body[:body.index("\n}\n")]
        self.assertNotIn("reverify", body)
        self.assertIn("saveDraftOnly", body)
        self.assertIn("verify: false", JS)

    def test_api_paths_are_encoded(self):  # SEC-18
        for m in re.finditer(r"`/api/[^`]*\$\{([^}]+)\}", JS):
            self.assertTrue(m.group(1).startswith("encodeURIComponent(") or m.group(1) == "q", m.group(0))

    def test_late_answers_are_dropped(self):  # UX-4
        self.assertGreaterEqual(JS.count("my !== nav"), 6)
        self.assertIn("session.session_id !== sid", JS)

    def test_confirmations_follow_a_key_not_the_words(self):  # UX-7
        self.assertIn("confirmed.has(s.key)", JS)
        self.assertNotIn("confirmed.has(s.text)", JS)
        self.assertNotIn("confirmed.add(s.text)", JS)

    def test_status_is_not_colour_only_and_updates_are_announced(self):  # UX-19, UX-20
        for state in ("supported", "weak", "unsupported", "dirty", "confirmed"):
            self.assertRegex(JS, rf'{state}: \{{ mark: "[^"]+", name: "[^"]+" \}}')
        self.assertIn("風險線索", JS)  # the text tag on a risk line
        self.assertGreaterEqual((HTML + JS).count("aria-live"), 6)
        self.assertNotIn("placeholder=\"會談編號", HTML)  # a label, not only a placeholder
        self.assertIn('lang="en"', HTML)
        self.assertNotIn("scrollIntoView({ block: \"center\", behavior: \"smooth\" });\n  });\n}", JS.split("function focusNextBlocking")[0])

    def test_layout_keeps_two_columns_on_a_zoomed_projector(self):  # UX-18
        # 1280 px at 150% zoom is 853 CSS px: the columns must not collapse above 720.
        widths = [int(w) for w in re.findall(r"@media \(max-width: (\d+)px\)", CSS)]
        collapse = CSS.split("@media (max-width: 720px)")[1]
        self.assertIn(".workspace { grid-template-columns: minmax(0, 1fr); }", collapse)
        self.assertEqual(sorted(widths), [720, 1100])
        self.assertNotRegex(CSS.split("@media (max-width: 1100px)")[1].split("@media")[0], r"\.workspace")
        self.assertRegex(CSS, r"\.risk-panel \{[^}]*max-height: 45vh")  # UX-21

    def test_wording(self):  # UX-22, UX-17, SEC-I8
        for old in ("確認無誤", "加入測試句", "用字與引用段落相符", "無法評估評估品質", "所有資料皆為模擬會談", "rule-based demo`"):
            self.assertNotIn(old, JS + HTML, old)
        for new in ("保留此句（我已核對）", "示範：插入捏造句", "載入逐字稿", "真實個案資料", "跳到下一句待處理", "＋ 新增句子", "刪除這一句"):
            self.assertIn(new, JS + HTML, new)


class UxRound1SourceTest(unittest.TestCase):
    """UX round 1 (2026-11-29 developer feedback): plain wording and the review-page layout."""

    def test_01_citations_sit_below_a_full_width_sentence(self):
        self.assertNotIn(".sentence .side", CSS)  # the column that squeezed the sentence
        self.assertRegex(CSS, r"\.sentence \.meta-row \{[^}]*flex-wrap: wrap")
        self.assertIn("function evidenceRanges(", JS)
        self.assertIn("function citationPeek(", JS)
        self.assertNotIn('`#${s.evidence.join(", #")}`', JS)  # one long list of numbers

    def test_01_plain_wording(self):
        ui = JS + HTML
        for old in ("逐字稿 Transcript", '"Transcript"', "未能證實", "已確認紀錄（", "更正請另寫補充說明", '"支持不足"'):
            self.assertNotIn(old, ui, old)
        for new in ("來源不足", "找不到來源", "逐字稿內容不足以支持此句", "找不到對應的逐字稿來源",
                    "已確認的會談紀錄", "會後口述紀錄", "新增補充紀錄"):
            self.assertIn(new, ui, new)

    def test_02_guessed_speaker_is_said_once_and_kept_in_one_step(self):
        from haven.agents.verifier import SPEAKER_GUESSED
        self.assertIn(f'const SPEAKER_GUESSED_REASON = "{SPEAKER_GUESSED}";', JS)  # the page matches the server's words
        self.assertIn('id: "speaker-banner"', JS)
        self.assertIn("/keep-speaker-guessed`", JS)
        self.assertIn("一次保留這", JS)
        self.assertNotIn("已由您確認保留。原因：", JS)  # the long text on every kept sentence

    def test_03_header_says_local_processing_and_details_open_on_click(self):
        self.assertNotIn("目前引擎：", JS)
        self.assertNotIn('class: `pill ${s.refused_connections', JS)  # no longer a pill in the header
        self.assertIn('el("details", { class: `sysinfo', JS)
        self.assertIn("本機處理 ✓", JS)
        sysinfo = JS.split("function renderSysInfo()")[1].split("\nfunction ")[0]
        for shown in ("模型端點", "轉寫端點", "已拒絕的非本機連線", "engineName(session.engine)", "timings_ms"):
            self.assertIn(shown, sysinfo, shown)  # still reachable (AC-12: the model name)
        self.assertIn('"AI 本機處理"', JS)
        self.assertNotIn('class: "timings"', JS.split("function renderSession(")[1].split("\nfunction ")[0])

    def test_04_audio_bar_privacy_line_and_one_primary_action(self):
        audio = (REPO / "web" / "audio.js").read_text(encoding="utf-8")
        self.assertIn('el("details", { class: `audio-notice', audio)
        for state in ("可回放", "已清除", "清除失敗"):
            self.assertIn(state, audio, state)
        self.assertIn('<footer class="privacy-note">機密個案資料，請勿未經授權分享。</footer>', HTML)
        self.assertNotIn(".sim-note.real", CSS)  # the red box
        self.assertNotIn("sim-badge.real", CSS)
        export = (REPO / "web" / "export.js").read_text(encoding="utf-8")
        self.assertIn('download("md", "匯出紀錄（Markdown）", true)', export)  # the confirmed page's one primary button
        review = JS.split("function renderSession(")[1].split("\nfunction ")[0]
        self.assertEqual(review.count('class: "primary"'), 1)  # 核對完成，確認紀錄

    def test_05_upload_area_says_what_the_server_accepts(self):
        from haven import server
        zone = HTML.split('class="dz-formats">')[1].split("</p>")[0]
        listed = set(re.findall(r"[a-z0-9]+", zone.split("，")[0]))
        self.assertEqual({f".{x}" for x in listed}, server.AUDIO_SUFFIXES)
        self.assertIn(f"{server.MAX_UPLOAD // (1024 * 1024)} MB", zone)
        self.assertIn('<button type="button" class="primary dz-pick">上傳晤談錄音</button>', HTML)
        self.assertIn('<button type="button" class="dz-record">開始錄音</button>', HTML)
        self.assertNotIn('class="primary record-start"', HTML)
        self.assertIn('upForm.audio.files = e.dataTransfer.files', JS)  # a dropped file goes into the same form

    def test_05_empty_states_say_what_to_do_next(self):
        self.assertIn("這位個案還沒有會談。", HTML)
        self.assertIn("您目前還沒有個案。", JS)
        self.assertIn("第一次審閱紀錄草稿？", JS)

    def test_06_therapist_can_add_a_client_from_the_list(self):
        self.assertIn('id="new-client-btn"', HTML)
        self.assertIn('<dialog id="client-dialog"', HTML)
        self.assertIn('post("/api/clients", body)', JS)
        new_client = JS.split("function openNewClient()")[1].split("function markActive(")[0]
        self.assertNotIn("therapist_user", new_client)  # the page never names an owner; the server decides
        self.assertNotIn("username", new_client)
        self.assertIn("openClient(r.client.id)", JS)  # straight to the new client

    def test_07_sessions_have_names_that_can_be_changed_in_place(self):
        self.assertIn("function sessionName(m)", JS)
        self.assertIn("/title`", JS)
        self.assertIn("function renameInPlace(", JS)
        self.assertNotIn("次會談・${r.date}", JS)  # the heading uses the name

    def test_03_password_field_looks_like_the_username_field(self):
        self.assertIn("input[type=text], input[type=password], textarea {", CSS)


class UxRound2SourceTest(unittest.TestCase):
    """UX round 2 (2026-11-29 developer feedback): exception-based draft block."""

    def test_01_slim_header(self):
        self.assertNotIn("心理師的本機 AI 紀錄助理", HTML + JS)
        self.assertNotIn('class="tagline"', HTML)
        self.assertIn('<ol class="stepper"', HTML)  # the four steps stay
        head = JS.split("function renderSession(")[1].split("\nfunction ")[0].split('const head = el("div", { class: "session-head" },')[1].split("  );")[0]
        self.assertNotIn("session_id", head)
        self.assertNotIn("engine", head)
        sysinfo = JS.split("function renderSysInfo()")[1].split("\nfunction ")[0]
        for kept in ("會談編號：${session.session_id}", "engineName(session.engine)", "用目前的引擎重新產生", "還原成 AI 原稿"):
            self.assertIn(kept, sysinfo, kept)

    def test_03_overview_and_priority(self):
        for word in ("會談紀錄草稿", "需優先核對", "查看來源查核明細", "草稿總計", "有來源支持", "需要處理才能確認紀錄"):
            self.assertIn(word, JS, word)
        self.assertNotIn('class: "legend"', JS)  # the always-on legend
        self.assertNotIn(".legend", CSS)
        self.assertIn("return isDirty(s) || isBlocking(s);", JS)  # one definition for the metric, filter and box
        self.assertIn("signBlocked", JS)

    def test_04_all_vs_priority_filter(self):
        self.assertIn("全部紀錄（${nAll}）", JS)
        self.assertIn("需優先核對（${nPriority}）", JS)
        self.assertIn('"aria-pressed"', JS)  # toggle buttons: keyboard and screen readers
        self.assertIn("這一段沒有需要處理的句子", JS)
        self.assertIn('try { localStorage.setItem("haven.noteFilter"', JS)  # storage off: the page still works
        sign = JS.split("function signBlocked()")[1].split("\n}")[0]
        self.assertNotIn("noteFilter", sign)  # the filter never changes what blocks confirming
        self.assertNotIn("noteFilter", JS.split("function notePayload()")[1].split("\n}")[0])  # every sentence is sent

    def test_07_semantic_colours_and_one_primary_per_block(self):
        # The tokens are aliases of the palette that ContrastTest checks in light and dark.
        for token, base in (("success", "good"), ("attention", "warn"), ("error", "bad")):
            self.assertIn(f"--{token}: var(--{base});", CSS)
            self.assertIn(f"--{token}-soft: var(--{base}-soft);", CSS)
        self.assertIn("var(--success)", CSS)
        self.assertIn("var(--error)", CSS)
        self.assertNotRegex(CSS, r"\.signed \{[^}]*font-weight")  # no coloured bold status text
        self.assertNotRegex(CSS, r"\.metric-n \{[^}]*font-weight: [67]00")
        self.assertNotIn('class: "primary fix"', JS)  # 修改內容 is emphasised, not a second primary button
        panel = JS.split("const notePanel = ")[1].split("const head = ")[0]
        self.assertEqual(panel.count('class: "primary"'), 1)  # 核對完成，確認紀錄

    def test_02_confirmed_block_is_short_and_archive_can_be_undone(self):
        box = JS.split("function signedBox(r)")[1].split("\n}")[0]
        shown = box.split("return el(\"div\", { class: \"signed-box\" },")[1]
        self.assertNotIn("紀錄雜湊", shown)  # inside 詳細資訊, not in view
        self.assertIn('el("summary", {}, "詳細資訊")', box)
        self.assertIn("已確認的紀錄不能修改，如需更正請新增補充紀錄。", box)
        export = (REPO / "web" / "export.js").read_text(encoding="utf-8")
        self.assertNotIn("匯出（不含逐字稿", export)
        self.assertIn("/unarchive`", export)
        self.assertIn('confirm("取消歸檔？', export)

    def test_06_regenerate_is_a_link_and_previous_versions_are_read_only(self):
        templates_js = (REPO / "web" / "templates.js").read_text(encoding="utf-8")
        self.assertIn('class: "link"', templates_js)
        self.assertNotIn("用此模板重新產生", templates_js)
        self.assertIn("先前版本可以在「查看來源查核明細」裡查看", HTML)
        self.assertRegex(HTML, r'name="understood" required')  # the round-1 guard stays
        versions = JS.split("async function loadVersions(")[1].split("\n}")[0]
        self.assertIn("/versions`", versions)
        self.assertNotIn("post(", versions)  # read only: no restore
        self.assertNotIn("還原", versions)

    def test_05_rows_are_read_only_until_edited(self):
        row = JS.split("function sentenceRow(")[1].split("\n}")[0]
        self.assertIn('contenteditable: editing ? EDITABLE : "false"', row)  # read-only unless this one is being edited
        self.assertIn("修改內容", row)
        self.assertIn('"aria-label": "修改這一句"', row)  # the pen has words for screen readers
        self.assertIn("不代表臨床判斷正確", JS)
        self.assertIn('if (e.key === "Escape")', row)
        self.assertIn("function humanLine(s)", JS)  # what the therapist did is apart from the AI tag
        for words in ("已由您保留", "已修改，待重新查核", "已確認說話者"):
            self.assertIn(words, JS.split("function humanLine(s)")[1].split("\n}")[0], words)
        tag = JS.split("function aiTag(s)")[1].split("\n}")[0]
        self.assertNotIn("confirmed", tag)  # the AI tag never says what the therapist did
        self.assertIn("el(\"span\", { \"aria-hidden\": \"true\" }, `${t.mark} `), t.name", JS)  # a word, not only a colour


class DemoWalkthroughTest(ServerCase, unittest.TestCase):
    """6.1: UX-1, UX-I3, UX-I9. The README demo, start to finish, in demo mode."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = dict(os.environ, HAVEN_DATA_DIR=str(config.DATA_DIR), HAVEN_LLM="demo")
        # A database in which S04 is already signed, as the reviewer found on the laptop.
        cls.call("/api/sessions/C002-S05/open", {})
        store.audit("before_reset", "x")
        os.rename(config.DB_FILE, config.DATA_DIR / "haven.db")
        cls.old_db = config.DB_FILE
        config.DB_FILE = config.DATA_DIR / "haven.db"
        cls.run_reset = staticmethod(lambda *args: subprocess.run([sys.executable, str(REPO / "scripts" / "reset_demo.py"), *args], env=env, capture_output=True, text=True))
        cls.out = cls.run_reset()

    @classmethod
    def tearDownClass(cls):
        config.DB_FILE = cls.old_db
        super().tearDownClass()

    def test_1_reset_leaves_every_session_drafted_and_unsigned(self):
        self.assertEqual(self.out.returncode, 0, self.out.stderr)
        self.assertEqual(len(list(config.DATA_DIR.glob("haven.db-backup-*"))), 1)  # the old database is kept, not deleted
        for sid in ("C001-S03", "C001-S04", "C002-S05"):
            self.assertIsNotNone(store.get_result(sid))
            self.assertIsNone(store.get_signature(sid))
        self.assertTrue(store.verify_audit()["ok"])

    def test_2_brief_has_no_alerts_by_default_and_five_with_the_clinical_aids(self):
        _, brief = self.call("/api/clients/C001/brief")
        self.assertIsNone(brief["outcome"])  # HAVEN_CLINICAL_AIDS is off by default
        saved, config.CLINICAL_AIDS = config.CLINICAL_AIDS, True
        try:
            self.assertEqual(len(self.call("/api/clients/C001/brief")[1]["outcome"]["alerts"]), 5)
        finally:
            config.CLINICAL_AIDS = saved
        self.assertEqual([m["signed"] for m in brief["sessions_meta"]], [False, False])
        self.assertTrue(all(m["simulated"] and m["processed"] for m in brief["sessions_meta"]))

    def test_3_demo_mode_has_one_red_sentence_and_says_it_was_planted(self):
        _, r = self.call("/api/sessions/C001-S04/open", {})
        red = [s for s in r["note"]["sections"]["P"] if s["status"] == "unsupported"]
        self.assertEqual([s["text"] for s in red], ["安排下週五提前會談。"])
        self.assertIn("下週", red[0]["reason"])
        self.assertTrue(any("示範用" in w for w in r["warnings"]))
        self.assertEqual(r["client_alias"], "小安（化名）")
        self.assertEqual(r["therapist"], "王心理師")

    def test_4_fix_verify_sign(self):
        r, note = self.draft("C001-S04")
        status, body = self.call("/api/sessions/C001-S04/sign", {"signed_by": "王心理師", "note": note})
        self.assertEqual(status, 409)  # blocked while the red sentence stands
        self.assertIn("message_zh", body)
        for s in note["sections"]["P"]:
            if s["text"] == "安排下週五提前會談。":
                s["text"] = "下次會談提前到這週五。"
        _, v = self.call("/api/sessions/C001-S04/verify", note)
        self.assertEqual(v["verification"]["unsupported"], 0)
        note["sections"]["S"].append({"text": "個案表示與母親關係良好，最近常一起出遊。", "evidence": []})  # 示範：插入捏造句
        self.assertEqual(self.call("/api/sessions/C001-S04/sign", {"signed_by": "王心理師", "note": note})[0], 409)
        note["sections"]["S"].pop()
        self.assertEqual(self.call("/api/sessions/C001-S04/sign", {"signed_by": "王心理師", "note": note})[0], 200)
        _, signed = self.call("/api/sessions/C001-S04")
        self.assertTrue(signed["signed"])
        self.assertIn("下次會談提前到這週五。", [s["text"] for s in signed["note"]["sections"]["P"]])

    def test_5_reset_again_unsigns_and_no_example_flag_works(self):
        out = self.run_reset("--no-example")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(len(list(config.DATA_DIR.glob("haven.db-backup-*[0-9]"))), 2)  # both backups kept, even within one second
        self.assertIsNone(store.get_signature("C001-S04"))
        self.assertEqual(store.get_result("C001-S04")["verification"]["unsupported"], 0)

    def test_6_reset_refuses_real_sessions(self):
        with IsolatedData() as data:
            data.add_session("C001-S09", [("client", "最近睡不好。")])
            path = config.SESSIONS_DIR / "C001-S09.json"
            path.write_text(json.dumps(dict(json.loads(path.read_text(encoding="utf-8")), simulated=False), ensure_ascii=False), encoding="utf-8")
            store.audit("x", "y")
            env = dict(os.environ, HAVEN_DATA_DIR=str(config.DATA_DIR), HAVEN_LLM="demo")
            out = subprocess.run([sys.executable, str(REPO / "scripts" / "reset_demo.py")], env=env, capture_output=True, text=True)
            self.assertEqual(out.returncode, 1)
            self.assertIn("C001-S09.json", out.stderr)


class ResetBackupNameTest(unittest.TestCase):
    """Ticket 16: two resets in the same second (even the same microsecond) keep both backups."""

    def test_backup_names_never_collide(self):
        import importlib.util
        from datetime import datetime
        from unittest import mock
        spec = importlib.util.spec_from_file_location("reset_demo", REPO / "scripts" / "reset_demo.py")
        reset_demo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reset_demo)
        frozen = mock.Mock(wraps=datetime)
        frozen.now.return_value = datetime(2026, 11, 27, 9, 0, 0, 123456)
        with IsolatedData(), mock.patch.object(reset_demo, "datetime", frozen):
            db = config.DATA_DIR / "haven.db"
            names = []
            for _ in range(3):
                db.write_text("x", encoding="utf-8")
                backup = reset_demo.backup_name(db)
                self.assertFalse(backup.exists())
                db.rename(backup)
                names.append(backup.name)
            self.assertEqual(len(set(names)), 3)
            self.assertEqual(len(list(config.DATA_DIR.glob("haven.db-backup-*"))), 3)


class Feedback3SourceTest(unittest.TestCase):
    """Developer feedback 2026-11-29: basis optional, 評估與概念化 optional, the confirm button explains."""

    def test_basis_for_a_kept_sentence_is_optional(self):
        keep = JS.split("function keep(s) {")[1].split("\nfunction ")[0]
        self.assertIn("可不填", keep)
        self.assertIn("}, true);", keep)  # askReason(..., optional)
        ask = JS.split("function askReason(")[1].split("\nfunction ")[0]
        self.assertIn("form.reason.required = !optional;", ask)
        dismiss = JS.split("function dismissCue(u) {")[1].split("\n}")[0]
        self.assertNotIn("true);", dismiss)  # a risk cue left out still needs a reason

    def test_optional_field_shows_it_may_stay_empty(self):
        tpl = (REPO / "web" / "templates.js").read_text(encoding="utf-8")
        self.assertIn("f.optional", tpl)
        self.assertIn("（可留空）", tpl)
        self.assertIn("f.optional && !session.signed && isPlaceholder(s.text)", JS)

    def test_confirm_button_says_what_is_missing(self):
        todo = JS.split("function signTodo() {")[1].split("\n}")[0]
        for word in ("正在重新查核", "紀錄是空的", "我已依目前逐字稿核對", "還沒重新查核", "需優先核對", "風險線索", "PLACEHOLDER"):
            self.assertIn(word, todo, word)
        self.assertIn("return signTodo().length > 0;", JS)
        self.assertIn("確認紀錄前還要完成 ${todo.length} 項", JS)
        btn = JS.split("function setSignButton(btn) {")[1].split("\n}")[0]
        self.assertIn('setAttribute("aria-disabled", "true")', btn)
        self.assertIn("btn.disabled = false;", btn)  # still focusable: a click explains
        self.assertNotIn("signBtn.disabled = blocked", JS)
        self.assertIn('button.primary[aria-disabled="true"]', CSS)


if __name__ == "__main__":
    unittest.main()
