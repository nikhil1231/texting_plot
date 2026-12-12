"""Snapchat, Skype, Telegram, iMessage, BBM and generic CSV importers."""
from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from pathlib import Path

from ..model import ParsedSource
from ..util import parse_iso

# --------------------------------------------------------------------------- Snapchat

SNAP_ME = "(you)"


def _snap_kind(media: str, snap: bool) -> str:
    media = (media or "").upper()
    if snap:
        return "snap"
    if media in ("TEXT", ""):
        return "text"
    if media in ("STICKER",):
        return "sticker"
    if media in ("SHARE", "LINK", "STORY_REPLY"):
        return "link"
    if media.startswith("STATUS"):
        return "system"
    if "CALL" in media:
        return "call"
    return "media"


def _snap_ts(r: dict) -> float:
    """'Created(microseconds)' has held milliseconds in every export seen so far: pick the unit
    that agrees with the whole-second 'Created' string."""
    precise = r.get("Created(microseconds)")
    coarse = parse_iso(r["Created"]) if r.get("Created") else None
    if not precise:
        return coarse
    for scale in (1e3, 1e6, 1.0):
        if coarse is None or abs(precise / scale - coarse) < 2:
            return precise / scale
    return coarse


def parse_snapchat(files, ctx) -> list:
    src = ParsedSource("snapchat", "Snapchat")
    owner = None
    for f in files:
        name = f.display_name.lower()
        if name == "account.json":
            try:
                owner = f.read_json().get("Basic Information", {}).get("Username") or owner
            except Exception:
                pass
        elif name == "friends.json":
            # {"Friends": [{Username, Display Name, ...}], "Deleted Friends": [...], ...}
            try:
                data = f.read_json()
            except Exception:
                continue
            for rows in (data.values() if isinstance(data, dict) else ()):
                for r in rows if isinstance(rows, list) else ():
                    u, dn = r.get("Username"), (r.get("Display Name") or "").strip()
                    if u and dn and dn != u:
                        src.display_names.setdefault(u, dn)
    for f in files:
        name = f.display_name.lower()
        if name not in ("chat_history.json", "snap_history.json"):
            continue
        snap = name.startswith("snap")
        data = f.read_json()
        legacy = any(k.startswith(("Received", "Sent")) and k.endswith("History") for k in data)
        if legacy:
            # 2019-2021: {"Received Chat History": [{From, Media Type, Created}], "Sent ...": [{To,...}]}
            for k, rows in data.items():
                sent = k.startswith("Sent")
                for r in rows:
                    other = r.get("To") if sent else r.get("From")
                    if not other:
                        continue
                    conv = src.conv(other, other)
                    conv.participants.add(other)
                    conv.is_group = False
                    me = owner or SNAP_ME
                    src.add(other, me if sent else other, parse_iso(r["Created"]),
                            None, _snap_kind(r.get("Media Type"), snap))
        else:
            # 2022+: {"<conversation id>": [{From, Media Type, Created, Content, Conversation Title, IsSender, ...}]}
            for conv_id, rows in data.items():
                if not isinstance(rows, list):
                    continue
                title = next((r.get("Conversation Title") for r in rows if r.get("Conversation Title")), None)
                conv = src.conv(conv_id, title or conv_id)
                conv.is_group = bool(title)
                if not title:
                    conv.participants.add(conv_id)
                for r in rows:
                    sender = r.get("From")
                    if r.get("IsSender"):
                        owner = owner or sender
                    ts = _snap_ts(r)
                    content = r.get("Content")
                    src.add(conv_id, sender, ts, content or None, _snap_kind(r.get("Media Type"), snap))
    src.owner = owner or (SNAP_ME if any(m.sender == SNAP_ME for m in src.messages) else None)
    return [src]


# --------------------------------------------------------------------------- Skype

def _skype_handle(h: str) -> str:
    if not h:
        return h
    return re.sub(r"^\d+:", "", h)


SKYPE_DB_KIND = {61: "text", 60: "text", 68: "media", 201: "media", 30: "call", 39: "call", 63: "media"}


def parse_skype_db(path: Path) -> ParsedSource:
    src = ParsedSource("skype", "Skype (main.db)")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT skypename, fullname FROM Accounts LIMIT 1").fetchone()
        if row:
            src.owner = row[0]
            if row[1]:
                src.display_names[row[0]] = row[1]
        convs = {}
        for cid, ident, ctype, dname in con.execute(
                "SELECT id, identity, type, displayname FROM Conversations"):
            convs[cid] = (ident, ctype, dname)
        members = {}
        try:
            for cid, ident in con.execute("SELECT convo_id, identity FROM Participants"):
                members.setdefault(cid, set()).add(ident)
        except sqlite3.Error:
            pass
        for cid, author, dname, ts, mtype, body in con.execute(
                "SELECT convo_id, author, from_dispname, timestamp, type, body_xml FROM Messages "
                "ORDER BY timestamp"):
            if ts is None:
                continue
            ident, ctype, title = convs.get(cid, (str(cid), 1, str(cid)))
            conv = src.conv(ident, title or ident)
            conv.is_group = ctype == 2
            kind = SKYPE_DB_KIND.get(mtype, "system")
            if author and dname:
                src.display_names.setdefault(author, dname)
            text = _strip_xml(body) if kind == "text" else None
            src.add(ident, author or None, float(ts), text, kind)
        for cid, (ident, ctype, title) in convs.items():
            if ident in src.conversations:
                c = src.conversations[ident]
                c.participants.update(members.get(cid, ()))
                if ctype != 2 and not ident.startswith(("#", "19:")):
                    c.participants.add(ident)
                c.is_group = len(c.participants) > 2 or (ctype == 2 and len(c.participants) != 2)
    finally:
        con.close()
    return src


_TAG = re.compile(r"<[^>]+>")


def _strip_xml(s):
    if not s:
        return s
    import html
    return html.unescape(_TAG.sub("", s))


def parse_skype_json(data: dict) -> ParsedSource:
    """New-style Skype export (messages.json inside the export .tar)."""
    src = ParsedSource("skype", "Skype")
    src.owner = _skype_handle(data.get("userId", "")) or None
    for c in data.get("conversations", []):
        cid = c.get("id", "")
        if cid.startswith(("48:", "28:")):  # notifications / bots
            continue
        key = _skype_handle(cid)
        conv = src.conv(key, c.get("displayName") or key)
        conv.is_group = cid.startswith("19:")
        if not conv.is_group:
            conv.participants.add(key)
        props = c.get("threadProperties") or {}
        members = props.get("members")
        if isinstance(members, str):
            try:
                members = json.loads(members)
            except ValueError:
                members = None
        for mem in members or []:
            conv.participants.add(_skype_handle(mem))
        for m in c.get("MessageList", []):
            mt = m.get("messagetype", "")
            if mt in ("Text", "RichText"):
                kind = "text"
            elif mt.startswith("RichText/") or mt.startswith("Media"):
                kind = "media"
            elif mt == "Event/Call":
                kind = "call"
            else:
                kind = "system"
            sender = _skype_handle(m.get("from", "")) or None
            if sender and m.get("displayName"):
                src.display_names.setdefault(sender, m["displayName"])
            try:
                ts = parse_iso(m["originalarrivaltime"])
            except (KeyError, ValueError):
                continue
            src.add(key, sender, ts, _strip_xml(m.get("content")) if kind == "text" else None, kind)
    return src


# --------------------------------------------------------------------------- Telegram

def _tg_text(t) -> str:
    if isinstance(t, str):
        return t
    if isinstance(t, list):
        return "".join(x if isinstance(x, str) else x.get("text", "") for x in t)
    return ""


def parse_telegram(data: dict, lt) -> ParsedSource:
    src = ParsedSource("telegram", "Telegram")
    pi = data.get("personal_information") or {}
    if pi.get("user_id"):
        src.owner = f"user{pi['user_id']}"
        name = " ".join(x for x in (pi.get("first_name"), pi.get("last_name")) if x)
        if name:
            src.display_names[src.owner] = name
    chats = data.get("chats", {}).get("list") if "chats" in data else [data]
    for chat in chats or []:
        ctype = chat.get("type", "")
        if ctype in ("saved_messages", "bot_chat"):
            continue
        key = str(chat.get("id"))
        title = chat.get("name") or key
        conv = src.conv(key, title)
        conv.is_group = ctype not in ("personal_chat",)
        for m in chat.get("messages", []):
            if m.get("date_unixtime"):
                ts = float(m["date_unixtime"])
            else:
                from datetime import datetime
                ts = lt.naive_to_epoch(datetime.fromisoformat(m["date"]))
            if m.get("type") != "message":
                src.add(key, None, ts, None, "system")
                continue
            sender = m.get("from_id") or m.get("actor_id")
            if sender and m.get("from"):
                src.display_names.setdefault(sender, m["from"])
            if m.get("media_type") == "sticker":
                kind = "sticker"
            elif m.get("media_type") in ("voice_message", "video_message", "animation", "video_file",
                                         "audio_file") or "photo" in m or "file" in m:
                kind = "media"
            else:
                kind = "text"
            src.add(key, sender, ts, _tg_text(m.get("text")) or None, kind)
    return src


# --------------------------------------------------------------------------- iMessage (macOS chat.db)

APPLE_EPOCH = 978307200


def parse_imessage(path: Path) -> ParsedSource:
    src = ParsedSource("imessage", "iMessage")
    src.owner = "(me)"
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        handles = {rid: hid for rid, hid in con.execute("SELECT ROWID, id FROM handle")}
        rows = con.execute(
            """SELECT m.date, m.text, m.is_from_me, m.handle_id, m.cache_has_attachments,
                      c.chat_identifier, c.display_name, m.item_type
               FROM message m
               JOIN chat_message_join cmj ON cmj.message_id = m.ROWID
               JOIN chat c ON c.ROWID = cmj.chat_id
               ORDER BY m.date""")
        for date, text, from_me, hid, attach, chat_ident, dname, item_type in rows:
            if date is None:
                continue
            ts = (date / 1e9 if date > 1e11 else date) + APPLE_EPOCH
            conv = src.conv(chat_ident, dname or chat_ident)
            conv.is_group = chat_ident.startswith("chat")
            if not conv.is_group:
                conv.participants.add(chat_ident)
            sender = "(me)" if from_me else handles.get(hid, chat_ident)
            if item_type and item_type != 0:
                kind = "system"
            elif attach and not text:
                kind = "media"
            else:
                kind = "text"
            src.add(chat_ident, sender, ts, text, kind)
        try:
            for chat_ident, hid in con.execute(
                    "SELECT c.chat_identifier, h.id FROM chat_handle_join chj "
                    "JOIN chat c ON c.ROWID = chj.chat_id JOIN handle h ON h.ROWID = chj.handle_id"):
                if chat_ident in src.conversations:
                    src.conversations[chat_ident].participants.add(hid)
        except sqlite3.Error:
            pass
    finally:
        con.close()
    return src


# --------------------------------------------------------------------------- BBM (BlackBerry Messenger CSV)

BBM_LINE = re.compile(r'^(\d{8})(\d{13}),"([0-9A-Fa-f]+)","([0-9A-Fa-f]+)",(.*)$')
HEX_PIN = re.compile(r"^[0-9A-Fa-f]{8}$")


def bbm_title(stem: str) -> str:
    if HEX_PIN.match(stem):
        return stem.upper()
    return re.sub(r"\d+$", "", stem) or stem


def parse_bbm(files, ctx) -> list:
    src = ParsedSource("bbm", "BBM")
    pin_names = {}
    for f in files:
        group = "group" in f.rel.lower()
        title = bbm_title(f.stem)
        key = ("group:" + f.stem) if group else title
        conv = src.conv(key, title if not group else f.stem)
        conv.is_group = group
        last = None
        for line in f.read_text().splitlines():
            m = BBM_LINE.match(line)
            if m:
                ts = int(m.group(2)) / 1000.0
                sender = m.group(3).upper()
                receiver = m.group(4).upper()
                body = m.group(5)
                kind = "media" if re.match(r"^‎?\S+\.(jpg|jpeg|png|gif|mp4|3gp|amr|wav)\s", body, re.I) else "text"
                src.add(key, sender, ts, body, kind)
                last = src.messages[-1]
                conv.participants.add(receiver)
            elif last is not None and line.strip():
                last.text = (last.text or "") + "\n" + line
    owner = src.infer_owner()
    src.owner = owner
    # Name the counterpart PIN in 1:1 chats after the file name.
    if owner:
        for c in src.conversations.values():
            if not c.is_group:
                others = [p for p in c.participants if p != owner]
                if not HEX_PIN.match(c.title):
                    for o in others:
                        pin_names.setdefault(o, c.title)
    src.display_names.update(pin_names)
    return [src]


# --------------------------------------------------------------------------- Generic CSV

CSV_TS = ("timestamp", "time", "date", "datetime", "sent_at", "created_at")
CSV_SENDER = ("sender", "from", "author", "sender_name")
CSV_CONV = ("conversation", "chat", "thread", "conversation_id", "chat_name")
CSV_TEXT = ("text", "message", "body", "content")


def _pick(header, names):
    for i, h in enumerate(header):
        if h.strip().lower() in names:
            return i
    return None


def csv_header_ok(first_line: str) -> bool:
    header = next(csv.reader(io.StringIO(first_line)), [])
    return all(_pick(header, n) is not None for n in (CSV_TS, CSV_SENDER, CSV_CONV))


def parse_csv(files, ctx) -> list:
    out = []
    from datetime import datetime
    for f in files:
        reader = csv.reader(io.StringIO(f.read_text()))
        header = next(reader)
        its, isnd, iconv = _pick(header, CSV_TS), _pick(header, CSV_SENDER), _pick(header, CSV_CONV)
        itext = _pick(header, CSV_TEXT)
        iplat = _pick(header, ("platform", "source"))
        iown = _pick(header, ("is_me", "is_from_me", "from_me"))
        sources = {}
        for row in reader:
            if len(row) <= max(its, isnd, iconv):
                continue
            plat = (row[iplat].strip().lower() if iplat is not None and row[iplat].strip() else "csv")
            src = sources.get(plat)
            if src is None:
                src = sources[plat] = ParsedSource(plat, f"{f.stem} ({plat})")
            raw = row[its].strip()
            try:
                ts = float(raw)
                if ts > 1e11:
                    ts /= 1000.0
            except ValueError:
                try:
                    if re.search(r"(Z|[+-]\d{2}:?\d{2}|UTC)$", raw):
                        ts = parse_iso(raw)
                    else:
                        ts = ctx.lt.naive_to_epoch(datetime.fromisoformat(raw.replace(" ", "T", 1)))
                except ValueError:
                    continue
            sender = row[isnd].strip() or None
            if iown is not None and row[iown].strip().lower() in ("1", "true", "yes"):
                src.owner = sender
            text = row[itext] if itext is not None else None
            src.conv(row[iconv].strip())
            src.add(row[iconv].strip(), sender, ts, text, "text")
        for s in sources.values():
            for c in s.conversations.values():
                c.is_group = len(c.participants) > 2
        out.extend(sources.values())
    return out
