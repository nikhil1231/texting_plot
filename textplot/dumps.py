"""Personal-data dumps ("Download your information" from Facebook and Instagram, "My Data" from Snapchat).

Separate from the chat statistics: a dump is a folder on disk that is browsed in place. Every JSON
file in it is turned into a small, uniform tree of nodes the UI can render without knowing Meta's
many file shapes:

  {"t": "text", "v": str}          {"t": "num", "v": n}          {"t": "bool", "v": b}
  {"t": "time", "v": epoch_s}      {"t": "link", "v": str, "href": url}
  {"t": "media", "uri": path relative to the dump root, "v": caption}
  {"t": "list", "items": [node]}
  {"t": "rec", "title": str?, "time": epoch_s?, "fields": [[label, node], ...]}

Chat threads are left out: they belong to the message importers.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Optional

from .util import fix_mojibake, parse_iso

PLATFORMS = {"facebook": "Facebook", "instagram": "Instagram", "snapchat": "Snapchat"}
# Snapchat puts every JSON file in one json/ folder: group them by file name instead.
SNAP_CATEGORIES = {
    "account": "personal_information", "user_profile": "personal_information", "bitmoji": "personal_information",
    "cameos_metadata": "personal_information", "account_history": "personal_information",
    "friends": "connections", "ranking": "connections",
    "memories_history": "memories", "custom_sticker": "memories",
    "location_history": "location", "snap_map_places_history": "location",
    "connected_apps": "apps_and_settings", "feature_emails": "apps_and_settings",
}
SNAP_SKIP = {"chat_history", "snap_history"}  # chats: imported as messages
MEDIA_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".heic", ".mp4", ".mov", ".webm"}
# Chat-thread folders inside a messages/ directory: imported as messages, not browsed here.
THREAD_DIRS = {"inbox", "archived_threads", "filtered_threads", "message_requests", "e2ee_cutover",
               "photos", "stickers_used", "videos", "audio", "files", "gifs"}
CATEGORY_ORDER = ["personal_information", "connections", "memories", "location", "your_facebook_activity", "your_instagram_activity",
                  "media", "logged_information", "security_and_login_information", "preferences",
                  "ads_information", "apps_and_websites_off_of_facebook", "apps_and_websites_off_of_instagram",
                  "apps_and_settings"]
BRANDS = {"facebook": "Facebook", "instagram": "Instagram", "meta": "Meta", "messenger": "Messenger",
          "ip": "IP", "id": "ID", "ids": "IDs", "faq": "FAQ", "url": "URL", "qr": "QR", "ai": "AI"}
_VERSION = re.compile(r"_v\d+$")
_MONTH_DIR = re.compile(r"20\d\d(0[1-9]|1[0-2])")  # Instagram files media by month: media/posts/201609


def humanize(key: str) -> str:
    """'apps_and_websites_off_of_facebook' -> 'Apps and websites off of Facebook'."""
    key = _VERSION.sub("", Path(key).stem if key.endswith(".json") else key)
    key = re.sub(r"_\d{6,}$", "", key)  # media folders end in an internal id
    month = re.fullmatch(r"(20\d\d)(0[1-9]|1[0-2])", key)  # Instagram media folders: 201609
    if month:
        import calendar
        return f"{calendar.month_abbr[int(month.group(2))]} {month.group(1)}"
    key = re.sub(r"(?<=[a-z])_\d$", "", key)  # followers_1.json -> Followers
    key = {"Profilepictures": "profile_pictures", "Coverphotos": "cover_photos",
           "Timelinephotos": "timeline_photos", "Mobileuploads": "mobile_uploads"}.get(key, key)
    words = [w for w in re.split(r"[_\s]+", key) if w]
    out = [BRANDS.get(w.lower(), w) for w in words]
    if out and out[0] == out[0].lower():
        out[0] = out[0][:1].upper() + out[0][1:]
    return " ".join(out)


# ---------------------------------------------------------------------------------- registry
def list_dumps(store) -> list:
    return store.get_setting("data_dumps", []) or []


def detect(path: Path) -> tuple[Path, str]:
    """Find the dump root (a zip often extracts into one wrapper folder) and its platform."""
    root = path
    for _ in range(2):
        kids = [k for k in root.iterdir() if not k.name.startswith(".")] if root.is_dir() else []
        if len(kids) == 1 and kids[0].is_dir():
            root = kids[0]
    names = {k.name for k in root.iterdir()} if root.is_dir() else set()
    if "your_instagram_activity" in names or "apps_and_websites_off_of_instagram" in names or (
            "media" in names and "your_facebook_activity" not in names):
        return root, "instagram"
    if names & {"your_facebook_activity", "personal_information", "logged_information", "connections"}:
        return root, "facebook"
    if _is_snapchat(root):
        return root, "snapchat"
    raise ValueError("This doesn't look like a Facebook, Instagram or Snapchat data export folder.")


def _is_snapchat(root: Path) -> bool:
    return (root / "json" / "account.json").exists() and (
        (root / "json" / "chat_history.json").exists() or (root / "json" / "snap_history.json").exists())


def add_dump(store, path: str, platform: Optional[str] = None, label: Optional[str] = None) -> dict:
    p = Path(os.path.expanduser(path.strip().strip('"'))).resolve()
    if not p.is_dir():
        raise ValueError(f"Not a folder: {p} (extract the .zip first)")
    root, plat = detect(p)
    plat = platform or plat
    dumps = list_dumps(store)
    for d in dumps:
        if Path(d["path"]).resolve() == root.resolve():
            return d
    d = {"id": uuid.uuid4().hex[:8], "platform": plat, "path": str(root), "added": time.time(),
         "label": label or root.name, "exported": _export_time(root)}
    store.set_setting("data_dumps", dumps + [d])
    return d


def remove_dump(store, did: str) -> None:
    store.set_setting("data_dumps", [d for d in list_dumps(store) if d["id"] != did])


def get_dump(store, did: str) -> dict:
    for d in list_dumps(store):
        if d["id"] == did:
            return d
    raise KeyError(did)


def _export_time(root: Path) -> Optional[float]:
    import datetime as dt
    m = re.search(r"(\d{1,2})_(\d{1,2})_(\d{4})", root.name)  # facebook-name-12_12_2026-XXXX
    iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", root.name)   # instagram-name-2026-12-12-XXXX
    try:
        if m:
            return dt.datetime(int(m.group(3)), int(m.group(2)), int(m.group(1))).timestamp()
        if iso:
            return dt.datetime(int(iso.group(1)), int(iso.group(2)), int(iso.group(3))).timestamp()
    except ValueError:
        pass
    try:
        return root.stat().st_mtime
    except OSError:
        return None


def safe_path(root: Path, rel: str) -> Path:
    """Resolve a path inside the dump; anything that escapes it is refused."""
    p = (root / rel).resolve()
    if p != root.resolve() and root.resolve() not in p.parents:
        raise PermissionError(rel)
    return p


# ---------------------------------------------------------------------------------- tree
def _excluded(parts: tuple) -> bool:
    for i, part in enumerate(parts[:-1]):
        if part == "messages" and i + 1 < len(parts) - 1 and parts[i + 1] in THREAD_DIRS:
            return True
        if part == "messages" and i + 2 < len(parts):
            return True  # anything deeper inside messages/ is a chat thread
    return False


_TREE_CACHE: dict = {}


def tree(root: Path) -> dict:
    """Categories (top-level folders) -> sections (sub-folders) -> pages (JSON files, galleries)."""
    root = Path(root)
    key = (str(root), root.stat().st_mtime)
    if key in _TREE_CACHE:
        return _TREE_CACHE[key]
    cats: dict = {}
    snap = _is_snapchat(root)
    for dirpath, dirs, files in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        parts = rel_dir.parts
        if _excluded(parts + ("x",)) or (snap and parts and parts[0] in ("chat_media", "html")):
            dirs[:] = []
            continue
        dirs.sort()
        media = [f for f in files if Path(f).suffix.lower() in MEDIA_EXT and "-overlay." not in f]
        jsons = sorted(f for f in files if f.lower().endswith(".json"))
        cat = parts[0] if parts else "_root"
        section = "/".join(parts[1:]) if len(parts) > 1 else ""
        for f in jsons:
            rel = (rel_dir / f).as_posix()
            if snap and parts == ("json",):
                stem = Path(f).stem
                if stem in SNAP_SKIP:
                    continue
                cat, section = SNAP_CATEGORIES.get(stem, "other"), ""
            try:
                summary = _summarize(root / rel)
            except Exception as e:  # a broken file shouldn't hide the rest
                summary = {"count": None, "error": str(e)}
            cats.setdefault(cat, {}).setdefault(section, []).append(
                {"path": rel, "title": humanize(f), "kind": "json", **summary})
        if media and not (parts and "messages" in parts):
            if len(parts) > 2 and _MONTH_DIR.fullmatch(parts[-1]):
                # one gallery for all the months, filed where the parent folder would be
                parts = parts[:-1]
                section = "/".join(parts[1:])
                gal_path = Path(*parts).as_posix()
            else:
                gal_path = rel_dir.as_posix()
            pages = cats.setdefault(cat, {}).setdefault(section, [])
            prev = next((g for g in pages if g["kind"] == "gallery" and g["path"] == gal_path), None)
            if prev:
                prev["count"] += len(media)
            else:
                pages.append({"path": gal_path, "title": humanize(parts[-1]) if parts else "Media",
                              "kind": "gallery", "count": len(media)})
    order = {c: i for i, c in enumerate(CATEGORY_ORDER)}
    out = []
    for cat in sorted(cats, key=lambda c: (order.get(c, 99), c)):
        sections = [{"id": s, "title": humanize(s.split("/")[-1]) if s else "", "pages": pages}
                    for s, pages in sorted(cats[cat].items())]
        out.append({"id": cat, "title": "General" if cat == "_root" else humanize(cat), "sections": sections,
                    "pages": sum(len(s["pages"]) for s in sections)})
    res = {"categories": out}
    _TREE_CACHE.clear()
    _TREE_CACHE[key] = res
    return res


def _summarize(p: Path) -> dict:
    root = load_file(p)["root"]
    if root["t"] == "list":
        return {"count": len(root["items"]), "shape": "list"}
    if root["t"] == "rec":
        return {"count": len(root["fields"]), "shape": "record"}
    return {"count": 1, "shape": "value"}


# ---------------------------------------------------------------------------------- normalize
_FILE_CACHE: dict = {}


def load_file(p: Path) -> dict:
    st = p.stat()
    key = (str(p), st.st_mtime, st.st_size)
    if key not in _FILE_CACHE:
        if len(_FILE_CACHE) > 64:
            _FILE_CACHE.clear()
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        title, root = _unwrap(data)
        _FILE_CACHE[key] = {"title": humanize(p.name), "subtitle": title, "root": root}
    return _FILE_CACHE[key]


def _unwrap(data):
    """A file is usually {"friends_v2": [...]} or a label_values object; peel the wrapper."""
    if isinstance(data, dict):
        keys = [k for k, v in data.items() if not _empty(v)]
        if len(keys) == 1 and isinstance(data[keys[0]], (list, dict)) and keys[0] not in ("label_values",):
            return humanize(keys[0]), _lift(node(data[keys[0]]))
    return None, _lift(node(data))


def _lift(n: dict) -> dict:
    """A record holding nothing but one list (e.g. 'Advertisers': [...]) is shown as that list."""
    if n["t"] == "rec" and len(n["fields"]) == 1 and n["fields"][0][1]["t"] == "list" and not n.get("time"):
        lst = dict(n["fields"][0][1])
        lst["label"] = n["fields"][0][0]
        return lst
    return n


def _empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _is_time_key(k: str) -> bool:
    k = k.lower()
    return (k in ("timestamp", "time", "timestamp_value", "verification_time", "creation_time", "start_time",
                  "end_time", "last_active_time", "last_modified", "date")
            or k.endswith(("_timestamp", "_time", "_at")))


def _time(v) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        return None
    if v > 1e11:
        v = v / 1000.0
    return float(v) if 1e8 < v < 4e9 else None


def _scalar(v, key: str = "") -> dict:
    if isinstance(v, bool):
        return {"t": "bool", "v": v}
    if isinstance(v, (int, float)):
        t = _time(v) if _is_time_key(key) else None
        return {"t": "time", "v": t} if t else {"t": "num", "v": v}
    s = fix_mojibake(str(v))
    if s.startswith(("http://", "https://")):
        return {"t": "link", "v": s, "href": s}
    if Path(s).suffix.lower() in MEDIA_EXT and "/" in s and " " not in s:
        return {"t": "media", "uri": s, "v": ""}
    if _UTC_TEXT.fullmatch(s):  # Snapchat: '2017-11-24 08:17:48 UTC', '2026/12/08 23:24:03 UTC'
        try:
            return {"t": "time", "v": parse_iso(s.replace("/", "-"))}
        except ValueError:
            pass
    return {"t": "text", "v": s}


_UTC_TEXT = re.compile(r"\d{4}[-/]\d\d[-/]\d\d \d\d:\d\d:\d\d UTC")


def node(v, key: str = "") -> dict:
    if isinstance(v, list):
        items = [node(x, key) for x in v if not _empty(x)]
        if len(items) == 1 and items[0]["t"] not in ("rec",) and key not in ("",):
            return items[0]
        return {"t": "list", "items": items}
    if not isinstance(v, dict):
        return _scalar(v, key)
    if "label_values" in v:
        return _label_values(v)
    if "string_map_data" in v or "string_list_data" in v:
        return _instagram(v)
    if "uri" in v and isinstance(v["uri"], str):
        return {"t": "media", "uri": v["uri"], "v": fix_mojibake(v.get("title") or v.get("description") or ""),
                "time": _time(v.get("creation_timestamp"))}
    keys = [k for k in v if not _empty(v[k])]
    if len(keys) == 1 and keys[0] in ("text", "value", "name") and not isinstance(v[keys[0]], (dict, list)):
        return _scalar(v[keys[0]], keys[0])
    if set(keys) == {"href", "text"} or set(keys) == {"href", "value"}:
        return {"t": "link", "v": fix_mojibake(v.get("text") or v.get("value")), "href": v["href"]}
    if set(keys) <= {"latitude", "longitude"} and keys:
        return {"t": "text", "v": f"{v.get('latitude')}, {v.get('longitude')}"}
    rec = {"t": "rec", "fields": []}
    for k in keys:
        val = v[k]
        if k == "title" and isinstance(val, str):
            rec["title"] = fix_mojibake(val)
        elif _is_time_key(k) and _time(val) and "time" not in rec and k in ("timestamp", "time"):
            rec["time"] = _time(val)
        else:
            rec["fields"].append([humanize(k), _collapse(node(val, k))])
    if "time" not in rec:
        # Snapchat-style records: {"Date": "2019-04-03 08:10:51 UTC", ...} sort by that date
        for i, (label, n) in enumerate(rec["fields"]):
            if n["t"] == "time" and label.lower() in _DATE_LABELS:
                rec["time"] = n["v"]
                del rec["fields"][i]
                break
    return rec


_DATE_LABELS = {"date", "created", "time", "creation timestamp", "date created", "timestamp", "date and time"}


_WRAPPER_LABELS = {"", "Data", "Text", "Value", "Name"}  # a real question ('Who can see…?') is kept


def _collapse(n: dict) -> dict:
    """Nested wrappers with a single field ({"data": [{"text": x}]}) are just their value."""
    while (n["t"] == "rec" and len(n["fields"]) == 1 and not n.get("title") and not n.get("time")
           and n["fields"][0][0] in _WRAPPER_LABELS):
        n = n["fields"][0][1]
    if n["t"] == "list":
        n = dict(n, items=[_collapse(i) for i in n["items"]])
        if len(n["items"]) == 1 and n["items"][0]["t"] != "rec":
            n = n["items"][0]
    return n


def _lv_entry(e: dict) -> Optional[dict]:
    if "timestamp_value" in e:
        t = _time(e["timestamp_value"])
        return {"t": "time", "v": t} if t else None
    if "vec" in e:
        items = [x for x in (_lv_entry(i) if isinstance(i, dict) else node(i) for i in e["vec"]) if x]
        return {"t": "list", "items": items}
    if "dict" in e:
        fields = []
        for d in e["dict"]:
            n = _lv_entry(d) if isinstance(d, dict) else node(d)
            if n:
                fields.append([fix_mojibake(d.get("label") or "") if isinstance(d, dict) else "", n])
        r = {"t": "rec", "fields": fields}
        if e.get("title") and e.get("title") != e.get("label") and "label" in e:
            r["title"] = fix_mojibake(e["title"])
        return _collapse(r) if fields else None
    if "href" in e and e.get("href"):
        return {"t": "link", "v": fix_mojibake(e.get("value") or e["href"]), "href": e["href"]}
    if "value" in e:
        return None if _empty(e["value"]) else _scalar(e["value"], e.get("label") or "")
    if "media" in e and e["media"]:
        return node(e["media"])
    return None


def _label_values(v: dict) -> dict:
    rec = {"t": "rec", "fields": []}
    if v.get("title"):
        rec["title"] = fix_mojibake(v["title"])
    t = _time(v.get("timestamp"))
    if t:
        rec["time"] = t
    for e in v.get("label_values", []):
        if not isinstance(e, dict):
            continue
        n = _lv_entry(e)
        label = fix_mojibake(e.get("label") or e.get("title") or "")
        if n is None:
            if label and not any(k in e for k in ("value", "vec", "dict", "timestamp_value")):
                rec["fields"].append(["", {"t": "text", "v": label}])  # a bare label is itself the datum
            continue
        rec["fields"].append([label, _collapse(n)])
    for m in v.get("media") or []:
        rec["fields"].append(["Media", node(m)])
    if v.get("fbid"):
        rec["fields"].append(["ID", {"t": "text", "v": str(v["fbid"])}])
    return rec


def _instagram(v: dict) -> dict:
    rec = {"t": "rec", "fields": []}
    if v.get("title"):
        rec["title"] = fix_mojibake(v["title"])
    for label, d in (v.get("string_map_data") or {}).items():
        label = fix_mojibake(label)
        if not isinstance(d, dict):
            continue
        if d.get("href"):
            rec["fields"].append([label, {"t": "link", "v": fix_mojibake(d.get("value") or d["href"]), "href": d["href"]}])
        elif not _empty(d.get("value")):
            rec["fields"].append([label, _scalar(d["value"], label)])
        elif _time(d.get("timestamp")):
            rec["fields"].append([label, {"t": "time", "v": _time(d["timestamp"])}])
    for d in v.get("string_list_data") or []:
        if d.get("href") or d.get("value"):
            val = fix_mojibake(d.get("value") or d.get("href"))
            n = {"t": "link", "v": val, "href": d["href"]} if d.get("href") else {"t": "text", "v": val}
            rec["fields"].append(["", n])
        if _time(d.get("timestamp")) and "time" not in rec:
            rec["time"] = _time(d["timestamp"])
    for k, d in (v.get("media_map_data") or {}).items():
        rec["fields"].append([fix_mojibake(k), node(d)])
    if _time(v.get("timestamp")) and "time" not in rec:
        rec["time"] = _time(v["timestamp"])
    return rec


def gallery(root: Path, rel: str) -> list:
    d = safe_path(root, rel)
    files = [f for f in d.iterdir() if f.is_file()]
    for sub in d.iterdir():
        if sub.is_dir() and _MONTH_DIR.fullmatch(sub.name):
            files += [f for f in sub.iterdir() if f.is_file()]
    out = []
    for f in files:
        if f.suffix.lower() in MEDIA_EXT and "-overlay." not in f.name:  # Snapchat caption layers
            st = f.stat()
            out.append({"uri": f.relative_to(root).as_posix(), "name": f.name, "size": st.st_size,
                        "time": st.st_mtime, "video": f.suffix.lower() in (".mp4", ".mov", ".webm")})
    # newest first; Snapchat memories are named by date (2019-04-03_<id>-main.jpg)
    out.sort(key=lambda x: (x["name"][:10] if re.match(r"\d{4}-\d\d-\d\d", x["name"]) else "", x["uri"]),
             reverse=True)
    return out


def profile(root: Path) -> dict:
    """Headline facts for the dump's landing page, whichever files exist."""
    out: dict = {}
    for rel in ("personal_information/profile_information/profile_information.json",
                "personal_information/personal_information/personal_information.json"):
        p = root / rel
        if p.exists():
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
            pr = data.get("profile_v2") if isinstance(data, dict) else None
            if pr:
                out["name"] = fix_mojibake((pr.get("name") or {}).get("full_name"))
                b = pr.get("birthday") or {}
                if b.get("year"):
                    out["birthday"] = f"{b['year']:04d}-{b.get('month', 1):02d}-{b.get('day', 1):02d}"
                out["city"] = fix_mojibake((pr.get("current_city") or {}).get("name"))
                out["joined"] = pr.get("registration_timestamp")
            elif isinstance(data, dict) and "profile_user" in data:
                for u in data["profile_user"]:
                    smd = u.get("string_map_data") or {}
                    out["name"] = fix_mojibake((smd.get("Name") or {}).get("value"))
                    out["username"] = fix_mojibake((smd.get("Username") or {}).get("value"))
    pics = root / "your_facebook_activity" / "posts" / "media"
    if pics.is_dir():
        for d in sorted(pics.iterdir()):
            if d.name.lower().startswith("profilepictures"):
                imgs = sorted((f for f in d.iterdir() if f.suffix.lower() in (".jpg", ".jpeg", ".png")),
                              key=lambda f: f.stat().st_size, reverse=True)
                if imgs:
                    out["picture"] = imgs[0].relative_to(root).as_posix()
    for rel in ("media/profile", ):
        p = root / rel
        if p.is_dir() and "picture" not in out:
            for f in sorted(p.rglob("*")):
                if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                    out["picture"] = f.relative_to(root).as_posix()
                    break
    acct = root / "json" / "account.json"
    if acct.exists():
        with open(acct, encoding="utf-8") as fh:
            basic = (json.load(fh) or {}).get("Basic Information") or {}
        out["name"] = basic.get("Name")
        out["username"] = basic.get("Username")
        if basic.get("Creation Date"):
            out["joined"] = parse_iso(basic["Creation Date"])
    return {k: v for k, v in out.items() if v}
