"""Format detection: point at a file, folder, .zip or .tar and get ParsedSources back."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..model import ParsedSource
from ..util import LocalTime
from . import meta, others, whatsapp

SKIP_DIRS = {"photos", "videos", "audio", "files", "gifs", "stickers", "__MACOSX", "media",
             "stickers_used", "shared_media"}
MAX_JSON_SNIFF = 4096


@dataclass
class InputFile:
    path: Path
    rel: str                       # path relative to the import root (forward slashes)
    container: Optional[str] = None  # archive name it came from, if any

    @property
    def display_name(self) -> str:
        return self.path.name

    @property
    def stem(self) -> str:
        return self.path.stem

    @property
    def parent_name(self) -> str:
        return self.path.parent.name

    @property
    def parent_rel(self) -> str:
        return self.rel.rsplit("/", 1)[0] if "/" in self.rel else ""

    def read_bytes(self) -> bytes:
        return self.path.read_bytes()

    def read_text(self) -> str:
        b = self.read_bytes()
        for enc in ("utf-8-sig", "utf-16"):
            try:
                return b.decode(enc)
            except UnicodeDecodeError:
                continue
        return b.decode("latin-1")

    def read_json(self):
        return json.loads(self.read_text())

    def head(self, n=MAX_JSON_SNIFF) -> str:
        with open(self.path, "rb") as fh:
            b = fh.read(n)
        return b.decode("utf-8-sig", errors="ignore")


@dataclass
class Context:
    lt: LocalTime = field(default_factory=LocalTime)
    options: dict = field(default_factory=dict)


class Workspace:
    """Collects files, extracting archives into a temp dir that is removed on close()."""

    def __init__(self):
        self.tmp: Optional[str] = None
        self.files: list[InputFile] = []

    def _tmpdir(self) -> Path:
        if self.tmp is None:
            self.tmp = tempfile.mkdtemp(prefix="textplot-")
        return Path(self.tmp)

    def add(self, path: Path, rel_prefix: str = "", container: Optional[str] = None):
        path = Path(path)
        if path.is_dir():
            for root, dirs, files in os.walk(path):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
                for fn in files:
                    p = Path(root) / fn
                    rel = (rel_prefix + "/" if rel_prefix else "") + p.relative_to(path).as_posix()
                    self._add_file(p, rel, container)
        elif path.is_file():
            self._add_file(path, (rel_prefix + "/" if rel_prefix else "") + path.name, container)
        else:
            raise FileNotFoundError(str(path))

    def _add_file(self, p: Path, rel: str, container):
        low = p.name.lower()
        if low.startswith(".") or low.endswith((".jpg", ".jpeg", ".png", ".gif", ".mp4", ".mp3",
                                                ".webp", ".opus", ".aac", ".m4a", ".pyc", ".html",
                                                ".heic", ".mov", ".pdf", ".vcf", ".wav")):
            return
        if low.endswith(".zip") and zipfile.is_zipfile(p):
            dest = self._tmpdir() / f"z{len(os.listdir(self._tmpdir()))}"
            with zipfile.ZipFile(p) as z:
                members = [m for m in z.namelist()
                           if not m.lower().endswith((".jpg", ".jpeg", ".png", ".mp4", ".webp",
                                                      ".opus", ".gif", ".mp3", ".heic", ".mov"))]
                for m in members:
                    target = (dest / m).resolve()
                    if not str(target).startswith(str(dest.resolve())):
                        continue  # zip-slip guard
                    z.extract(m, dest)
            self.add(dest, rel.rsplit("/", 1)[0] + "/" + p.stem if "/" in rel else p.stem, p.name)
        elif low.endswith((".tar", ".tar.gz", ".tgz")) and tarfile.is_tarfile(p):
            dest = self._tmpdir() / f"t{len(os.listdir(self._tmpdir()))}"
            with tarfile.open(p) as t:
                safe = [m for m in t.getmembers()
                        if m.isfile() and not m.name.startswith(("/", "..")) and ".." not in m.name
                        and m.name.lower().endswith((".json", ".txt", ".csv", ".db"))]
                t.extractall(dest, members=safe)
            self.add(dest, p.name, p.name)
        else:
            self.files.append(InputFile(p, rel, container))

    def close(self):
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
            self.tmp = None


def _sqlite_tables(p: Path) -> set:
    try:
        with open(p, "rb") as fh:
            if not fh.read(16).startswith(b"SQLite format 3"):
                return set()
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            return {r[0].lower() for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()
    except sqlite3.Error:
        return set()


def classify(files: list[InputFile], platform_hint: Optional[str] = None) -> dict:
    """-> {kind: [InputFile]} where kind is a parser key."""
    groups = defaultdict(list)
    snap_extra = []  # account.json / friends.json: Snapchat's only if they sit beside its chat history
    for f in files:
        low = f.display_name.lower()
        rel = f.rel.lower()
        if meta.THREAD_FILE.match(low):
            plat = platform_hint if platform_hint in ("messenger", "instagram") else (
                "instagram" if "instagram" in rel or "instagram" in (f.container or "").lower()
                else "messenger")
            groups["meta:" + plat].append(f)
        elif low.endswith(".json"):
            if low in ("chat_history.json", "snap_history.json"):
                groups["snapchat"].append(f)
                continue
            if low in ("account.json", "friends.json"):
                snap_extra.append(f)
                if "snap" in rel:
                    continue
            head = f.head()
            if low == "result.json" or ('"chats"' in head and '"personal_information"' in head) or (
                    '"type": "personal_chat"' in head or '"type":"personal_chat"' in head):
                groups["telegram"].append(f)
            elif '"threadName"' in head:
                groups["meta-e2ee"].append(f)
            elif '"conversations"' in head and ('"userId"' in head or '"exportDate"' in head):
                groups["skype-json"].append(f)
            elif low == "messages.json" and '"conversation"' in head and '"participants"' in head:
                groups["instagram-legacy"].append(f)
        elif low.endswith(".txt"):
            try:
                if whatsapp.sniff(f.head(8192)):
                    groups["whatsapp"].append(f)
            except Exception:
                pass
        elif low.endswith(".csv"):
            head = f.head(512)
            first = head.splitlines()[0] if head else ""
            if first.startswith("BlackBerry Messenger"):
                groups["bbm"].append(f)
            elif others.csv_header_ok(first):
                groups["csv"].append(f)
        elif low.endswith((".db", ".sqlite", ".sqlite3")) or "." not in low:
            # extensionless files are how iPhone backups store everything (named by SHA-1)
            tables = _sqlite_tables(f.path)
            if whatsapp.IOS_TABLES <= tables:
                groups["whatsapp-ios-db"].append(f)
            elif whatsapp.IOS_CONTACTS_TABLES <= tables:
                groups["whatsapp-ios-contacts"].append(f)
            elif {"messages", "conversations", "accounts"} <= tables:
                groups["skype-db"].append(f)
            elif {"message", "handle", "chat"} <= tables:
                groups["imessage"].append(f)
    if groups.get("snapchat"):
        homes = {f.parent_rel for f in groups["snapchat"]}
        groups["snapchat"] += [f for f in snap_extra if f.parent_rel in homes or "snap" in f.rel.lower()]
    return groups


def parse_groups(groups: dict, ctx: Context) -> list[ParsedSource]:
    out: list[ParsedSource] = []
    for kind, files in groups.items():
        if kind.startswith("meta:"):
            plat = kind.split(":", 1)[1]
            threads = defaultdict(list)
            for f in files:
                threads[f.parent_rel].append(f)
            threads = {k.rsplit("/", 1)[-1]: v for k, v in threads.items()}
            out.append(meta.parse_classic(threads, plat))
        elif kind == "meta-e2ee":
            out.append(meta.parse_e2ee(files))
        elif kind == "instagram-legacy":
            out.append(meta.parse_instagram_legacy(files))
        elif kind == "whatsapp":
            out.extend(whatsapp.parse(files, ctx))
        elif kind == "whatsapp-ios-db":
            out.extend(whatsapp.parse_ios_db(f.path) for f in files)
        elif kind == "whatsapp-ios-contacts":
            out.extend(whatsapp.parse_ios_contacts(f.path) for f in files)
        elif kind == "snapchat":
            out.extend(others.parse_snapchat(files, ctx))
        elif kind == "skype-db":
            out.extend(others.parse_skype_db(f.path) for f in files)
        elif kind == "skype-json":
            out.extend(others.parse_skype_json(f.read_json()) for f in files)
        elif kind == "telegram":
            out.extend(others.parse_telegram(f.read_json(), ctx.lt) for f in files)
        elif kind == "imessage":
            out.extend(others.parse_imessage(f.path) for f in files)
        elif kind == "bbm":
            out.extend(others.parse_bbm(files, ctx))
        elif kind == "csv":
            out.extend(others.parse_csv(files, ctx))
    for s in out:
        if not s.owner:
            s.owner = s.infer_owner()
    return [s for s in out if s.messages or s.links]


def load_path(paths, ctx: Optional[Context] = None, platform_hint: Optional[str] = None):
    """Detect and parse everything under the given paths. Returns (sources, detected_kinds)."""
    ctx = ctx or Context()
    if isinstance(paths, (str, Path)):
        paths = [paths]
    ws = Workspace()
    try:
        for p in paths:
            ws.add(Path(p))
        groups = classify(ws.files, platform_hint)
        sources = parse_groups(groups, ctx)
        return sources, {k: len(v) for k, v in groups.items()}
    finally:
        ws.close()
