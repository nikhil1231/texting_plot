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
from typing import Optional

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


# --------------------------------------------------------------------------- iPhone database (ChatStorage.sqlite)

APPLE_EPOCH = 978307200
IOS_KIND = {0: "text", 7: "link", 1: "media", 2: "media", 3: "media", 4: "media", 5: "media", 8: "media",
            11: "media", 13: "media", 46: "media", 15: "sticker", 14: "deleted", 59: "call", 66: "call",
            6: "system", 10: "system"}
IOS_TABLES = {"zwamessage", "zwachatsession"}
IOS_OWNER = "(me)"


_ENCODED = re.compile(r"\+[A-Za-z0-9+/]{3,}={0,2}")


def _clean_name(name) -> Optional[str]:
    """Contact names as stored by the app; newer versions keep encoded blobs such as '+EAA=' in
    ZFIRSTNAME, and many fields are empty strings rather than NULL."""
    if not isinstance(name, str):
        return None
    name = name.strip()
    if not name or _ENCODED.fullmatch(name):
        return None
    return name


def _jid_handle(jid: str) -> str:
    """'447700900123@s.whatsapp.net' -> '+447700900123'; '1234@lid' -> 'lid:1234'."""
    user, _, domain = (jid or "").partition("@")
    if domain == "s.whatsapp.net":
        return "+" + user
    if domain == "lid":
        return "lid:" + user
    return jid


def parse_ios_db(path) -> ParsedSource:
    """WhatsApp's own iPhone database, from an iPhone backup (file id 7c7fba66680ef796b916b067077cc246adacf01d)."""
    import sqlite3
    src = ParsedSource("whatsapp", "WhatsApp (iPhone database)")
    src.owner = IOS_OWNER
    src.precise = True
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(ZWAMESSAGE)")}
        push = {}
        try:
            push = {jid: _clean_name(n) for jid, n in con.execute("SELECT ZJID, ZPUSHNAME FROM ZWAPROFILEPUSHNAME")
                    if _clean_name(n)}
        except sqlite3.Error:
            pass

        sessions = {}
        for pk, jid, name, stype in con.execute(
                "SELECT Z_PK, ZCONTACTJID, ZPARTNERNAME, ZSESSIONTYPE FROM ZWACHATSESSION"):
            if not jid or stype in (2, 3) or jid.endswith(("@broadcast", "@newsletter")) or jid == "status@broadcast":
                continue  # status updates, broadcast lists, channels
            sessions[pk] = (jid, _clean_name(name) or push.get(jid) or _jid_handle(jid), jid.endswith("@g.us"))

        members = {}
        member_names = {}
        try:
            for pk, jid, cname, fname in con.execute(
                    "SELECT Z_PK, ZMEMBERJID, ZCONTACTNAME, ZFIRSTNAME FROM ZWAGROUPMEMBER"):
                if jid:
                    members[pk] = jid
                    n = _clean_name(cname) or _clean_name(fname) or push.get(jid)
                    if n or jid not in member_names:
                        member_names[jid] = member_names.get(jid) or n
        except sqlite3.Error:
            pass

        # A person can appear by phone number in one chat and by private id (@lid) in another.
        # Contact names come from the phone's address book, so fold an @lid onto the phone
        # number that carries exactly the same name.
        names = {}
        for jid, name, is_group in sessions.values():
            if not is_group:
                names.setdefault(jid, name)
        # Group members with no saved contact name: the name they set on their own profile,
        # as last seen on one of their messages.
        pushcol = "m.ZPUSHNAME" if "ZPUSHNAME" in cols else "NULL"
        for member, pname in con.execute(
                f"SELECT m.ZGROUPMEMBER, {pushcol} FROM ZWAMESSAGE m WHERE m.ZGROUPMEMBER IS NOT NULL "
                "ORDER BY m.ZMESSAGEDATE"):
            jid = members.get(member)
            if jid and _clean_name(pname) and not member_names.get(jid):
                push[jid] = _clean_name(pname)
        for jid, name in member_names.items():
            name = name or push.get(jid)
            if name and (not names.get(jid) or names[jid] == _jid_handle(jid)):
                names[jid] = name
        by_name: dict = {}
        for jid, name in names.items():
            if jid.endswith("@s.whatsapp.net") and name:
                by_name.setdefault(normalize_name(name), set()).add(jid)
        alias = {}
        for jid, name in names.items():
            if jid.endswith("@lid") and name:
                cands = by_name.get(normalize_name(name), set())
                if len(cands) == 1:
                    alias[jid] = next(iter(cands))

        def handle(jid):
            jid = alias.get(jid, jid)
            h = _jid_handle(jid)
            n = names.get(jid) or push.get(jid)
            if n and n != h:
                src.display_names.setdefault(h, n)
            return h

        for pk, (jid, name, is_group) in sessions.items():
            key = "jid:" + jid
            conv = src.conv(key, name)
            conv.is_group = is_group
            if not is_group:
                conv.participants.add(handle(jid))

        for sess, from_me, member, mtype, text, date, pname in con.execute(
                f"SELECT m.ZCHATSESSION, m.ZISFROMME, m.ZGROUPMEMBER, m.ZMESSAGETYPE, m.ZTEXT, m.ZMESSAGEDATE, "
                f"{pushcol} FROM ZWAMESSAGE m ORDER BY m.ZMESSAGEDATE"):
            if sess not in sessions or date is None:
                continue
            jid, _, is_group = sessions[sess]
            kind = IOS_KIND.get(mtype, "text" if text else "system")
            if from_me:
                sender = IOS_OWNER
            elif not is_group:
                sender = handle(jid)
            elif member in members:
                sender = handle(members[member])
            else:
                sender = None
            if kind == "system":
                sender = None
            src.add("jid:" + jid, sender, date + APPLE_EPOCH, text if kind in ("text", "link") else None, kind)
    finally:
        con.close()
    for c in src.conversations.values():
        c.participants.add(IOS_OWNER)
    return src


IOS_CONTACTS_TABLES = {"zwaaddressbookcontact"}


def parse_ios_contacts(path) -> ParsedSource:
    """WhatsApp's copy of the iPhone address book (ContactsV2.sqlite; backup file id
    b8548dc30aa1030df0ce18ef08b882cf7ab5212f). It records each contact's private id (@lid)
    next to their phone number, which links the two kinds of handle without guessing."""
    import sqlite3
    src = ParsedSource("whatsapp", "WhatsApp contacts (iPhone)")
    src.owner = IOS_OWNER
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(ZWAADDRESSBOOKCONTACT)")}
        pick = [c if c in cols else "NULL" for c in
                ("ZWHATSAPPID", "ZLID", "ZFULLNAME", "ZGIVENNAME", "ZLASTNAME", "ZBUSINESSNAME")]
        seen = set()
        for jid, lid, full, given, last, biz in con.execute(f"SELECT {', '.join(pick)} FROM ZWAADDRESSBOOKCONTACT"):
            name = (_clean_name(full) or _clean_name(" ".join(x for x in (given, last) if _clean_name(x)))
                    or _clean_name(biz))
            handles = [_jid_handle(j) for j in (jid, lid) if isinstance(j, str) and "@" in j]
            for h in handles:
                if name:
                    src.display_names.setdefault(h, name)
            if len(handles) == 2 and tuple(handles) not in seen:
                seen.add(tuple(handles))
                src.links.append(tuple(handles))
    finally:
        con.close()
    return src
