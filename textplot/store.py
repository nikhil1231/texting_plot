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
            if display and not r["display_name"]:
                self.con.execute("UPDATE handles SET display_name = ? WHERE id = ?", (display, r["id"]))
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
        return [self.ingest(s, origin) for s in sorted(sources, key=lambda s: s.owner is None)]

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
            if owner:
                me_name = src.display_names.get(owner) or owner
                cur = con.execute("SELECT name FROM persons WHERE is_me = 1").fetchone()[0]
                if cur == "Me" or _name_quality(me_name) > _name_quality(cur):
                    if me_name and not me_name.startswith("(") and _name_quality(me_name)[0]:
                        con.execute("UPDATE persons SET name = ? WHERE is_me = 1", (me_name,))
            for key, c in src.conversations.items():
                r = con.execute("SELECT id FROM conversations WHERE platform = ? AND external_key = ?",
                                (src.platform, key)).fetchone()
                is_group = 1 if (c.is_group if c.is_group is not None else len(c.participants) > 2) else 0
                if r:
                    cid = r[0]
                    con.execute("UPDATE conversations SET title = ?, is_group = MAX(is_group, ?) WHERE id = ?",
                                (c.title, is_group, cid))
                else:
                    cid = con.execute(
                        "INSERT INTO conversations(platform, external_key, title, is_group) VALUES (?,?,?,?)",
                        (src.platform, key, c.title, is_group)).lastrowid
                conv_ids[key] = cid
                for p in c.participants:
                    hid = self._handle_id(src.platform, p, src.display_names.get(p), owner, hcache)
                    con.execute("INSERT OR IGNORE INTO members VALUES (?, ?)", (cid, hid))

            seen = defaultdict(int)
            rows = []
            for m in src.messages:
                cid = conv_ids.get(m.conversation)
                if cid is None:
                    cid = conv_ids[m.conversation] = con.execute(
                        "INSERT OR IGNORE INTO conversations(platform, external_key, title) VALUES (?,?,?)",
                        (src.platform, m.conversation, m.conversation)).lastrowid or con.execute(
                        "SELECT id FROM conversations WHERE platform=? AND external_key=?",
                        (src.platform, m.conversation)).fetchone()[0]
                hid = (self._handle_id(src.platform, m.sender, src.display_names.get(m.sender), owner, hcache)
                       if m.sender else None)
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
            con.execute("UPDATE sources SET message_count = ?, duplicate_count = ?, conversation_count = ? "
                        "WHERE id = ?", (inserted, len(rows) - inserted, len(conv_ids), sid))
            if inserted == 0:
                con.execute("DELETE FROM sources WHERE id = ?", (sid,))
                sid = None
            self.refresh()
            con.commit()
            return {"source_id": sid, "platform": src.platform, "label": src.label, "owner": owner,
                    "messages": inserted, "duplicates": len(rows) - inserted,
                    "conversations": len(conv_ids), "warnings": src.warnings}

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
        con.execute("DELETE FROM persons WHERE is_me = 0 AND id NOT IN (SELECT person_id FROM handles)")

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
            self.refresh()
            self.con.commit()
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
            old = h["person_id"]
            self.con.execute("UPDATE handles SET person_id = ? WHERE id = ?", (person_id, handle_id))
            self.con.execute("DELETE FROM persons WHERE id = ? AND is_me = 0 AND id NOT IN "
                             "(SELECT person_id FROM handles)", (old,))
            self.refresh()
            self.con.commit()
            return person_id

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

    def suggestions(self, limit: int = 60) -> list:
        """Candidate merges across platforms, scored by name similarity."""
        dismissed = set(tuple(x) for x in self.get_setting("dismissed_suggestions", []) or [])
        people = defaultdict(lambda: {"names": set(), "platforms": set(), "name": "", "count": 0})
        for r in self.con.execute(
                "SELECT p.id, p.name, h.platform, h.handle, h.display_name FROM persons p "
                "JOIN handles h ON h.person_id = p.id WHERE p.is_me = 0 AND p.hidden = 0"):
            d = people[r["id"]]
            d["name"] = r["name"]
            d["platforms"].add(r["platform"])
            for n in (r["name"], r["handle"], r["display_name"]):
                if n:
                    d["names"].add(n)
        counts = dict(self.con.execute(
            "SELECT c.counterpart_id, SUM(c.message_count) FROM conversations c "
            "WHERE c.counterpart_id IS NOT NULL GROUP BY 1").fetchall())
        # people only seen in group chats still count, by what they wrote
        for pid, n in self.con.execute(
                "SELECT h.person_id, COUNT(*) FROM messages m JOIN handles h ON h.id = m.handle_id "
                "WHERE m.kind != 'system' GROUP BY 1"):
            counts.setdefault(pid, n)
        ids = [p for p in people if counts.get(p, 0) > 0]
        norm = {p: {normalize_name(n) for n in people[p]["names"]} - {""} for p in ids}
        firsts = {}
        for p in ids:
            firsts[p] = {normalize_name(n.split()[0]) for n in people[p]["names"] if n.split()}
        blocks = defaultdict(set)
        for p in ids:
            for n in norm[p]:
                if len(n) >= 3:
                    blocks["n:" + n[:4]].add(p)
            for f in firsts[p]:
                if len(f) >= 3:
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
            if people[a]["platforms"] & people[b]["platforms"] and not (
                    norm[a] & norm[b]):
                continue  # same platform: different accounts unless names identical
            if (min(a, b), max(a, b)) in dismissed:
                continue
            score, why = 0.0, ""
            if norm[a] & norm[b]:
                score, why = 1.0, "identical name"
            else:
                best = 0.0
                for x in norm[a]:
                    for y in norm[b]:
                        if len(x) >= 4 and len(y) >= 4:
                            if x.startswith(y) or y.startswith(x):
                                best = max(best, 0.9)
                            r = difflib.SequenceMatcher(None, x, y).ratio()
                            best = max(best, r)
                if best >= 0.9:
                    score, why = best, "similar name"
                elif firsts[a] & firsts[b] and all(len(f) >= 3 for f in firsts[a] & firsts[b]):
                    score, why = 0.6, "same first name"
            if score >= 0.6:
                out.append({"a": a, "b": b, "score": round(score, 2), "reason": why})
        out.sort(key=lambda s: (-s["score"], -(counts.get(s["a"], 0) + counts.get(s["b"], 0))))
        return out[:limit]

    def dismiss_suggestion(self, a: int, b: int) -> None:
        d = self.get_setting("dismissed_suggestions", []) or []
        d.append([min(a, b), max(a, b)])
        self.set_setting("dismissed_suggestions", d)
