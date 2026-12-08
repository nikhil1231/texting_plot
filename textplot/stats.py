"""Aggregations that power the web UI. All counts exclude 'system' messages."""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Optional

from .store import Store
from .util import EMOJI_RE, WORD_RE

BUCKETS = {
    "day": "m.day",
    "week": "date(m.day, '-' || m.dow || ' days')",
    "month": "substr(m.day, 1, 7) || '-01'",
    "year": "substr(m.day, 1, 4) || '-01-01'",
}

STOPWORDS = set("""
a about above after again against all am an and any are aren't as at be because been before being
below between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down
during each few for from further had hadn't has hasn't have haven't having he he'd he'll he's her here
here's hers herself him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself
let's me more most mustn't my myself no nor not of off on once only or other ought our ours ourselves
out over own same shan't she she'd she'll she's should shouldn't so some such than that that's the their
theirs them themselves then there there's these they they'd they'll they're they've this those through to
too under until up very was wasn't we we'd we'll we're we've were weren't what what's when when's where
where's which while who who's whom why why's with won't would wouldn't you you'd you'll you're you've your
yours yourself yourselves im dont its ill ive id youre thats yeah yes ok okay just like get got one u ur
also will know think go going really well oh lol na yh ye ya gonna wanna haha hahaha now see want can
didnt doesnt cant wont isnt omitted media image null message deleted sent attachment
""".split())


class Filters:
    def __init__(self, platforms: Optional[list] = None, start: Optional[str] = None,
                 end: Optional[str] = None, direction: str = "all", kinds: Optional[list] = None):
        self.platforms = [p for p in (platforms or []) if p]
        self.start, self.end = start or None, end or None
        self.direction = direction or "all"
        self.kinds = [k for k in (kinds or []) if k]

    def sql(self, params: list) -> str:
        w = ["m.kind != 'system'"]
        if self.platforms:
            w.append(f"c.platform IN ({','.join('?' * len(self.platforms))})")
            params.extend(self.platforms)
        if self.start:
            w.append("m.day >= ?")
            params.append(self.start)
        if self.end:
            w.append("m.day <= ?")
            params.append(self.end)
        if self.direction == "sent":
            w.append("m.is_me = 1")
        elif self.direction == "received":
            w.append("m.is_me = 0")
        if self.kinds:
            w.append(f"m.kind IN ({','.join('?' * len(self.kinds))})")
            params.extend(self.kinds)
        return " AND ".join(w)


def _spec_sql(spec: str, params: list) -> str:
    kind, _, arg = spec.partition(":")
    if kind == "all":
        return "1"
    if kind == "person":
        params.append(int(arg))
        return "c.counterpart_id = ?"
    if kind == "conv":
        params.append(int(arg))
        return "c.id = ?"
    if kind == "platform":
        params.append(arg)
        return "c.platform = ?"
    if kind == "dms":
        return "c.counterpart_id IS NOT NULL"
    if kind == "groups":
        return "c.is_group = 1"
    raise ValueError(f"bad series spec {spec!r}")


def spec_label(store: Store, spec: str) -> str:
    kind, _, arg = spec.partition(":")
    if kind == "person":
        r = store.con.execute("SELECT name FROM persons WHERE id = ?", (int(arg),)).fetchone()
        return r[0] if r else spec
    if kind == "conv":
        r = store.con.execute("SELECT title FROM conversations WHERE id = ?", (int(arg),)).fetchone()
        return r[0] if r else spec
    if kind == "platform":
        from .model import PLATFORMS
        return PLATFORMS.get(arg, arg)
    return {"all": "Everything", "dms": "All 1:1 chats", "groups": "All group chats"}.get(kind, spec)


def _dense(buckets: set, bucket: str, start=None, end=None) -> list:
    if not buckets:
        return []
    lo = date.fromisoformat(min(buckets))
    hi = date.fromisoformat(max(buckets))
    out = []
    d = lo
    while d <= hi:
        out.append(d.isoformat())
        if bucket == "day":
            d += timedelta(days=1)
        elif bucket == "week":
            d += timedelta(days=7)
        elif bucket == "month":
            d = date(d.year + (d.month // 12), d.month % 12 + 1, 1)
        else:
            d = date(d.year + 1, 1, 1)
    return out


def timeseries(store: Store, specs: list, bucket: str = "month", metric: str = "messages",
               f: Optional[Filters] = None) -> dict:
    f = f or Filters()
    bexpr = BUCKETS[bucket]
    agg = "SUM(m.length)" if metric == "chars" else "COUNT(*)"
    data = {}
    keys = set()
    for spec in specs:
        params: list = []
        where = _spec_sql(spec, params) + " AND " + f.sql(params)
        rows = store.con.execute(
            f"SELECT {bexpr} AS b, {agg} FROM messages m JOIN conversations c ON c.id = m.conversation_id "
            f"WHERE {where} GROUP BY b", params).fetchall()
        data[spec] = dict(rows)
        keys.update(data[spec])
    axis = _dense(keys, bucket)
    return {
        "bucket": bucket, "metric": metric, "buckets": axis,
        "series": [{"key": s, "label": spec_label(store, s),
                    "values": [data[s].get(b, 0) or 0 for b in axis],
                    "total": sum(v or 0 for v in data[s].values())} for s in specs],
    }


def heatmap(store: Store, spec: str = "all", f: Optional[Filters] = None) -> dict:
    f = f or Filters()
    params: list = []
    where = _spec_sql(spec, params) + " AND " + f.sql(params)
    grid = [[0] * 24 for _ in range(7)]
    for dow, hour, n in store.con.execute(
            f"SELECT m.dow, m.hour, COUNT(*) FROM messages m JOIN conversations c ON c.id = m.conversation_id "
            f"WHERE {where} GROUP BY 1, 2", params):
        grid[dow][hour] = n
    return {"grid": grid}


def calendar(store: Store, spec: str = "all", f: Optional[Filters] = None) -> dict:
    f = f or Filters()
    params: list = []
    where = _spec_sql(spec, params) + " AND " + f.sql(params)
    rows = store.con.execute(
        f"SELECT m.day, COUNT(*) FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        f"WHERE {where} GROUP BY 1 ORDER BY 1", params).fetchall()
    return {"days": [[d, n] for d, n in rows]}


def summary(store: Store, f: Optional[Filters] = None) -> dict:
    f = f or Filters()
    con = store.con
    params: list = []
    where = f.sql(params)
    base = f"FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE {where}"
    tot = con.execute(f"SELECT COUNT(*), SUM(m.is_me), MIN(m.day), MAX(m.day), COUNT(DISTINCT m.day), "
                      f"SUM(m.length) {base}", params).fetchone()
    plats = [dict(platform=r[0], messages=r[1], first=r[2], last=r[3], conversations=r[4]) for r in con.execute(
        f"SELECT c.platform, COUNT(*), MIN(m.day), MAX(m.day), COUNT(DISTINCT c.id) {base} GROUP BY 1 "
        f"ORDER BY 2 DESC", params)]
    busiest = con.execute(f"SELECT m.day, COUNT(*) {base} GROUP BY 1 ORDER BY 2 DESC LIMIT 1", params).fetchone()
    people = con.execute(
        f"SELECT COUNT(DISTINCT c.counterpart_id) {base} AND c.counterpart_id IS NOT NULL", params).fetchone()[0]
    groups = con.execute(f"SELECT COUNT(DISTINCT c.id) {base} AND c.is_group = 1", params).fetchone()[0]
    top = top_people(store, f, limit=15)
    by_kind = dict(con.execute(f"SELECT m.kind, COUNT(*) {base} GROUP BY 1", params).fetchall())
    unresolved = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(message_count), 0) FROM conversations c "
        "WHERE is_group = 0 AND counterpart_id IS NULL AND message_count > 0 AND EXISTS ("
        " SELECT 1 FROM members mb JOIN handles h ON h.id = mb.handle_id JOIN persons p ON p.id = h.person_id"
        " WHERE mb.conversation_id = c.id AND p.is_me = 0)").fetchone()
    return {
        "messages": tot[0] or 0, "sent": tot[1] or 0, "received": (tot[0] or 0) - (tot[1] or 0),
        "first": tot[2], "last": tot[3], "active_days": tot[4] or 0, "characters": tot[5] or 0,
        "platforms": plats, "busiest_day": {"day": busiest[0], "messages": busiest[1]} if busiest else None,
        "people": people, "groups": groups, "top_people": top, "kinds": by_kind,
        "unresolved_dms": {"conversations": unresolved[0], "messages": unresolved[1]},
        "me": dict(con.execute("SELECT id, name FROM persons WHERE is_me = 1").fetchone()),
    }


def top_people(store: Store, f: Optional[Filters] = None, limit: int = 15) -> list:
    f = f or Filters()
    params: list = []
    where = f.sql(params)
    rows = store.con.execute(
        f"SELECT p.id, p.name, COUNT(*) AS n, SUM(m.is_me), MIN(m.day), MAX(m.day), "
        f"GROUP_CONCAT(DISTINCT c.platform) "
        f"FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        f"JOIN persons p ON p.id = c.counterpart_id WHERE {where} AND p.hidden = 0 "
        f"GROUP BY p.id ORDER BY n DESC LIMIT ?", params + [limit]).fetchall()
    return [{"id": r[0], "name": r[1], "messages": r[2], "sent": r[3] or 0, "received": r[2] - (r[3] or 0),
             "first": r[4], "last": r[5], "platforms": sorted((r[6] or "").split(","))} for r in rows]


def entities(store: Store) -> dict:
    con = store.con
    people = [dict(r) for r in con.execute(
        "SELECT p.id, p.name, p.hidden, SUM(c.message_count) AS messages, MIN(c.first_ts) AS first_ts, "
        "MAX(c.last_ts) AS last_ts, GROUP_CONCAT(DISTINCT c.platform) AS platforms "
        "FROM persons p JOIN conversations c ON c.counterpart_id = p.id "
        "GROUP BY p.id ORDER BY messages DESC")]
    for p in people:
        p["platforms"] = sorted((p["platforms"] or "").split(","))
    groups = [dict(r) for r in con.execute(
        "SELECT id, title AS name, platform, message_count AS messages, first_ts, last_ts "
        "FROM conversations WHERE is_group = 1 AND message_count > 0 ORDER BY message_count DESC")]
    return {"people": people, "groups": groups}


def ranking(store: Store, bucket: str = "year", top: int = 10, f: Optional[Filters] = None) -> dict:
    f = f or Filters()
    params: list = []
    where = f.sql(params)
    bexpr = BUCKETS[bucket]
    rows = store.con.execute(
        f"SELECT {bexpr} AS b, c.counterpart_id, COUNT(*) AS n FROM messages m "
        f"JOIN conversations c ON c.id = m.conversation_id JOIN persons p ON p.id = c.counterpart_id "
        f"WHERE {where} AND p.hidden = 0 GROUP BY b, c.counterpart_id", params).fetchall()
    per = defaultdict(list)
    for b, pid, n in rows:
        per[b].append((n, pid))
    periods = sorted(per)
    ranks = {}
    ids = set()
    for b in periods:
        ordered = sorted(per[b], reverse=True)[:top]
        ranks[b] = [{"id": pid, "messages": n, "rank": i + 1} for i, (n, pid) in enumerate(ordered)]
        ids.update(pid for _, pid in ordered)
    names = {}
    if ids:
        q = ",".join("?" * len(ids))
        names = dict(store.con.execute(f"SELECT id, name FROM persons WHERE id IN ({q})", list(ids)).fetchall())
    return {"periods": periods, "ranks": ranks, "people": [{"id": i, "name": names.get(i, "?")} for i in ids]}


def _streak(days: list) -> tuple:
    best = cur = 0
    best_end = None
    prev = None
    for d in days:
        dd = date.fromisoformat(d)
        cur = cur + 1 if prev and (dd - prev).days == 1 else 1
        if cur > best:
            best, best_end = cur, dd
        prev = dd
    start = (best_end - timedelta(days=best - 1)).isoformat() if best_end else None
    return best, start, best_end.isoformat() if best_end else None


def _words(texts, n=25):
    wc, ec = Counter(), Counter()
    for t in texts:
        if not t:
            continue
        ec.update(EMOJI_RE.findall(t))
        for w in WORD_RE.findall(t.lower()):
            w = w.replace("’", "'").strip("'")
            if len(w) >= 3 and w not in STOPWORDS and not w.startswith("http"):
                wc[w] += 1
    return [[w, c] for w, c in wc.most_common(n)], [[e, c] for e, c in ec.most_common(16)]


def _detail(store: Store, where_sql: str, wparams: list, f: Filters, members: bool) -> dict:
    con = store.con
    params = list(wparams)
    where = where_sql + " AND " + f.sql(params)
    base = f"FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE {where}"
    t = con.execute(
        f"SELECT COUNT(*), SUM(m.is_me), SUM(CASE WHEN m.is_me THEN m.length ELSE 0 END), "
        f"SUM(CASE WHEN m.is_me THEN 0 ELSE m.length END), MIN(m.ts), MAX(m.ts), COUNT(DISTINCT m.day), "
        f"SUM(CASE WHEN m.is_me AND m.kind = 'text' THEN 1 ELSE 0 END), "
        f"SUM(CASE WHEN NOT m.is_me AND m.kind = 'text' THEN 1 ELSE 0 END) {base}", params).fetchone()
    total, sent = t[0] or 0, t[1] or 0
    received = total - sent
    platforms = [dict(platform=r[0], messages=r[1], first=r[2], last=r[3]) for r in con.execute(
        f"SELECT c.platform, COUNT(*), MIN(m.day), MAX(m.day) {base} GROUP BY 1 ORDER BY 2 DESC", params)]
    kinds = dict(con.execute(f"SELECT m.kind, COUNT(*) {base} GROUP BY 1", params).fetchall())
    days = [r[0] for r in con.execute(f"SELECT DISTINCT m.day {base} ORDER BY 1", params)]
    streak, s_start, s_end = _streak(days)
    busiest = con.execute(f"SELECT m.day, COUNT(*) {base} GROUP BY 1 ORDER BY 2 DESC LIMIT 1", params).fetchone()

    # reply latency & who starts conversations (a new "session" after 6h of silence)
    my_lat, their_lat = [], []
    starts = Counter()
    prev = {}
    for cid, ts, is_me in con.execute(f"SELECT m.conversation_id, m.ts, m.is_me {base} ORDER BY m.conversation_id, m.ts",
                                      params):
        p = prev.get(cid)
        if p is None or ts - p[0] > 6 * 3600:
            starts["me" if is_me else "them"] += 1
        elif p[1] != is_me:
            gap = ts - p[0]
            if gap < 6 * 3600:
                (my_lat if is_me else their_lat).append(gap)
        prev[cid] = (ts, is_me)

    my_texts = (r[0] for r in con.execute(f"SELECT m.text {base} AND m.is_me = 1 AND m.kind = 'text'", params))
    w_me, e_me = _words(my_texts)
    their_texts = (r[0] for r in con.execute(f"SELECT m.text {base} AND m.is_me = 0 AND m.kind = 'text'", params))
    w_them, e_them = _words(their_texts)
    first = con.execute(
        f"SELECT m.ts, m.is_me, m.text, m.kind, c.platform {base} AND m.kind = 'text' ORDER BY m.ts LIMIT 1",
        params).fetchone()
    convs = [dict(r) for r in con.execute(
        f"SELECT c.id, c.title, c.platform, c.is_group, COUNT(*) AS messages {base} GROUP BY c.id ORDER BY messages DESC",
        params)]
    out = {
        "messages": total, "sent": sent, "received": received,
        "chars_sent": t[2] or 0, "chars_received": t[3] or 0,
        "avg_len_sent": round((t[2] or 0) / t[7], 1) if t[7] else 0,
        "avg_len_received": round((t[3] or 0) / t[8], 1) if t[8] else 0,
        "first_ts": t[4], "last_ts": t[5], "active_days": t[6] or 0,
        "platforms": platforms, "kinds": kinds,
        "streak": {"days": streak, "start": s_start, "end": s_end},
        "busiest_day": {"day": busiest[0], "messages": busiest[1]} if busiest else None,
        "reply_minutes": {
            "me": round(statistics.median(my_lat) / 60, 1) if my_lat else None,
            "them": round(statistics.median(their_lat) / 60, 1) if their_lat else None,
        },
        "initiations": dict(starts),
        "words": {"me": w_me, "them": w_them}, "emoji": {"me": e_me, "them": e_them},
        "first_message": dict(zip(("ts", "is_me", "text", "kind", "platform"), first)) if first else None,
        "conversations": convs,
    }
    if members:
        out["members"] = [dict(r) for r in con.execute(
            f"SELECT p.id, p.name, p.is_me, COUNT(*) AS messages {base.replace('WHERE', 'JOIN handles h ON h.id = m.handle_id JOIN persons p ON p.id = h.person_id WHERE', 1)} "
            f"GROUP BY p.id ORDER BY messages DESC", params)]
    return out


def person_detail(store: Store, pid: int, f: Optional[Filters] = None) -> dict:
    f = f or Filters()
    p = store.con.execute("SELECT id, name, is_me, hidden FROM persons WHERE id = ?", (pid,)).fetchone()
    if not p:
        raise KeyError(pid)
    d = _detail(store, "c.counterpart_id = ?", [pid], f, members=False)
    d["person"] = dict(p)
    d["handles"] = [dict(r) for r in store.con.execute(
        "SELECT id, platform, handle, display_name FROM handles WHERE person_id = ? ORDER BY platform", (pid,))]
    # group chats they share with you, and how much they wrote in each
    params = [pid]
    where = f.sql(params)
    by = {r[0]: r[1:] for r in store.con.execute(
        f"SELECT c.id, COUNT(*), MIN(m.ts), MAX(m.ts) FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        f"JOIN handles h ON h.id = m.handle_id WHERE h.person_id = ? AND c.is_group = 1 AND {where} GROUP BY c.id",
        params)}
    groups = []
    for r in store.con.execute(
            "SELECT DISTINCT c.id, c.title, c.platform, c.message_count FROM conversations c "
            "JOIN members mb ON mb.conversation_id = c.id JOIN handles h ON h.id = mb.handle_id "
            "WHERE h.person_id = ? AND c.is_group = 1", (pid,)):
        n, first, last = by.pop(r[0], (0, None, None))
        groups.append({"id": r[0], "title": r[1], "platform": r[2], "group_messages": r[3],
                       "sent": n, "first_ts": first, "last_ts": last})
    for cid, (n, first, last) in by.items():  # wrote there but not listed as a member
        c = store.con.execute("SELECT title, platform, message_count FROM conversations WHERE id = ?", (cid,)).fetchone()
        groups.append({"id": cid, "title": c[0], "platform": c[1], "group_messages": c[2],
                       "sent": n, "first_ts": first, "last_ts": last})
    if f.platforms:
        groups = [g for g in groups if g["platform"] in f.platforms]
    groups.sort(key=lambda g: (-g["sent"], -g["group_messages"]))
    d["groups"] = groups
    return d


def group_detail(store: Store, cid: int, f: Optional[Filters] = None) -> dict:
    f = f or Filters()
    c = store.con.execute("SELECT id, title, platform, is_group FROM conversations WHERE id = ?", (cid,)).fetchone()
    if not c:
        raise KeyError(cid)
    d = _detail(store, "c.id = ?", [cid], f, members=True)
    d["conversation"] = dict(c)
    return d
