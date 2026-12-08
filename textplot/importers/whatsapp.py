"""WhatsApp "Export chat" text files (Android & iOS, any locale date order, 12/24h).

Examples of the line formats handled:
    04/07/2018, 08:12 - Shami: Found you.                 (Android, D/M/Y 24h)
    7/4/18, 8:12 AM - Shami: Found you.                   (Android, M/D/Y 12h,   before AM)
    [04/07/2018, 08:12:34] Shami: Found you.              (iOS)
    [2018-07-04, 8:12:34 a.m.] Shami: Found you.          (iOS, Y-M-D)
    04.07.18, 08:12 - Shami: Found you.                   (German locale)
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from ..model import ParsedSource
from ..util import normalize_name

LINE_RE = re.compile(
    r"^[‎‏﻿]*\[?"
    r"(\d{1,4})[/.\-](\d{1,2})[/.\-](\d{1,4}),?\s+"
    r"(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?"
    r"[\s  ]*([AaPp]\.?\s?[Mm]\.?)?"
    r"\]?\s*(?:[-–~]\s)?"
    r"(.*)$"
)
SENDER_RE = re.compile(r"^[‎‏]*([^:]{1,80}?):\s?(.*)$", re.S)

MEDIA_PATTERNS = re.compile(
    r"^[‎]*(<Media omitted>|<attached: .*>|.*\(file attached\)|"
    r"(image|video|audio|sticker|GIF|document|Contact card) omitted|"
    r".* (document|file) omitted|<Médias omis>|<Medien ausgeschlossen>)\s*$",
    re.I | re.S,
)
CALL_PATTERNS = re.compile(r"^[‎]*(Missed (voice|video) call|(Voice|Video) call)\b", re.I)
DELETED_PATTERNS = re.compile(
    r"^[‎]*(This message was deleted|You deleted this message|"
    r"‎This message was deleted)\.?\s*$", re.I)
STICKER = re.compile(r"sticker omitted", re.I)
LINK = re.compile(r"https?://\S+")
SYSTEM_IOS = re.compile(r"end-to-end encrypted|created (this )?group|changed (the|this) group|"
                        r"added |removed |left$|joined using|security code", re.I)


def title_from_filename(name: str) -> str:
    stem = Path(name).stem
    for pfx in ("WhatsApp Chat with ", "WhatsApp Chat - ", "Chat de WhatsApp con ",
                "WhatsApp-Chat mit ", "Discussion WhatsApp avec "):
        if stem.startswith(pfx):
            return stem[len(pfx):].strip()
    if stem in ("_chat", "chat"):
        return ""
    return stem


def sniff(text: str) -> bool:
    lines = [l for l in text.splitlines()[:40] if l.strip()]
    hits = 0
    for l in lines:
        m = LINE_RE.match(l)
        if m and int(m.group(4)) < 24 and int(m.group(5)) < 60:
            hits += 1
    return hits >= max(1, len(lines) // 3)


def _date_order(heads):
    """Decide DMY / MDY / YMD from all date triples in the file."""
    a_gt12 = b_gt12 = False
    for a, b, c in heads:
        if len(a) == 4:
            return "YMD"
        if int(a) > 12:
            a_gt12 = True
        if int(b) > 12:
            b_gt12 = True
    if a_gt12 and not b_gt12:
        return "DMY"
    if b_gt12 and not a_gt12:
        return "MDY"
    return None


def _year(y: str) -> int:
    y = int(y)
    return y + 2000 if y < 100 else y


def parse_text(text: str, title: str, src: ParsedSource, lt, date_order: str | None = None) -> None:
    raw = []
    for line in text.splitlines():
        m = LINE_RE.match(line)
        if m and int(m.group(4)) < 24:
            raw.append([m, m.group(8)])
        elif raw:
            raw[-1][1] += "\n" + line
    if not raw:
        return
    order = date_order or _date_order([(m.group(1), m.group(2), m.group(3)) for m, _ in raw])
    if order is None:
        # Ambiguous throughout: 12h clocks are mostly US-style M/D/Y.
        order = "MDY" if any(m.group(7) for m, _ in raw) else "DMY"

    key = title or "chat"
    conv = src.conv(key, title or key)
    for m, body in raw:
        a, b, c = m.group(1), m.group(2), m.group(3)
        if order == "YMD":
            y, mo, d = int(a), int(b), int(c)
        elif order == "MDY":
            mo, d, y = int(a), int(b), _year(c)
        else:
            d, mo, y = int(a), int(b), _year(c)
        hh, mm, ss = int(m.group(4)), int(m.group(5)), int(m.group(6) or 0)
        ampm = (m.group(7) or "").lower().replace(".", "").replace(" ", "")
        if ampm == "pm" and hh < 12:
            hh += 12
        elif ampm == "am" and hh == 12:
            hh = 0
        try:
            ts = lt.naive_to_epoch(datetime(y, mo, d, hh, mm, ss))
        except ValueError:
            continue
        sm = SENDER_RE.match(body)
        if not sm or "\n" in sm.group(1):
            src.add(key, None, ts, body, "system")
            continue
        sender, msg = sm.group(1).strip(), sm.group(2)
        if msg.startswith("‎") and (SYSTEM_IOS.search(msg) or (
                normalize_name(sender) == normalize_name(title) and not MEDIA_PATTERNS.match(msg)
                and not CALL_PATTERNS.match(msg) and not DELETED_PATTERNS.match(msg))):
            # iOS writes notices as "<chat name>: ‎<notice>"
            src.add(key, None, ts, msg.replace("‎", ""), "system")
            continue
        if MEDIA_PATTERNS.match(msg):
            kind = "sticker" if STICKER.search(msg) else "media"
        elif CALL_PATTERNS.match(msg):
            kind = "call"
        elif DELETED_PATTERNS.match(msg):
            kind = "deleted"
        elif LINK.search(msg) and len(LINK.sub("", msg).strip()) == 0:
            kind = "link"
        else:
            kind = "text"
        src.add(key, sender, ts, msg.replace("‎", ""), kind)
    senders = conv.participants
    conv.is_group = len(senders) > 2


def parse(files, ctx) -> list:
    src = ParsedSource("whatsapp", "WhatsApp")
    for f in files:
        title = title_from_filename(f.display_name)
        if not title:
            title = title_from_filename(f.container or "") or "Chat"
        text = f.read_text()
        parse_text(text, title, src, ctx.lt, ctx.options.get("date_order"))
    _single_chat_names(src)
    return [src]


def _single_chat_names(src: ParsedSource):
    """A 1:1 chat with only one person speaking still needs a named counterpart."""
    for c in src.conversations.values():
        if not c.is_group and len(c.participants) == 1:
            only = next(iter(c.participants))
            if normalize_name(only) != normalize_name(c.title):
                c.participants.add(c.title)
