"""Read-only queries for the message browser: a source's chats, a chat's messages page by page,
and text search. Messages are ordered by (ts, id) everywhere so paging is stable."""
from __future__ import annotations

from typing import Optional

from .store import Store

PAGE_MAX = 300

_MSG_COLS = """
    m.id, m.ts, m.kind, m.text, m.is_me, m.source_id,
    CASE WHEN m.is_me = 1 THEN NULL
         ELSE COALESCE(p.name, h.display_name, h.handle) END AS sender,
    h.person_id AS person_id
"""
_MSG_JOIN = "LEFT JOIN handles h ON h.id = m.handle_id LEFT JOIN persons p ON p.id = h.person_id"


def _conv_title_sql() -> str:
    # A 1:1 chat is titled by its (possibly renamed / merged) counterpart.
    return "CASE WHEN c.is_group = 0 AND cp.id IS NOT NULL THEN cp.name ELSE c.title END"


def conversations(store: Store, source_id: int) -> list:
    """Every chat with at least one message from this source, newest activity first, with the
    latest message as a preview. Uses SQLite's bare-column rule: with a single MAX() aggregate,
    the other columns come from the row holding the maximum."""
    rows = store.con.execute(f"""
        SELECT agg.conversation_id AS id, {_conv_title_sql()} AS title, c.platform, c.is_group,
               c.counterpart_id, agg.messages, agg.last_ts, agg.last_text, agg.last_kind, agg.last_is_me,
               (SELECT MIN(ts) FROM messages WHERE conversation_id = agg.conversation_id
                                              AND source_id = :sid) AS first_ts,
               c.message_count AS total_messages
        FROM (SELECT conversation_id, COUNT(*) AS messages, MAX(ts) AS last_ts,
                     text AS last_text, kind AS last_kind, is_me AS last_is_me
              FROM messages WHERE source_id = :sid AND kind != 'system'
              GROUP BY conversation_id) agg
        JOIN conversations c ON c.id = agg.conversation_id
        LEFT JOIN persons cp ON cp.id = c.counterpart_id
        ORDER BY agg.last_ts DESC""", {"sid": source_id}).fetchall()
    return [dict(r) for r in rows]


def conversation(store: Store, cid: int, source_id: Optional[int]) -> Optional[dict]:
    r = store.con.execute(f"""
        SELECT c.id, {_conv_title_sql()} AS title, c.platform, c.is_group, c.counterpart_id
        FROM conversations c LEFT JOIN persons cp ON cp.id = c.counterpart_id WHERE c.id = ?""",
                          (cid,)).fetchone()
    if not r:
        return None
    out = dict(r)
    agg = store.con.execute(
        "SELECT COUNT(*) AS n, MIN(ts) AS first_ts, MAX(ts) AS last_ts, "
        "SUM(CASE WHEN source_id = :sid THEN 1 ELSE 0 END) AS in_source, "
        "MIN(CASE WHEN source_id = :sid THEN ts END) AS src_first, "
        "MAX(CASE WHEN source_id = :sid THEN ts END) AS src_last "
        "FROM messages WHERE conversation_id = :cid", {"sid": source_id or -1, "cid": cid}).fetchone()
    out.update(messages=agg["n"], first_ts=agg["first_ts"], last_ts=agg["last_ts"],
               in_source=agg["in_source"] if source_id else agg["n"],
               source_first_ts=agg["src_first"] if source_id else agg["first_ts"],
               source_last_ts=agg["src_last"] if source_id else agg["last_ts"])
    out["members"] = [dict(m) for m in store.con.execute(
        "SELECT DISTINCT p.id, p.name, p.is_me FROM members mb JOIN handles h ON h.id = mb.handle_id "
        "JOIN persons p ON p.id = h.person_id WHERE mb.conversation_id = ? ORDER BY p.is_me, p.name", (cid,))]
    return out


def messages(store: Store, cid: int, source_id: Optional[int] = None, before: Optional[int] = None,
             after: Optional[int] = None, around: Optional[int] = None, date: Optional[str] = None,
             limit: int = 120) -> dict:
    """One page of a chat. With no cursor, the newest page. `before`/`after` are message ids to
    page from; `around` centres the page on a message; `date` (YYYY-MM-DD, local) starts the page
    at the first message on or after that day."""
    limit = max(1, min(limit, PAGE_MAX))
    where = ["m.conversation_id = :cid"]
    args: dict = {"cid": cid}
    if source_id:
        where.append("m.source_id = :sid")
        args["sid"] = source_id
    base = " AND ".join(where)

    def fetch(cond: str, order: str, n: int, extra: dict) -> list:
        return [dict(r) for r in store.con.execute(
            f"SELECT {_MSG_COLS} FROM messages m {_MSG_JOIN} WHERE {base}{cond} "
            f"ORDER BY m.ts {order}, m.id {order} LIMIT :n", {**args, **extra, "n": n})]

    def key_of(mid: int):
        r = store.con.execute("SELECT ts, id FROM messages WHERE id = ? AND conversation_id = ?",
                              (mid, cid)).fetchone()
        return (r[0], r[1]) if r else None

    older = " AND (m.ts < :ts OR (m.ts = :ts AND m.id < :id))"
    newer = " AND (m.ts > :ts OR (m.ts = :ts AND m.id > :id))"
    anchor = None
    if around is not None and (k := key_of(around)):
        half = limit // 2
        prev = fetch(older, "DESC", half, {"ts": k[0], "id": k[1]})[::-1]
        rest = fetch(" AND (m.ts > :ts OR (m.ts = :ts AND m.id >= :id))", "ASC", limit - half,
                     {"ts": k[0], "id": k[1]})
        page, anchor = prev + rest, around
    elif date:
        page = fetch(" AND m.day >= :day", "ASC", limit, {"day": date})
        if not page:   # past the end: show the newest page instead
            page = fetch("", "DESC", limit, {})[::-1]
        anchor = page[0]["id"] if page else None
    elif before is not None and (k := key_of(before)):
        page = fetch(older, "DESC", limit, {"ts": k[0], "id": k[1]})[::-1]
    elif after is not None and (k := key_of(after)):
        page = fetch(newer, "ASC", limit, {"ts": k[0], "id": k[1]})
    else:
        page = fetch("", "DESC", limit, {})[::-1]

    def exists(cond: str, m: dict) -> bool:
        return store.con.execute(f"SELECT 1 FROM messages m WHERE {base}{cond} LIMIT 1",
                                 {**args, "ts": m["ts"], "id": m["id"]}).fetchone() is not None

    return {
        "messages": page,
        "has_older": bool(page) and exists(older, page[0]),
        "has_newer": bool(page) and exists(newer, page[-1]),
        "anchor": anchor,
    }


def search(store: Store, q: str, source_id: Optional[int] = None, cid: Optional[int] = None,
           limit: int = 200) -> dict:
    """Case-insensitive substring search over message text, newest first."""
    q = (q or "").strip()
    if not q:
        return {"results": [], "total": 0}
    where = ["m.text LIKE :q ESCAPE '\\'", "m.kind != 'system'"]
    args: dict = {"q": "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"}
    if source_id:
        where.append("m.source_id = :sid")
        args["sid"] = source_id
    if cid:
        where.append("m.conversation_id = :cid")
        args["cid"] = cid
    w = " AND ".join(where)
    total = store.con.execute(f"SELECT COUNT(*) FROM messages m WHERE {w}", args).fetchone()[0]
    rows = store.con.execute(f"""
        SELECT {_MSG_COLS}, m.conversation_id, {_conv_title_sql()} AS conversation_title, c.is_group
        FROM messages m {_MSG_JOIN}
        JOIN conversations c ON c.id = m.conversation_id
        LEFT JOIN persons cp ON cp.id = c.counterpart_id
        WHERE {w} ORDER BY m.ts DESC, m.id DESC LIMIT :n""", {**args, "n": min(limit, 500)}).fetchall()
    return {"results": [dict(r) for r in rows], "total": total}


def days(store: Store, cid: int, source_id: Optional[int] = None) -> list:
    """Messages per local day in a chat, oldest first: [[YYYY-MM-DD, n], ...]."""
    args: dict = {"cid": cid}
    cond = ""
    if source_id:
        cond, args["sid"] = " AND source_id = :sid", source_id
    return [[r[0], r[1]] for r in store.con.execute(
        f"SELECT day, COUNT(*) FROM messages WHERE conversation_id = :cid AND kind != 'system'{cond} "
        "GROUP BY day ORDER BY day", args)]
