"""The therapist UI and the demo reset (backlog batch 6 of the 2026-11-12 review).

The page itself was exercised in a browser against a running server; what can be
checked without one is checked here: colour contrast, the things the review
found in the source, and the README demo walked through the API.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import IsolatedData, ServerCase

from haven import config, store, templates  # noqa: E402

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
    """6.7: UX-19, rewritten for Design A ticket 01 (DESIGN.md §10.1) and ticket 15 (§10.2). Every
    text colour on every background it is used on, 4.5:1 or better, in the light theme and in the
    two dark palettes: the dark interface (desk, header, drawer, margin) and the light paper."""

    TOKENS = {"desk", "paper", "ink", "muted", "line", "evidence", "attention", "attention-bg",
              "verified", "error", "error-bg", "brand"}
    PAIRS = [("ink", "paper"), ("ink", "desk"), ("muted", "paper"), ("muted", "desk"),
             ("evidence", "paper"), ("evidence", "desk"), ("evidence", "attention-bg"),
             ("attention", "paper"), ("attention", "desk"), ("attention", "attention-bg"),
             ("ink", "attention-bg"), ("muted", "attention-bg"),
             ("verified", "paper"), ("verified", "desk"),
             ("error", "paper"), ("error", "desk"), ("error", "error-bg"), ("ink", "error-bg"), ("muted", "error-bg"),
             ("paper", "ink"),  # the primary button: solid ink
             ("brand", "paper")]

    DARK = ':root:not([data-theme="light"]) {'
    PAPER = ':root:not([data-theme="light"]) .paper {'

    @staticmethod
    def themes():
        light = CSS.split(":root {", 1)[1].split("\n}", 1)[0]
        dark = CSS.split(ContrastTest.DARK, 1)[1].split("}", 1)[0]
        paper = CSS.split(ContrastTest.PAPER, 1)[1].split("}", 1)[0]
        return {"light": palette(light), "dark interface": palette(dark), "dark: light paper": palette(paper)}

    def test_light_and_dark(self):
        for name, colours in self.themes().items():
            self.assertEqual(set(colours), self.TOKENS, name)
            for fg, bg in self.PAIRS:
                ratio = contrast(colours[fg], colours[bg])
                self.assertGreaterEqual(ratio, 4.5, f"{name}: --{fg} on --{bg} is {ratio:.2f}")

    def test_light_values_are_the_design(self):
        light = self.themes()["light"]
        self.assertEqual({k: v.upper() for k, v in light.items()}, {
            "desk": "#E6E8EB", "paper": "#FFFFFF", "ink": "#1E2630", "muted": "#4F5966", "line": "#C7CCD2",
            "evidence": "#2A5599", "attention": "#8A4B00", "attention-bg": "#FFF4E0", "verified": "#2E6B4F",
            "error": "#A3211A", "error-bg": "#FBE5E3", "brand": "#25605B"})

    def test_the_margin_on_the_desk_uses_the_dark_interface(self):
        # From the mid width the margin sits on the desk: it takes the interface palette back.
        for sel in (':root:not([data-theme="light"]) .paper .margin {', ':root[data-theme="dark"] .paper .margin {'):
            margin = CSS.split(sel, 1)[1].split("}", 1)[0]
            self.assertEqual(palette(margin), self.themes()["dark interface"], sel)
            self.assertIn("color: var(--ink);", margin)  # the inherited colour is the paper's, set it again

    def test_forced_dark_blocks_match_the_media_query_blocks(self):
        # The dark palette is written twice (media query and :root[data-theme="dark"]); no drift.
        def decls(sel):
            body = CSS.split(sel + " {", 1)[1].split("}", 1)[0]
            body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
            return [d.strip() for d in body.split(";") if d.strip()]
        for media, forced in ((self.DARK[:-2], ':root[data-theme="dark"]'),
                              (self.PAPER[:-2], ':root[data-theme="dark"] .paper'),
                              (':root:not([data-theme="light"]) .paper .margin', ':root[data-theme="dark"] .paper .margin')):
            self.assertEqual(decls(media), decls(forced), forced)
            self.assertGreater(len(decls(forced)), 5)

    def test_borders_are_visible(self):
        # The card border was 1.32:1 on white and vanished on a projector. DESIGN.md sets --line to
        # #C7CCD2 (1.62:1 on the paper); the floor stays well above the old 1.32.
        light = self.themes()["light"]
        self.assertGreaterEqual(contrast(light["line"], light["paper"]), 1.6)


class TokenTest(unittest.TestCase):
    """Design A ticket 01: every colour, type size and space in the stylesheet is a token."""

    RULES = CSS.split("* { box-sizing: border-box; }", 1)[1]
    # html sets the scalable root; the chart labels are SVG user units of the clinical aids (off by default).
    ALLOWED_SIZES = {"clamp(15px, 0.55vw + 9px, 19px)"}
    SVG_SIZES = {"9px", "10px"}

    def test_type_sizes_are_the_four_tokens(self):
        for name, size in (("title", "1.75rem"), ("section", "1.25rem"), ("body", "1.125rem")):
            self.assertIn(f"--fs-{name}: {size};", CSS)
        self.assertIn("--fs-ui: max(14px, .875rem);", CSS)  # never below 14 px on the 15 px root
        sizes = set()
        for selector, block in re.findall(r"([^{}]+)\{([^{}]*)\}", self.RULES):
            for size in re.findall(r"(?<![\w-])font-size:\s*([^;}]+)", block):
                if selector.strip().startswith("svg ") and size.strip() in self.SVG_SIZES:
                    continue
                sizes.add(size.strip())
        self.assertEqual(sizes - self.ALLOWED_SIZES, {"var(--fs-title)", "var(--fs-section)", "var(--fs-body)", "var(--fs-ui)"})
        # UA defaults for headings and <small> would add sizes of their own.
        self.assertIn("h1, h2, h3, h4, h5, h6 { font-size: var(--fs-ui); }", CSS)
        self.assertRegex(CSS, r"\nsmall \{[^}]*font-size: var\(--fs-ui\)")

    def test_no_colour_outside_the_tokens(self):
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,6}\b|rgba?\(", self.RULES), [])
        for old in ("--bg", "--panel", "--accent", "--good", "--warn", "--bad", "--hl", "--success", "--card"):
            self.assertNotIn(f"var({old}", self.RULES, old)
        self.assertNotRegex(self.RULES, r"var\(--[a-z]+-soft\)")

    def test_spacing_is_the_scale(self):
        steps = [".25rem", ".5rem", ".75rem", "1rem", "1.5rem", "2rem", "3rem", "4rem"]
        for n, step in enumerate(steps, 1):
            self.assertIn(f"--space-{n}: {step};", CSS)
        # Design A ticket 05 adds the paper's own spacing tokens (DESIGN.md §3, §5.3, §5.4); a calc()
        # may only combine tokens.
        tokens = r"var\(--(?:space-[1-8]|paper-pad|margin-w|margin-gap|gap-sentence|gap-section)\)"
        for prop, value in re.findall(r"(?<![\w-])((?:padding|margin)(?:-[a-z]+)?|gap|row-gap|column-gap):\s*([^;}]+)", self.RULES):
            rest = re.sub(tokens + r"|\b0\b|1px|auto", "", value)
            rest = re.sub(r"calc\(|[()*+]|-1\b|\s", "", rest)
            self.assertEqual(rest, "", f"{prop}: {value}")

    def test_buttons_and_radii(self):
        self.assertIn("--btn-h: 2.25rem;", CSS)
        self.assertIn("--btn-h-lg: 2.75rem;", CSS)
        self.assertIn("--radius: 4px;", CSS)
        self.assertIn("--radius-paper: 2px;", CSS)
        radii = {r.strip() for r in re.findall(r"border-radius:\s*([^;}]+)", self.RULES)}
        self.assertLessEqual(radii, {"var(--radius)", "var(--radius-paper)", "50%", "0"})
        self.assertRegex(CSS, r"\nbutton \{[^}]*min-height: var\(--btn-h\)")
        self.assertRegex(CSS, r"\.verify-bar \.actions button[^{]*\{ min-height: var\(--btn-h-lg\)")

    def test_brand_colour_only_on_the_wordmark(self):
        users = [s.strip() for s, b in re.findall(r"([^{}]+)\{([^{}]*)\}", self.RULES) if "var(--brand)" in b]
        self.assertEqual(users, [".brand"])
        self.assertIn("button.primary { background: var(--ink);", CSS)  # the primary button is solid ink

    def test_header_logo_is_inline_svg_named_once(self):
        # 2026-12-03 LOGO: the inline svg takes --brand through currentColor (an <img> would not), and
        # its aria-label is the brand's only name, so a screen reader says 「Haven 心港」 once.
        brand = HTML.split('<div class="brand">', 1)[1].split("</div>", 1)[0]
        self.assertTrue(brand.startswith("<svg "), brand[:40])
        self.assertIn('role="img"', brand)
        self.assertIn('aria-label="Haven 心港"', brand)
        self.assertIn("<title>Haven 心港</title>", brand)
        self.assertNotIn("<img", brand)
        self.assertEqual(brand.count("Haven 心港"), 2)  # aria-label and title, no hidden copy beside them
        self.assertIn('stroke="currentColor"', brand)
        self.assertNotIn('fill="#', brand + HTML.split('<div class="brand">', 1)[1].split("</svg>", 1)[0])  # no fixed colour
        logo = (REPO / "web" / "brand" / "haven-logo.svg").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r' d="([^"]*)"', brand), re.findall(r' d="([^"]*)"', logo))  # same paths as the file
        self.assertIn(".brand svg { height: 1em; width: auto; display: block; }", CSS)
        self.assertRegex(CSS, r"\.brand \{[^}]*font-size: var\(--fs-section\);[^}]*color: var\(--brand\);")
        self.assertNotIn(".brand .zh", CSS)

    def test_brand_contrast_is_on_the_header_background(self):
        # ContrastTest checks --brand on --paper in every palette; that is the header's background.
        self.assertRegex(CSS, r"\.topbar \{[^}]*background: var\(--paper\);")
        self.assertIn(("brand", "paper"), ContrastTest.PAIRS)

    def test_fonts_are_served_by_haven(self):
        faces = re.findall(r"@font-face \{([^}]*)\}", CSS)
        self.assertEqual(len(faces), 2)
        for face, weight in zip(faces, ("500", "700")):
            self.assertIn(f"font-weight: {weight}", face)
            self.assertIn(f'url("fonts/haven-serif-{weight}.woff2")', face)  # relative: from 'self'
            self.assertIn("font-display: swap", face)
            self.assertTrue((REPO / "web" / "fonts" / f"haven-serif-{weight}.woff2").is_file())
        self.assertNotRegex(CSS + HTML, r"https?://")  # nothing from another origin
        self.assertIn("SIL OPEN FONT LICENSE", (REPO / "web" / "fonts" / "OFL.txt").read_text(encoding="utf-8"))
        self.assertTrue((REPO / "scripts" / "make_serif_subset.py").is_file())
        self.assertIn('--font-serif: "Haven Serif"', CSS)
        self.assertIn('--font-sans: "Microsoft JhengHei", "PingFang TC", "Noto Sans TC", system-ui, sans-serif;', CSS)
        self.assertRegex(CSS, r"\.sentence \.txt \{[^}]*font-family: var\(--font-serif\)[^}]*font-size: var\(--fs-body\)")

    def test_numbers_are_tabular(self):
        self.assertRegex(CSS, r"html \{[^}]*font-variant-numeric: tabular-nums")


class FontServingTest(ServerCase, unittest.TestCase):
    """Design A ticket 01: the 明體 subset comes from Haven itself, typed so nosniff lets it load."""

    def test_woff2_is_served_as_a_font_under_the_strict_policy(self):
        import urllib.request
        with urllib.request.urlopen(self.base + "/fonts/haven-serif-500.woff2") as r:
            self.assertEqual(r.headers["Content-Type"], "font/woff2")
            self.assertTrue(r.headers["Content-Security-Policy"].startswith("default-src 'self';"))
            self.assertEqual(r.read(4), b"wOF2")
        with urllib.request.urlopen(self.base + "/style.css") as r:
            self.assertEqual(r.headers["Content-Type"], "text/css; charset=utf-8")


class SourceTest(unittest.TestCase):
    """What the front-end review found by reading the source."""

    def test_no_native_prompt_and_a_signing_dialog(self):  # UX-16
        self.assertNotRegex(JS, r"(?<![A-Za-z_.])prompt\(")
        # Design A ticket 11: the sign-off is the end of the paper, not a dialog; the statement
        # must still be ticked (checked in sign(), since the button explains while blocked).
        self.assertNotIn('id="sign-dialog"', HTML)
        area = JS.split("function signArea() {")[1].split("\n}")[0]
        self.assertIn("我已逐句核對這份紀錄與逐字稿，內容由我負責。", area)
        self.assertIn('el("input", { type: "checkbox", name: "checked" })', area)
        sign = JS.split("async function sign() {")[1].split("\n}")[0]
        self.assertIn("if (!form.checked.checked)", sign)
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
        # lang="en" on 「Haven」 went with the text wordmark: the header logo is now one svg named by aria-label.
        self.assertNotIn("scrollIntoView({ block: \"center\", behavior: \"smooth\" });\n  });\n}", JS.split("function focusNextBlocking")[0])

    def test_layout_keeps_two_columns_on_a_zoomed_projector(self):  # UX-18
        # 1280 px at 150% zoom is 853 CSS px. Rewritten for Design A ticket 04: the transcript is
        # no longer a column that could squeeze the note there. The note keeps the page's width
        # at every size, the transcript is a drawer over it, and only from 1440 px can it be
        # pinned as a second column beside the note.
        widths = [int(w) for w in re.findall(r"@media \(max-width: (\d+)px\)", CSS)]
        self.assertEqual(sorted(widths), [1100])
        self.assertIn(".workspace { display: grid; grid-template-columns: minmax(0, 1fr);", CSS)
        self.assertNotRegex(CSS.split("@media (max-width: 1100px)")[1].split("@media")[0], r"\.workspace")
        self.assertIn("body.page-session.drawer-pinned.drawer-open .layout { grid-template-columns: minmax(0, 1fr) 480px; }",
                      CSS.split("@media (min-width: 1440px) {")[1])
        self.assertRegex(CSS, r"\.risk-panel \{[^}]*max-height: 45vh")  # UX-21

    def test_wording(self):  # UX-22, UX-17, SEC-I8
        for old in ("確認無誤", "加入測試句", "用字與引用段落相符", "無法評估評估品質", "所有資料皆為模擬會談", "rule-based demo`"):
            self.assertNotIn(old, JS + HTML, old)
        # Design A ticket 06: 跳到下一句待處理 became the status line's 下一處.
        # Design A ticket 07: the actions are 修改、保留此句、刪除 (DESIGN.md §6.2).
        for new in ('"保留此句"', '"修改"', "示範：插入捏造句", "載入逐字稿", "真實個案資料", '"下一處 "', "＋ 新增句子", "刪除這一句"):
            self.assertIn(new, JS + HTML, new)


class UxRound1SourceTest(unittest.TestCase):
    """UX round 1 (2026-11-29 developer feedback): plain wording and the review-page layout."""

    def test_01_citations_sit_below_a_full_width_sentence(self):
        self.assertNotIn(".sentence .side", CSS)  # the column that squeezed the sentence
        # Design A ticket 05: the citations are in the margin beside the paper (below the sentence
        # under 1100 px); they still wrap rather than squeeze the sentence.
        self.assertRegex(CSS, r"\.margin \.pass-line \{[^}]*flex-wrap: wrap")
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
        # Design A ticket 09: said once as a note at the top of the paper's margin (not a banner),
        # which still offers keeping those sentences in one step.
        self.assertIn('id: "speaker-note"', JS)
        self.assertNotIn("speaker-banner", JS)
        self.assertIn("/keep-speaker-guessed`", JS)
        self.assertIn("一次保留這", JS)
        self.assertNotIn("已由您確認保留。原因：", JS)  # the long text on every kept sentence

    def test_03_header_says_local_processing_and_details_open_on_click(self):
        self.assertNotIn("目前引擎：", JS)
        self.assertNotIn('class: `pill ${s.refused_connections', JS)  # no longer a pill in the header
        self.assertIn('el("details", { class: `sysinfo', JS)
        self.assertIn("本機處理 ✓", JS)
        sysinfo = JS.split("function renderSysInfo()")[1].split("\nfunction ")[0]
        for shown in ("模型端點", "轉寫端點", "已拒絕的非本機連線", "engineName(s.engine)"):
            self.assertIn(shown, sysinfo, shown)  # still reachable (AC-12: the model name)
        # Design A ticket 03: the session's engine and timings moved to the 更多 menu.
        info = JS.split("function renderSessionInfo()")[1].split("\nfunction ")[0]
        for shown in ("engineName(session.engine)", "timings_ms"):
            self.assertIn(shown, info, shown)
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
        panel = review.split("const notePanel = ")[1].split("const head = ")[0]
        # Design A ticket 11: the paper's one primary is 確認並簽核, in the sign-off block at its end.
        self.assertEqual(panel.count('class: "primary"'), 0)
        self.assertIn("locked ? signedBox(r) : signArea(),", panel)
        self.assertEqual(JS.split("function signArea() {")[1].split("\n}")[0].count('class: "primary"'), 1)
        # Design A ticket 09: the transcript drawer is its own block; its one primary is 全部確認.
        drawer = review.split("const transcriptSpec = ")[1].split("const notePanel = ")[0]
        self.assertEqual(drawer.count('class: "primary"'), 1)

    def test_04b_delete_audio_entries_beside_player_and_in_more_menu(self):
        # ticket 04: three entries (status label, player, 更多), one delete function and one confirm
        audio = (REPO / "web" / "audio.js").read_text(encoding="utf-8")
        play = (REPO / "web" / "playback.js").read_text(encoding="utf-8")
        self.assertEqual(audio.count("confirm("), 1)
        self.assertIn("刪除原始錄音？刪除後無法復原，也無法再回聽；逐字稿與草稿仍會保留。", audio)
        self.assertIn("function audioDeleteButton(", audio)
        self.assertIn("onclick: () => deleteAudio(btn)", audio)
        self.assertIn('id: "audio-delete-btn"', audio)           # the status label's own button stays
        self.assertIn('id: "player-audio-delete"', play)         # beside the player
        self.assertIn('id: "more-audio-delete"', audio)          # in the 更多 menu
        sync = audio.split("function syncMoreAudio(")[1].split("\n}")[0]
        self.assertIn('r.audio_status !== "available"', sync)    # only while available
        self.assertIn("syncMoreAudio(r)", audio.split("function decorateAudio(")[1].split("\nasync function")[0])
        # a delete redraws the label, the player and the menu from the new status
        after = audio.split("async function deleteAudio(")[1]
        self.assertIn("decorateAudio(session)", after)
        self.assertIn("decoratePlayback(session)", after)
        self.assertIn('if (r.audio_status === "available") bar.append(audioDeleteButton', play)
        self.assertNotIn("innerHTML", audio + play)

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
        # Design A ticket 06: the four-line first-visit box is gone; the status line says what is
        # left and where (下一處), and each margin note says what to do with its sentence.
        self.assertNotIn("第一次審閱紀錄草稿？", JS)
        self.assertIn("需要您處理", JS)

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
        # Design A ticket 03: the four-step bar is gone (it ticked itself and showed false progress).
        self.assertNotIn("stepper", HTML + JS + CSS)
        self.assertNotIn("setStep", JS)
        head = JS.split("function renderSession(")[1].split("\nfunction ")[0].split('const head = el("div", { class: "session-head" },')[1].split("  );")[0]
        self.assertNotIn("session_id", head)
        self.assertNotIn("engine", head)
        # The session's id, engine, regenerate-with-this-engine and restore are in the 更多 menu.
        info = JS.split("function renderSessionInfo()")[1].split("\nfunction ")[0]
        for kept in ("會談編號：${session.session_id}", "engineName(session.engine)", "用目前的引擎重新產生", "還原成 AI 原稿"):
            self.assertIn(kept, info, kept)

    def test_03_overview_and_priority(self):
        # Design A ticket 06: the three metrics, the bar and the exception box are gone; the status
        # line counts what is left, and the per-state counts stay in 更多 › 查核明細.
        for word in ("會談紀錄草稿", '"查核明細"', "有來源支持", "需要您處理"):
            self.assertIn(word, JS, word)
        for gone in ("草稿總計", "需要處理才能確認紀錄", "function renderOverview(", 'id: "priority-box"'):
            self.assertNotIn(gone, JS, gone)
        self.assertNotIn('class: "legend"', JS)  # the always-on legend
        self.assertNotIn(".legend", CSS)
        self.assertIn("return isDirty(s) || isBlocking(s);", JS)  # one definition for the metric, filter and box
        self.assertIn("signBlocked", JS)

    def test_04_all_vs_priority_filter(self):
        # Design A ticket 06: the 全部／需優先核對 filter is gone. The whole note is always shown
        # and 下一處 walks the places that need the therapist; every sentence is still sent.
        for gone in ("全部紀錄（${nAll}）", "需優先核對（${nPriority}）", "noteFilter", "function renderFilterBar(", "這一段沒有需要處理的句子"):
            self.assertNotIn(gone, JS, gone)
        self.assertNotIn(".filter-btn", CSS)
        payload = JS.split("function notePayload()")[1].split("\n}")[0]
        self.assertIn("for (const [key, items] of Object.entries(sentences))", payload)

    def test_07_semantic_colours_and_one_primary_per_block(self):
        # Design A ticket 01: the three semantic colours are now the DESIGN.md tokens that
        # ContrastTest checks in light and dark (--verified, --attention, --error).
        # Design A ticket 06 removed the metrics and the bar that used them; the tokens are used
        # by the margin: ✓ in --verified, a note's title in --attention.
        self.assertIn(".ai-tag.good { color: var(--verified); }", CSS)
        self.assertIn(".margin-note .note-title { font-weight: 700; color: var(--attention); }", CSS)
        self.assertNotIn(".metric", CSS)
        self.assertNotIn(".ratio-bar", CSS)
        self.assertNotRegex(CSS, r"\.signed \{[^}]*font-weight")  # no coloured bold status text
        self.assertNotRegex(CSS, r"\.metric-n \{[^}]*font-weight: [67]00")
        # Design A ticket 07 (DESIGN.md §6.2): 修改 is the solid-ink main action only on a rule verdict;
        # on a similarity verdict the three actions weigh the same.
        self.assertIn('class: rule ? "primary fix" : "fix"', JS)
        self.assertNotIn('class: "primary fix"', JS)
        panel = JS.split("const notePanel = ")[1].split("const head = ")[0]
        self.assertEqual(panel.count('class: "primary"'), 0)  # Design A ticket 11: 確認並簽核 is in signArea
        self.assertEqual(JS.split("function signArea() {")[1].split("\n}")[0].count('class: "primary"'), 1)

    def test_02_confirmed_block_is_short_and_archive_can_be_undone(self):
        box = JS.split("function signedBox(r)")[1].split("\n}")[0]
        # Design A ticket 12: the block is a section in a fixed order; the hashes stay in 詳細資訊.
        shown = box.split('return el("section", { class: "signed-box"')[1]
        self.assertNotIn("紀錄雜湊", shown)  # inside 詳細資訊, not in view
        self.assertIn('el("summary", {}, "詳細資訊")', box)
        self.assertIn("已簽核的紀錄不能修改，如需更正請新增補充紀錄。", box)
        export = (REPO / "web" / "export.js").read_text(encoding="utf-8")
        self.assertNotIn("匯出（不含逐字稿", export)
        self.assertIn("/unarchive`", export)
        self.assertIn('confirm("取消歸檔？', export)

    def test_06_regenerate_is_a_link_and_previous_versions_are_read_only(self):
        templates_js = (REPO / "web" / "templates.js").read_text(encoding="utf-8")
        self.assertIn('class: "link"', templates_js)
        self.assertNotIn("用此模板重新產生", templates_js)
        self.assertIn("先前版本可以在「更多 › 查核明細」裡查看", HTML)  # Design A ticket 03: the details are in 更多
        self.assertRegex(HTML, r'name="understood" required')  # the round-1 guard stays
        versions = JS.split("async function loadVersions(")[1].split("\n}")[0]
        self.assertIn("/versions`", versions)
        self.assertNotIn("post(", versions)  # read only: no restore
        self.assertNotIn("還原", versions)

    def test_05_rows_are_read_only_until_edited(self):
        # Design A ticket 05: a row is its words plus a margin cell; the actions are in the cell.
        row = JS.split("function sentenceRow(")[1].split("\n}")[0] + JS.split("function marginCell(")[1].split("\n}")[0]
        self.assertIn('contenteditable: editing ? EDITABLE : "false"', row)  # read-only unless this one is being edited
        self.assertIn('"修改"', row)  # Design A ticket 07: 修改內容 is 修改
        self.assertIn('"aria-label": "修改這一句"', row)  # the pen has words for screen readers
        self.assertIn("不代表臨床判斷正確", JS)
        self.assertIn('if (e.key === "Escape")', row)
        self.assertIn("function humanLine(s)", JS)  # what the therapist did is apart from the AI tag
        # Design A ticket 08: an edit not yet checked is 修改中，尚未查核; a checked one says 已修改.
        for words in ("已由您保留", "修改中，尚未查核", "已修改", "已確認說話者"):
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

    def test_2_brief_has_no_outcome_by_default_and_the_seeded_worsening_with_the_clinical_aids(self):
        _, brief = self.call("/api/clients/C001/brief")
        self.assertIsNone(brief["outcome"])  # HAVEN_CLINICAL_AIDS is off by default
        saved, config.CLINICAL_AIDS = config.CLINICAL_AIDS, True
        try:
            # Alerts come from the assessments table; the reset seeds C001 as the client who gets worse (ticket 10).
            alerts = self.call("/api/clients/C001/brief")[1]["outcome"]["alerts"]
            self.assertTrue(alerts)
            self.assertTrue(all(a["measure"] == "BSRS5" for a in alerts if "measure" in a))
        finally:
            config.CLINICAL_AIDS = saved
        self.assertEqual([m["signed"] for m in brief["sessions_meta"]], [False] * 6)  # S01-S06; this run's SOAP default signs no PIE3 seed note
        self.assertTrue(all(m["simulated"] and m["processed"] for m in brief["sessions_meta"]))

    def test_3_demo_mode_has_one_red_sentence_and_says_it_was_planted(self):
        _, r = self.call("/api/sessions/C001-S04/open", {})
        red = [s for s in r["note"]["sections"]["P"] if s["status"] == "unsupported"]
        self.assertEqual([s["text"] for s in red], ["安排下週五提前會談。"])
        self.assertIn("下週", red[0]["reason"])
        self.assertTrue(any("示範用" in w for w in r["warnings"]))
        self.assertEqual(r["client_alias"], "小安（化名）")
        self.assertEqual(r["therapist"], "王心理師")
        # ticket UX3-01: the planted sentence goes into a section of the template, never a made-up INTERACTION
        self.assertLessEqual(set(r["note"]["sections"]), set(templates.get(r["note"]["template"]).keys))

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

    def test_7_a_critical_check_gives_the_page_its_banner_text_with_the_contact(self):  # ticket 02
        from types import SimpleNamespace
        from unittest import mock
        from haven import health
        gone = lambda p: SimpleNamespace(total=100, free=2, used=98)
        health.reset()
        try:
            with mock.patch.object(health, "disk_usage", gone), mock.patch.object(config, "SUPPORT_CONTACT", "小張 0912-000-000"):
                _, h = self.call("/api/health")
        finally:
            health.reset()
        self.assertEqual(h["level"], "critical")
        self.assertEqual(h["support_contact"], "小張 0912-000-000")
        self.assertTrue([c["message_zh"] for c in h["checks"] if c["level"] == "critical"])
        # The page: a banner on every page, polled each minute, text only, and 系統狀態 on the admin page.
        self.assertIn('id="health-banner"', HTML)
        self.assertRegex(JS, r"HEALTH_EVERY_MS = 60000")
        self.assertIn("h.support_contact", JS)
        self.assertIn('el("h2", {}, "系統狀態")', JS)
        self.assertNotIn("innerHTML", JS[JS.index("health banner (ticket 02)"):JS.index("status & client list")])
        self.assertNotIn("style=", HTML[HTML.index("health-banner") - 40:HTML.index("health-banner") + 120])

    def test_status_list_follows_the_poll(self):
        # The admin list is redrawn from each banner poll, so the two never disagree.
        load = JS[JS.index("async function loadHealth"):JS.index("function watchHealth")]
        self.assertIn("renderChecks(h)", load)
        self.assertIn('id: "system-checks"', JS)
        self.assertIn('getElementById("system-checks")', JS)

    def test_signed_out_banner_never_lists_details(self):
        # The page signs out on every open; a health answer from just before that must not list checks.
        load = JS[JS.index("async function loadHealth"):JS.index("function watchHealth")]
        self.assertIn("me.login_required && !me.user", load)
        start = JS[JS.index("async function start()"):JS.index("function signedIn()")]
        self.assertLess(start.index('post("/api/logout"'), start.index("watchHealth()"))
        tail = JS[JS.index("function signedIn()"):JS.index("function boot()")]
        self.assertNotIn("watchHealth()", tail)  # not started in parallel with start()

    def test_status_page_values_are_in_chinese(self):
        import re
        source = (REPO / "haven" / "health.py").read_text(encoding="utf-8")
        keys = {k for d in re.findall(r"\{(\"[a-z_]+\":[^{}]*)\}", source) for k in re.findall(r'"([a-z_]+)":', d)}
        keys -= {"level", "message_zh", "value", "locked", "support_contact", "id"}
        labels = JS[JS.index("const VALUE_LABELS"):JS.index("function valueText")]
        for key in sorted(keys):
            self.assertRegex(labels, rf"\b{key}: ", key)
        section = JS[JS.index("function systemSection"):JS.index("status & client list")]
        self.assertNotIn("s.note", section)
        self.assertNotIn("`${k}: ${v}`", JS)

    def test_status_page_names_skipped_checks_in_chinese(self):
        from haven import health
        names = JS[JS.index("const SKIPPED_NAMES"):JS.index("function systemSection")]
        for check_id in health.SKIPPABLE:
            self.assertRegex(names, rf"\b{check_id}: ", check_id)
        section = JS[JS.index("function systemSection"):JS.index("status & client list")]
        self.assertIn("s.health_skipped", section)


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
        # Design A ticket 07: no dialog at all; the basis is an optional field folded in the
        # margin note (補充依據（選填）) of a sentence with no citation, read when 保留此句 is pressed.
        keep = JS.split('function keep(s, basis = "") {')[1].split("\nfunction ")[0]
        self.assertNotIn("askReason(", keep)
        self.assertIn('if (!(s.evidence || []).length && reason) keepReasons.set(s.key, reason);', keep)
        cell = JS.split("function marginCell(")[1].split("\n}")[0]
        self.assertIn('el("summary", {}, "補充依據（選填）")', cell)
        self.assertIn('onclick: () => keep(s, basis ? basis.querySelector("textarea").value : "")', cell)
        ask = JS.split("function askReason(")[1].split("\nfunction ")[0]
        self.assertIn("form.reason.required = !optional;", ask)
        dismiss = JS.split("function dismissCue(u) {")[1].split("\n}")[0]
        self.assertNotIn("true);", dismiss)  # a risk cue left out still needs a reason

    def test_one_open_template_means_no_select_but_regenerate_stays(self):
        tpl = (REPO / "web" / "templates.js").read_text(encoding="utf-8")
        one = tpl.split("if (list.length < 2) {")[1].split("return;")[0]
        self.assertNotIn("select", one.replace("no select", ""))
        self.assertIn('"紀錄草稿"', one)
        self.assertIn("regenerate(e.currentTarget, list.length ? list[0].id", one)

    def test_optional_field_shows_it_may_stay_empty(self):
        tpl = (REPO / "web" / "templates.js").read_text(encoding="utf-8")
        self.assertIn("f.optional", tpl)
        self.assertIn("（可留空）", tpl)
        self.assertIn("f.optional && !session.signed && isPlaceholder(s.text)", JS)

    def test_confirm_button_says_what_is_missing(self):
        todo = JS.split("function signTodo() {")[1].split("\n}")[0]
        # Design A ticket 06: the places to handle (sentences, placeholders, edits, the transcript
        # review, risk cues) are one count, said by the status line; the button names it and goes
        # to the first place. The reasons with no place (checking, an empty note) stay.
        for word in ("正在重新查核", "紀錄是空的", "pendingItems().length", "需要您處理", "goPending(1)"):
            self.assertIn(word, todo, word)
        items = JS.split("function pendingItems() {")[1].split("\n}")[0]
        for kind in ("openRiskCues()", 'session.review_status === "needs_review"', "needsPriority(s)", "needsAttestation(key)"):
            self.assertIn(kind, items, kind)
        self.assertIn("return signTodo().length > 0;", JS)
        # Design A ticket 11: the reason is said under 確認並簽核, pointing up to the first place.
        sign = JS.split("async function sign() {")[1].split("const by = ")[0]
        self.assertIn("renderSignArea(); // says why, under the button", sign)
        self.assertIn("goPending(1)", sign)
        why = JS.split("function renderSignArea() {")[1].split("\n}")[0]
        self.assertIn("第一處在上方", why)
        self.assertIn('"前往第一處"', why)
        btn = JS.split("function setSignButton(btn) {")[1].split("\n}")[0]
        self.assertIn('setAttribute("aria-disabled", "true")', btn)
        self.assertIn("btn.disabled = false;", btn)  # still focusable: a click explains
        self.assertNotIn("signBtn.disabled = blocked", JS)
        self.assertIn('button.primary[aria-disabled="true"]', CSS)


class DesignA03HeaderTest(unittest.TestCase):
    """Design A ticket 03: the session page's header and navigation (DESIGN.md §4.2, §5.1)."""

    HEAD = JS.split("function renderPageHead(r) {")[1].split("\n}")[0]

    def test_breadcrumb_goes_back_to_each_level(self):
        for part in ('navLink("個案", "?home=1", showHome)', "() => openClient(r.client_id)", '"aria-current": "page"',
                     'el("nav", { class: "crumbs", "aria-label": "目前位置" }'):
            self.assertIn(part, self.HEAD, part)
        link = JS.split("function navLink(")[1].split("\n}")[0]
        self.assertIn('el("a", { href', link)  # a real link: Enter follows it, a modifier-click opens a tab
        self.assertIn("if (leaveOk()) go();", link)  # unsaved edits still ask first
        self.assertIn('params.get("home") === "1"', JS)
        self.assertIn("function showHome()", JS)

    def test_more_menu_holds_the_low_frequency_tools(self):
        for part in ("templatePicker(r)", 'el("ul", { id: "check-detail-list" })', 'el("div", { id: "versions-box" })',
                     '"引擎與耗時"', 'id: "session-info"', '"aria-expanded": "false"', '"aria-controls": "more-panel"'):
            self.assertIn(part, self.HEAD, part)
        session = JS.split("function renderSession(")[1].split("\nfunction ")[0]
        self.assertNotIn("templatePicker(r)", session)  # not on the page any more
        self.assertNotIn("check-details", session)
        self.assertLess(session.index("renderPageHead(r);"), session.index("renderNote();"))  # the details exist before they are filled
        keys = JS.split("function moreOpen(open) {")[1].split("\nfunction ")[0]
        self.assertIn('e.key !== "Escape"', keys)
        self.assertIn('document.getElementById("more-btn").focus();', keys)  # Esc gives the focus back
        self.assertIn(".more-panel[hidden] { display: none; }", CSS)

    def test_case_tag_is_shape_and_words_not_red(self):
        tag = JS.split("function caseTag(r) {")[1].split("\n}")[0]
        self.assertIn('"真實個案資料"', tag)
        self.assertIn('"模擬會談"', tag)
        self.assertIn(".case-tag { font-weight: 700; padding: 1px var(--space-2); border-radius: var(--radius); border: 1px solid var(--ink); color: var(--ink); background: transparent;", CSS)
        self.assertIn(".case-tag.real { background: var(--ink); color: var(--paper); }", CSS)
        self.assertNotRegex(CSS, r"\.case-tag[^{]*\{[^}]*var\(--error")
        self.assertIn("caseTag(r)", self.HEAD)

    def test_no_sidebar_on_the_session_page(self):
        self.assertIn("body.page-session .sidebar { display: none; }", CSS)
        page = JS.split("function setPage(kind) {")[1].split("\n}")[0]
        self.assertIn('document.body.classList.toggle("page-session", kind === "session")', page)
        for caller in ("async function openClient(", "async function openAdmin(", "function showLogin(", "function showHome()"):
            body = JS.split(caller)[1].split("\nfunction ")[0]
            self.assertIn("setPage(", body, caller)
        session = JS.split("function renderSession(")[1].split("\nfunction ")[0]
        self.assertIn('setPage("session");', session)
        self.assertNotIn("回個案", session)  # the breadcrumb replaces the back button

    def test_transcript_button(self):
        # Design A ticket 04: the button opens and closes the transcript drawer.
        self.assertIn('id: "transcript-btn", "data-drawer-kind": "transcript", "aria-controls": "drawer", "aria-expanded": String(drawerOpen)', self.HEAD)
        self.assertIn('onclick: (e) => toggleDrawer("transcript", e.currentTarget)', self.HEAD)  # closes it when showing, else shows the transcript and opens
        self.assertIn('el("section", { class: `drawer ${spec.className || ""}`.trim(), id: "drawer"', JS)
        self.assertIn('kind: "transcript", className: "transcript"', JS)


class DesignA04DrawerTest(unittest.TestCase):
    """Design A ticket 04: the transcript drawer (DESIGN.md §5.2)."""

    SESSION = JS.split("function renderSession(")[1].split("\nfunction ")[0]

    def test_numbers_open_the_drawer_at_their_lines(self):
        show = JS.split("function showSegments(ids, trigger) {")[1].split("\n}")[0]
        self.assertIn("openDrawer(trigger, !!trigger);", show)
        self.assertIn("highlight(ids);", show)
        peek = JS.split("function citationPeek(")[1].split("\n}")[0]
        self.assertIn("showSegments(ids, btn);", peek)
        # every #number button opens the drawer, not only marks a hidden line
        self.assertNotRegex(JS, r'class: "ev", onclick: \(\) => highlight\(')
        self.assertIn("if (focusSeg) showSegments([focusSeg], null);", self.SESSION)

    def test_esc_and_close_give_the_focus_back(self):
        # ticket 17: closeDrawer(returnFocus = true); only a click outside passes false
        close = JS.split("function closeDrawer(returnFocus = true) {")[1].split("\n}")[0]
        self.assertIn("drawerTrigger && drawerTrigger.isConnected ? drawerTrigger : drawerHome()", close)
        self.assertIn("back.focus(", close)
        esc = JS.split("document.addEventListener(\"keydown\", (e) => {\n  if (e.key !== \"Escape\" || e.defaultPrevented || !drawerOpen")[1].split("\n});")[0]
        self.assertIn("closeDrawer();", esc)
        self.assertIn('document.querySelector("dialog[open]")', esc.split("\n")[0] + JS.split('e.defaultPrevented || !drawerOpen')[1].split("\n")[0])  # a dialog's Esc is its own
        more = JS.split("function moreOpen(open) {")[1].split("\nfunction ")[0]
        self.assertIn("e.preventDefault(); // handled", more)  # Esc in 更多 does not also close the drawer
        # Design A ticket 16: the icon-only ✕ says the same to the eye (title) and the screen reader.
        self.assertIn('closeLabel: "關閉逐字稿（Esc）"', self.SESSION)
        self.assertIn('class: "drawer-close", "aria-label": spec.closeLabel, title: spec.closeLabel, "aria-keyshortcuts": "Escape"', JS)
        # Esc while editing a sentence or a transcript line is theirs (they prevent the default)
        edit = (REPO / "web" / "transcript_edit.js").read_text(encoding="utf-8")
        self.assertIn('if (e.key === "Escape") { e.preventDefault(); put(said, kept); }', edit)

    def test_pinning_only_from_1440_and_kept_for_the_tab(self):
        self.assertIn('const PIN_WIDTH = matchMedia("(min-width: 1440px)");', JS)
        self.assertIn('sessionStorage.getItem("haven.drawerPinned") === "1"', JS)
        self.assertIn('try { sessionStorage.setItem("haven.drawerPinned"', JS)
        self.assertIn(".drawer-pin { display: none; }", CSS)
        wide = CSS.split("@media (min-width: 1440px) {")[1].split("\n}")[0]
        self.assertIn(".drawer-pin { display: inline-flex;", wide)
        self.assertIn("body.page-session.drawer-pinned.drawer-open .layout { grid-template-columns: minmax(0, 1fr) 480px; }", wide)
        self.assertIn("position: sticky", wide)  # a column beside the note, not over it
        self.assertIn('"aria-pressed": String(drawerPinned)', JS.split("function drawerParts(")[1].split("\n}")[0])

    def test_drawer_size_motion_and_hiding(self):
        drawer = CSS.split(".drawer {")[1].split("}")[0]
        self.assertIn("width: min(480px, 100vw);", drawer)
        self.assertIn("visibility: hidden;", drawer)  # closed: out of the tab order and the reading order
        self.assertIn("transition: transform 200ms ease", drawer)
        reduced = CSS.split("@media (prefers-reduced-motion: reduce) {\n  .drawer")[1].split("}")[0]
        self.assertIn("transition: none;", reduced)
        self.assertIn('matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"', JS)
        self.assertNotIn(".transcript { position: sticky", CSS)  # no longer a column of the workspace

    def test_drawer_lives_beside_main_and_leaves_with_the_page(self):
        self.assertIn('main.replaceChildren(head, warnings || "", el("div", { class: "workspace" }, notePanel));', self.SESSION)
        self.assertIn("main.after(transcript);", self.SESSION)
        self.assertIn("const transcriptSpec = {", self.SESSION)
        self.assertIn("const transcript = buildDrawer(transcriptSpec);", self.SESSION)
        page = JS.split("function setPage(kind) {")[1].split("\n}")[0]
        self.assertIn("drawer.remove();", page)
        self.assertIn('document.body.classList.remove("drawer-open");', page)
        audio = (REPO / "web" / "audio.js").read_text(encoding="utf-8")
        self.assertIn('box.querySelector(".drawer-head")', audio)
        playback = (REPO / "web" / "playback.js").read_text(encoding="utf-8")
        self.assertIn('document.querySelector("section.transcript .transcript-lines")', playback)


class DesignA05PaperTest(unittest.TestCase):
    """Design A ticket 05: the paper and its margin notes (DESIGN.md §3, §5.3, §5.4, §8)."""

    ROW = JS.split("function sentenceRow(")[1].split("\n}")[0]
    CELL = JS.split("function marginCell(")[1].split("\n}")[0]

    def test_one_sentence_one_paragraph_without_numbers(self):
        self.assertNotIn("padStart", self.ROW + self.CELL)
        self.assertNotIn('class: "num"', JS)
        self.assertNotIn(".sentence .num", CSS)
        self.assertNotIn("row-top", JS + CSS)
        for token in ("--gap-sentence: .5em;", "--gap-section: 2em;", "--paper-pad: 4rem;", "--measure: 38;", "--margin-w: 300px;"):
            self.assertIn(token, CSS, token)
        self.assertIn(".sentence { margin-bottom: var(--gap-sentence);", CSS)
        self.assertIn(".note-section + .note-section { margin-top: var(--gap-section); }", CSS)
        self.assertIn(".note-section { font-size: var(--fs-body); }", CSS)  # the em of both gaps is the note's text

    def test_line_length_and_margin_follow_the_width(self):
        self.assertIn("body.page-session main { container: page / inline-size; }", CSS)
        # the layout tier is the top-level rule that sets --measure; the dark margin palettes have their own
        mid = [b for b in (p.split("\n}")[0] for p in CSS.split("\n@container page (min-width: 940px) {")[1:]) if "--measure" in b][0]
        self.assertIn("--measure: 32; --margin-w: 260px;", mid)
        self.assertIn("calc(var(--measure) * var(--fs-body) + 2 * var(--paper-pad))", mid)
        self.assertIn("grid-template-columns: minmax(0, 1fr) var(--margin-w)", mid)  # a row: words, then the margin
        self.assertIn("margin-right: calc(-1 * (var(--margin-w) + var(--paper-pad) + var(--margin-gap)))", mid)
        self.assertIn("align-items: start", mid)  # a note starts level with its sentence; a tall one pushes the next row
        wide = CSS.split("@container page (min-width: 1180px) {")[1].split("\n}")[0]
        self.assertIn("--paper-pad: 4rem; --measure: 38; --margin-w: 300px;", wide)
        self.assertIn(".paper, .workspace { --paper-pad: 2.5rem; }", CSS)  # narrow default: 40 px
        self.assertIn(".sentence.normal .margin.pass, .sentence.speaker .margin.pass { display: inline;", CSS)  # under 1100: ✓ at the end of the words

    def test_margin_notes_and_the_quiet_check(self):
        for part in ('class: "note-title"', 'class: "note-body"', 'class: "note-quote"', 'class: "note-actions"',
                     "fix, keepBtn, del", 'class: "pass-line"', 'class: "quote-first"'):
            self.assertIn(part, self.CELL, part)
        self.assertIn('"aria-describedby": described ? noteId : byTop ? "speaker-note" : null', self.ROW)
        self.assertIn(".sentence.attention .body, .sentence.priority .body { background: var(--attention-bg);", CSS)
        self.assertIn(".sentence:hover .quote-first, .sentence:focus-within .quote-first { opacity: 1; }", CSS)
        self.assertIn("@media (prefers-reduced-motion: reduce) { .margin .quote-first { transition: none; } }", CSS)
        self.assertIn('el("span", { "aria-hidden": "true" }, "✓"), el("span", { class: "sr-only" }, t.name)', self.CELL)

    def test_number_peeks_then_opens_the_drawer(self):
        peek = JS.split("function citationPeek(")[1].split("\n}")[0]
        self.assertIn('if (open && open.getAttribute("data-ids") === ids.join(",")) { showSegments(ids, btn); return; }', peek)
        self.assertIn('row.querySelector(".margin").append(', peek)

    def test_demo_notice_is_a_grey_note_beside_its_sentence(self):
        self.assertNotIn("data-quote", JS)
        self.assertNotIn("renderDemoNotices", JS)
        self.assertIn("const engineWarnings = (r.warnings || []).filter((w) => !demoQuote(w));", JS)
        self.assertIn('el("div", { class: "margin-note demo", role: "note" }, w)', self.CELL)
        self.assertIn(".margin-note.demo { border-left-color: var(--muted); background: var(--desk);", CSS)

    def test_empty_section_is_a_dashed_box(self):
        self.assertIn('el("p", { class: "empty-section" }', JS)
        self.assertIn(".empty-section { border: 1px dashed var(--line);", CSS)


class DesignA06StatusLineTest(unittest.TestCase):
    """Design A ticket 06: the status line and one count of what needs the therapist (DESIGN.md §7)."""

    LINE = JS.split("function renderStatusLine() {")[1].split("\n}")[0]

    def test_status_line_is_one_line_with_role_status(self):
        self.assertIn('<div class="status-line" id="status-line" role="status" hidden></div>', HTML)
        self.assertIn("`第 ${at + 1} 處，共 ${items.length} 處需要您處理`", self.LINE)
        for save in ('"儲存中…"', '"有修改，尚未存檔"', "`已存檔 ${session.draft_saved_at.slice(11, 16)}`"):
            self.assertIn(save, self.LINE, save)
        self.assertIn('"前往簽核"', self.LINE)  # nothing left: it leads to the end of the paper
        self.assertIn("已由 ${sig.signed_by", self.LINE)

    def test_one_count_on_the_page(self):
        # the only place that counts what is left is the status line
        # the line (twice), the confirm button's reason, and (Design A ticket 11) the sign-off summary
        # and its reason under 確認並簽核, both from the same pendingItems()
        self.assertEqual(len(re.findall(r"需要您處理", JS)), 5)
        for fn in ("signSummary", "renderSignArea"):
            body = JS.split(f"function {fn}() {{")[1].split("\n}")[0]
            self.assertIn("const items = pendingItems();", body, fn)
            self.assertIn("${items.length} 處需要您處理", body, fn)
        for gone in ('"verify-summary"', '"verify-counter"', "class: \"metric", "renderFilterBar", "reviewIntro"):
            self.assertNotIn(gone, JS, gone)
        summary = JS.split("function renderSummary() {")[1].split("\n}")[0]
        self.assertIn("renderStatusLine();", summary)

    def test_next_and_previous_with_a_modifier(self):
        keys = JS.split("// Only with a modifier (DESIGN.md §6.7)")[1].split("\n});")[0]
        self.assertIn('e.key !== "ArrowDown" && e.key !== "ArrowUp"', keys)
        self.assertIn("!e.altKey", keys)
        self.assertIn('e.target.tagName === "SELECT"', keys)  # Alt+↓ opens a select
        self.assertIn('goPending(e.key === "ArrowDown" ? 1 : -1);', keys)
        go = JS.split("function goPending(step) {")[1].split("\n}")[0]
        self.assertIn("% items.length", go)  # wraps around
        focus = JS.split("function focusPending(item) {")[1].split("\n}")[0]
        self.assertIn("target.focus(", focus)

    def test_header_and_status_line_stay_at_the_top(self):
        self.assertIn("body.page-session .topbar { position: sticky; top: 0;", CSS)
        self.assertIn(".status-line {\n  position: sticky; top: var(--head-h);", CSS)
        self.assertIn("--head-h: calc(var(--btn-h) + 2 * var(--space-2));", CSS)
        self.assertIn("top: calc(var(--head-h) + var(--status-h)); height: calc(100vh - var(--head-h) - var(--status-h));", CSS)
        self.assertIn("scroll-padding-top: calc(var(--head-h) + var(--status-h)", CSS)

    def test_coming_back_to_the_same_place(self):
        self.assertIn("sessionStorage.setItem(`haven.place.${session.session_id}`", JS)
        self.assertIn("if (reopened && !focusSeg) window.scrollTo(0, lastPlace(r.session_id));", JS)


class DesignA06ServerTest(ServerCase, unittest.TestCase):
    def test_session_view_and_client_list_carry_the_count(self):
        status, view = self.call("/api/sessions/C001-S04/open", {})
        self.assertEqual(status, 200, view)
        p = view["pending"]
        self.assertEqual(p["count"], p["sentences"] + p["review"] + p["risk"])
        self.assertEqual(p["risk"], 0)  # the clinical aids are off
        status, brief = self.call("/api/clients/C001/brief")
        self.assertEqual(status, 200, brief)
        meta = {m["session_id"]: m for m in brief["sessions_meta"]}
        self.assertEqual(meta["C001-S04"]["pending"], p["count"])


class DesignA07ActionsTest(unittest.TestCase):
    """Design A ticket 07: margin-note actions by how the check reached its verdict (DESIGN.md §6.2)."""

    CELL = JS.split("function marginCell(")[1].split("\n}")[0]

    def test_titles_say_the_problem_or_ask_to_confirm(self):
        titles = JS.split("const RULE_TITLES = {")[1].split("};")[0]
        for words in ('time: "時間對不上"', 'number: "數字對不上"', 'pronoun: "代名詞對不上"', 'negation: "否定語對不上"'):
            self.assertIn(words, titles, words)
        title = JS.split("function noteTitle(s, state) {")[1].split("\n}")[0]
        self.assertIn('if (s.check === "similarity") return "請確認";', title)
        self.assertIn("by-rule", self.CELL)  # a class for the two kinds, but they differ in words first
        self.assertNotRegex(CSS, r"\.by-(?:rule|similarity)[^{]*\{[^}]*(?:color|background)")

    def test_quote_marks_the_words_that_do_not_agree(self):
        self.assertIn("quoteLines(s.evidence, 3, true, (s.mismatch && s.mismatch.source) || [])", self.CELL)
        self.assertIn('out.push(el("mark", { class: "miss" }, m[0]));', JS)
        self.assertIn("mark.miss {", CSS)

    def test_delete_has_no_confirm_and_can_be_undone_for_ten_seconds(self):
        remove = JS.split("function removeSentence(sectionKey, s) {")[1].split("\n}")[0]
        self.assertNotIn("confirm(", remove)
        self.assertIn("const UNDO_MS = 10000;", JS)
        self.assertIn("reverify();", remove)  # sent at once: the undo saves again
        undo = JS.split("function undoRemove() {")[1].split("\n}")[0]
        for part in ("list.splice(Math.min(u.index, list.length), 0, u.s);", "if (u.kept) confirmed.add(u.s.key);",
                     "if (u.reason) keepReasons.set(u.s.key, u.reason);", "reverify();"):
            self.assertIn(part, undo, part)
        self.assertIn('"已刪除這一句"', JS)
        self.assertIn('id: "undo-delete", onclick: undoRemove }, "復原")', JS)
        self.assertIn(".note-actions .del { margin-left: auto; }", CSS)  # 刪除 at the right end


class DesignA08EditTest(unittest.TestCase):
    """Design A ticket 08: editing in place (DESIGN.md §6.1)."""

    ROW = JS.split("function sentenceRow(")[1].split("\n}")[0]
    END = JS.split("function endEdit(s, row, how) {")[1].split("\n}")[0]
    CELL = JS.split("function marginCell(")[1].split("\n}")[0]

    def test_edit_box_with_done_and_cancel(self):
        for part in ('"完成"', '"取消"', "Ctrl+Enter 完成，Esc 取消", 'e.key === "Enter" && (e.ctrlKey || e.metaKey)',
                     'endEdit(s, row, "cancel")', "if (e.isComposing) return;"):
            self.assertIn(part, self.ROW, part)
        self.assertIn("if (editable && !editing) startEdit(s);", self.ROW)  # a click on the sentence opens it

    def test_done_checks_in_place_and_keeps_the_focus(self):
        self.assertIn("checkingKey = s.key; renderNote(); focusSentence(s); reverify();", self.END)
        self.assertIn('"重新查核中…"', self.CELL)
        self.assertIn('class: "checking", role: "status"', self.CELL)  # in the margin, not a toast
        focus = JS.split("function focusSentence(s) {")[1].split("\n}")[0]
        self.assertIn("txt.focus(", focus)
        self.assertIn('parts.push("已修改")', JS.split("function humanLine(s)")[1].split("\n}")[0])
        verify = JS.split("async function reverify() {")[1].split("\nasync function ")[0]
        self.assertIn("origin: v.origin", verify)
        self.assertIn("checkingKey = null;", verify)

    def test_leaving_keeps_a_draft_that_counts(self):
        self.assertIn("saveUnchecked();", self.END)
        save = JS.split("async function saveUnchecked() {")[1].split("\n}")[0]
        self.assertIn("verify: false", save)
        self.assertIn("showConflict(err.message)", save)  # a 409 is handled as before
        self.assertIn('"修改中，尚未查核"', self.CELL)
        self.assertIn('state === "dirty" || s.status === "unchecked"', self.CELL)
        self.assertIn("return isDirty(s) || isBlocking(s);", JS)  # so 下一處 and the status line count it
        go = JS.split("function goPending(step) {")[1].split("\n}")[0]
        self.assertIn('closest(".sentence[data-key]")', go)  # 下一處 from the sentence being edited moves on
        onedit = JS.split("function onEdit(s, row) {")[1].split("\n}")[0]
        self.assertNotIn("setTimeout(() => reverify()", onedit)  # no check while typing

    def test_one_verb(self):
        edit = (REPO / "web" / "transcript_edit.js").read_text(encoding="utf-8")
        ui = JS + HTML + edit
        for other in ('"編輯"', '"修改內容"', '}, "✎")'):
            self.assertNotIn(other, ui, other)
        self.assertIn('onclick: () => editLine(s, row) }, "修改")', edit)


class DesignA09SpeakerTest(unittest.TestCase):
    """Design A ticket 09: one note for the guessed speakers (DESIGN.md §6.3)."""

    def test_one_place_for_the_guessed_speakers(self):
        items = JS.split("function pendingItems() {")[1].split("\n}")[0]
        self.assertIn('if (speakerHeldSentences().length) items.push({ kind: "speakers", key: "speakers" });', items)
        self.assertIn("if (needsPriority(s) && !speakerHeld(s)) items.push(", items)  # not counted one by one
        held = JS.split("function speakerHeld(s) {")[1].split("\n}")[0]
        for part in ('session.input_mode !== "recap"', "s.reason === SPEAKER_GUESSED_REASON", "!confirmed.has(s.key)", "(s.evidence || []).length > 0"):
            self.assertIn(part, held, part)

    def test_the_note_and_the_faint_marks(self):
        note = JS.split("function speakerNoteRow() {")[1].split("\n}")[0]
        self.assertIn("`${segs} 段的說話者由模型推測，${held.length} 句因此待確認。", note)
        self.assertIn('"對照逐字稿確認"', note)
        self.assertIn("speakerNoteRow() ||", JS.split("function renderNote() {")[1].split("\n}")[0])
        cell = JS.split("function marginCell(")[1].split("\n}")[0]
        self.assertIn('"見頂端說話者確認"', cell)

    def test_drawer_confirm_mode(self):
        self.assertIn('drawer.classList.add("confirm-mode");', JS.split("function openSpeakerConfirm(trigger) {")[1].split("\n}")[0])
        self.assertIn('id: "speakers-btn", onclick: (e) => confirmSpeakers(e.currentTarget) }, "全部確認")', JS)


class DesignA09ServerTest(ServerCase, unittest.TestCase):
    def test_guessed_speakers_count_once_and_a_dictation_has_none(self):
        from haven import signing
        from haven.agents.verifier import SPEAKER_GUESSED
        held = {"text": "個案表示睡不好。", "evidence": [2], "status": "weak", "reason": SPEAKER_GUESSED, "must_confirm": True}
        note = {"sections": {"S": [dict(held), dict(held, text="個案表示吃不下。"), {"text": "x", "evidence": [], "status": "unsupported"}]}}
        p = signing.pending(note, "editing")
        self.assertEqual((p["count"], p["sentences"], p["speakers"], p["speaker_sentences"]), (2, 1, 1, 2))
        note["sections"]["S"][0]["confirmed_by_therapist"] = True
        note["sections"]["S"][1]["confirmed_by_therapist"] = True
        self.assertEqual(signing.pending(note, "editing")["speakers"], 0)
        # a dictation never gets the guessed-speaker reason, so it has no speaker place
        status, view = self.call("/api/sessions/C001-S04/open", {})
        self.assertEqual(view["pending"]["speakers"], 0)

    def test_signing_waits_for_the_speakers_and_confirming_them_clears_it(self):
        from test_regenerate import LINES
        sid = "C001-S72"
        self.data.add_session(sid, LINES, session_no=72, source="model")
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        self.assertEqual(view["pending"]["speakers"], 1)
        plain = {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v] for k, v in view["note"]["sections"].items()}
        status, refused = self.call(f"/api/sessions/{sid}/sign", {"note": {"template": view["note"]["template"], "sections": plain},
                                                                  "signed_by": "王心理師", "base_revision": view["revision"]})
        self.assertEqual(status, 409, refused)
        self.assertEqual(refused["needs_speakers"], view["pending"]["speaker_sentences"])  # enforced on the server
        speakers = {str(t["id"]): t["speaker"] for t in view["transcript"]}
        status, after = self.call(f"/api/sessions/{sid}/speakers", {"speakers": speakers, "base_revision": view["revision"]})
        self.assertEqual(status, 200, after)
        self.assertEqual((after["pending"]["speakers"], after["pending"]["speaker_sentences"]), (0, 0))


class DesignA10AttestTest(unittest.TestCase):
    """Design A ticket 10: the statement for an empty 安全相關敘述 (DESIGN.md §6.4); server side in test_attestation.py."""

    def test_two_choices_and_the_statement(self):
        row = JS.split("function attestRow(key, locked) {")[1].split("\n}")[0]
        for part in ('"寫入安全相關內容"', '"本次會談未談及"', '"取消表態"', "notDiscussedText(key)"):
            self.assertIn(part, row, part)
        self.assertIn('SAFETY: "心理師確認本次會談未談及安全相關內容"', JS)
        payload = JS.split("function notePayload()")[1].split("\n}")[0]
        self.assertIn("const not_discussed = [...attested].filter((key) => !(sections[key] || []).length);", payload)
        self.assertIn("attested.delete(sectionKey); // writing in it is the other answer", JS)
        items = JS.split("function pendingItems() {")[1].split("\n}")[0]
        self.assertIn('if (needsAttestation(key)) items.push({ kind: "attest"', items)

    def test_clinical_aid_hint_only_with_the_aids_and_never_counted(self):
        hint = JS.split("function aidHintRow(key) {")[1].split("\n}")[0]
        self.assertIn("!me.clinical_aids", hint)
        self.assertIn('"提示（臨床輔助）"', hint)
        self.assertNotIn("aidHintRow", JS.split("function pendingItems() {")[1].split("\n}")[0])
        self.assertIn(".margin-note.aid { border-left-color: var(--line);", CSS)  # grey, not amber


class DesignA02BaselineTest(unittest.TestCase):
    """Design A ticket 02: the five P0 fixes of the Design Audit (DESIGN.md §12.1)."""

    TEMPLATES_JS = (REPO / "web" / "templates.js").read_text(encoding="utf-8")

    def test_brief_never_prints_null(self):
        # append()/prepend() print "null" for an absent child; the brief printed "nullnull"
        # when there was no last plan. Children that may be null go through add() or put().
        self.assertIn("function add(node, ...children)", JS)
        # Design A ticket 13: the 上次計畫 block is filled through add() and stays hidden without a signed note.
        brief = JS.split("const plan = frag.querySelector(\".last-plan\");")[1].split("frag.querySelector(\".session-list\")")[0]
        self.assertIn('add(plan.querySelector(".plan-body"),', brief)
        self.assertIn("plan.hidden = !lp;", brief)
        self.assertNotIn("plan.append(\n", brief)
        for name in ("app.js", "templates.js", "issues.js", "transcript_edit.js", "jobs.js", "audio.js", "playback.js", "export.js", "recap.js", "regenerate.js", "assessments.js", "caseload.js"):
            src = (REPO / "web" / name).read_text(encoding="utf-8")
            for call in re.findall(r"\.(?:append|prepend|before|after|replaceChildren)\(((?:[^()]|\([^()]*\))*)\)", src):
                self.assertNotRegex(call, r"\?\s*[^:]+:\s*null\b|:\s*null\s*[,)]?$", f"{name}: {call[:80]}")

    def test_an_empty_section_never_says_not_discussed(self):
        self.assertNotIn("未提及", JS + HTML)
        self.assertNotIn('"未提及"', self.TEMPLATES_JS)
        self.assertIn('const EMPTY_SECTION = "這一段目前沒有句子";', self.TEMPLATES_JS)
        from haven import templates
        for t in templates.all_templates():
            for f in t.fields:
                self.assertNotIn("未提及", f.empty or "", f"{t.id}.{f.key}")
                self.assertNotIn("未提及", f.hint, f"{t.id}.{f.key}")

    def test_the_signer_is_never_someone_else(self):
        # Design A ticket 11: the name field of the sign-off block.
        sign = JS.split("function signArea() {")[1].split("\n}")[0]
        self.assertIn('value: me.user ? me.user.display_name : "",', sign)
        self.assertIn("readOnly: !!me.user,", sign)
        self.assertNotIn("session.therapist", sign)
        box = JS.split("function signedBox(r)")[1].split("\n}")[0]
        self.assertIn('value: me.user ? me.user.display_name : "",', box)  # an addendum is not by the signer either
        self.assertNotIn("sig.signed_by,\n", box)

    def test_flagged_sentences_are_said_at_the_bottom_and_in_the_dialog(self):
        # Design A ticket 06: the bottom line moved into the status line.
        summary = JS.split("function renderStatusLine() {")[1].split("\n}")[0]
        self.assertIn("const flagged = flaggedSentences();", summary)
        # "every sentence passed" only when nothing carries a mark
        self.assertRegex(summary, r"flagged\.length\s*\?[^:]*仍有 \$\{flagged\.length\} 句帶查核標示[\s\S]*?:\s*\"可以簽核：每一句都通過查核。\"")
        # Design A ticket 11: the sign-off summary names the kept ones and the ones still marked.
        sign = JS.split("function signSummary() {")[1].split("\n}")[0]
        self.assertIn("const kept = keptFlagged();", sign)
        self.assertIn("flaggedSentences().filter((s) => !confirmed.has(s.key))", sign)
        self.assertIn("仍帶查核標示（${flagSummary(open)}）", sign)
        self.assertIn("return flaggedSentences().filter((s) => confirmed.has(s.key));", JS)
        flagged = JS.split("function flaggedSentences() {")[1].split("\n}")[0]
        self.assertIn('s.status === "weak" || s.status === "unsupported"', flagged)  # 來源不足 included, kept or not
        self.assertNotIn("confirmed", flagged)
        self.assertNotIn("isBlocking", flagged)
        self.assertIn("if (me.clinical_aids && dismissed.size)", sign)  # no 風險線索 line while the clinical aids are off

    def test_the_session_page_has_one_h1(self):
        render = JS.split("function renderSession(")[1].split("\nasync function ")[0].split("\nfunction ")[0]
        self.assertEqual(render.count('el("h1"'), 1)
        # the only h2 is the transcript drawer's title (Design A ticket 04)
        self.assertEqual(re.findall(r'el\("h2", \{[^}]*\}', render), [])  # the drawer's title is built by drawerParts
        self.assertEqual(re.findall(r'el\("h2", \{[^}]*\}', JS.split("function drawerParts(")[1].split("\n}")[0]), ['el("h2", { id: "drawer-title" }'])
        self.assertIn('head.querySelector("h1").focus', render)
        self.assertIn(".session-head h1", CSS)
        self.assertNotIn(".session-head h2", CSS)


class DesignA02ServerTest(ServerCase, unittest.TestCase):
    def test_templates_api_says_no_not_discussed(self):
        status, body = self.call("/api/templates")
        self.assertEqual(status, 200)
        self.assertNotIn("未提及", json.dumps(body, ensure_ascii=False))


class DesignA11SignOffTest(unittest.TestCase):
    """Design A ticket 11: the sign-off at the end of the paper (DESIGN.md §6.5)."""

    AREA = JS.split("function signArea() {")[1].split("\n}")[0]
    SUMMARY = JS.split("function signSummary() {")[1].split("\n}")[0]
    WHY = JS.split("function renderSignArea() {")[1].split("\n}")[0]

    def test_no_dialog_and_the_block_ends_the_paper(self):
        self.assertNotIn("sign-dialog", HTML + JS)
        self.assertNotIn("showModal", JS.split("async function sign() {")[1].split("\n}")[0])
        panel = JS.split("const notePanel = ")[1].split("const head = ")[0]
        self.assertRegex(panel, r"locked \? signedBox\(r\) : signArea\(\),\s*\);\s*(//[^\n]*\s*)*$")  # the paper's last part
        self.assertIn('"確認並簽核"', self.AREA)
        self.assertIn(".sign-actions button.primary { min-height: var(--btn-h-lg);", CSS)  # 2.75 rem
        self.assertIn("--btn-h-lg: 2.75rem;", CSS)

    def test_the_summary_reads_the_same_state_as_the_notes_and_the_status_line(self):
        self.assertIn("const items = pendingItems();", self.SUMMARY)
        self.assertIn("signTodo()", self.SUMMARY)
        self.assertIn("onclick: () => focusPending(item)", self.SUMMARY)  # 前往 each place
        for word in ("您保留了 ${kept.length} 句被標出的句子", "句未寫依據", "已確認未談及", "說話者：已確認", "attestField", "guessedSegments()"):
            self.assertIn(word, self.SUMMARY, word)
        # every exception goes back to its place
        self.assertIn("goTo(s)", self.SUMMARY)
        self.assertIn("goToSection(key)", self.SUMMARY)
        self.assertIn("renderSignArea();", JS.split("function renderSummary() {")[1].split("\n}")[0])

    def test_the_name_is_the_account_or_empty(self):
        self.assertIn('value: me.user ? me.user.display_name : "",', self.AREA)
        self.assertIn("readOnly: !!me.user,", self.AREA)
        for other in ("session.therapist", "signed_by ||", "王心理師"):
            self.assertNotIn(other, self.AREA)

    def test_blocked_says_why_and_points_up_to_the_first_place(self):
        self.assertIn("第一處在上方的${pendingPlace(items[0])}", self.WHY)
        self.assertIn("goPending(1)", self.WHY)
        btn = JS.split("function setSignButton(btn) {")[1].split("\n}")[0]
        self.assertIn('setAttribute("aria-disabled", "true")', btn)
        self.assertIn('"aria-describedby": "sign-why"', self.AREA)

    def test_a_redraw_keeps_the_name_and_the_tick(self):
        # the form is built once with the paper; renderSignArea only redraws the summary and the reason
        self.assertNotIn("sign-form", self.WHY.replace('getElementById("sign-why")', ""))
        self.assertIn('box.getAttribute("data-sig") !== sig', self.WHY)


class DesignA11ServerTest(ServerCase, unittest.TestCase):
    """The sign-off summary's numbers come with the session (signing.exceptions)."""

    def test_exceptions_count_kept_flagged_sentences(self):
        from haven import signing
        note = {"sections": {"S": [
            {"text": "a", "status": "weak", "confirmed_by_therapist": True, "keep_reason": "依據"},
            {"text": "b", "status": "unsupported", "confirmed_by_therapist": True},
            {"text": "c", "status": "weak"},
            {"text": "d", "status": "supported", "confirmed_by_therapist": True},
            {"text": "e", "status": "weak", "confirmed_by_therapist": True, "source": "measure"},
            {"text": "f", "status": "weak", "confirmed_by_therapist": True, "source": "therapist"},
        ]}}
        self.assertEqual(signing.exceptions(note), {"kept": 2, "kept_no_basis": 1})
        _, view = self.call("/api/sessions/C001-S04/open", {})
        self.assertEqual(set(view["exceptions"]), {"kept", "kept_no_basis"})


class DesignA12SignedViewTest(unittest.TestCase):
    """Design A ticket 12: the signed paper (DESIGN.md §6.6)."""

    MARGIN = JS.split("function signedMargin(s) {")[1].split("\n}")[0]
    BOX = JS.split("function signedBox(r) {")[1].split("\n}")[0]

    def test_no_edit_entry_and_no_tick_on_a_signed_paper(self):
        cell = JS.split("function marginCell(sectionKey, s, row) {")[1].split("\n}")[0]
        self.assertIn("if (locked) return signedMargin(s);", cell.split("const state = rowState(s);")[0])
        for gone in ("startEdit", "removeSentence", "keep(", "ai-tag good", "evButtons", "✓"):
            self.assertNotIn(gone, self.MARGIN, gone)
        render = JS.split("function renderNote() {")[1].split("\n}")[0]
        self.assertIn('locked ? null : el("button", { type: "button", class: "add"', render)

    def test_the_margin_reads_what_the_sign_off_summary_read(self):
        self.assertIn("flaggedSentences().includes(s)", self.MARGIN)
        self.assertIn("keptFlagged().includes(s)", self.MARGIN)
        self.assertIn("您保留此句：${basis ? `依據：${basis}` : \"未寫依據\"}", self.MARGIN)
        self.assertIn("margin-note signed-exception", self.MARGIN)
        # the kept sentences of a signed note are put back where the summary looks for them
        load = JS.split("// A saved working draft brings back what the therapist had already confirmed; a signed note,")[1].split("\n  if (!r.signed)")[0]
        self.assertIn("if (s.confirmed_by_therapist) confirmed.add(s.key);", load)
        attest = JS.split("function attestRow(key, locked) {")[1].split("\n}")[0]
        self.assertIn("${shortSectionName(key)}：心理師確認未談及", attest)
        self.assertIn(".margin-note.signed-exception { border: 0; background: transparent; padding: 0; color: var(--muted);", CSS)

    def test_status_line_says_signed_and_has_no_next(self):
        line = JS.split("function renderStatusLine() {")[1].split("\n}")[0]
        signed = line.split("if (session.signed) {")[1].split("} else {")[0]
        self.assertIn("簽核`", signed)
        self.assertNotIn("next-pending", signed)

    def test_the_end_of_the_paper_in_order(self):
        order = [self.BOX.index(part) for part in (
            'el("div", { class: "signature-record" }', "    exportPart,", "    details,", 'el("div", { class: "addenda-part" }', "      form));")]
        self.assertEqual(order, sorted(order))
        self.assertIn('el("ol", { class: "addenda"', self.BOX)  # oldest first, as the server lists them
        self.assertIn("${a.author}・${fmtDateTime(a.created_at)}", self.BOX)

    def test_every_sentence_result_is_in_the_check_details(self):
        head = JS.split("function renderPageHead(r) {")[1].split("\n}")[0]
        self.assertIn('locked ? el("div", { id: "check-detail-sentences" }) : null,', head)
        details = JS.split("function renderCheckDetails() {")[1].split("\n}")[0]
        self.assertIn('"逐句查核結果"', details)
        self.assertIn("showSegments(ids, e.currentTarget)", details)


class DesignA12ServerTest(ServerCase, unittest.TestCase):
    """The signed note carries exactly what the sign-off summary counted."""

    def test_exceptions_are_the_same_before_and_after_signing(self):
        sid = "C002-S05"
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        sections = {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v if s["source"] != "therapist"]
                    for k, v in view["note"]["sections"].items()}
        first = next(iter(sections))
        sections[first] += [
            {"text": "心理師觀察到個案進門時眼眶泛紅。", "evidence": [], "source": "transcript",
             "confirmed_by_therapist": True, "keep_reason": "會談中觀察到的非語言行為"},
            {"text": "心理師觀察到個案說話時不斷搓手。", "evidence": [], "source": "transcript", "confirmed_by_therapist": True},
        ]
        note = {"template": view["note"]["template"], "sections": sections, "not_discussed": ["SAFETY"]}
        status, checked = self.call(f"/api/sessions/{sid}/verify", dict(note, base_revision=view["revision"]))
        self.assertEqual(status, 200, checked)
        _, before = self.call(f"/api/sessions/{sid}/open", {})
        self.assertEqual(before["exceptions"], {"kept": 2, "kept_no_basis": 1})
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王心理師", "note": note, "base_revision": before["revision"]})
        self.assertEqual(status, 200, sig)
        _, after = self.call(f"/api/sessions/{sid}/open", {})
        self.assertTrue(after["signed"])
        self.assertEqual(after["exceptions"], before["exceptions"])
        self.assertEqual(after["pending"]["count"], 0)


class DesignA13ClientPageTest(unittest.TestCase):
    """Design A ticket 13: the case folder and the home page's to-sign overview (DESIGN.md §4.1, §4.3)."""

    TPL = HTML.split('<template id="tpl-client">')[1].split("</template>")[0]

    def test_the_folder_top_to_bottom(self):
        order = [self.TPL.index(part) for part in ('class="client-name"', 'dz-pick', 'class="card last-plan"',
                                                    'class="card aids"', 'class="session-list"', 'class="card ask-card"')]
        self.assertEqual(order, sorted(order))
        self.assertIn('<button type="button" class="primary dz-pick">上傳晤談錄音</button>', self.TPL)
        self.assertIn('<button type="button" class="dz-record">開始錄音</button>', self.TPL)
        self.assertIn('class="card last-plan" hidden', self.TPL)  # no heading until there is a signed note
        self.assertIn('class="card aids" hidden', self.TPL)       # no measures while the clinical aids are off
        self.assertIn('frag.querySelector(".aids").hidden = !brief.outcome;', JS)
        self.assertIn('el("blockquote", { class: "plan-quote" }', JS)
        self.assertIn(".plan-quote { margin: 0; padding-left: var(--space-3); border-left: 2px solid var(--line); font-family: var(--font-serif);", CSS)

    def test_no_english_beside_the_titles(self):
        self.assertNotIn('<small lang="en">', HTML)
        for gone in ("Clients", "Pre-session brief", "Ask about this client", "會談前摘要"):
            self.assertNotIn(gone, HTML, gone)

    def test_session_status_words(self):
        status = JS.split("function sessionStatus(m) {")[1].split("\n}")[0]
        for word in ("處需要處理`", '"可以簽核"', "`已由${m.signed_by", '"尚未產生紀錄"', "m.pending ?"):
            self.assertIn(word, status, word)
        self.assertIn("[...(b.sessions_meta || [])].reverse()", JS)  # newest first
        self.assertIn(".map(sessionRow)", JS)
        jobs = (REPO / "web" / "jobs.js").read_text(encoding="utf-8")
        self.assertIn('"轉寫中…"', jobs)

    def test_home_lists_what_waits_to_be_signed(self):
        home = JS.split("function toSignCard(clients) {")[1].split("\n}")[0]
        self.assertIn("`${items.length} 份會談待簽核`", home)
        self.assertIn("items.map(toSignRow)", home)  # ticket UX3-02: the client page's row, see test_ux3_02
        self.assertIn("openSession(m.session_id, null, e.currentTarget)", JS.split("function toSignRow(m) {")[1].split("\n}")[0])
        boot = JS.split("loadClients().then((clients) => {")[-1].split("\n});")[0]
        self.assertIn("showHome(); // the home page", boot)


@unittest.skipUnless(shutil.which("node"), "node runs the page's own sessionStatus")
class DesignA13ServerTest(ServerCase, unittest.TestCase):
    """The client page's status words come from the session page's count."""

    def setUp(self):
        super().setUp()
        for sid in ("C001-S03", "C001-S04", "C002-S05"):  # a draft for each, as opening them makes
            self.call(f"/api/sessions/{sid}/open", {})

    def page_status(self, m):
        body = "function sessionStatus(m) {" + JS.split("function sessionStatus(m) {")[1].split("\n}")[0] + "\n}"
        out = subprocess.run([shutil.which("node"), "-e", body + f"\nprocess.stdout.write(sessionStatus({json.dumps(m, ensure_ascii=False)}));"],
                             capture_output=True, text=True, encoding="utf-8", check=True)
        return out.stdout

    def test_list_status_matches_the_session_status_line(self):
        _, brief = self.call("/api/clients/C001/brief")
        unsigned = [m for m in brief["sessions_meta"] if m["processed"] and not m["signed"]]
        self.assertTrue(unsigned)
        for m in unsigned:
            _, view = self.call(f"/api/sessions/{m['session_id']}/open", {})
            self.assertEqual(m["pending"], view["pending"]["count"], m["session_id"])
            n = view["pending"]["count"]
            self.assertEqual(self.page_status(m), f"{n} 處需要處理" if n else "可以簽核")
        self.assertIsNone(brief["last_plan"])  # nothing signed yet: no 上次計畫

    def test_signed_session_shows_who_and_the_plan_is_quoted(self):
        sid = "C002-S05"
        _, view = self.call(f"/api/sessions/{sid}/open", {})
        sections = {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"],
                         "confirmed_by_therapist": s["status"] != "supported"} for s in v if s["source"] != "therapist"]
                    for k, v in view["note"]["sections"].items()}
        from haven import templates
        field = templates.plan_field(view["note"]["template"])  # SOAP's P here (tests/helpers.py), QUAL's 後續計畫 by default
        sections[field.key] = [{"text": "下次練習在課堂上先發言一次。", "evidence": [], "source": "therapist", "confirmed_by_therapist": True}]
        note = {"template": view["note"]["template"], "sections": sections}
        if view["note"]["template"] == "QUAL":
            note["not_discussed"] = ["SAFETY"]
        status, sig = self.call(f"/api/sessions/{sid}/sign", {"signed_by": "王心理師", "base_revision": view["revision"], "note": note})
        self.assertEqual(status, 200, sig)
        _, brief = self.call("/api/clients/C002/brief")
        m = next(m for m in brief["sessions_meta"] if m["session_id"] == sid)
        self.assertEqual((m["signed_by"], m["signed_at"]), (sig["signed_by"], sig["signed_at"]))
        self.assertTrue(self.page_status(m).startswith("已由王心理師簽核 "))
        self.assertEqual(brief["last_plan"]["sentences"], ["下次練習在課堂上先發言一次。"])
        self.assertEqual(brief["last_plan"]["label"], field.label)
        self.assertEqual(brief["last_plan"]["session_id"], sid)

    def test_home_count_is_the_unsigned_drafts(self):
        _, clients = self.call("/api/clients")
        to_sign = [m["session_id"] for c in clients for m in c["to_sign"]]
        expected = []
        for c in clients:
            _, brief = self.call(f"/api/clients/{c['id']}/brief")
            expected += [m["session_id"] for m in brief["sessions_meta"] if m.get("processed") and not m.get("signed")]
        self.assertEqual(sorted(to_sign), sorted(expected))
        self.assertTrue(to_sign)


class DesignA14UploadInPlaceTest(unittest.TestCase):
    """Design A ticket 14: the upload form opens in place (DESIGN.md §4.4)."""

    TPL = HTML.split('<template id="tpl-client">')[1].split("</template>")[0]
    JOBS = (REPO / "web" / "jobs.js").read_text(encoding="utf-8")

    def form(self, cls):
        return self.TPL.split(f'<form class="{cls}" hidden>')[1].split("</form>")[0]

    def test_two_buttons_until_a_file_is_chosen(self):
        zone = self.TPL.split('<div class="dropzone">')[1].split('<div class="dz-start">')[0]
        self.assertEqual(zone.strip(), "")  # the start part comes first; both forms start hidden
        self.assertIn('<form class="upload-form" hidden>', self.TPL)
        self.assertIn('<form class="record-form" hidden>', self.TPL)
        self.assertLess(self.TPL.index('<form class="upload-form"'), self.TPL.index('<p class="upload-msg"'))
        drop = JS.split("function setUpDropzone(")[1].split("\n}")[0]
        self.assertIn("start.hidden = !!form;", drop)
        self.assertIn("upForm.audio.files = e.dataTransfer.files;", drop)

    def test_the_fields_in_order(self):
        up = self.form("upload-form")
        order = [up.index(x) for x in ('class="dz-file-name"', 'name="session_id"', 'class="input-mode"', 'name="consent" required',
                                        'name="simulated"', "轉寫並產生紀錄")]
        self.assertEqual(order, sorted(order))
        rec = self.form("record-form")
        order = [rec.index(x) for x in ('name="session_id"', 'class="input-mode"', 'name="consent" required', 'name="simulated"', "開始錄音")]
        self.assertEqual(order, sorted(order))
        for f in (up, rec):
            self.assertIn('<input type="checkbox" name="simulated">', f)  # 模擬會談 starts unticked: real data
            self.assertIn('value="session" checked> 完整晤談錄音</label>', f)
            self.assertIn('class="mode-note"', f)  # one line under 會後口述

    def test_next_number_and_no_repeat(self):
        client = JS.split("async function openClient(id) {")[1].split("\nfunction ")[0]
        self.assertIn("const nextId = () => {", client)
        self.assertIn("input.setCustomValidity(sessionIdProblem(input.value, id, taken))", client)
        problem = JS.split("function sessionIdProblem(value, clientId, taken) {")[1].split("\n}")[0]
        self.assertIn("v.startsWith(`${clientId.toUpperCase()}-`)", problem)
        self.assertIn("taken.has(v)", problem)
        self.assertIn('session_id: upForm.session_id.value.trim().toUpperCase()', client)

    def test_progress_is_a_row_in_the_list(self):
        client = JS.split("async function openClient(id) {")[1].split("\nfunction ")[0]
        self.assertNotIn("showJob(", client)  # no separate processing screen after a send
        self.assertIn("list.prepend(jobRow(job, done));", client)
        self.assertIn("zone.close();", client)
        self.assertIn("jobs.map((j) => jobRow(j, done))", client)  # back on the page: still there
        row = self.JOBS.split("function jobRow(job, onDone) {")[1].split("\n}")[0]
        self.assertIn("j.message_zh", row)
        self.assertIn('"重試"', row)
        self.assertIn("if (!li.isConnected) return;", row)
        finish = JS.split("async function finishRecording(form) {")[1].split("\n}")[0]
        self.assertNotIn("showJob(", finish)
        self.assertIn('new CustomEvent("recording-finished"', finish)


class DesignA14ServerTest(ServerCase, unittest.TestCase):
    """The page's check is a convenience: the server refuses a session id that is taken."""

    def test_a_taken_id_is_refused(self):
        import urllib.request
        req = urllib.request.Request(self.base + "/api/upload?client=C001&session_id=C001-S04&consent=1&simulated=1&input_mode=session",
                                     data=b"RIFF0000WAVE", method="POST", headers={"X-Haven": "1", "X-Filename": "a.wav"})
        try:
            urllib.request.urlopen(req)
            status = 200
        except urllib.error.HTTPError as err:
            status = err.code
        self.assertEqual(status, 409)


class DesignA15DarkModeTest(unittest.TestCase):
    """Design A ticket 15: dark desk, light paper, and the light theme forced for a projector."""

    THEME = (REPO / "web" / "theme.js").read_text(encoding="utf-8")

    def test_paper_stays_light_and_apart_from_the_desk(self):
        themes = ContrastTest.themes()
        paper, desk = themes["dark: light paper"], themes["dark interface"]
        self.assertEqual(paper["paper"].upper(), "#ECEAE4")  # DESIGN.md §10.2's soft grey-beige
        self.assertEqual(paper["ink"].upper(), "#1E2630")    # the words stay ink
        self.assertGreaterEqual(contrast(paper["paper"], desk["desk"]), 10)
        self.assertGreaterEqual(contrast(paper["line"], desk["desk"]), 3)  # the paper's edge
        # the dark margin has its own amber and evidence blue, not the paper's
        self.assertNotEqual(desk["attention"], paper["attention"])
        self.assertNotEqual(desk["evidence"], paper["evidence"])

    def test_two_state_toggle_is_always_visible_and_stored(self):
        head = HTML.split("</head>")[0]
        self.assertIn('<script src="theme.js"></script>', head)  # before the page draws; no inline script
        self.assertLess(head.index('href="style.css"'), head.index("theme.js"))
        self.assertIn('const THEME_KEY = "haven.theme";', self.THEME)
        self.assertIn("localStorage.setItem(THEME_KEY, next)", self.THEME)
        self.assertIn('document.documentElement.setAttribute("data-theme", chosen)', self.THEME)
        self.assertIn('document.documentElement.removeAttribute("data-theme")', self.THEME)  # no choice: follow the system
        self.assertNotIn("投影用淺色", HTML + self.THEME + CSS)
        self.assertNotIn("btn.hidden", self.THEME)
        btn = re.search(r'<button[^>]*id="theme-btn"[^>]*>', HTML).group(0)
        self.assertNotIn("hidden", btn)
        self.assertNotIn("aria-pressed", btn)  # the label says what a click does instead
        self.assertIn("切換淺色", self.THEME)
        self.assertIn("切換深色", self.THEME)
        self.assertNotIn("#theme-btn[hidden]", CSS)

    def test_narrow_header_keeps_room_for_the_breadcrumb(self):
        # 2026-12-04: at 853 px the logo, the always-shown theme button and the account name left
        # the breadcrumb no room. Below 1100 px: theme button as an icon, account name hidden.
        self.assertIn(".topbar button, .topbar summary { white-space: nowrap; }", CSS)
        narrow = CSS.split("@media (max-width: 1100px) {", 1)[1].split("\n}", 1)[0]
        self.assertIn("#theme-btn { position: relative; width: var(--btn-h); padding: 0; overflow: hidden; color: transparent; }", narrow)
        self.assertIn('#theme-btn[data-next="light"]::before', narrow)
        self.assertIn('/ ""', narrow)  # the icon is decoration: the button's words stay its name
        self.assertIn("#account-name { display: none; }", narrow)
        self.assertIn(".topbar-right, .page-head { gap: var(--space-2); }", narrow)
        self.assertIn('getElementById("logout-btn").setAttribute("aria-label", `登出 ${who}`)', JS)

    def test_css_has_both_ways_into_dark(self):
        for sel in (':root:not([data-theme="light"]) {', ':root:not([data-theme="light"]) .paper {',
                    ':root[data-theme="dark"] {', ':root[data-theme="dark"] .paper {'):
            self.assertIn(sel, CSS)
        # the forced copies sit outside any media query
        head = CSS.split(':root[data-theme="dark"] {', 1)[0]
        self.assertEqual(head.count("{"), head.count("}"))


class DesignA16PassTest(unittest.TestCase):
    """Design A ticket 16: keyboard, accessibility and motion (DESIGN.md §6.7, §11, §12)."""

    WEB_JS = "\n".join((REPO / "web" / n).read_text(encoding="utf-8") for n in
                        ("app.js", "templates.js", "transcript_edit.js", "jobs.js", "audio.js", "playback.js", "export.js", "recap.js", "regenerate.js", "theme.js"))

    def test_reduced_motion_stops_everything_and_there_is_no_loading_animation(self):
        self.assertIn("@media (prefers-reduced-motion: reduce) {\n  *, *::before, *::after { transition: none !important; animation: none !important; scroll-behavior: auto !important; }", CSS)
        self.assertNotIn("@keyframes", CSS)  # no spinner, no loading animation
        self.assertNotIn("spinner", JS)
        # the only moving parts: the drawer's 200 ms slide and the first quoted line's fade
        self.assertEqual(sorted(set(re.findall(r"transition: ([a-z-]+) \d+ms", CSS))), ["opacity", "transform"])
        # every smooth scroll asks first
        self.assertIn('return matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";', JS)
        for line in self.WEB_JS.splitlines():
            if '"smooth"' in line:
                self.assertTrue("reduced-motion" in line or "smooth ?" in line, line.strip())

    def test_targets_are_24_px(self):
        self.assertIn("input[type=checkbox], input[type=radio] { width: max(24px, 1.25rem); height: max(24px, 1.25rem);", CSS)
        self.assertIn("--btn-h: 2.25rem;", CSS)
        self.assertRegex(CSS, r"\nbutton \{[^}]*min-height: var\(--btn-h\)")

    def test_focus_ring_is_two_pixels_of_ink(self):
        self.assertIn(":focus-visible { outline: 2px solid var(--ink); outline-offset: 2px; }", CSS)
        # outline: none twice: the sentence, which draws the same ring as a box-shadow, and the page's
        # h1, which only the page focuses (tabindex -1) when it opens; it is not in the Tab order.
        # Plus the admin headings, only when focus is NOT from the keyboard (ticket 04), so Tab still shows the ring.
        self.assertEqual(CSS.count("outline: none"), 3)
        self.assertIn(".admin h2:focus:not(:focus-visible), .admin h3:focus:not(:focus-visible) { outline: none; }", CSS)
        self.assertIn(".card-head h1:focus, .session-head h1:focus { outline: none; }", CSS)
        self.assertIn(".sentence .txt:focus, .sentence.editing .txt { background: var(--paper); box-shadow: 0 0 0 2px var(--ink); }", CSS)

    def test_icon_only_buttons_say_the_same_to_eye_and_ear(self):
        icons = re.findall(r'(el\("button", \{[^}]*\}), "([^"\w]{1,2})"\)', self.WEB_JS)
        self.assertTrue(icons)  # the drawer's ✕ at least
        for attrs, text in icons:
            label = re.search(r'"aria-label": ("[^"]+"|spec\.\w+)', attrs)  # the drawer's ✕ takes its words from the content's spec (same name for both)
            title = re.search(r'title: ("[^"]+"|spec\.\w+)', attrs)
            self.assertTrue(label and title, text)
            self.assertEqual(label.group(1), title.group(1), text)

    def test_landmarks_and_one_h1(self):
        self.assertIn('<header class="topbar">', HTML)
        self.assertIn('<main id="main">', HTML)
        self.assertIn('id: "drawer", "aria-labelledby": "drawer-title" }', JS)  # a named region
        self.assertEqual(len(re.findall(r'el\("h1"', JS.split("function toSignCard(")[1].split("\n}")[0])), 1)
        self.assertEqual(HTML.split('<template id="tpl-client">')[1].split("</template>")[0].count("<h1"), 1)
        render = JS.split("function renderSession(")[1].split("\nasync function ")[0]
        self.assertEqual(render.count('el("h1"'), 1)

    def test_save_failures_stay_in_the_status_line_with_a_retry(self):
        line = JS.split("function renderStatusLine() {")[1].split("\n}")[0]
        self.assertIn('el("button", { type: "button", id: "save-retry", onclick: problem.run }, problem.label)', line)
        self.assertIn('class: "save-state problem", role: "alert"', line)
        verify = JS.split("async function reverify() {")[1].split("\n}")[0]
        self.assertIn('saveProblem = { text: `沒有存檔：${error.message}`, label: "重試", run: () => reverify() };', verify)
        self.assertIn("saveProblem = null; // saved: the failure line goes", verify)
        unchecked = JS.split("async function saveUnchecked() {")[1].split("\n}")[0]
        self.assertIn("saveProblem = { text: `草稿沒有存檔：", unchecked)
        conflict = JS.split("function showConflict(text) {")[1].split("\n}")[0]
        self.assertNotIn("toast(", conflict)  # not a pop-up
        self.assertIn('label: "重新載入"', conflict)

    def test_a_redraw_after_a_save_keeps_the_keyboard(self):
        render = JS.split("function renderNote() {")[1].split("\n}")[0]
        self.assertIn('document.activeElement.closest("[id]")', render)
        self.assertIn("if (again) again.focus({ preventScroll: true });", render)


class DesignA17DrawerClickOutsideTest(unittest.TestCase):
    """Design A ticket 17: a click outside the covering transcript drawer closes it."""

    def test_a_click_outside_closes_a_drawer_that_covers_the_page(self):
        press = JS.split('document.addEventListener("pointerdown", (e) => {')[1].split("}, true);")[0]
        self.assertIn("drawerOpen && !pinnedNow() && e.button === 0 && drawer && !drawer.contains(e.target)", press)
        self.assertIn('!document.querySelector("dialog[open]")', press)
        click = JS.split('document.addEventListener("click", (e) => {\n  const press = outsidePress;')[1].split("\n});")[0]
        self.assertIn("if (!press || !drawerOpen || pinnedNow() || drawerUses !== press.uses) return;", click)
        self.assertIn("closeDrawer(false);", click)  # the focus stays where the click put it

    def test_a_click_that_uses_the_drawer_keeps_it(self):
        opener = JS.split("function openDrawer(")[1].split("\n}")[0]
        self.assertIn("drawerUses++;", opener)
        self.assertIn('if (drawerOpen && drawerSpec && drawerSpec.kind === "transcript") { drawerUses++; highlight(ids); }', JS)  # a #number with the drawer open
        # a sentence's own click marks its lines too, but it is a click on the paper: the drawer closes
        self.assertNotIn("drawerUses", JS.split("function highlight(")[1].split("\n}")[0])
        close = JS.split("function closeDrawer(returnFocus = true) {")[1].split("\n}")[0]
        self.assertIn("if (!returnFocus) return;", close)
        # the header button and ✕ still close it the old way, giving the focus back
        self.assertIn('onclick: (e) => toggleDrawer("transcript", e.currentTarget)', JS)
        self.assertIn('"aria-keyshortcuts": "Escape", onclick: () => closeDrawer() }', JS)  # in drawerParts, for every content


class WordmarkTest(unittest.TestCase):
    """2026-12-03: the text wordmark became the logo (an inline svg, its text as paths); the
    checks are in test_header_logo_is_inline_svg_named_once."""

    def test_no_text_wordmark_left(self):
        self.assertNotIn('<span class="zh">心港</span>', HTML)
        self.assertNotRegex(CSS, r"\.brand \{[^}]*font-family")


class LegacyDraftConvertTest(ServerCase, unittest.TestCase):
    """Ticket 03: a draft of a template that is no longer open gets a visible 改用 PIE 重新產生."""

    def setUp(self):
        saved = (config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES)
        config.DEFAULT_TEMPLATE, config.ENABLED_TEMPLATES = "PIE", ("PIE", "QUAL")
        self.addCleanup(lambda: (setattr(config, "DEFAULT_TEMPLATE", saved[0]), setattr(config, "ENABLED_TEMPLATES", saved[1])))

    def _legacy(self, sid="C002-S05"):
        status, r = self.call(f"/api/sessions/{sid}/process?template=QUAL", {"discard_edits": True})
        self.assertIn(status, (200, 202), r)
        config.ENABLED_TEMPLATES = ("PIE",)
        status, view = self.call(f"/api/sessions/{sid}/open", {})
        self.assertEqual(status, 200, view)
        return view

    def test_page_source_has_the_button_wired_to_regenerate(self):
        js = (REPO / "web" / "templates.js").read_text(encoding="utf-8")
        row = js[js.index("function legacyDraftRow"):]
        self.assertIn("enabled !== false", row)
        self.assertIn("session.signed", row)
        self.assertIn("改用 ${d.name} 重新產生", row)
        self.assertIn("regenerate(e.currentTarget, d.id)", row)
        self.assertIn("legacyDraftRow()", JS)  # drawn in the draft block, not only in 更多
        self.assertIn("regenerateTemplate()", JS)  # plain 重新產生 of a closed template uses the default
        self.assertIn(".legacy-draft", CSS)

    def test_templates_api_marks_the_default(self):
        config.ENABLED_TEMPLATES = ("PIE", "QUAL")
        status, body = self.call("/api/templates")
        self.assertEqual([(t["id"], t["default"]) for t in body], [("PIE", True), ("QUAL", False)])

    def test_closed_draft_is_marked_and_converts_to_pie_keeping_the_old_one(self):
        view = self._legacy()
        self.assertEqual((view["note"]["template"], view["template"]["enabled"]), ("QUAL", False))
        before = store.get_result("C002-S05")["note"]
        status, r = self.call("/api/sessions/C002-S05/process?template=PIE", {"base_revision": view["revision"]})
        self.assertEqual(status, 200, r)
        self.assertEqual((r["note"]["template"], r["template"]["enabled"]), ("PIE", True))
        self.assertIn("QUAL", json.dumps(before, ensure_ascii=False))
        self.assertEqual(r["superseded_drafts"], [])  # existing rule: only a draft with human edits is kept as a version

    def test_edited_legacy_draft_needs_discard_edits(self):
        view = self._legacy()
        sections = {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v]
                    for k, v in view["note"]["sections"].items()}
        key = next(iter(sections))
        sections[key].append({"text": "心理師自己補上的一句。", "evidence": [], "origin": "ai"})
        status, saved = self.call("/api/sessions/C002-S05/verify",
                                  {"template": "QUAL", "sections": sections, "base_revision": view["revision"]})
        self.assertEqual(status, 200, saved)
        status, body = self.call("/api/sessions/C002-S05/process?template=PIE", {"base_revision": saved["revision"]})
        self.assertEqual(status, 409, body)
        self.assertTrue(body["has_edits"])
        self.assertEqual(store.get_result("C002-S05")["note"]["template"], "QUAL")
        status, r = self.call("/api/sessions/C002-S05/process?template=PIE", {"base_revision": saved["revision"], "discard_edits": True})
        self.assertEqual(status, 200, r)
        self.assertEqual(r["note"]["template"], "PIE")
        self.assertEqual(len(r["superseded_drafts"]), 1)
        self.assertEqual(r["superseded_drafts"][0]["note"]["template"], "QUAL")

    def test_closed_draft_is_never_signed_in_the_old_format(self):
        view = self._legacy()
        sections = {k: [{"text": s["text"], "evidence": s["evidence"], "source": s["source"]} for s in v]
                    for k, v in view["note"]["sections"].items()}
        status, body = self.call("/api/sessions/C002-S05/sign",
                                 {"signed_by": "王心理師", "note": {"template": "QUAL", "sections": sections},
                                  "base_revision": view["revision"]})
        self.assertEqual(status, 409, body)
        self.assertTrue(body["template_closed"])
        self.assertIn("改用 ", body["message_zh"])
        self.assertIsNone(store.get_signature("C002-S05"))
        # the page says so under the button and points at the conversion, before any other item
        todo = JS.split("function signTodo() {")[1].split("\n}")[0]
        self.assertIn("session.template.enabled === false", todo)
        self.assertLess(todo.index("closed: true"), todo.index("if (verifying)"))
        self.assertIn('focusFirst("#legacy-convert")', todo)

    def test_plain_process_of_a_closed_draft_uses_the_default(self):
        view = self._legacy()
        status, r = self.call("/api/sessions/C002-S05/process", {"base_revision": view["revision"]})
        self.assertEqual(status, 200, r)
        self.assertEqual(r["note"]["template"], "PIE")



class LockedScreenTest(ServerCase, unittest.TestCase):
    """Ticket 06: the page a laptop sees while Haven is locked (an explanation), and the one on
    the main PC itself (a passphrase box). Both are built by showLocked() from /api/health."""

    def setUp(self):
        from haven import unlock
        unlock.reset()
        unlock.enter_locked()
        self.addCleanup(unlock.reset)

    def test_the_page_loads_and_health_tells_it_what_to_show(self):
        import urllib.request
        with urllib.request.urlopen(self.base + "/") as r:
            self.assertIn('id="locked"', r.read().decode())
        _, here = self.call("/api/health")
        _, laptop = self.call("/api/health", headers=dict(__import__("helpers").H, **{"X-Forwarded-For": "192.168.1.30"}))
        self.assertEqual((here["locked"], here["local"]), (True, True))   # main PC: passphrase box
        self.assertEqual((laptop["locked"], laptop["local"]), (True, False))  # laptop: explanation only

    def test_source_of_the_two_screens(self):
        block = JS[JS.index("locked mode (ticket 06)"):JS.index("const LIGHTS")]
        self.assertIn("系統尚未解鎖", block)
        self.assertIn("這台裝置不能解鎖", block)          # the laptop's explanation
        self.assertIn("h.local ? lockedForm", block)       # the box only on the main PC
        self.assertIn('post("/api/unlock"', block)
        self.assertIn("h.support_contact", block)
        self.assertNotIn("innerHTML", block)
        self.assertIn('data.error === "locked"', JS)       # any API answer 503 locked brings the screen up
        self.assertIn("if (h.locked)", JS[JS.index("async function start()"):])
        self.assertNotIn("style=", HTML[HTML.index('id="locked"') - 40:HTML.index('id="locked"') + 120])
        self.assertIn("#locked[hidden]", CSS)


if __name__ == "__main__":
    unittest.main()
