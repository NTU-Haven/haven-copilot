"""Demo seed data for scripts/reset_demo.py (ticket 10): three simulated clients with 4-6 sessions
each, their BSRS-5 and CLINICIAN6 questionnaires, and signed PIE3 notes for the issue grid.

Everything here is simulated (scripted transcripts, invented numbers). It writes through the same
functions the app uses: ``assessments.save`` for questionnaires (table ``assessments``, never
clients.json ``scores``) and the real HTTP sign route for the signed notes, so the audit rows,
signature and transcript hash are the ones a therapist's signing makes.

The three stories: C001 gets worse (BSRS-5 9 -> 16, CGI-S 3 -> 5), C002 improves (11 -> 5, CGI-S 5 -> 2),
C003 stays flat (8-9, CGI-S 3). Some items are 未評估 (null) so the dashboard shows gaps.
The latest session of each client stays an unsigned draft.
"""

import json
import socket
import threading
import urllib.error
import urllib.request

from haven import accounts, assessments, config, files, store

SEED_USER = "demo-seed"
SIGNER = "王心理師"

# (client_id, session_no) of every seeded session, in order. Sessions marked SIGN are signed as PIE3.
# C001-S03, C001-S04 and C002-S05 are the files tracked in git; the rest are written here.
SIGN = {"C001": (1, 2), "C002": (1, 2, 3, 4), "C003": (1, 2, 3)}

NEW_CLIENT = {
    "id": "C003", "alias": "小雨（化名）", "age": 34, "presenting_concern": "工作與伴侶關係的壓力、情緒起伏",
    "therapist": "王心理師", "consent": {"recording": True, "signed_on": "2026-10-27"}, "scores": {}, "sessions": [],
}
DATES = {
    "C001": {1: "2026-09-22", 2: "2026-09-29", 5: "2026-11-03", 6: "2026-11-17"},
    "C002": {1: "2026-09-15", 2: "2026-09-22", 3: "2026-09-29", 4: "2026-10-06"},
    "C003": {1: "2026-10-27", 2: "2026-11-03", 3: "2026-11-10", 4: "2026-11-17"},
}
NOTE = "模擬會談，內容為團隊撰寫的腳本，非真實個案，也不是錄音。"

# T = therapist, C = client. A client line with an issue word opens an issue in the rule engine; the
# therapist line after it and the client line after that are its I and E, so the lines alternate.
SCRIPTS = {
    "C001-S01": ["T:這是我們第一次正式談話，想先聽聽你最近最困擾的事。",
                 "C:我最近在公司壓力很大，主管一直把新專案丟給我，每天都要加班。",
                 "T:聽起來工作量已經超過你能負荷的程度了。我們先把這件事記下來。",
                 "C:對，我不知道要怎麼跟主管開口說不。",
                 "T:除了這些，生活上還有哪些地方受到影響？",
                 "C:晚上也睡不好，常常半夜醒來就再也睡不著。",
                 "T:睡不好會讓白天更難應付，之後我們可以一起看看睡前的習慣。",
                 "C:好，我平常睡前都會滑手機到很晚。",
                 "T:下次會談我們繼續談工作上的界線，預約維持每週同一個時間。",
                 "C:好的，謝謝。"],
    "C001-S02": ["T:這一週過得怎麼樣？",
                 "C:還是很忙，主管這週又加了兩個案子，我只好每天留到九點。",
                 "T:你這週有試著跟主管說明目前的工作量嗎？先從一件小事開始就好。",
                 "C:我有想過，但是一直沒有開口。",
                 "T:家裡的狀況呢？",
                 "C:我媽媽一直打電話問我什麼時候回家，我每次都不知道怎麼回答。",
                 "T:聽起來你很在意她的期待，也想保留自己的空間。",
                 "C:嗯，是這樣沒錯。",
                 "T:半夜醒來的情形有改變嗎？",
                 "C:還是常常醒來，醒了就睡不著，一直想著事情。",
                 "T:這是壓力帶來的常見反應，我們可以練習睡前放鬆。",
                 "C:我願意試試看。",
                 "T:下次會談我們看看這週的練習，預約時間照舊。",
                 "C:好的，謝謝。"],
    "C001-S05": ["T:上次到現在，有什麼想先說的嗎？",
                 "C:我這週在公司又被主管當眾念了一頓，回家後整個人很低落。",
                 "T:被當眾指責是很難受的經驗，你的反應很合理。",
                 "C:我自己也覺得，最近越來越沒有力氣。",
                 "T:睡眠這兩週有比較好嗎？",
                 "C:沒有，半夜醒來的次數更多了。",
                 "T:我們把睡眠和工作壓力放在一起看，會比較清楚。",
                 "C:好，我也想知道怎麼辦。",
                 "T:下次會談我們討論要不要安排其他協助，預約照舊。",
                 "C:好的，謝謝。"],
    "C001-S06": ["T:這週最想談的是什麼？",
                 "C:我媽媽又打來說要我回去住，我真的不知道怎麼拒絕。",
                 "T:你想保留自己的生活，同時也不想讓她失望。",
                 "C:對，很兩難。",
                 "T:工作那邊有變化嗎？",
                 "C:主管還是一樣，我每天都在想要不要離職。",
                 "T:先不急著決定，我們可以把考慮的條件一項一項列出來。",
                 "C:好，我回去想一想。",
                 "T:下次會談我們繼續整理這些選擇，預約照舊。",
                 "C:好的，謝謝。"],
    "C002-S01": ["T:這是第一次談話，想聽聽你為什麼想來。",
                 "C:我一站在同學面前報告就全身發抖，這學期有一門課的成績差點因此不及格。",
                 "T:報告的情境讓你很緊張，這很常見，我們會一步一步來。",
                 "C:我真的很怕被人看笑話。",
                 "T:平常跟人相處的情形呢？",
                 "C:我很少跟朋友聯絡，大多一個人吃飯。",
                 "T:一個人的時候會比較自在，也可能少了一些支持。",
                 "C:應該是吧。",
                 "T:下次會談我們從報告前的緊張開始練習，預約維持每週同一個時間。",
                 "C:好的，謝謝。"],
    "C002-S02": ["T:這週有遇到需要上台的場合嗎？",
                 "C:有一堂課老師要我們小組討論，我整堂課都沒敢發言，回家後一直在想這件事。",
                 "T:你已經走進教室參加討論，這本身就是一步。",
                 "C:可是我還是覺得自己很差。",
                 "T:你和朋友有聯絡嗎？",
                 "C:有一個朋友約我吃飯，我拒絕了，因為我怕沒話聊。",
                 "T:我們可以先從短時間的見面開始，不用一次做到很多。",
                 "C:好，我下次試試看。",
                 "T:下次會談我們繼續練習，預約照舊。",
                 "C:好的，謝謝。"],
    "C002-S03": ["T:上次的小練習做得怎麼樣？",
                 "C:我在課堂上舉手發問了一次，雖然聲音很小，老師還是回答我了。",
                 "T:你願意開口，並且得到回應，這是很好的經驗。",
                 "C:對，我自己也很意外。",
                 "T:跟朋友見面呢？",
                 "C:我跟朋友喝了一杯咖啡，大概聊了半小時。",
                 "T:半小時的相處已經足夠累積信心。",
                 "C:嗯，沒有我想像的可怕。",
                 "T:下次會談我們挑一個更有挑戰的情境，預約照舊。",
                 "C:好的，謝謝。"],
    "C002-S04": ["T:這週有什麼想分享的？",
                 "C:我主動報名了期末報告的小組，也跟同學約好要一起準備。",
                 "T:你主動跟別人合作，是很具體的進步。",
                 "C:我自己都覺得有進步，不過報告前還是會緊張。",
                 "T:睡眠有受到影響嗎？",
                 "C:報告前一晚比較難入睡，其他時候都還好。",
                 "T:這是考前常見的反應，我們可以準備一個放鬆的流程。",
                 "C:好，我會試試。",
                 "T:下次會談我們回顧報告當天的狀況，預約照舊。",
                 "C:好的，謝謝。"],
    "C003-S01": ["T:這是第一次談話，想聽聽你最近的狀況。",
                 "C:我跟女友最近常吵架，她說我很少聽她講話。",
                 "T:聽起來你們都很想被對方理解。",
                 "C:我想改，但是不知道從哪裡開始。",
                 "T:工作方面呢？",
                 "C:公司最近重組，我的工作內容變很多，常常加班。",
                 "T:伴侶和工作兩邊的壓力疊在一起，確實不輕鬆。",
                 "C:對，回到家就沒有力氣好好說話。",
                 "T:下次會談我們先談溝通的方式，預約維持每週同一個時間。",
                 "C:好的，謝謝。"],
    "C003-S02": ["T:這週跟女友的相處怎麼樣？",
                 "C:我試著先聽她說完再回答，她好像有注意到，不過還是吵了一次。",
                 "T:你有嘗試新的做法，這是重要的一步，吵架也不代表失敗。",
                 "C:嗯，我會再試試看。",
                 "T:你的情緒起伏呢？",
                 "C:我有時候會突然很煩躁，連小事都會發脾氣。",
                 "T:先注意到這個變化，之後比較容易找到緩解的方法。",
                 "C:好，我會留意一下。",
                 "T:下次會談我們看看煩躁出現的情境，預約照舊。",
                 "C:好的，謝謝。"],
    "C003-S03": ["T:這週有什麼想先說的？",
                 "C:公司這週又調整了組織，我的主管換了人，我不確定自己的位置。",
                 "T:不確定感本身就會讓人不安，我們一起整理你能掌握的部分。",
                 "C:我想先把手上的專案做好。",
                 "T:跟女友的狀況呢？",
                 "C:她說最近有感覺到我比較願意聊，我們這週沒有大吵。",
                 "T:這個變化值得肯定，也值得持續。",
                 "C:嗯，我會繼續。",
                 "T:下次會談我們繼續看工作上的不確定，預約照舊。",
                 "C:好的，謝謝。"],
    "C003-S04": ["T:這週過得怎麼樣？",
                 "C:我最近心情起起伏伏，有時候很好，有時候又很低落。",
                 "T:你願意描述這些起伏，是很好的觀察。",
                 "C:我也想知道原因。",
                 "T:工作那邊有進展嗎？",
                 "C:新主管很多事都要我重做，我很挫折。",
                 "T:我們可以一起想想怎麼跟新主管確認期待。",
                 "C:好，我回去先整理想問的問題。",
                 "T:下次會談我們繼續談這些，預約照舊。",
                 "C:好的，謝謝。"],
}

# BSRS-5 (items 1-5, item 6) and CLINICIAN6 (six scores, None = 未評估) per session number.
BSRS5 = {
    "C001": {1: ([2, 2, 2, 2, 1], 0), 2: ([2, 2, 2, 2, 2], 0), 3: ([2, 2, 2, 2, 2], 1),
             4: ([3, 3, 3, 2, 2], 2), 5: ([3, 3, 3, 3, 2], 2), 6: ([3, 3, 4, 3, 3], 2)},
    "C002": {1: ([3, 3, 2, 2, 1], 0), 2: ([3, 2, 2, 2, 1], 0), 3: ([2, 2, 2, 1, 1], 0),
             4: ([2, 1, 1, 1, 1], 0), 5: ([1, 1, 1, 1, 1], 0)},
    "C003": {1: ([2, 2, 2, 1, 1], 0), 2: ([2, 2, 1, 2, 1], 0), 3: ([2, 2, 2, 1, 2], 0), 4: ([2, 2, 2, 2, 1], 0)},
}
CLINICIAN6 = {
    "C001": {1: [1, 1, 3, 3, 3, 3], 2: [1, 1, 3, 3, 3, 3], 3: [2, 1, 4, 3, 3, 4],
             4: [3, 1, 4, 4, 3, 4], 5: [3, 1, 5, 4, 4, 5], 6: [3, None, 5, 4, 4, 5]},
    "C002": {1: [1, 1, 5, 4, 4, 5], 2: [1, 1, 4, 4, 4, 4], 3: [1, 1, 4, 3, 3, 4],
             4: [1, None, 3, 3, 3, 3], 5: [1, 1, 2, 2, 2, 2]},
    "C003": {1: [1, 1, 3, 3, 2, 3], 2: [1, 1, 3, 3, 2, 3], 3: [1, None, 3, 3, 3, 3], 4: [1, 1, 3, 3, 2, 3]},
}
INVOLVES = {  # item no -> ids, used when the item has a score above 1
    "C001": {3: ["mood", "anxiety", "sleep"], 4: ["work_school"], 5: ["family"]},
    "C002": {3: ["anxiety"], 4: ["work_school"], 5: ["peers"]},
    "C003": {3: ["mood"], 4: ["work_school"], 5: ["partner"]},
}


def session_id(client_id: str, no: int) -> str:
    return f"{client_id}-S{no:02d}"


def _transcript(client_id: str, no: int) -> dict:
    segments, clock = [], 0.0
    for i, line in enumerate(SCRIPTS[session_id(client_id, no)], start=1):
        who, text = line.split(":", 1)
        length = round(max(4.0, len(text) * 0.45), 1)
        segments.append({"id": i, "start": clock, "end": round(clock + length, 1),
                         "speaker": "therapist" if who == "T" else "client", "text": text})
        clock = round(clock + length, 1)
    return {"session_id": session_id(client_id, no), "client_id": client_id, "session_no": no,
            "date": DATES[client_id][no], "simulated": True, "note": NOTE, "segments": segments}


def seed_clients() -> list[str]:
    """Writes the missing transcripts and registers every seeded session in the client records
    (C003 is added). Existing sessions and clients are left as they are. Returns the new session ids."""
    config.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    made = []
    for client_id, dates in DATES.items():
        for no in dates:
            path = config.SESSIONS_DIR / f"{session_id(client_id, no)}.json"
            if not path.exists():
                files.write_private(path, json.dumps(_transcript(client_id, no), ensure_ascii=False, indent=2) + "\n")
                made.append(path.stem)
    clients = json.loads(files.read_private(config.CLIENTS_FILE))
    changed = False
    if not any(c["id"] == NEW_CLIENT["id"] for c in clients):
        clients.append(json.loads(json.dumps(NEW_CLIENT)))
        changed = True
    for c in clients:
        if c["id"] not in BSRS5:
            continue
        # Only sessions that have a transcript; kept in session order (the caseload reads the last one).
        wanted = {session_id(c["id"], no) for no in BSRS5[c["id"]]}
        have = set(c.get("sessions", [])) | {s for s in wanted if (config.SESSIONS_DIR / f"{s}.json").exists()}
        ordered = sorted(have, key=lambda s: int(s.rsplit("S", 1)[1]))
        if ordered != c.get("sessions"):
            c["sessions"], changed = ordered, True
    if changed:
        files.write_private(config.CLIENTS_FILE, json.dumps(clients, ensure_ascii=False, indent=2) + "\n")
    return made


def seed_assessments() -> int:
    """One BSRS-5 and one CLINICIAN6 per seeded session (skipped where one is already current)."""
    saved = 0
    for client_id, by_no in BSRS5.items():
        for no, (items, item6) in by_no.items():
            sid = session_id(client_id, no)
            have = assessments.current(sid)
            if have[assessments.BSRS5] is None:
                assessments.save(client_id, sid, assessments.BSRS5, {"items": items, "suicide_item": item6}, None, SEED_USER)
                saved += 1
            if have[assessments.CLINICIAN6] is None:
                assessments.save(client_id, sid, assessments.CLINICIAN6, {"items": _clinician_items(client_id, no)}, None, SEED_USER)
                saved += 1
    return saved


def _clinician_items(client_id: str, no: int) -> list[dict]:
    out = []
    for item_no, score in enumerate(CLINICIAN6[client_id][no], start=1):
        if score is None:
            out.append({"score": None, "basis": None, "involves": []})
        elif score == 1:
            out.append({"score": 1, "basis": "denied", "involves": []})
        else:
            out.append({"score": score, "basis": "stated" if item_no < 6 else "inferred",
                        "involves": INVOLVES[client_id].get(item_no, [])})
    return out


def _call(base: str, path: str, body: dict | None = None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-Haven": "1", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        with e:
            return e.code, json.load(e)


def sign_notes(orch) -> tuple[list[str], list[str]]:
    """Signs the seeded PIE3 notes through the real sign route of a server started on a free port
    (needs the drafts to exist). Returns (signed ids, ids left unsigned with the reason)."""
    from haven import human_fields, server  # imported late: they read config at import
    saved = (server.ORCH, accounts.required, config.PORT)
    server.ORCH, accounts.required = orch, (lambda: False)  # this script is the machine's operator, not a browser
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        config.PORT = probe.getsockname()[1]  # the Host check compares against config.PORT
    httpd = server.HavenHTTPServer(("127.0.0.1", config.PORT), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{config.PORT}"
    signed, left = [], []
    try:
        for client_id, numbers in SIGN.items():
            for no in numbers:
                sid = session_id(client_id, no)
                if store.get_signature(sid):
                    continue
                status, r = _call(base, f"/api/sessions/{sid}/open", {})
                if status != 200 or r["note"]["template"] != "PIE3":
                    left.append(f"{sid}: draft is not PIE3 ({status})")
                    continue
                sections = {}
                for key, items in r["note"]["sections"].items():
                    sections[key] = []
                    for s in items:
                        text = "下週續談目前的重點。" if human_fields.is_placeholder(s["text"]) else s["text"]
                        d = {"text": text, "evidence": s["evidence"], "source": s["source"]}
                        if "pie" in s:
                            d.update(pie=s["pie"], issue=s["issue"])
                        sections[key].append(d)
                note = {"template": "PIE3", "sections": sections, "issues": r["note"]["issues"],
                        "base_revision": r["revision"], "not_discussed": ["SAFETY"]}
                status, v = _call(base, f"/api/sessions/{sid}/verify", note)
                if status != 200:
                    left.append(f"{sid}: verify {status}")
                    continue
                note["base_revision"] = v["revision"]
                status, sig = _call(base, f"/api/sessions/{sid}/sign", {"signed_by": SIGNER, "note": note, "base_revision": v["revision"]})
                (signed if status == 200 else left).append(sid if status == 200 else f"{sid}: sign {status} {sig.get('error')}")
    finally:
        httpd.shutdown()
        httpd.server_close()
        server.ORCH, accounts.required, config.PORT = saved
    return signed, left
