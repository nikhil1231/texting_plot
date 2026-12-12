import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from textplot import stats
from textplot.api import create_app
from textplot.importers import Context, load_path
from textplot.store import Store
from textplot.util import LocalTime

UTC = Context(lt=LocalTime("UTC"))


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.db")
    s.set_setting("timezone", "UTC")
    return s


def ingest(store, path, **kw):
    sources, _ = load_path(path, UTC, **kw)
    return store.ingest_all(sources, str(path))


def person_by_name(store, name):
    r = store.con.execute("SELECT id FROM persons WHERE name = ?", (name,)).fetchone()
    return r[0] if r else None


def test_ingest_everything_links_alice(store, exports):
    results = ingest(store, exports["root"])
    assert all(r["owner"] for r in results), results
    # every account owner became "me"
    me_handles = {r[0] for r in store.con.execute(
        "SELECT h.handle FROM handles h JOIN persons p ON p.id = h.person_id WHERE p.is_me = 1")}
    assert {"Sam Owner", "Sam O", "sam.owner", "user111", "live:sam.owner", "(me)", "BBBB2222"} <= me_handles
    # the me person took the owner's real name
    assert store.con.execute("SELECT name FROM persons WHERE is_me = 1").fetchone()[0] == "Sam Owner"
    # 'Alice Smith' / 'alice_smith' / live:alice.smith (display 'Alice Smith') auto-link into one person
    alice = person_by_name(store, "Alice Smith")
    plats = {r[0] for r in store.con.execute("SELECT platform FROM handles WHERE person_id = ?", (alice,))}
    assert {"whatsapp", "messenger", "instagram", "snapchat", "telegram", "skype", "csv"} <= plats
    d = stats.person_detail(store, alice)
    assert d["messages"] > 15 and d["sent"] > 0 and d["received"] > 0
    assert {p["platform"] for p in d["platforms"]} >= {"whatsapp", "messenger", "telegram"}
    s = stats.summary(store)
    assert s["unresolved_dms"]["conversations"] == 0
    assert s["top_people"][0]["name"] == "Alice Smith"


def test_reimport_is_deduplicated(store, exports):
    first = ingest(store, exports["wa_android"])[0]
    again = ingest(store, exports["wa_android"])[0]
    assert first["messages"] == 8 and again["messages"] == 0 and again["duplicates"] == 8
    assert again["source_id"] is None  # empty re-import leaves no source row
    assert store.con.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 1


def test_overlapping_export_adds_only_new(store, exports, tmp_path):
    ingest(store, exports["wa_android"])
    newer = tmp_path / "WhatsApp Chat with Alice Smith.txt"
    newer.write_text(exports["wa_android"].read_text(encoding="utf-8") +
                     "3/20/24, 8:00\u202fPM - Alice Smith: brand new\n", encoding="utf-8")
    r = ingest(store, newer)[0]
    assert r["messages"] == 1 and r["duplicates"] == 8


def test_delete_source_cleans_up(store, exports):
    r = ingest(store, exports["instagram"])[0]
    store.delete_source(r["source_id"])
    assert store.con.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
    assert store.con.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 0
    assert store.con.execute("SELECT COUNT(*) FROM persons WHERE is_me = 0").fetchone()[0] == 0


def test_merge_split_and_suggestions(store, exports):
    store.SUGGEST_MIN_GROUP_ONLY = 1  # the sample WhatsApp Bob only wrote in a group
    ingest(store, exports["messenger"])
    ingest(store, exports["wa_ios_zip"])
    # 'Bob Jones' auto-linked across messenger + whatsapp
    bob = person_by_name(store, "Bob Jones")
    assert store.con.execute("SELECT COUNT(*) FROM handles WHERE person_id = ?", (bob,)).fetchone()[0] == 2
    # split the whatsapp handle off, then it should come back as a suggestion
    wa = store.con.execute("SELECT id FROM handles WHERE person_id = ? AND platform = 'whatsapp'", (bob,)).fetchone()[0]
    new = store.assign_handle(wa, None)
    assert new != bob
    sugg = store.suggestions()
    assert any({s["a"], s["b"]} == {bob, new} and s["reason"] == "identical name" for s in sugg)
    store.dismiss_suggestion(bob, new)
    assert not any({s["a"], s["b"]} == {bob, new} for s in store.suggestions())
    target = store.merge_persons(new, [bob])
    assert store.con.execute("SELECT COUNT(*) FROM handles WHERE person_id = ?", (target,)).fetchone()[0] == 2
    assert store.con.execute("SELECT COUNT(*) FROM persons WHERE id = ?", (bob,)).fetchone()[0] == 0


def test_merge_prefers_full_name(store, exports, tmp_path):
    ingest(store, exports["messenger"])
    p = tmp_path / "WhatsApp Chat with alice.txt"
    p.write_text("01/03/2024, 10:00 - alice: hi\n01/03/2024, 10:01 - Sam Owner: hi\n", encoding="utf-8")
    ingest(store, p)
    short = person_by_name(store, "alice")
    full = person_by_name(store, "Alice Smith")
    assert short and full and short != full
    t = store.merge_persons(short, [full], prefer_full_name=True)
    assert store.con.execute("SELECT name FROM persons WHERE id = ?", (t,)).fetchone()[0] == "Alice Smith"


def test_owner_unknown_then_set_me(store, tmp_path):
    p = tmp_path / "WhatsApp Chat with Zed.txt"
    p.write_text("01/03/2024, 10:00 - Zed: hi\n01/03/2024, 10:01 - Pat: yo\n", encoding="utf-8")
    r = ingest(store, p)[0]
    assert r["owner"] == "Pat"  # the participant who isn't the chat title
    # and if it had been wrong, marking someone as me fixes attribution
    zed = person_by_name(store, "Zed")
    store.set_me(zed)
    assert store.con.execute("SELECT COUNT(*) FROM messages WHERE is_me = 1").fetchone()[0] == 2


def test_alias_map(store, exports):
    ingest(store, exports["messenger"])
    ingest(store, exports["snapchat"])
    n = store.apply_alias_map({"alice_smith": "Alice S.", "Alice Smith": "Alice S."})
    assert n >= 1
    pid = person_by_name(store, "Alice S.")
    assert store.con.execute("SELECT COUNT(DISTINCT platform) FROM handles WHERE person_id = ?", (pid,)).fetchone()[0] == 2


def test_timezone_shifts_days(store, exports):
    ingest(store, exports["wa_android"])
    late = store.con.execute("SELECT day, hour FROM messages WHERE text = 'line one\nline two'").fetchone()
    assert tuple(late) == ("2024-03-13", 23)
    store.set_setting("timezone", "Asia/Tokyo")
    store.recompute_local_fields()
    late = store.con.execute("SELECT day, hour FROM messages WHERE text = 'line one\nline two'").fetchone()
    assert tuple(late) == ("2024-03-14", 8)


# ---------------------------------------------------------------------------- API

@pytest.fixture
def client(tmp_path):
    app = create_app(str(tmp_path / "api.db"))
    app.state.store.set_setting("timezone", "UTC")
    return TestClient(app)


def wait_job(client, jid):
    for _ in range(200):
        j = client.get(f"/api/jobs/{jid}").json()
        if j["status"] != "running":
            return j
        import time
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_api_end_to_end(client, exports):
    j = wait_job(client, client.post("/api/import/path", json={"path": str(exports["root"])}).json()["job"])
    assert j["status"] == "done", j
    assert len(j["results"]) == 10

    s = client.get("/api/summary").json()
    assert s["messages"] > 30 and s["people"] >= 3
    alice = s["top_people"][0]
    assert alice["name"] == "Alice Smith"

    ts = client.get("/api/timeseries", params={"series": f"person:{alice['id']},all,platforms", "bucket": "week"})
    assert ts.status_code == 400  # 'platforms' is only valid alone
    ts = client.get("/api/timeseries", params={"series": f"person:{alice['id']},all", "bucket": "day",
                                               "direction": "sent"}).json()
    assert len(ts["series"]) == 2 and len(ts["buckets"]) == len(ts["series"][0]["values"])
    assert ts["series"][1]["total"] >= ts["series"][0]["total"] > 0
    plats = client.get("/api/timeseries", params={"series": "platforms", "bucket": "month"}).json()
    assert {x["key"] for x in plats["series"]} >= {"platform:whatsapp", "platform:telegram"}

    f = client.get("/api/timeseries", params={"series": "all", "bucket": "year", "platforms": "telegram"}).json()
    assert f["series"][0]["total"] == 3  # service message excluded

    assert len(client.get("/api/heatmap").json()["grid"]) == 7
    assert client.get("/api/calendar", params={"series": f"person:{alice['id']}"}).json()["days"]
    assert client.get("/api/ranking").json()["periods"]
    d = client.get(f"/api/person/{alice['id']}").json()
    assert d["person"]["name"] == "Alice Smith" and d["first_message"]
    g = client.get("/api/entities").json()["groups"]
    assert g and client.get(f"/api/group/{g[0]['id']}").json()["members"]

    people = client.get("/api/people").json()
    assert people[0]["is_me"] == 1
    srcs = client.get("/api/sources").json()
    assert len(srcs) == 10
    assert client.delete(f"/api/sources/{srcs[0]['id']}").json()["ok"]
    assert len(client.get("/api/sources").json()) == 9


def test_api_upload_zip_and_folder(client, exports):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in exports["instagram"].rglob("*.json"):
            z.write(p, "instagram-sam/" + p.relative_to(exports["instagram"]).as_posix())
    r = client.post("/api/import/upload", files=[("files", ("export.zip", buf.getvalue(), "application/zip"))])
    j = wait_job(client, r.json()["job"])
    assert j["status"] == "done" and j["results"][0]["platform"] == "instagram"
    # folder upload: relative paths with subdirectories, path traversal neutralised
    files = [("files", ("snapchat/json/chat_history.json", exports["snapchat"].joinpath("json/chat_history.json").read_bytes(), "application/json")),
             ("files", ("../../evil/chat_history.json", b"{}", "application/json"))]
    j = wait_job(client, client.post("/api/import/upload", files=files).json()["job"])
    assert j["status"] == "done" and j["results"][0]["platform"] == "snapchat"


def test_api_identity_endpoints(client, exports):
    client.app.state.store.SUGGEST_MIN_GROUP_ONLY = 1
    wait_job(client, client.post("/api/import/path", json={"path": str(exports["messenger"])}).json()["job"])
    wait_job(client, client.post("/api/import/path", json={"path": str(exports["wa_ios_zip"])}).json()["job"])
    people = {p["name"]: p for p in client.get("/api/people").json()}
    bob = people["Bob Jones"]
    wa = [h for h in bob["handles"] if h["platform"] == "whatsapp"][0]
    new = client.post(f"/api/handles/{wa['id']}/assign", json={"person_id": None}).json()["person_id"]
    assert any({s["a"]["id"], s["b"]["id"]} == {bob["id"], new} for s in client.get("/api/people/suggestions").json())
    assert client.post("/api/people/merge", json={"target": bob["id"], "others": [new]}).status_code == 200
    assert client.patch(f"/api/people/{bob['id']}", json={"name": "Robert"}).status_code == 200
    assert any(p["name"] == "Robert" for p in client.get("/api/people").json())
    assert client.put("/api/settings", json={"timezone": "Not/AZone"}).status_code == 400
    assert client.put("/api/settings", json={"timezone": "Europe/London", "my_names": ["Sam"]}).json()["my_names"] == ["Sam"]
    assert client.post("/api/import/path", json={"path": "Z:/definitely/missing"}).status_code == 400


def test_whatsapp_db_replaces_txt_export(store, wa_ios_db):
    r1 = ingest(store, wa_ios_db["txt"])[0]
    assert r1["messages"] == 13
    alice = person_by_name(store, "Alice Smith")
    store.update_person(alice, name="Alice S.")  # an edit the user made that must survive

    r2 = ingest(store, wa_ios_db["dir"])[0]
    assert r2["replaced"] == 11  # the overlapping span of the export
    convs = store.con.execute("SELECT id, title FROM conversations WHERE platform = 'whatsapp' "
                              "AND is_group = 0").fetchall()
    assert len(convs) == 1
    n = store.con.execute("SELECT COUNT(*) FROM messages WHERE conversation_id = ?", (convs[0][0],)).fetchone()[0]
    assert n == 2 + 11  # the export's older messages + the database's
    # Alice's new phone-number handle joined the person she already was
    pid = store.con.execute("SELECT person_id FROM handles WHERE handle = '+61400000001'").fetchone()[0]
    assert pid == alice
    assert store.con.execute("SELECT name FROM persons WHERE id = ?", (alice,)).fetchone()[0] == "Alice S."

    # importing the export again after the database adds nothing
    r3 = ingest(store, wa_ios_db["txt"])[0]
    assert r3["messages"] == 2 or r3["source_id"] is None
    n2 = store.con.execute("SELECT COUNT(*) FROM messages WHERE conversation_id = ?", (convs[0][0],)).fetchone()[0]
    assert n2 == n


def test_whatsapp_address_book_links_private_ids(store, wa_ios_db):
    def person(h):
        return store.con.execute("SELECT p.id, p.name FROM handles h JOIN persons p ON p.id = h.person_id "
                                 "WHERE h.handle = ?", (h,)).fetchone()
    # address book first: nothing to link yet, so the link waits for the chats
    r = ingest(store, wa_ios_db["book"])[0]
    assert r["linked"] == 0 and r["source_id"] is None
    r = ingest(store, wa_ios_db["db"].parent)[0]
    assert r["linked"] == 1
    assert person("+61400000004")[0] == person("lid:55555")[0]
    assert person("lid:55555")[1] == "Dave Davies"


def test_whatsapp_backup_folder_links_in_one_go(store, wa_ios_db):
    results = ingest(store, wa_ios_db["dir"])
    assert [r["linked"] for r in results] == [0, 1]
    pids = {r[0] for r in store.con.execute(
        "SELECT person_id FROM handles WHERE handle IN ('+61400000004', 'lid:55555')")}
    assert len(pids) == 1
    # no suggestion left to make by hand for Dave
    assert not [s for s in store.suggestions() if s["a"] in pids or s["b"] in pids]


def test_person_page_lists_shared_groups(store, wa_ios_db):
    ingest(store, wa_ios_db["db"].parent)
    pid = store.con.execute("SELECT person_id FROM handles WHERE handle = '+61400000003'").fetchone()[0]
    d = stats.person_detail(store, pid)
    assert d["messages"] == 0  # Carol has no 1:1 chat with us
    assert [(g["title"], g["sent"]) for g in d["groups"]] == [("Group Fun", 1)]


def test_hide_group_strangers(store, wa_ios_db):
    ingest(store, wa_ios_db["db"].parent)
    cid = store.con.execute("SELECT id FROM conversations WHERE title = 'Group Fun'").fetchone()[0]
    names = {p["name"] for p in store.group_strangers(cid)}
    assert "Alice Smith" not in names  # we have a 1:1 chat with Alice
    assert {"Bob", "Carol"} <= names
    assert len(store.group_strangers(cid, hide=True)) == len(names)
    assert store.group_strangers(cid) == []
    hidden = {r[0] for r in store.con.execute("SELECT name FROM persons WHERE hidden = 1")}
    assert hidden == names
    assert not [s for s in store.suggestions() if store.con.execute(
        "SELECT hidden FROM persons WHERE id IN (?, ?) AND hidden = 1", (s["a"], s["b"])).fetchone()]
    assert len(store.group_strangers(cid, hidden=True)) == len(names)
    assert store.unhide_group_strangers(cid) == len(names)
    assert {p["name"] for p in store.group_strangers(cid)} == names


def test_move_only_handle_of_a_dm_partner(store, exports):
    """Moving someone's only handle onto another person used to hit a foreign key error,
    because their 1:1 chat still named them as its partner."""
    ingest(store, exports["root"])
    hid, pid = store.con.execute(
        "SELECT h.id, h.person_id FROM handles h JOIN conversations c ON c.counterpart_id = h.person_id "
        "WHERE c.is_group = 0 "
        "AND (SELECT COUNT(*) FROM handles x WHERE x.person_id = h.person_id) = 1 LIMIT 1").fetchone()
    target = store.con.execute("SELECT id FROM persons WHERE is_me = 0 AND id != ? LIMIT 1", (pid,)).fetchone()[0]
    assert store.assign_handle(hid, target) == target
    assert store.con.execute("SELECT 1 FROM persons WHERE id = ?", (pid,)).fetchone() is None
    assert store.con.execute("SELECT counterpart_id FROM conversations WHERE counterpart_id = ?", (pid,)).fetchone() is None
    import pytest
    with pytest.raises(KeyError):
        store.assign_handle(hid, 10 ** 9)


def test_suggestions_skip_noise(store):
    """Pairs a person would want to see, and the noise big group chats used to add."""
    from textplot.model import ParsedSource
    T = 1709294400
    src = ParsedSource("whatsapp", "w")
    src.owner = "(me)"
    def chat(key, who, n, group=False, others=()):
        c = src.conv(key, key)
        c.is_group = group
        c.participants |= {"(me)", who, *others}
        for i in range(n):
            src.add(key, who, T + i * 60 + hash(key) % 50, f"{key} {i}", "text")
    src.display_names.update({"+1": "Ossian", "+2": "Josh", "+3": "Josh", "+4": "Shami", "+5": "Max Haines"})
    chat("dm-ossian", "+1", 20)
    chat("dm-josh", "+2", 20)
    chat("group", "+3", 1, group=True, others=("+4",))        # Josh again, 1 group message
    chat("dm-shami", "+4", 20)
    chat("dm-max", "+5", 20)
    store.ingest(src)
    m = ParsedSource("messenger", "m")
    m.owner = "Me Myself"
    for key, who in (("ok", "Ossian Keith"), ("sa", "Shamil Amirov"), ("mh", "Max Haines")):
        c = m.conv(key, key)
        c.participants |= {"Me Myself", who}
        for i in range(20):
            m.add(key, who, T + i, f"{key} {i}", "text")
    store.ingest(m)
    names = dict(store.con.execute("SELECT id, name FROM persons"))
    got = {frozenset((names[s["a"]], names[s["b"]])): s["reason"] for s in store.suggestions()}
    assert got.get(frozenset(("Ossian", "Ossian Keith"))) == "first name matches"
    assert frozenset(("Josh", "Josh")) not in got              # 1 group message, and same platform
    assert frozenset(("Shami", "Shamil Amirov")) not in got    # 'Shami' is not 'Shamil'


def test_people_table_numbers_add_up(client, exports):
    wait_job(client, client.post("/api/import/path", json={"path": str(exports["root"])}).json()["job"])
    rows = client.get("/api/people").json()
    assert any(r["dm_messages"] for r in rows) and any(r["group_messages"] for r in rows)
    for r in rows:
        assert sum(h["dm_messages"] for h in r["handles"]) == r["dm_messages"], r
        assert sum(h["group_messages"] for h in r["handles"]) == r["group_messages"], r


def _fb_thread(root, folder, title, participants, msgs):
    import json
    d = root / "messages" / "inbox" / folder
    d.mkdir(parents=True)
    (d / "message_1.json").write_text(json.dumps({
        "participants": [{"name": p} for p in participants], "title": title,
        "thread_path": f"inbox/{folder}",
        "messages": [{"sender_name": s, "timestamp_ms": t, "content": c} for s, t, c in msgs]}), encoding="utf-8")


def test_newer_messenger_export_reconciles_renumbered_threads(store, tmp_path):
    """A newer Facebook export renumbers chat folders, blanks deactivated accounts' names
    and drops the 'type' field. Shared messages are matched by exact timestamp, not doubled."""
    T = 1_600_000_000_000
    old, new = tmp_path / "old", tmp_path / "new"
    alice = [("Alice Smith" if i % 2 else "Sam Owner", T + i * 1000, f"msg {i}") for i in range(10)]
    _fb_thread(old, "alicesmith_x1y2z3", "Alice Smith", ["Alice Smith", "Sam Owner"], alice)
    _fb_thread(old, "bobjones_q9q9q9", "Bob Jones", ["Bob Jones", "Sam Owner"],
               [("Bob Jones", T + 5, "hi"), ("Sam Owner", T + 7, "yo"), ("Bob Jones", T + 9, "ok")])
    ingest(store, old)

    later = [("" if s == "Alice Smith" else s, t, c) for s, t, c in alice]
    later += [("", T + 99_000, "still here"), ("Sam Owner", T + 99_500, "Sam Owner left the group.")]
    _fb_thread(new, "10208624846373296", "", ["", "Sam Owner"], later)
    # Bob renamed himself; an unrelated chat with him only exists in the new export
    _fb_thread(new, "bobjones_7777", "Robert Jones", ["Robert Jones", "Sam Owner"],
               [("Robert Jones", T + 5, "hi"), ("Sam Owner", T + 7, "yo"), ("Robert Jones", T + 9, "ok"),
                ("Robert Jones", T + 50_000, "new")])
    _fb_thread(new, "bobgroup_1", "Bob & co", ["Robert Jones", "Sam Owner", "Carol"],
               [("Robert Jones", T + 60_000, "group hi"), ("Carol", T + 61_000, "hey")])
    r = {x["label"]: x for x in ingest(store, new)}["Messenger"]
    assert r["messages"] == 5 and r["duplicates"] == 13

    con = store.con
    convs = dict(con.execute("SELECT external_key, title FROM conversations"))
    assert convs["alicesmith_x1y2z3"] == "Alice Smith"          # stored key and title kept
    assert "10208624846373296" not in convs
    alice_pid = person_by_name(store, "Alice Smith")
    row = con.execute("SELECT h.person_id, m.kind FROM messages m JOIN handles h ON h.id = m.handle_id "
                      "WHERE m.text = 'still here'").fetchone()
    assert row[0] == alice_pid                                   # credited to Alice, not "Facebook user"
    assert con.execute("SELECT kind FROM messages WHERE text LIKE '%left the group.'").fetchone()[0] == "system"
    assert con.execute("SELECT counterpart_id FROM conversations WHERE external_key = 'alicesmith_x1y2z3'"
                       ).fetchone()[0] == alice_pid
    assert not con.execute("SELECT 1 FROM persons WHERE name = 'Facebook user'").fetchone()
    # Robert Jones is Bob Jones: one person, group message included
    bob = person_by_name(store, "Bob Jones") or person_by_name(store, "Robert Jones")
    assert con.execute("SELECT COUNT(DISTINCT person_id) FROM handles WHERE handle IN ('Bob Jones', 'Robert Jones')"
                       ).fetchone()[0] == 1
    assert con.execute("SELECT h.person_id FROM messages m JOIN handles h ON h.id = m.handle_id "
                       "WHERE m.text = 'group hi'").fetchone()[0] == bob


def test_newer_snapchat_export_replaces_legacy_stubs(store, tmp_path):
    """A 2019-style export (no text, whole seconds, group messages under the group's name) and a
    newer one (text, millisecond times stored in 'Created(microseconds)') describe the same chats."""
    import json
    from datetime import datetime, timezone

    def iso(t):
        return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    T = 1554596321.925
    old = tmp_path / "old_snap"
    old.mkdir()
    (old / "chat_history.json").write_text(json.dumps({
        "Received Chat History": [
            {"From": "alice.s", "Media Type": "TEXT", "Created": iso(round(T + 60))},
            {"From": "THE GROUP", "Media Type": "TEXT", "Created": iso(round(T + 120))},  # from bob, in a group
            {"From": "alice.s", "Media Type": "TEXT", "Created": iso(T + 900)},  # never saved: stays
        ],
        "Sent Chat History": [
            {"To": "alice.s", "Media Type": "TEXT", "Created": iso(round(T) - 2)},  # logged 2 s early
            {"To": "me.myself", "Media Type": "TEXT", "Created": iso(T + 1000)},  # a note to self
        ]}))
    r = ingest(store, old)[0]
    assert r["messages"] == 5

    new = tmp_path / "snapchat_new" / "json"
    new.mkdir(parents=True)
    ms = lambda t: int(t * 1000)  # noqa: E731
    row = lambda frm, t, text, title=None, me=False: {  # noqa: E731
        "From": frm, "Media Type": "TEXT", "Created": iso(t), "Content": text, "Conversation Title": title,
        "IsSender": me, "Created(microseconds)": ms(t), "IsSaved": True, "Media IDs": ""}
    (new / "chat_history.json").write_text(json.dumps({
        "alice.s": [row("me.myself", T, "hi alice", me=True), row("alice.s", T + 60.3, "hey")],
        "9f3b-group": [row("bob.b", T + 119.6, "group hello", title="New group name")],
    }))
    (new / "account.json").write_text(json.dumps({"Basic Information": {"Username": "me.myself", "Name": "Me"}}))
    (new / "friends.json").write_text(json.dumps({"Friends": [
        {"Username": "alice.s", "Display Name": "Alice Smith"}, {"Username": "bob.b", "Display Name": "Bob"}]}))
    r = ingest(store, new)[0]
    assert r["messages"] == 3 and r["replaced"] == 3
    rows = store.con.execute("SELECT ts, text, is_me FROM messages ORDER BY ts").fetchall()
    assert [(x["text"], x["is_me"]) for x in rows] == [
        ("hi alice", 1), ("hey", 0), ("group hello", 0), (None, 0), (None, 1)]
    assert abs(rows[0]["ts"] - T) < 0.01  # milliseconds, not microseconds
    # the bare usernames now carry their friends-list names; the owner's old contact is me
    assert person_by_name(store, "Alice Smith") and not person_by_name(store, "alice.s")
    assert store.con.execute("SELECT p.is_me FROM handles h JOIN persons p ON p.id = h.person_id "
                             "WHERE h.handle = 'me.myself'").fetchone()[0] == 1
    # importing it again changes nothing
    again = ingest(store, new)[0]
    assert again["messages"] == 0 and again["replaced"] == 0
