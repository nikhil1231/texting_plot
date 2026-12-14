from fastapi.testclient import TestClient

from textplot.api import create_app
from textplot.importers import Context, load_path
from textplot.util import LocalTime

UTC = Context(lt=LocalTime("UTC"))


def make_client(tmp_path, *paths):
    app = create_app(str(tmp_path / "b.db"))
    store = app.state.store
    store.set_setting("timezone", "UTC")
    for p in paths:
        sources, _ = load_path(p, UTC)
        store.ingest_all(sources, str(p))
    return TestClient(app), store


def test_source_conversations_and_messages(tmp_path, exports):
    client, store = make_client(tmp_path, exports["messenger"])
    sid = client.get("/api/sources").json()[0]["id"]
    convs = client.get(f"/api/sources/{sid}/conversations").json()
    assert {c["title"] for c in convs} == {"Alice Smith", "Bob Jones"}
    alice = next(c for c in convs if c["title"] == "Alice Smith")
    assert alice["messages"] == 3
    assert alice["last_text"] == "Café ☕" and alice["last_is_me"] == 0   # preview is the newest message
    assert convs[0]["last_ts"] >= convs[1]["last_ts"]                    # newest chat first

    info = client.get(f"/api/conversations/{alice['id']}", params={"source": sid}).json()
    assert info["in_source"] == 3 and info["source_first_ts"] <= info["source_last_ts"]

    page = client.get(f"/api/conversations/{alice['id']}/messages", params={"source": sid}).json()
    texts = [m["text"] for m in page["messages"]]
    assert texts[0] == "first!" and texts[-1] == "Café ☕"               # oldest -> newest
    assert page["messages"][0]["is_me"] == 1 and page["messages"][0]["sender"] is None
    assert page["messages"][-1]["sender"] == "Alice Smith"
    assert not page["has_older"] and not page["has_newer"]

    assert client.get("/api/sources/9999/conversations").status_code == 404
    assert client.get("/api/conversations/9999").status_code == 404


def test_paging_around_and_date(tmp_path, wa_ios_db):
    client, store = make_client(tmp_path, wa_ios_db["db"])
    sid = client.get("/api/sources").json()[0]["id"]
    alice = next(c for c in client.get(f"/api/sources/{sid}/conversations").json() if not c["is_group"])
    url = f"/api/conversations/{alice['id']}/messages"
    newest = client.get(url, params={"source": sid, "limit": 4}).json()
    assert len(newest["messages"]) == 4 and newest["has_older"] and not newest["has_newer"]

    seen = [m["id"] for m in newest["messages"]]
    cur = newest
    while cur["has_older"]:
        cur = client.get(url, params={"source": sid, "limit": 4, "before": cur["messages"][0]["id"]}).json()
        seen = [m["id"] for m in cur["messages"]] + seen
    all_at_once = client.get(url, params={"source": sid, "limit": 300}).json()["messages"]
    assert seen == [m["id"] for m in all_at_once]                     # no gaps, no repeats
    ts = [m["ts"] for m in all_at_once]
    assert ts == sorted(ts)

    mid = all_at_once[5]["id"]
    around = client.get(url, params={"source": sid, "limit": 4, "around": mid}).json()
    assert around["anchor"] == mid and mid in [m["id"] for m in around["messages"]]
    assert around["has_older"] and around["has_newer"]
    after = client.get(url, params={"source": sid, "limit": 2, "after": mid}).json()
    assert [m["id"] for m in after["messages"]] == [m["id"] for m in all_at_once[6:8]]

    dated = client.get(url, params={"source": sid, "date": "2000-01-01"}).json()
    assert dated["messages"][0]["id"] == all_at_once[0]["id"] and dated["anchor"] == all_at_once[0]["id"]
    future = client.get(url, params={"source": sid, "date": "2999-01-01"}).json()
    assert future["messages"][-1]["id"] == all_at_once[-1]["id"]     # past the end -> newest page


def test_messages_limited_to_source_unless_asked(tmp_path, wa_ios_db):
    # The .txt export has two older messages the phone database lacks; both land in one chat.
    client, store = make_client(tmp_path, wa_ios_db["db"], wa_ios_db["txt"])
    srcs = {s["label"]: s["id"] for s in client.get("/api/sources").json()}
    db_sid = next(v for k, v in srcs.items() if "iPhone" in k)
    alice = next(c for c in client.get(f"/api/sources/{db_sid}/conversations").json() if not c["is_group"])
    url = f"/api/conversations/{alice['id']}/messages"
    only_db = client.get(url, params={"source": db_sid}).json()["messages"]
    everything = client.get(url).json()["messages"]
    assert all(m["source_id"] == db_sid for m in only_db)
    assert len(everything) > len(only_db)
    info = client.get(f"/api/conversations/{alice['id']}", params={"source": db_sid}).json()
    assert info["messages"] - info["in_source"] == len(everything) - len(only_db)


def test_search(tmp_path, exports):
    client, store = make_client(tmp_path, exports["root"])
    r = client.get("/api/search", params={"q": "HI"}).json()      # case-insensitive
    assert r["total"] >= 3 and all("hi" in m["text"].lower() for m in r["results"])
    assert all(r["results"][i]["ts"] >= r["results"][i + 1]["ts"] for i in range(len(r["results"]) - 1))
    hit = next(m for m in r["results"] if m["text"] == "snap hi")
    assert hit["conversation_title"] and hit["conversation_id"]

    sid = hit["source_id"]
    scoped = client.get("/api/search", params={"q": "hi", "source": sid}).json()
    assert scoped["results"] and all(m["source_id"] == sid for m in scoped["results"])
    in_chat = client.get("/api/search", params={"q": "hi", "conversation": hit["conversation_id"]}).json()
    assert all(m["conversation_id"] == hit["conversation_id"] for m in in_chat["results"])

    # LIKE wildcards are literal
    assert client.get("/api/search", params={"q": "%"}).json()["total"] == 0
    assert client.get("/api/search", params={"q": "  "}).json() == {"results": [], "total": 0}


def test_days(tmp_path, wa_ios_db):
    client, store = make_client(tmp_path, wa_ios_db["db"], wa_ios_db["txt"])
    srcs = {s["label"]: s["id"] for s in client.get("/api/sources").json()}
    db_sid = next(v for k, v in srcs.items() if "iPhone" in k)
    alice = next(c for c in client.get(f"/api/sources/{db_sid}/conversations").json() if not c["is_group"])
    url = f"/api/conversations/{alice['id']}/days"
    only_db = client.get(url, params={"source": db_sid}).json()["days"]
    everything = client.get(url).json()["days"]
    assert only_db == [["2024-03-01", 11]]
    assert everything[0] == ["2024-02-29", 2] and sum(n for _, n in everything) == 13
