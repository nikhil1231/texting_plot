"""FastAPI app: JSON API under /api, built web UI served from web/dist."""
from __future__ import annotations

import mimetypes
import os
import shutil
import tempfile
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import browse, dumps, stats
from .importers import Context, load_path
from .model import PLATFORMS
from .store import Store

# Windows registries often map .js to text/plain, which browsers refuse for module scripts.
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"

PLATFORM_HELP = {
    "whatsapp": "Every chat at once: make an unencrypted iPhone backup (Apple Devices / Finder) and drop "
                "ChatStorage.sqlite, the backup file 7c7fba66680ef796b916b067077cc246adacf01d, or the whole "
                "backup folder path; also drop ContactsV2.sqlite (backup file b8548dc30aa1030df0ce18ef08b882cf7ab5212f) "
                "to link private ids to phone numbers. One chat: ⋮ → More → Export chat → Without media, then drop the .txt or .zip.",
    "messenger": "Facebook → Settings → Download your information → Messages, format JSON. "
                 "Drop the .zip (or the extracted folder path). End-to-end-encrypted chats: "
                 "Messenger → Settings → Privacy → End-to-end encrypted chats → Message storage → Download.",
    "instagram": "Instagram → Accounts Center → Your information and permissions → Download your information → "
                 "Messages, format JSON. Drop the .zip.",
    "snapchat": "accounts.snapchat.com → My Data → include Chat History, export JSON. Drop the .zip.",
    "skype": "Skype export (messages.json / .tar), or an old desktop main.db.",
    "telegram": "Telegram Desktop → Settings → Advanced → Export Telegram data → Personal chats, "
                "format: Machine-readable JSON. Drop result.json.",
    "imessage": "macOS: ~/Library/Messages/chat.db (copy it first; needs Full Disk Access).",
    "bbm": "BlackBerry Messenger CSV chat history files.",
    "csv": "Any CSV with columns timestamp, sender, conversation (+ optional text, platform, is_me).",
}


class Jobs:
    def __init__(self):
        self.jobs: dict = {}
        self.lock = threading.Lock()

    def start(self, label: str, fn) -> str:
        jid = uuid.uuid4().hex[:10]
        job = {"id": jid, "label": label, "status": "running", "started": time.time(),
               "results": [], "error": None, "detected": {}}
        self.jobs[jid] = job

        def run():
            try:
                fn(job)
                job["status"] = "done"
            except Exception as e:  # surfaced to the UI
                job["status"] = "error"
                job["error"] = f"{type(e).__name__}: {e}"
                traceback.print_exc()
            job["finished"] = time.time()

        threading.Thread(target=run, daemon=True).start()
        return jid


class PathImport(BaseModel):
    path: str
    platform: Optional[str] = None


class Merge(BaseModel):
    target: int
    others: List[int]
    prefer_full_name: bool = False


class PersonPatch(BaseModel):
    name: Optional[str] = None
    hidden: Optional[bool] = None
    is_me: Optional[bool] = None


class Assign(BaseModel):
    person_id: Optional[int] = None


class Dismiss(BaseModel):
    a: int
    b: int


class SettingsBody(BaseModel):
    timezone: Optional[str] = None
    my_names: Optional[List[str]] = None


class AliasMap(BaseModel):
    mapping: dict


class DumpBody(BaseModel):
    path: str
    platform: Optional[str] = None


def create_app(db_path: str = "textplot.db") -> FastAPI:
    store = Store(db_path)
    jobs = Jobs()
    app = FastAPI(title="textplot")
    app.state.store = store

    @app.get("/health")
    def health():
        store.con.execute("SELECT 1").fetchone()
        return {"ok": True}

    def filters(platforms: Optional[str], start: Optional[str], end: Optional[str], direction: str,
                kinds: Optional[str] = None) -> stats.Filters:
        return stats.Filters((platforms or "").split(","), start, end, direction, (kinds or "").split(","))

    def run_import(job, paths, platform, origin):
        ctx = Context(lt=store.local_time())
        sources, detected = load_path(paths, ctx, platform)
        job["detected"] = detected
        if not sources:
            raise ValueError("No supported chat exports found. " + (
                f"Detected files: {detected}" if detected else "Nothing recognisable in that location."))
        for s in sorted(sources, key=lambda s: s.owner is None):
            job["results"].append(store.ingest(s, origin))

    # ---------------------------------------------------------------- meta
    @app.get("/api/platforms")
    def platforms():
        return [{"id": k, "name": v, "help": PLATFORM_HELP.get(k, "")} for k, v in PLATFORMS.items()]

    @app.get("/api/settings")
    def get_settings():
        return {"timezone": store.get_setting("timezone"), "my_names": store.get_setting("my_names", []),
                "me": dict(store.con.execute("SELECT id, name FROM persons WHERE is_me = 1").fetchone())}

    @app.put("/api/settings")
    def put_settings(body: SettingsBody):
        with store.lock:
            if body.timezone is not None:
                tz = body.timezone.strip() or None
                if tz:
                    try:
                        from zoneinfo import ZoneInfo
                        ZoneInfo(tz)
                    except Exception:
                        raise HTTPException(400, f"Unknown timezone {tz!r}")
                if tz != store.get_setting("timezone"):
                    store.set_setting("timezone", tz)
                    store.recompute_local_fields()
            if body.my_names is not None:
                store.set_setting("my_names", [n.strip() for n in body.my_names if n.strip()])
        return get_settings()

    # ---------------------------------------------------------------- sources
    @app.get("/api/sources")
    def sources():
        return [dict(r) for r in store.con.execute(
            "SELECT s.*, (SELECT MIN(day) FROM messages WHERE source_id = s.id) AS first_day, "
            "(SELECT MAX(day) FROM messages WHERE source_id = s.id) AS last_day "
            "FROM sources s ORDER BY imported_at DESC")]

    @app.delete("/api/sources/{sid}")
    def delete_source(sid: int):
        store.delete_source(sid)
        return {"ok": True}

    # ---------------------------------------------------------------- message browser
    @app.get("/api/sources/{sid}/conversations")
    def source_conversations(sid: int):
        if not store.con.execute("SELECT 1 FROM sources WHERE id = ?", (sid,)).fetchone():
            raise HTTPException(404, "No such source")
        return browse.conversations(store, sid)

    @app.get("/api/conversations/{cid}")
    def conversation(cid: int, source: Optional[int] = None):
        c = browse.conversation(store, cid, source)
        if not c:
            raise HTTPException(404, "No such conversation")
        return c

    @app.get("/api/conversations/{cid}/messages")
    def conversation_messages(cid: int, source: Optional[int] = None, before: Optional[int] = None,
                              after: Optional[int] = None, around: Optional[int] = None,
                              date: Optional[str] = None, limit: int = 120):
        return browse.messages(store, cid, source, before, after, around, date, limit)

    @app.get("/api/conversations/{cid}/days")
    def conversation_days(cid: int, source: Optional[int] = None):
        return {"days": browse.days(store, cid, source)}

    @app.get("/api/search")
    def search(q: str, source: Optional[int] = None, conversation: Optional[int] = None, limit: int = 200):
        return browse.search(store, q, source, conversation, limit)

    @app.post("/api/import/path")
    def import_path(body: PathImport):
        p = Path(os.path.expanduser(body.path.strip().strip('"')))
        if not p.exists():
            raise HTTPException(400, f"Path not found: {p}")
        jid = jobs.start(str(p), lambda job: run_import(job, [p], body.platform or None, str(p)))
        return {"job": jid}

    @app.post("/api/import/upload")
    async def import_upload(files: List[UploadFile] = File(...), platform: Optional[str] = Form(None)):
        tmp = Path(tempfile.mkdtemp(prefix="textplot-up-"))
        names = []
        for i, uf in enumerate(files):
            # keep relative folder structure for folder uploads (webkitdirectory)
            rel = (uf.filename or f"file{i}").replace("\\", "/").lstrip("/")
            rel = "/".join(part for part in rel.split("/") if part not in ("", ".", ".."))
            dest = tmp / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with open(dest, "wb") as out:
                shutil.copyfileobj(uf.file, out)
            names.append(rel)
        label = names[0] if len(names) == 1 else f"{len(names)} files"

        def work(job):
            try:
                run_import(job, [tmp], platform or None, "upload: " + label)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)

        return {"job": jobs.start(label, work)}

    @app.get("/api/jobs/{jid}")
    def job(jid: str):
        if jid not in jobs.jobs:
            raise HTTPException(404)
        return jobs.jobs[jid]

    # ---------------------------------------------------------------- stats
    @app.get("/api/summary")
    def summary(platforms: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None):
        return stats.summary(store, filters(platforms, start, end, "all"))

    @app.get("/api/entities")
    def entities():
        return stats.entities(store)

    @app.get("/api/timeseries")
    def timeseries(series: str = "all", bucket: str = "month", metric: str = "messages",
                   platforms: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None,
                   direction: str = "all", kinds: Optional[str] = None):
        if bucket not in stats.BUCKETS:
            raise HTTPException(400, "bad bucket")
        specs = [s for s in series.split(",") if s]
        if specs == ["platforms"]:
            specs = [f"platform:{r[0]}" for r in store.con.execute(
                "SELECT platform, COUNT(*) FROM conversations GROUP BY 1 ORDER BY 2 DESC")]
        try:
            return stats.timeseries(store, specs, bucket, metric, filters(platforms, start, end, direction, kinds))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/heatmap")
    def heatmap(series: str = "all", platforms: Optional[str] = None, start: Optional[str] = None,
                end: Optional[str] = None, direction: str = "all"):
        return stats.heatmap(store, series, filters(platforms, start, end, direction))

    @app.get("/api/calendar")
    def calendar(series: str = "all", platforms: Optional[str] = None, direction: str = "all"):
        return stats.calendar(store, series, filters(platforms, None, None, direction))

    @app.get("/api/ranking")
    def ranking(bucket: str = "year", top: int = 10, platforms: Optional[str] = None):
        if bucket not in ("year", "month"):
            raise HTTPException(400, "bad bucket")
        return stats.ranking(store, bucket, top, filters(platforms, None, None, "all"))

    @app.get("/api/person/{pid}")
    def person(pid: int, platforms: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None):
        try:
            return stats.person_detail(store, pid, filters(platforms, start, end, "all"))
        except KeyError:
            raise HTTPException(404)

    @app.get("/api/group/{cid}/strangers")
    def group_strangers(cid: int):
        return {"visible": store.group_strangers(cid), "hidden": store.group_strangers(cid, hidden=True)}

    @app.post("/api/group/{cid}/hide-strangers")
    def hide_group_strangers(cid: int):
        return {"hidden": len(store.group_strangers(cid, hide=True))}

    @app.post("/api/group/{cid}/unhide-strangers")
    def unhide_group_strangers(cid: int):
        return {"unhidden": store.unhide_group_strangers(cid)}

    @app.get("/api/group/{cid}")
    def group(cid: int, platforms: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None):
        try:
            return stats.group_detail(store, cid, filters(platforms, start, end, "all"))
        except KeyError:
            raise HTTPException(404)

    # ---------------------------------------------------------------- identities
    @app.get("/api/people")
    def people(q: Optional[str] = None):
        by_handle, by_person = store.message_counts()
        rows = [dict(r) for r in store.con.execute("SELECT p.id, p.name, p.is_me, p.hidden FROM persons p")]
        for r in rows:
            c = by_person.get(r["id"]) or {"dm": 0, "group": 0}
            r["dm_messages"], r["group_messages"] = c["dm"], c["group"]
        rows.sort(key=lambda r: (-r["is_me"], -r["dm_messages"], -r["group_messages"]))
        handles = {}
        for h in store.con.execute("SELECT h.id, h.platform, h.handle, h.display_name, h.person_id FROM handles h"):
            h = dict(h)
            c = by_handle.get(h["id"]) or {"dm": 0, "group": 0}
            h["dm_messages"], h["group_messages"] = c["dm"], c["group"]
            h["messages"] = c["dm"] + c["group"]
            handles.setdefault(h["person_id"], []).append(h)
        out = []
        for r in rows:
            d = r
            d["handles"] = sorted(handles.get(r["id"], []), key=lambda h: -h["messages"])
            if q:
                ql = q.lower()
                if ql not in d["name"].lower() and not any(
                        ql in (h["handle"] or "").lower() or ql in (h["display_name"] or "").lower()
                        for h in d["handles"]):
                    continue
            out.append(d)
        return out

    @app.get("/api/people/suggestions")
    def suggestions():
        sugg = store.suggestions(limit=200)
        _, by_person = store.message_counts()
        ids = {s["a"] for s in sugg} | {s["b"] for s in sugg}
        info = {}
        for pid in ids:
            p = store.con.execute("SELECT id, name FROM persons WHERE id = ?", (pid,)).fetchone()
            hs = [dict(h) for h in store.con.execute(
                "SELECT platform, handle, display_name FROM handles WHERE person_id = ?", (pid,))]
            c = by_person.get(pid) or {"dm": 0, "group": 0}
            info[pid] = {"id": pid, "name": p["name"], "handles": hs, "messages": c["dm"] + c["group"],
                         "dm_messages": c["dm"], "group_messages": c["group"]}
        return [{**s, "a": info[s["a"]], "b": info[s["b"]]} for s in sugg]

    @app.post("/api/people/suggestions/dismiss")
    def dismiss(body: Dismiss):
        store.dismiss_suggestion(body.a, body.b)
        return {"ok": True}

    @app.post("/api/people/merge")
    def merge(body: Merge):
        try:
            return {"id": store.merge_persons(body.target, body.others, body.prefer_full_name)}
        except KeyError:
            raise HTTPException(404)

    @app.patch("/api/people/{pid}")
    def patch_person(pid: int, body: PersonPatch):
        if body.is_me:
            store.set_me(pid)
            return {"ok": True}
        store.update_person(pid, body.name, body.hidden)
        return {"ok": True}

    @app.post("/api/handles/{hid}/assign")
    def assign(hid: int, body: Assign):
        try:
            return {"person_id": store.assign_handle(hid, body.person_id)}
        except KeyError:
            raise HTTPException(404)

    @app.post("/api/people/alias-map")
    def alias_map(body: AliasMap):
        return {"merged": store.apply_alias_map(body.mapping)}

    @app.get("/api/conversations/unresolved")
    def unresolved():
        rows = store.con.execute(
            "SELECT c.id, c.title, c.platform, c.message_count FROM conversations c "
            "WHERE c.is_group = 0 AND c.counterpart_id IS NULL AND c.message_count > 0 AND EXISTS ("
            " SELECT 1 FROM members mb JOIN handles h ON h.id = mb.handle_id JOIN persons p ON p.id = h.person_id"
            " WHERE mb.conversation_id = c.id AND p.is_me = 0) "
            "ORDER BY c.message_count DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["members"] = [dict(m) for m in store.con.execute(
                "SELECT p.id, p.name, h.handle FROM members mb JOIN handles h ON h.id = mb.handle_id "
                "JOIN persons p ON p.id = h.person_id WHERE mb.conversation_id = ?", (r["id"],))]
            out.append(d)
        return out

    # ---------------------------------------------------------------- personal data dumps
    def dump_root(did: str) -> Path:
        try:
            return Path(dumps.get_dump(store, did)["path"]).resolve()  # stored paths may be relative
        except KeyError:
            raise HTTPException(404, "Unknown data dump")

    @app.get("/api/dumps")
    def list_dumps():
        out = []
        for d in dumps.list_dumps(store):
            root = Path(d["path"]).resolve()
            d = dict(d, available=root.is_dir())
            if d["available"]:
                d["profile"] = dumps.profile(root)
            out.append(d)
        return out

    @app.post("/api/dumps")
    def add_dump(body: DumpBody):
        try:
            return dumps.add_dump(store, body.path, body.platform or None)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/dumps/{did}")
    def remove_dump(did: str):
        dumps.remove_dump(store, did)
        return {"ok": True}

    @app.get("/api/dumps/{did}/tree")
    def dump_tree(did: str):
        root = dump_root(did)
        if not root.is_dir():
            raise HTTPException(404, f"Folder is gone: {root}")
        return dumps.tree(root)

    @app.get("/api/dumps/{did}/file")
    def dump_file(did: str, path: str):
        root = dump_root(did)
        try:
            p = dumps.safe_path(root, path)
        except PermissionError:
            raise HTTPException(403)
        if not p.is_file() or p.suffix.lower() != ".json":
            raise HTTPException(404)
        try:
            return dict(dumps.load_file(p), path=path)
        except (ValueError, UnicodeDecodeError) as e:
            raise HTTPException(422, f"Could not read {path}: {e}")

    @app.get("/api/dumps/{did}/gallery")
    def dump_gallery(did: str, path: str):
        root = dump_root(did)
        try:
            return {"path": path, "title": dumps.humanize(Path(path).name or "Media"), "items": dumps.gallery(root, path)}
        except PermissionError:
            raise HTTPException(403)
        except FileNotFoundError:
            raise HTTPException(404)

    @app.get("/api/dumps/{did}/media")
    def dump_media(did: str, path: str):
        root = dump_root(did)
        try:
            p = dumps.safe_path(root, path)
        except PermissionError:
            raise HTTPException(403)
        if not p.is_file() or p.suffix.lower() not in dumps.MEDIA_EXT:
            raise HTTPException(404)
        return FileResponse(p, headers={"Cache-Control": "max-age=86400"})

    # ---------------------------------------------------------------- web UI
    if WEB_DIST.exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/{path:path}")
        def spa(path: str):
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404, f"Unknown API route /{path} (is the server older than the web build? Restart it.)")
            f = WEB_DIST / path
            if path and f.is_file() and WEB_DIST in f.resolve().parents:
                return FileResponse(f)
            return FileResponse(WEB_DIST / "index.html")

    return app
