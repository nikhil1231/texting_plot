"""SQLite store: ingestion, de-duplication, identities (people <-> platform handles)."""
from __future__ import annotations

import difflib
import hashlib
import json
import sqlite3
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Optional

from .model import ParsedSource
from .util import LocalTime, normalize_name

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS persons (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    is_me INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS handles (
    id INTEGER PRIMARY KEY,
    platform TEXT NOT NULL,
    handle TEXT NOT NULL,
    display_name TEXT,
    person_id INTEGER NOT NULL REFERENCES persons(id),
    UNIQUE(platform, handle)
);
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    platform TEXT NOT NULL,
    label TEXT NOT NULL,
    origin TEXT,
    owner_handle TEXT,
    imported_at REAL NOT NULL,
    message_count INTEGER NOT NULL DEFAULT 0,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    conversation_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY,
    platform TEXT NOT NULL,
    external_key TEXT NOT NULL,
    title TEXT NOT NULL,
    is_group INTEGER NOT NULL DEFAULT 0,
    counterpart_id INTEGER REFERENCES persons(id),
    message_count INTEGER NOT NULL DEFAULT 0,
    first_ts REAL, last_ts REAL,
    UNIQUE(platform, external_key)
);
CREATE TABLE IF NOT EXISTS members (
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    handle_id INTEGER NOT NULL REFERENCES handles(id),
    PRIMARY KEY (conversation_id, handle_id)
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    handle_id INTEGER REFERENCES handles(id),
    ts REAL NOT NULL,
    day TEXT NOT NULL,
    hour INTEGER NOT NULL,
    dow INTEGER NOT NULL,
    kind TEXT NOT NULL,
    length INTEGER NOT NULL DEFAULT 0,
    is_me INTEGER NOT NULL DEFAULT 0,
    text TEXT,
    fp TEXT NOT NULL,
    UNIQUE(conversation_id, fp)
);
CREATE INDEX IF NOT EXISTS ix_msg_conv_day ON messages(conversation_id, day);
CREATE INDEX IF NOT EXISTS ix_msg_day ON messages(day);
CREATE INDEX IF NOT EXISTS ix_msg_source ON messages(source_id);
CREATE INDEX IF NOT EXISTS ix_msg_conv_ts ON messages(conversation_id, ts);
CREATE INDEX IF NOT EXISTS ix_msg_handle ON messages(handle_id);
CREATE INDEX IF NOT EXISTS ix_conv_cp ON conversations(counterpart_id);
CREATE INDEX IF NOT EXISTS ix_handles_person ON handles(person_id);
"""

AUTO_MERGE_MIN_LEN = 8   # normalized-name length needed before cross-platform auto-linking


def _name_quality(name: str):
    """Rank display names: 'Ossian Keith' > 'Ossian' > 'ossian_keith' > '264A9119'."""
    n = (name or "").strip()
    words = len(n.split())
    return (words > 1, any(c.isupper() for c in n), not any(c.isdigit() for c in n), words, len(n))


def _is_number_like(s: str) -> bool:
    """Phone numbers, WhatsApp private ids and BBM PINs are not names."""
    t = s.strip()
    return t.startswith(("+", "lid:")) or sum(c.isdigit() for c in t) > len(t) / 2


def _name_words(s: str) -> tuple:
    """'Ossian  Keith' -> ('ossian', 'keith'); 'ossian_keith' -> ('ossian', 'keith')."""
    import re
    return tuple(w for w in (normalize_name(x) for x in re.split(r"[\s._\-]+", s or "")) if w)


def _word_prefix(short: tuple, long: tuple) -> bool:
    """('ossian',) is a word-prefix of ('ossian', 'keith'); ('shami',) is not of ('shamil', ...)."""
    return 0 < len(short) < len(long) and len(short[0]) >= 3 and long[:len(short)] == short


class Store:
    def __init__(self, path: str | Path = "textplot.db"):
        self.path = str(path)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(self.path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self.con.execute("PRAGMA journal_mode = WAL")
        self.con.execute("PRAGMA synchronous = NORMAL")
        self.con.executescript(SCHEMA)
        if not self.con.execute("SELECT 1 FROM persons WHERE is_me = 1").fetchone():
            self.con.execute("INSERT INTO persons(name, is_me) VALUES ('Me', 1)")
        self.con.commit()

    # ------------------------------------------------------------------ settings
    def get_setting(self, key: str, default=None):
        r = self.con.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def set_setting(self, key: str, value) -> None:
        with self.lock:
            self.con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) "
                             "DO UPDATE SET value = excluded.value", (key, json.dumps(value)))
            self.con.commit()

    def local_time(self) -> LocalTime:
        return LocalTime(self.get_setting("timezone") or None)

    @property
    def me_id(self) -> int:
        return self.con.execute("SELECT id FROM persons WHERE is_me = 1 ORDER BY id LIMIT 1").fetchone()[0]

    # ------------------------------------------------------------------ ingest
    def _me_names(self) -> set:
        names = set()
        for r in self.con.execute(
                "SELECT h.handle, h.display_name, p.name FROM handles h JOIN persons p ON p.id = h.person_id "
                "WHERE p.is_me = 1"):
            for n in r:
                if n:
                    names.add(normalize_name(n))
        for n in self.get_setting("my_names", []) or []:
            names.add(normalize_name(n))
        p = self.con.execute("SELECT name FROM persons WHERE is_me = 1").fetchone()[0]
        if p and p != "Me":
            names.add(normalize_name(p))
        names.discard("")
        return names

    def _guess_owner(self, src: ParsedSource) -> Optional[str]:
        """Fallback when the export does not say who the owner is: match known 'me' names."""
        me = self._me_names()
        if not me:
            return None
        firsts = {n for n in me if n}
        cands = set()
        for c in src.conversations.values():
            cands |= c.participants
        hits = []
        for h in cands:
            n = normalize_name(src.display_names.get(h, h))
            raw = (src.display_names.get(h, h) or "").strip().lower()
            first = normalize_name(raw.split(" ")[0]) if raw else ""
            if n in firsts or any(m.startswith(n) and len(n) >= 3 for m in me) or (
                    first and any(m.startswith(first) and len(first) >= 3 for m in me) and n == first):
                hits.append(h)
        return hits[0] if len(hits) == 1 else None

    def _handle_id(self, platform: str, handle: str, display: Optional[str], owner: Optional[str],
                   cache: dict) -> int:
        key = (platform, handle)
        if key in cache:
            return cache[key]
        r = self.con.execute("SELECT id, display_name FROM handles WHERE platform = ? AND handle = ?",
                             key).fetchone()
        if r:
            if owner is not None and handle == owner:
                # the account owner, perhaps stored earlier as a contact (e.g. a note to self)
                self.con.execute("UPDATE handles SET person_id = ? WHERE id = ?", (self.me_id, r["id"]))
            if display and not r["display_name"]:
                self.con.execute("UPDATE handles SET display_name = ? WHERE id = ?", (display, r["id"]))
                self._adopt_display_name(r["id"], platform, handle, display, cache)
            cache[key] = r["id"]
            return r["id"]
        name = display or handle
        if owner is not None and handle == owner:
            pid = self.me_id
        else:
            if "_idx" not in cache:
                cache["_idx"] = self._name_index()
            pid = self._auto_person(platform, name, handle, cache["_idx"])
        cur = self.con.execute(
            "INSERT INTO handles(platform, handle, display_name, person_id) VALUES (?, ?, ?, ?)",
            (platform, handle, display, pid))
        cache[key] = cur.lastrowid
        return cur.lastrowid

    def _adopt_display_name(self, hid: int, platform: str, handle: str, display: str, cache: dict) -> None:
        """A handle first seen bare (a username) has now got a human name: link it to the person
        of that name, as a new handle would be, or else name its own person after it."""
        r = self.con.execute("SELECT p.id, p.name, p.is_me, (SELECT COUNT(*) FROM handles WHERE person_id = p.id) n "
                             "FROM handles h JOIN persons p ON p.id = h.person_id WHERE h.id = ?", (hid,)).fetchone()
        if not r or r["is_me"] or r["n"] != 1 or r["name"] != handle:
            return  # already named or merged by hand
        if "_idx" not in cache:
            cache["_idx"] = self._name_index()
        idx = cache["_idx"]
        norm = normalize_name(display)
        match = idx["names"].get(norm, set()) - {r["id"]}
        if len(norm) >= AUTO_MERGE_MIN_LEN and len(match) == 1:
            pid = next(iter(match))
            if platform not in idx["plats"][pid]:
                self.con.execute("UPDATE handles SET person_id = ? WHERE id = ?", (pid, hid))
                idx["plats"][pid].add(platform)
                return
        self.con.execute("UPDATE persons SET name = ? WHERE id = ?", (display, r["id"]))
        idx["names"][norm].add(r["id"])

    def _name_index(self) -> dict:
        idx = {"names": defaultdict(set), "plats": defaultdict(set)}
        for r in self.con.execute(
                "SELECT p.id, p.name, h.platform, h.handle, h.display_name FROM persons p "
                "JOIN handles h ON h.person_id = p.id WHERE p.is_me = 0"):
            for n in (r["name"], r["handle"], r["display_name"]):
                if n:
                    idx["names"][normalize_name(n)].add(r["id"])
            idx["plats"][r["id"]].add(r["platform"])
        return idx

    def _auto_person(self, platform: str, name: str, handle: str, idx: dict) -> int:
        norm = normalize_name(name)
        if len(norm) >= AUTO_MERGE_MIN_LEN:
            # Link to an existing person with the same full name, if exactly one exists and it
            # does not already own a handle on this platform.
            match = idx["names"].get(norm, set())
            if len(match) == 1:
                pid = next(iter(match))
                if platform not in idx["plats"][pid]:
                    idx["plats"][pid].add(platform)
                    return pid
        pid = self.con.execute("INSERT INTO persons(name) VALUES (?)", (name,)).lastrowid
        idx["names"][norm].add(pid)
        idx["names"][normalize_name(handle)].add(pid)
        idx["plats"][pid].add(platform)
        return pid

    def ingest_all(self, sources: list, origin: str = "") -> list:
        """Ingest several sources, those that name their owner first (helps owner guessing)."""
        # links-only sources (address books) last, so the handles they connect already exist
        return [self.ingest(s, origin) for s in
                sorted(sources, key=lambda s: (not s.messages, s.owner is None))]

    def ingest(self, src: ParsedSource, origin: str = "") -> dict:
        """Store a parsed source. Re-importing overlapping data is de-duplicated."""
        with self.lock:
            lt = self.local_time()
            owner = src.owner or self._guess_owner(src)
            con = self.con
            sid = con.execute(
                "INSERT INTO sources(platform, label, origin, owner_handle, imported_at) VALUES (?,?,?,?,?)",
                (src.platform, src.label, origin, owner, time.time())).lastrowid
            hcache: dict = {}
            conv_ids = {}
            remap, skip_ranges, relink, replaced = self._reconcile_overlaps(src)
            senders = {}
            if src.platform in ("messenger", "instagram"):
                senders, relink, skip_ts, skip_ranges = relink, {}, skip_ranges, {}
            else:
                skip_ts = {}
            if owner:
                me_name = src.display_names.get(owner) or owner
                cur = con.execute("SELECT name FROM persons WHERE is_me = 1").fetchone()[0]
                if cur == "Me" or _name_quality(me_name) > _name_quality(cur):
                    if me_name and not me_name.startswith("(") and _name_quality(me_name)[0]:
                        con.execute("UPDATE persons SET name = ? WHERE is_me = 1", (me_name,))
            for key, c in src.conversations.items():
                key = remap.get(key, key)
                r = con.execute("SELECT id FROM conversations WHERE platform = ? AND external_key = ?",
                                (src.platform, key)).fetchone()
                is_group = 1 if (c.is_group if c.is_group is not None else len(c.participants) > 2) else 0
                if r:
                    cid = r[0]
                    # an untitled chat keeps the stored title (e.g. a deactivated account's old name)
                    keep = c.key != key and (c.title == c.key or "Facebook user" in c.title
                                             or "Instagram user" in c.title)
                    con.execute("UPDATE conversations SET title = CASE WHEN ? THEN title ELSE ? END, "
                                "is_group = MAX(is_group, ?) WHERE id = ?", (keep, c.title, is_group, cid))
                else:
                    cid = con.execute(
                        "INSERT INTO conversations(platform, external_key, title, is_group) VALUES (?,?,?,?)",
                        (src.platform, key, c.title, is_group)).lastrowid
                conv_ids[key] = cid
                for p in c.participants:
                    hid = senders.get((c.key, p))
                    if hid is None:
                        if p.startswith("anon:") and c.key != key:
                            continue  # a deactivated account in a matched chat is already a member
                        hid = self._handle_id(src.platform, p, src.display_names.get(p), owner, hcache)
                    con.execute("INSERT OR IGNORE INTO members VALUES (?, ?)", (cid, hid))

            self._relink_handles(relink, conv_ids, hcache)

            seen = defaultdict(int)
            rows = []
            skipped = 0
            for m in src.messages:
                ckey = remap.get(m.conversation, m.conversation)
                rng = skip_ranges.get(ckey)
                if rng and rng[0] <= m.ts <= rng[1]:
                    skipped += 1
                    continue
                already = skip_ts.get(ckey)
                if already and already.get(round(m.ts, 3), 0) > 0:
                    already[round(m.ts, 3)] -= 1
                    skipped += 1
                    continue
                cid = conv_ids.get(ckey)
                if cid is None:
                    cid = conv_ids[ckey] = con.execute(
                        "INSERT OR IGNORE INTO conversations(platform, external_key, title) VALUES (?,?,?)",
                        (src.platform, ckey, ckey)).lastrowid or con.execute(
                        "SELECT id FROM conversations WHERE platform=? AND external_key=?",
                        (src.platform, ckey)).fetchone()[0]
                hid = senders.get((m.conversation, m.sender))
                if hid is None and m.sender:
                    hid = self._handle_id(src.platform, m.sender, src.display_names.get(m.sender), owner, hcache)
                ts = round(m.ts, 3)
                base = f"{int(ts)}|{m.sender}|{m.kind}|{(m.text or '')[:500]}"
                seen[(cid, base)] += 1
                fp = hashlib.blake2b(f"{base}|{seen[(cid, base)]}".encode("utf-8", "replace"),
                                     digest_size=10).hexdigest()
                day, hour, dow = lt.fields(ts)
                text = m.text
                rows.append((sid, cid, hid, ts, day, hour, dow, m.kind, len(text or ""), text, fp))
            before = con.total_changes
            con.executemany(
                "INSERT OR IGNORE INTO messages(source_id, conversation_id, handle_id, ts, day, hour, dow, kind,"
                " length, text, fp) VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
            inserted = con.total_changes - before
            dups = len(rows) - inserted + skipped
            con.execute("UPDATE sources SET message_count = ?, duplicate_count = ?, conversation_count = ? "
                        "WHERE id = ?", (inserted, dups, len(conv_ids), sid))
            if replaced:
                # Older sources lost messages to this one: fix their counts, drop emptied ones.
                con.execute("UPDATE sources SET message_count = (SELECT COUNT(*) FROM messages m "
                            "WHERE m.source_id = sources.id) WHERE id != ?", (sid,))
                con.execute("DELETE FROM sources WHERE id != ? AND message_count = 0 AND platform = ?",
                            (sid, src.platform))
                self._gc()
            if senders:
                self._link_renamed(src, senders)
            if src.platform in ("messenger", "instagram"):
                # deactivated accounts nobody can identify: hidden from people lists, still counted
                con.execute("UPDATE persons SET hidden = 1 WHERE is_me = 0 AND id IN (SELECT person_id FROM handles "
                            "WHERE handle LIKE 'anon:%') AND id NOT IN (SELECT person_id FROM handles "
                            "WHERE handle NOT LIKE 'anon:%')")
            linked = self._apply_links(src)
            if inserted == 0:
                con.execute("DELETE FROM sources WHERE id = ?", (sid,))
                sid = None
            self.refresh()
            con.commit()
            return {"source_id": sid, "platform": src.platform, "label": src.label, "owner": owner,
                    "messages": inserted, "duplicates": dups, "replaced": replaced, "linked": linked,
                    "conversations": len(conv_ids), "warnings": src.warnings}

    # ------------------------------------------------------------------ known identity links
    def _apply_links(self, src: ParsedSource) -> int:
        """Merge people whose handles a source says are the same person (e.g. a WhatsApp private
        id and a phone number, from the app's address book). Links whose handles are not stored
        yet are kept and applied by later imports. Returns the number of merges made."""
        con = self.con
        pending = self.get_setting("pending_links", {}) or {}
        todo = [tuple(x) for x in pending.get(src.platform, [])]
        todo += [(a, b, src.display_names.get(a) or src.display_names.get(b)) for a, b in src.links]
        if not todo:
            return 0
        merged, left, seen = 0, [], set()
        for a, b, name in todo:
            if (a, b) in seen:
                continue
            seen.add((a, b))
            ra = con.execute("SELECT id, person_id, display_name FROM handles WHERE platform = ? AND handle = ?",
                             (src.platform, a)).fetchone()
            rb = con.execute("SELECT id, person_id, display_name FROM handles WHERE platform = ? AND handle = ?",
                             (src.platform, b)).fetchone()
            for r, h in ((ra, a), (rb, b)):
                if r is None or not name:
                    continue
                if not r["display_name"]:
                    con.execute("UPDATE handles SET display_name = ? WHERE id = ?", (name, r["id"]))
                # a person still named after a bare number or id gets the contact's name
                con.execute("UPDATE persons SET name = ? WHERE id = ? AND is_me = 0 AND name = ?",
                            (name, r["person_id"], h))
            if ra is None or rb is None:
                left.append([a, b, name])
                continue
            if ra["person_id"] != rb["person_id"]:
                self._merge(ra["person_id"], [rb["person_id"]], prefer_full_name=True)
                merged += 1
        pending[src.platform] = left
        con.execute("INSERT INTO settings(key, value) VALUES ('pending_links', ?) ON CONFLICT(key) "
                    "DO UPDATE SET value = excluded.value", (json.dumps(pending),))
        return merged

    # ------------------------------------------------------------------ cross-source overlap
    @staticmethod
    def _sig(ts: float, text: Optional[str]):
        return int(ts // 60), (text or "").strip()[:40]

    def _replace_snap_stubs(self, src: ParsedSource) -> int:
        """Old Snapchat exports (2019-2021) list every message with a whole-second time and no
        text, in a chat named after the other username, or after the group for group messages,
        and log sent messages a few seconds off. Newer exports carry the text of saved messages,
        millisecond times and the real chat. Each new message takes the place of the nearest
        matching stub (same direction and chat, sender too for received ones), if any."""
        owner = src.owner
        direct = {k for k, c in src.conversations.items() if not c.is_group}
        stored = {(k, round(ts, 3)) for k, ts in self.con.execute(
            "SELECT c.external_key, m.ts FROM messages m JOIN conversations c ON c.id = m.conversation_id "
            "WHERE c.platform = 'snapchat' AND m.ts != CAST(m.ts AS INTEGER)")}
        cand = sorted((m for m in src.messages if (m.text or m.ts != int(m.ts))
                       and (m.conversation, round(m.ts, 3)) not in stored), key=lambda m: m.ts)
        if not cand:
            return 0
        stubs = defaultdict(list)  # (is_me, second) -> [(id, ts, chat key, handle)]
        for mid, ts, is_me, key, handle in self.con.execute(
                "SELECT m.id, m.ts, m.is_me, c.external_key, h.handle FROM messages m "
                "JOIN conversations c ON c.id = m.conversation_id LEFT JOIN handles h ON h.id = m.handle_id "
                "WHERE c.platform = 'snapchat' AND m.text IS NULL AND m.ts = CAST(m.ts AS INTEGER) "
                "AND m.ts BETWEEN ? AND ? AND m.source_id IN (SELECT s.id FROM sources s WHERE NOT EXISTS "
                "(SELECT 1 FROM messages t WHERE t.source_id = s.id AND t.text IS NOT NULL))",
                (cand[0].ts - 6, cand[-1].ts + 6)):
            stubs[(is_me, int(ts))].append((mid, ts, key, handle))
        if not stubs:
            return 0
        used = set()
        for m in cand:
            me = 1 if m.sender == owner else 0
            group = m.conversation not in direct
            window = 5 if me else 1.5
            best = None
            for sec in range(int(m.ts - window), int(m.ts + window) + 1):
                for mid, ts, key, handle in stubs.get((me, sec), ()):
                    if mid in used or abs(ts - m.ts) > window:
                        continue
                    if group:
                        ok = key not in direct  # the old export named the chat after the group
                    else:
                        ok = key == m.conversation and (me or handle == m.sender)
                    if ok and (best is None or abs(ts - m.ts) < abs(best[1] - m.ts)):
                        best = (mid, ts)
            if best:
                used.add(best[0])
        self.con.executemany("DELETE FROM messages WHERE id = ?", [(i,) for i in used])
        return len(used)

    def _reconcile_overlaps(self, src: ParsedSource):
        """Spot chats already stored under a different key (e.g. a WhatsApp .txt export, later
        imported again from the phone's database) by matching minute+text signatures.

        A precise source (a phone database) replaces the overlapping time span of an imprecise
        one; an imprecise source is folded into the existing chat, skipping the span it covers.
        Returns (key remap, skip ranges by key, handles to relink, number of replaced messages).
        """
        remap, skip, relink, replaced = {}, {}, {}, 0
        if src.platform in ("messenger", "instagram"):
            return self._reconcile_meta(src)
        if src.platform == "snapchat":
            return remap, skip, relink, self._replace_snap_stubs(src)
        if src.platform != "whatsapp":
            return remap, skip, relink, replaced
        con = self.con
        inc = defaultdict(set)
        span: dict = {}
        for m in src.messages:
            if m.kind == "text" and m.text and m.text.strip():
                inc[m.conversation].add(self._sig(m.ts, m.text))
            lo, hi = span.get(m.conversation, (m.ts, m.ts))
            span[m.conversation] = (min(lo, m.ts), max(hi, m.ts))
        if not inc:
            return remap, skip, relink, replaced
        index = defaultdict(set)
        sizes = defaultdict(int)
        keys = {}
        for r in con.execute("SELECT c.id, c.external_key, m.ts, m.text FROM messages m "
                             "JOIN conversations c ON c.id = m.conversation_id "
                             "WHERE c.platform = ? AND m.kind = 'text'", (src.platform,)):
            if r[1] in src.conversations:
                continue  # same key: ordinary fingerprint de-duplication handles it
            sg = self._sig(r[2], r[3])
            if r[0] not in index[sg]:
                index[sg].add(r[0])
                sizes[r[0]] += 1
            keys[r[0]] = r[1]
        if not keys:
            return remap, skip, relink, replaced
        taken = set()
        for key, sigs in sorted(inc.items(), key=lambda kv: -len(kv[1])):
            hits = defaultdict(int)
            for sg in sigs:
                for cid in index.get(sg, ()):
                    hits[cid] += 1
            best = max((c for c in hits if c not in taken), key=lambda c: hits[c], default=None)
            if best is None:
                continue
            shared = hits[best]
            if shared < 5 or shared < 0.6 * min(len(sigs), sizes[best]):
                continue
            taken.add(best)
            old_precise = keys[best].startswith("jid:")
            if src.precise and not old_precise:
                lo, hi = span[key]
                old = [dict(r) for r in con.execute(
                    "SELECT DISTINCT h.id, h.handle, h.display_name, h.person_id, p.name, p.is_me "
                    "FROM handles h JOIN persons p ON p.id = h.person_id WHERE h.id IN "
                    "(SELECT handle_id FROM members WHERE conversation_id = ? UNION "
                    " SELECT handle_id FROM messages WHERE conversation_id = ?)", (best, best))]
                replaced += con.execute("DELETE FROM messages WHERE conversation_id = ? AND ts BETWEEN ? AND ?",
                                        (best, lo - 60, hi + 60)).rowcount
                con.execute("DELETE FROM members WHERE conversation_id = ?", (best,))
                con.execute("UPDATE conversations SET external_key = ? WHERE id = ?", (key, best))
                relink[key] = old
            else:
                remap[key] = keys[best]
                lo, hi = con.execute("SELECT MIN(ts), MAX(ts) FROM messages WHERE conversation_id = ?",
                                     (best,)).fetchone()
                skip[keys[best]] = (lo - 60, hi + 60)
        return remap, skip, relink, replaced

    META_MIN_SHARED = 3

    def _reconcile_meta(self, src: ParsedSource):
        """Messenger and Instagram renumber their chat folders between exports (an old
        'alicesmith_9ojtzcxfda' is '10208624846373296' today), and newer exports blank out the
        names of deactivated accounts. Both keep millisecond timestamps, so a chat is matched to
        a stored one by the exact timestamps they share.

        A matched chat keeps its stored key; messages already stored (same timestamp) are skipped,
        and the senders of the shared messages tell which stored handle each incoming name is.
        Returns (key remap, skip timestamps by key, sender map, 0)."""
        con = self.con
        incoming = defaultdict(list)
        for m in src.messages:
            incoming[m.conversation].append(m)
        index = defaultdict(set)
        span = {}
        for cid, key, lo, hi in con.execute(
                "SELECT id, external_key, first_ts, last_ts FROM conversations WHERE platform = ?",
                (src.platform,)):
            if key in src.conversations:
                continue  # same key: ordinary fingerprint de-duplication handles it
            span[cid] = (key, lo, hi)
        if not span:
            return {}, {}, {}, 0
        for cid, ts in con.execute("SELECT m.conversation_id, m.ts FROM messages m JOIN conversations c "
                                   "ON c.id = m.conversation_id WHERE c.platform = ?", (src.platform,)):
            if cid in span:
                index[round(ts, 3)].add(cid)
        remap, skip, senders = {}, {}, {}
        taken = set()
        for key, msgs in sorted(incoming.items(), key=lambda kv: -len(kv[1])):
            hits = defaultdict(int)
            for m in msgs:
                for cid in index.get(round(m.ts, 3), ()):
                    hits[cid] += 1
            best = max((c for c in hits if c not in taken), key=lambda c: hits[c], default=None)
            if best is None:
                continue
            okey, lo, hi = span[best]
            inside = sum(1 for m in msgs if lo is not None and lo - 1 <= m.ts <= hi + 1)
            size = con.execute("SELECT COUNT(*) FROM messages WHERE conversation_id = ?", (best,)).fetchone()[0]
            if hits[best] < min(self.META_MIN_SHARED, size) or hits[best] < 0.5 * inside:
                continue  # a few coincidental timestamps, not the same chat
            taken.add(best)
            remap[key] = okey
            stored = defaultdict(list)
            for ts, hid in con.execute("SELECT ts, handle_id FROM messages WHERE conversation_id = ?", (best,)):
                stored[round(ts, 3)].append(hid)
            skip[okey] = {t: len(h) for t, h in stored.items()}
            votes = defaultdict(lambda: defaultdict(int))
            for m in msgs:
                for hid in stored.get(round(m.ts, 3), ()):
                    if hid is not None and m.sender is not None:
                        votes[m.sender][hid] += 1
            for name, v in votes.items():
                top = max(v, key=v.get)
                # one placeholder can stand for several deactivated people in a group chat:
                # only map it when the shared messages agree on who it is
                if v[top] >= (0.9 if name.startswith("anon:") else 0.5) * sum(v.values()):
                    senders[(key, name)] = top
        return remap, skip, senders, 0

    def _link_renamed(self, src: ParsedSource, senders: dict) -> None:
        """Someone who changed their name since the stored export: their new-name handle joins
        the person the stored handle belongs to. Placeholder (deactivated) handles are left alone."""
        con = self.con
        done = set()
        for (key, name), hid in senders.items():
            if name.startswith("anon:") or (name, hid) in done:
                continue
            done.add((name, hid))
            new = con.execute("SELECT id, person_id FROM handles WHERE platform = ? AND handle = ?",
                              (src.platform, name)).fetchone()
            old = con.execute("SELECT person_id, handle FROM handles WHERE id = ?", (hid,)).fetchone()
            if new and old and new["id"] != hid and new["person_id"] != old["person_id"]:
                self._merge(old["person_id"], [new["person_id"]])

    def _relink_handles(self, relink: dict, conv_ids: dict, hcache: dict) -> None:
        """Point the new handles of a replaced chat at the people the old handles belonged to,
        so merges and renames made earlier survive the switch to the better source."""
        con = self.con
        for key, old in relink.items():
            cid = conv_ids.get(key)
            if cid is None:
                continue
            new = [dict(r) for r in con.execute(
                "SELECT h.id, h.handle, h.display_name, h.person_id, p.is_me FROM members mb "
                "JOIN handles h ON h.id = mb.handle_id JOIN persons p ON p.id = h.person_id "
                "WHERE mb.conversation_id = ?", (cid,))]
            old_o = [o for o in old if not o["is_me"]]
            new_o = [n for n in new if not n["is_me"]]
            used = set()
            for o in old_o:
                names = {normalize_name(x) for x in (o["handle"], o["display_name"], o["name"]) if x}
                names.discard("")
                match = [n for n in new_o if n["id"] not in used and names & {
                    normalize_name(x) for x in (n["handle"], n["display_name"]) if x}]
                if not match and len(old_o) == 1 and len(new_o) == 1:
                    match = new_o  # a 1:1 chat: the one other person is the same person
                if match:
                    n = match[0]
                    used.add(n["id"])
                    if n["person_id"] != o["person_id"]:
                        con.execute("UPDATE handles SET person_id = ? WHERE id = ?", (o["person_id"], n["id"]))
            hcache.pop("_idx", None)

    def delete_source(self, sid: int) -> None:
        with self.lock:
            self.con.execute("DELETE FROM messages WHERE source_id = ?", (sid,))
            self.con.execute("DELETE FROM sources WHERE id = ?", (sid,))
            self._gc()
            self.refresh()
            self.con.commit()

    def _gc(self):
        con = self.con
        con.execute("DELETE FROM conversations WHERE id NOT IN (SELECT DISTINCT conversation_id FROM messages)")
        con.execute("DELETE FROM handles WHERE id NOT IN (SELECT handle_id FROM members) "
                    "AND id NOT IN (SELECT handle_id FROM messages WHERE handle_id IS NOT NULL)")
        self._drop_empty_persons()

    def _drop_empty_persons(self):
        """Delete people left with no handles. Chats still naming them as the 1:1 partner are
        cleared first (refresh() recomputes partners), or the foreign key blocks the delete."""
        empty = "SELECT id FROM persons WHERE is_me = 0 AND id NOT IN (SELECT person_id FROM handles)"
        self.con.execute(f"UPDATE conversations SET counterpart_id = NULL WHERE counterpart_id IN ({empty})")
        self.con.execute(f"DELETE FROM persons WHERE id IN ({empty})")

    # ------------------------------------------------------------------ derived data
    def refresh(self) -> None:
        """Recompute is_me flags, DM counterparts and per-conversation stats."""
        con = self.con
        con.execute("UPDATE messages SET is_me = COALESCE(handle_id IN (SELECT h.id FROM handles h JOIN persons p "
                    "ON p.id = h.person_id WHERE p.is_me = 1), 0)")
        con.execute("""
            UPDATE conversations SET
              message_count = (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = conversations.id
                               AND m.kind != 'system'),
              first_ts = (SELECT MIN(ts) FROM messages m WHERE m.conversation_id = conversations.id),
              last_ts = (SELECT MAX(ts) FROM messages m WHERE m.conversation_id = conversations.id)""")
        members = defaultdict(set)
        for cid, pid, is_me in con.execute(
                "SELECT m.conversation_id, p.id, p.is_me FROM members m JOIN handles h ON h.id = m.handle_id "
                "JOIN persons p ON p.id = h.person_id"):
            if not is_me:
                members[cid].add(pid)
        has_me = {r[0] for r in con.execute(
            "SELECT DISTINCT m.conversation_id FROM members m JOIN handles h ON h.id = m.handle_id "
            "JOIN persons p ON p.id = h.person_id WHERE p.is_me = 1")}
        # messages authored per (conversation, person), for tie-breaking
        authored = defaultdict(dict)
        for cid, pid, n in con.execute(
                "SELECT m.conversation_id, h.person_id, COUNT(*) FROM messages m JOIN handles h ON h.id = m.handle_id "
                "JOIN conversations c ON c.id = m.conversation_id WHERE c.is_group = 0 GROUP BY 1, 2"):
            authored[cid][pid] = n
        updates = []
        for cid, is_group, title in con.execute("SELECT id, is_group, title FROM conversations").fetchall():
            others = members.get(cid, set())
            cp = None
            if not is_group and others:
                if len(others) == 1:
                    cp = next(iter(others))
                elif cid in has_me:
                    # 1:1 chat with several non-me handles (changed account/PIN, deleted user):
                    # attribute to whichever of them wrote the most.
                    cp = max(others, key=lambda p: (authored[cid].get(p, 0), -p))
                else:
                    # owner unknown: pick the member whose name matches the chat title
                    tn = normalize_name(title)
                    named = [p for p in others if normalize_name(self._pname(p)) == tn]
                    cp = named[0] if len(named) == 1 else None
            updates.append((cp, cid))
        con.executemany("UPDATE conversations SET counterpart_id = ? WHERE id = ?", updates)

    def _pname(self, pid):
        r = self.con.execute("SELECT name FROM persons WHERE id = ?", (pid,)).fetchone()
        return r[0] if r else ""

    def recompute_local_fields(self) -> None:
        with self.lock:
            lt = self.local_time()
            rows = self.con.execute("SELECT id, ts FROM messages").fetchall()
            self.con.executemany("UPDATE messages SET day = ?, hour = ?, dow = ? WHERE id = ?",
                                 [(*lt.fields(ts), mid) for mid, ts in rows])
            self.con.commit()

    # ------------------------------------------------------------------ identity editing
    def merge_persons(self, target: int, others: Iterable[int], prefer_full_name: bool = False) -> int:
        """Fold `others` into `target`. The 'me' person always survives a merge it takes part in."""
        with self.lock:
            target = self._merge(target, others, prefer_full_name)
            self.refresh()
            self.con.commit()
            return target

    def _merge(self, target: int, others: Iterable[int], prefer_full_name: bool = False) -> int:
        if True:
            others = [o for o in others if o != target]
            t = self.con.execute("SELECT is_me, name FROM persons WHERE id = ?", (target,)).fetchone()
            if t is None:
                raise KeyError(target)
            names = [t["name"]]
            for o in others:
                r = self.con.execute("SELECT is_me, name FROM persons WHERE id = ?", (o,)).fetchone()
                if r is None:
                    continue
                names.append(r["name"])
                if r["is_me"] and not t["is_me"]:
                    target, o, t = o, target, r   # keep the me row; fold the old target into it
                self.con.execute("UPDATE handles SET person_id = ? WHERE person_id = ?", (target, o))
                self.con.execute("UPDATE conversations SET counterpart_id = NULL WHERE counterpart_id = ?", (o,))
                self.con.execute("DELETE FROM persons WHERE id = ? AND is_me = 0", (o,))
            if prefer_full_name and not t["is_me"]:
                best = max(names, key=_name_quality)
                if best != t["name"]:
                    self.con.execute("UPDATE persons SET name = ? WHERE id = ?", (best, target))
            return target

    def assign_handle(self, handle_id: int, person_id: Optional[int]) -> int:
        """Move a handle to a person, or to a fresh person if person_id is None."""
        with self.lock:
            h = self.con.execute("SELECT * FROM handles WHERE id = ?", (handle_id,)).fetchone()
            if h is None:
                raise KeyError(handle_id)
            if person_id is None:
                person_id = self.con.execute("INSERT INTO persons(name) VALUES (?)",
                                             (h["display_name"] or h["handle"],)).lastrowid
            elif not self.con.execute("SELECT 1 FROM persons WHERE id = ?", (person_id,)).fetchone():
                raise KeyError(person_id)
            self.con.execute("UPDATE handles SET person_id = ? WHERE id = ?", (person_id, handle_id))
            self._drop_empty_persons()
            self.refresh()
            self.con.commit()
            return person_id

    def message_counts(self) -> tuple:
        """Two numbers that never overlap, per handle and per person:
        'dm' = every message in their 1:1 chats with you (both sides), each chat credited to the
        handle it happened on; 'group' = what they wrote in group chats.
        Per-handle numbers add up to the person's. Returns (by_handle, by_person)."""
        con = self.con
        by_handle = defaultdict(lambda: {"dm": 0, "group": 0})
        by_person = defaultdict(lambda: {"dm": 0, "group": 0})
        best = {}  # 1:1 chat -> (their messages from this handle, handle, person, chat size)
        for cid, size, pid, hid, n in con.execute(
                "SELECT c.id, c.message_count, c.counterpart_id, h.id, "
                "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id AND m.handle_id = h.id) "
                "FROM conversations c JOIN handles h ON h.person_id = c.counterpart_id "
                "WHERE c.is_group = 0 AND c.counterpart_id IS NOT NULL AND (h.id IN "
                "(SELECT handle_id FROM members WHERE conversation_id = c.id) OR h.id IN "
                "(SELECT handle_id FROM messages WHERE conversation_id = c.id))"):
            if cid not in best or n > best[cid][0]:
                best[cid] = (n, hid, pid, size)
        for _, hid, pid, size in best.values():
            by_handle[hid]["dm"] += size
            by_person[pid]["dm"] += size
        for hid, pid, n in con.execute(
                "SELECT m.handle_id, h.person_id, COUNT(*) FROM messages m "
                "JOIN conversations c ON c.id = m.conversation_id JOIN handles h ON h.id = m.handle_id "
                "WHERE c.is_group = 1 AND m.kind != 'system' GROUP BY m.handle_id"):
            by_handle[hid]["group"] += n
            by_person[pid]["group"] += n
        return by_handle, by_person

    def group_strangers(self, cid: int, hide: bool = False, hidden: bool = False) -> list:
        """People in a group chat you have no 1:1 chat with on any platform: the friends of friends
        that big groups bring in. With hide=True they are hidden from charts, people lists and
        merge suggestions (undo per person in Identities). hidden=True lists the ones already hidden."""
        with self.lock:
            rows = self.con.execute(
                f"SELECT p.id, p.name FROM persons p WHERE p.is_me = 0 AND p.hidden = {1 if hidden else 0} AND p.id IN ("
                "  SELECT h.person_id FROM members mb JOIN handles h ON h.id = mb.handle_id WHERE mb.conversation_id = ?"
                "  UNION SELECT h.person_id FROM messages m JOIN handles h ON h.id = m.handle_id WHERE m.conversation_id = ?)"
                " AND NOT EXISTS (SELECT 1 FROM conversations c WHERE c.counterpart_id = p.id AND c.message_count > 0)"
                " ORDER BY p.name", (cid, cid)).fetchall()
            out = [{"id": r[0], "name": r[1]} for r in rows]
            if hidden:
                return out
            if hide and out:
                self.con.executemany("UPDATE persons SET hidden = 1 WHERE id = ?", [(r["id"],) for r in out])
                self.con.commit()
            return out

    def unhide_group_strangers(self, cid: int) -> int:
        with self.lock:
            ids = [p["id"] for p in self.group_strangers(cid, hidden=True)]
            self.con.executemany("UPDATE persons SET hidden = 0 WHERE id = ?", [(i,) for i in ids])
            self.con.commit()
            return len(ids)

    def update_person(self, pid: int, name: Optional[str] = None, hidden: Optional[bool] = None) -> None:
        with self.lock:
            if name is not None:
                self.con.execute("UPDATE persons SET name = ? WHERE id = ?", (name.strip() or "Unnamed", pid))
            if hidden is not None:
                self.con.execute("UPDATE persons SET hidden = ? WHERE id = ?", (1 if hidden else 0, pid))
            self.con.commit()

    def set_me(self, pid: int) -> None:
        """Declare that this person is the account owner: merge them into the 'me' person."""
        self.merge_persons(self.me_id, [pid])

    def apply_alias_map(self, mapping: dict) -> int:
        """{handle_or_name: canonical name}. Merges every matching handle into one person per name."""
        with self.lock:
            changed = 0
            by_target = defaultdict(list)
            for k, v in mapping.items():
                by_target[v].append(normalize_name(k))
            for target_name, keys in by_target.items():
                keys = set(keys) | {normalize_name(target_name)}
                pids = set()
                for r in self.con.execute("SELECT h.person_id, h.handle, h.display_name, p.name FROM handles h "
                                          "JOIN persons p ON p.id = h.person_id"):
                    if {normalize_name(r["handle"]), normalize_name(r["display_name"]),
                            normalize_name(r["name"])} & keys:
                        pids.add(r["person_id"])
                if pids:
                    me = [p for p in pids if p == self.me_id]
                    target = me[0] if me else min(pids)
                    self.merge_persons(target, pids)
                    if not me:
                        self.update_person(target, name=target_name)
                    changed += len(pids)
            return changed

    # A person seen only in group chats must have written this much to be worth suggesting:
    # big groups otherwise flood the list with people who said one thing once.
    SUGGEST_MIN_GROUP_ONLY = 10

    def suggestions(self, limit: int = 60) -> list:
        """Candidate merges, scored by how strongly the names agree.

        - 'identical name': the same full name (two or more words, or a long username) on
          different platforms, or on one platform for two accounts (a changed number).
        - 'similar name': near-identical spellings ('Papavassiliou' / 'Papavasiliou').
        - 'first name matches': one side is just the other's first name ('Ossian' / 'Ossian Keith').
        - 'same first name': only first names agree; weakest, kept for cross-platform pairs.
        People only seen in group chats with few messages are left out, and so are pairs on
        the same platform unless their full names are identical."""
        dismissed = set(tuple(x) for x in self.get_setting("dismissed_suggestions", []) or [])
        people = defaultdict(lambda: {"names": set(), "platforms": set(), "name": ""})
        for r in self.con.execute(
                "SELECT p.id, p.name, h.platform, h.handle, h.display_name FROM persons p "
                "JOIN handles h ON h.person_id = p.id WHERE p.is_me = 0 AND p.hidden = 0"):
            d = people[r["id"]]
            d["name"] = r["name"]
            d["platforms"].add(r["platform"])
            for n in (r["name"], r["handle"], r["display_name"]):
                if n and not _is_number_like(n):
                    d["names"].add(n)
        dm = dict(self.con.execute(
            "SELECT c.counterpart_id, SUM(c.message_count) FROM conversations c "
            "WHERE c.counterpart_id IS NOT NULL GROUP BY 1").fetchall())
        sent = dict(self.con.execute(
            "SELECT h.person_id, COUNT(*) FROM messages m JOIN handles h ON h.id = m.handle_id "
            "WHERE m.kind != 'system' GROUP BY 1").fetchall())

        def weight(p):
            return max(dm.get(p) or 0, sent.get(p) or 0)

        ids = [p for p in people if people[p]["names"] and (
            (dm.get(p) or 0) > 0 or (sent.get(p) or 0) >= self.SUGGEST_MIN_GROUP_ONLY)]
        words = {p: [w for w in (_name_words(n) for n in people[p]["names"]) if w] for p in ids}
        full = {p: {"".join(w) for w in words[p] if len(w) >= 2 or len(w[0]) >= 8} for p in ids}
        norm = {p: {"".join(w) for w in words[p]} for p in ids}
        firsts = {p: {w[0] for w in words[p] if len(w[0]) >= 3} for p in ids}

        blocks = defaultdict(set)
        for p in ids:
            for n in norm[p]:
                if len(n) >= 3:
                    blocks["n:" + n[:4]].add(p)
            for f in firsts[p]:
                blocks["f:" + f].add(p)
        pairs = set()
        for members in blocks.values():
            if len(members) > 200:
                continue
            ms = sorted(members)
            for i, a in enumerate(ms):
                for b in ms[i + 1:]:
                    pairs.add((a, b))

        out = []
        for a, b in sorted(pairs):
            if (a, b) in dismissed:
                continue
            same_platform = bool(people[a]["platforms"] & people[b]["platforms"])
            score, why = 0.0, ""
            if full[a] & full[b]:
                score, why = 1.0, "identical name"
            elif not same_platform:
                best = 0.0
                for x in norm[a]:
                    for y in norm[b]:
                        if len(x) >= 5 and len(y) >= 5:
                            best = max(best, difflib.SequenceMatcher(None, x, y).ratio())
                if best >= 0.9:
                    score, why = round(best, 2), "similar name"
                elif any(_word_prefix(x, y) or _word_prefix(y, x) for x in words[a] for y in words[b]):
                    score, why = 0.8, "first name matches"
                elif firsts[a] & firsts[b]:
                    score, why = 0.6, "same first name"
            if score:
                out.append({"a": a, "b": b, "score": score, "reason": why,
                            "weight": min(weight(a), weight(b))})
        out.sort(key=lambda s: (-s["score"], -s["weight"]))
        for s in out:
            del s["weight"]
        return out[:limit]

    def dismiss_suggestion(self, a: int, b: int) -> None:
        d = self.get_setting("dismissed_suggestions", []) or []
        d.append([min(a, b), max(a, b)])
        self.set_setting("dismissed_suggestions", d)
