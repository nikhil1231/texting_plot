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

# Names Meta puts on messages from deactivated or deleted accounts. Newer exports also leave the
# name empty. They are not one person: each chat gets its own placeholder handle.
ANONYMOUS = {"", "facebook user", "instagram user", "deleted user", "messenger user"}
ANON_PREFIX = "anon:"

# Exports since about 2023 dropped the "type" field (Subscribe/Unsubscribe marked group events).
# Without it, events are told apart from chat text by their wording.
SYSTEM_TEXT = re.compile(
    r"( (left|joined) the (group|call|audio call|video call|video chat)\.?"
    r"| (added|removed) .{1,120} (to|from) the group\.?"
    r"| (added|removed) a participant( from the group)?\.?"
    r"| added you (and \d+ others? )?to the group\.?"
    r"| removed you from the group\.?"
    r"| (named|renamed) the group( .*)?"
    r"| changed the group (photo|name)\.?"
    r"| changed the (chat )?theme\.?"
    r"| changed the (chat )?emoji\.?"
    r"| set the quick reaction to .*"
    r"| set (the|your|his own|her own|their own) nickname.*"
    r"| (created|started) (the group chat|this chat|a plan)\.?"
    r"| started (a call|a video chat|sharing video)\.?"
    r"| (is|are) now (an )?admins?\.?"
    r"| and \d+ others? are now admins\.?"
    r"| turned (on|off) member approval.*"
    r"| poll is no longer available\.?"
    r"| pinned a message\.?"
    r"| marked the listing as .*"
    r")$"
    r"|^You('| a)re now connected on Messenger\.?$"
    r"|^You are now connected on Messenger\.?$"
    r"|^You can now (message and )?call each other.*"
    r"|^You('re| are) now friends with .*"
    r"|^Reacted .+ to your message ?$"
)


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
    if "type" not in m and SYSTEM_TEXT.search(c):
        return "system"
    return "text"


def _anon(name, key: str):
    """Deactivated or deleted accounts become a placeholder handle unique to the chat."""
    return ANON_PREFIX + key if (name or "").strip().lower() in ANONYMOUS else name


def parse_classic(threads: dict, platform: str) -> ParsedSource:
    """threads: thread-dir name -> list of InputFile (message_N.json)."""
    label = "Instagram" if platform == "instagram" else "Messenger"
    src = ParsedSource(platform, label)
    untitled = []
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
                participants = [_anon(fix_mojibake(p.get("name") if isinstance(p, dict) else p), key)
                                for p in data.get("participants", [])]
                tt = data.get("thread_type")
                if tt:
                    explicit_group = tt == "RegularGroup"
            conv = src.conv(key, title)
            for m in data.get("messages", []):
                sender = _anon(fix_mojibake(m.get("sender_name") or ""), key)
                ts = m.get("timestamp_ms")
                ts = ts / 1000.0 if ts is not None else float(m.get("timestamp", 0))
                text = fix_mojibake(m.get("content"))
                src.add(key, sender, ts, text, _kind_classic(m))
        conv = src.conv(key, title)
        for p in participants:
            if p:
                conv.participants.add(p)
        conv.is_group = explicit_group if explicit_group is not None else len(conv.participants) > 2
        for p in conv.participants:
            if p.startswith(ANON_PREFIX):
                src.display_names[p] = "Facebook user" if platform == "messenger" else "Instagram user"
        untitled.append((conv, tdir))
    owner = src.infer_owner()
    for conv, tdir in untitled:
        if conv.title == tdir or not conv.title.strip():
            # an untitled chat (e.g. with a deactivated account): name it after the other people
            names = [src.display_names.get(p, p) for p in sorted(conv.participants) if p != owner]
            conv.title = ", ".join(names) or tdir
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
