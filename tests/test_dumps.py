import json

from fastapi.testclient import TestClient

from textplot.api import create_app


def w(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data), encoding="utf-8")


def test_facebook_and_instagram_dumps(tmp_path):
    fb = tmp_path / "facebook-sam-12_12_2026-abc"
    w(fb / "connections" / "friends" / "your_friends.json",
      {"friends_v2": [{"name": "Alice Smith", "timestamp": 1700000000}, {"name": "Bob", "timestamp": 1600000000}]})
    w(fb / "preferences" / "preferences" / "privacy_settings.json", {"media": [], "label_values": [
        {"label": "Settings", "dict": [{"label": "Who can see your future posts?", "value": "Friends"}]}]})
    w(fb / "personal_information" / "profile_information" / "profile_information.json",
      {"profile_v2": {"name": {"full_name": "Sam Owner"}, "birthday": {"year": 1990, "month": 2, "day": 3}}})
    w(fb / "your_facebook_activity" / "messages" / "inbox" / "alice_1" / "message_1.json", {"messages": []})
    w(fb / "your_facebook_activity" / "messages" / "messaging_settings.json",
      {"media": [], "label_values": [{"label": "Read receipts", "value": "On"}]})
    (fb / "your_facebook_activity" / "posts" / "media" / "Profilepictures_1").mkdir(parents=True)
    (fb / "your_facebook_activity" / "posts" / "media" / "Profilepictures_1" / "p.jpg").write_bytes(b"\xff\xd8")
    ig = tmp_path / "instagram-sam"
    w(ig / "connections" / "followers_and_following" / "followers_1.json", [
        {"title": "", "media_list_data": [], "string_list_data": [
            {"href": "https://www.instagram.com/alice", "value": "alice", "timestamp": 1700000000}]}])
    w(ig / "your_instagram_activity" / "likes" / "liked_posts.json", {"likes_media_likes": []})

    c = TestClient(create_app(str(tmp_path / "t.db")))
    d = c.post("/api/dumps", json={"path": str(fb)}).json()
    assert d["platform"] == "facebook"
    assert c.post("/api/dumps", json={"path": str(ig)}).json()["platform"] == "instagram"
    assert c.post("/api/dumps", json={"path": str(tmp_path / "nope")}).status_code == 400
    dumps = c.get("/api/dumps").json()
    assert len(dumps) == 2 and dumps[0]["profile"]["name"] == "Sam Owner"
    assert dumps[0]["profile"]["picture"].endswith("p.jpg")

    tree = c.get(f"/api/dumps/{d['id']}/tree").json()
    pages = {p["path"]: p for cat in tree["categories"] for s in cat["sections"] for p in s["pages"]}
    assert "your_facebook_activity/messages/messaging_settings.json" in pages
    assert not any("inbox" in p for p in pages)                    # chats stay with the importers
    assert pages["connections/friends/your_friends.json"]["count"] == 2
    assert pages["your_facebook_activity/posts/media/Profilepictures_1"]["kind"] == "gallery"
    assert tree["categories"][0]["title"] == "Personal information"

    f = c.get(f"/api/dumps/{d['id']}/file", params={"path": "connections/friends/your_friends.json"}).json()
    assert f["subtitle"] == "Friends" and f["root"]["t"] == "list"
    assert f["root"]["items"][0] == {"t": "rec", "fields": [["Name", {"t": "text", "v": "Alice Smith"}]],
                                     "time": 1700000000.0}
    f = c.get(f"/api/dumps/{d['id']}/file", params={"path": "preferences/preferences/privacy_settings.json"}).json()
    assert f["root"]["fields"][0][1]["fields"] == [["Who can see your future posts?", {"t": "text", "v": "Friends"}]]
    assert c.get(f"/api/dumps/{d['id']}/file", params={"path": "../../etc/passwd"}).status_code == 403
    assert c.get(f"/api/dumps/{d['id']}/media", params={
        "path": "your_facebook_activity/posts/media/Profilepictures_1/p.jpg"}).status_code == 200

    igd = [x for x in dumps if x["platform"] == "instagram"][0]
    f = c.get(f"/api/dumps/{igd['id']}/file", params={"path": "connections/followers_and_following/followers_1.json"}).json()
    item = f["root"]["items"][0]
    assert item["time"] == 1700000000.0 and item["fields"][0][1]["href"] == "https://www.instagram.com/alice"


def test_snapchat_dump(tmp_path):
    sc = tmp_path / "snapchat-sam"
    w(sc / "json" / "account.json", {"Basic Information": {"Username": "sam1", "Name": "Sam",
                                                           "Creation Date": "2013-07-14 12:07:03 UTC"}})
    w(sc / "json" / "chat_history.json", {"alice": []})
    w(sc / "json" / "friends.json", {"Friends": [
        {"Username": "alice", "Display Name": "Alice", "Creation Timestamp": "2017-11-24 08:17:48 UTC"}]})
    w(sc / "json" / "memories_history.json", {"Saved Media": [
        {"Date": "2025-10-04 08:53:42 UTC", "Media Type": "Image"}]})
    (sc / "memories").mkdir()
    (sc / "memories" / "2019-04-03_abc-main.jpg").write_bytes(b"\xff\xd8")
    (sc / "memories" / "2021-01-01_def-main.mp4").write_bytes(b"\0")
    (sc / "chat_media").mkdir()
    (sc / "chat_media" / "x.jpg").write_bytes(b"\xff\xd8")
    c = TestClient(create_app(tmp_path / "t.db"))
    d = c.post("/api/dumps", json={"path": str(sc)}).json()
    assert d["platform"] == "snapchat"
    listed = c.get("/api/dumps").json()[0]
    assert listed["profile"]["username"] == "sam1" and listed["profile"]["joined"]
    t = c.get(f"/api/dumps/{d['id']}/tree").json()
    pages = {p["path"]: (cat["id"], p) for cat in t["categories"] for s in cat["sections"] for p in s["pages"]}
    assert "json/chat_history.json" not in pages and "chat_media" not in pages
    assert pages["json/friends.json"][0] == "connections" and pages["memories"][1]["count"] == 2
    mem = c.get(f"/api/dumps/{d['id']}/file", params={"path": "json/memories_history.json"}).json()["root"]
    item = mem["items"][0] if mem["t"] == "list" else mem
    assert item["time"] and all(label != "Date" for label, _ in item["fields"])
    g = c.get(f"/api/dumps/{d['id']}/gallery", params={"path": "memories"}).json()
    assert [i["name"][:4] for i in g["items"]] == ["2021", "2019"]  # newest first


def test_dump_stored_by_relative_path(tmp_path, monkeypatch):
    """A dump path relative to the working directory (as the deployed copy stores them) still
    serves its tree and media, and re-adding the folder finds the same dump."""
    sc = tmp_path / "data" / "snapchat-sam"
    w(sc / "json" / "account.json", {"Basic Information": {"Username": "sam1"}})
    w(sc / "json" / "chat_history.json", {"alice": []})
    w(sc / "json" / "friends.json", {"Friends": []})
    (sc / "memories").mkdir()
    (sc / "memories" / "2019-04-03_abc-main.jpg").write_bytes(b"\xff\xd8")
    monkeypatch.chdir(tmp_path)
    c = TestClient(create_app(tmp_path / "t.db"))
    d = c.post("/api/dumps", json={"path": str(sc)}).json()
    store = c.app.state.store
    store.set_setting("data_dumps", [dict(d, path="data/snapchat-sam")])
    assert c.get("/api/dumps").json()[0]["available"]
    assert c.get(f"/api/dumps/{d['id']}/tree").status_code == 200
    g = c.get(f"/api/dumps/{d['id']}/gallery", params={"path": "memories"}).json()
    assert [i["uri"] for i in g["items"]] == ["memories/2019-04-03_abc-main.jpg"]
    assert c.get(f"/api/dumps/{d['id']}/media", params={"path": g["items"][0]["uri"]}).status_code == 200
    assert c.post("/api/dumps", json={"path": str(sc)}).json()["id"] == d["id"]
