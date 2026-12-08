"""Facebook Messenger and Instagram DM exports ("Download your information", JSON).

Handled layouts:
  * Classic thread folders: .../messages/inbox/<thread>/message_1.json (+ message_2.json ...)
    used by Facebook (2018-today, incl. your_facebook_activity/...) and Instagram (2020-today,
    incl. your_instagram_activity/...). Text is latin-1 mojibake and is repaired.
  * Messenger end-to-end-encrypted export (2024+): one JSON per chat with
    {"participants": [...], "threadName": ..., "messages": [{"senderName", "timestamp", "text", ...}]}
  * Legacy Instagram (pre-2020) messages.json: [{"participants": [...], "conversation": [...]}]
"""
from __future__ import annotations

import re
from collections import defaultdict

from ..model import ParsedSource
from ..util import fix_mojibake, parse_iso

THREAD_FILE = re.compile(r"^message_\d+\.json$")
GROUP_SUFFIX = re.compile(r"_[A-Za-z0-9_\-]{6,}$")


def _kind_classic(m: dict) -> str:
    t = m.get("type", "Generic")
    if t in ("Subscribe", "Unsubscribe"):
        return "system"
    if t == "Call" or "call_duration" in m:
        return "call"
    if m.get("is_unsent") or m.get("is_unsent_image_by_messenger_kid_parent"):
        return "deleted"
    if "sticker" in m:
        return "sticker"
    if any(k in m for k in ("photos", "videos", "audio_files", "gifs", "files")):
        return "media"
    if t == "Share" or "share" in m:
        return "link" if not m.get("content") or m.get("content", "").startswith("http") else "text"
    if "content" not in m:
        return "media"
    c = m["content"]
    if c.endswith(" sent an attachment.") or c.endswith("sent an attachment."):
        return "media"
    if c in ("Liked a message",) or c.startswith("Reacted "):
        return "system"
    return "text"


def parse_classic(threads: dict, platform: str) -> ParsedSource:
    """threads: thread-dir name -> list of InputFile (message_N.json)."""
    label = "Instagram" if platform == "instagram" else "Messenger"
    src = ParsedSource(platform, label)
    for tdir, files in threads.items():
        title = None
        key = None
        participants = []
        explicit_group = None
        for f in sorted(files, key=lambda f: f.display_name):
            data = f.read_json()
            if title is None:
                title = fix_mojibake(data.get("title") or "") or tdir
                key = data.get("thread_path") or tdir
                key = key.split("/")[-1]
                participants = [fix_mojibake(p.get("name") if isinstance(p, dict) else p)
                                for p in data.get("participants", [])]
                tt = data.get("thread_type")
                if tt:
                    explicit_group = tt == "RegularGroup"
            conv = src.conv(key, title)
            for m in data.get("messages", []):
                sender = fix_mojibake(m.get("sender_name") or "") or None
                ts = m.get("timestamp_ms")
                ts = ts / 1000.0 if ts is not None else float(m.get("timestamp", 0))
                text = fix_mojibake(m.get("content"))
                src.add(key, sender, ts, text, _kind_classic(m))
        conv = src.conv(key, title)
        for p in participants:
            if p:
                conv.participants.add(p)
        conv.is_group = explicit_group if explicit_group is not None else len(conv.participants) > 2
    return src


def _kind_e2ee(m: dict) -> str:
    t = (m.get("type") or "text").lower()
    if m.get("isUnsent"):
        return "deleted"
    if t in ("text",) and m.get("text"):
        return "link" if m["text"].startswith("http") and " " not in m["text"] else "text"
    if t in ("call", "voip"):
        return "call"
    if t == "sticker":
        return "sticker"
    if m.get("media") or t in ("media", "photo", "video", "audio", "file", "gif"):
        return "media"
    if t in ("link", "share"):
        return "link"
    if t in ("text",):
        return "media"
    return "system"


def parse_e2ee(files) -> ParsedSource:
    src = ParsedSource("messenger", "Messenger (E2EE)")
    for f in files:
        data = f.read_json()
        title = data.get("threadName") or f.stem
        participants = [p for p in data.get("participants", []) if isinstance(p, str)]
        key = "e2ee:" + (title + "|" + ",".join(sorted(participants)))
        conv = src.conv(key, title)
        for m in data.get("messages", []):
            ts = m.get("timestamp") or 0
            ts = ts / 1000.0 if ts > 1e11 else float(ts)
            src.add(key, m.get("senderName"), ts, m.get("text"), _kind_e2ee(m))
        conv.participants.update(participants)
        conv.is_group = len(conv.participants) > 2
    return src


def parse_instagram_legacy(files) -> ParsedSource:
    src = ParsedSource("instagram", "Instagram (legacy)")
    for f in files:
        data = f.read_json()
        for i, chat in enumerate(data):
            parts = [p for p in chat.get("participants", [])]
            key = "legacy:" + ",".join(sorted(parts))
            conv = src.conv(key, ", ".join(parts))
            for m in chat.get("conversation", []):
                text = m.get("text")
                if text:
                    kind = "text"
                elif "heart" in m or "likes" in m:
                    kind = "system"
                elif "story_share" in m or "media_share_url" in m or "link" in m:
                    kind = "link"
                else:
                    kind = "media"
                src.add(key, m.get("sender"), parse_iso(m["created_at"]), text, kind)
            conv.participants.update(parts)
            conv.is_group = len(conv.participants) > 2
    return src


def is_e2ee(data) -> bool:
    return isinstance(data, dict) and "threadName" in data and "messages" in data


def is_ig_legacy(data) -> bool:
    return (isinstance(data, list) and data and isinstance(data[0], dict)
            and "conversation" in data[0] and "participants" in data[0])


def group_threads(files):
    threads = defaultdict(list)
    for f in files:
        threads[f.parent_name].append(f)
    return threads
