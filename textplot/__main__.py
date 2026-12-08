"""Command line: python -m textplot serve | import <path...> | stats | aliases <map.json>"""
from __future__ import annotations

import argparse
import json
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="textplot", description="Messaging history visualiser")
    ap.add_argument("--db", default="textplot.db", help="SQLite database file (default: textplot.db)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the web UI")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)

    i = sub.add_parser("import", help="import exports (files, folders, .zip, .tar)")
    i.add_argument("paths", nargs="+")
    i.add_argument("--platform", choices=["messenger", "instagram"], help="force Meta thread platform")

    sub.add_parser("stats", help="print a summary")

    a = sub.add_parser("aliases", help='apply an alias map JSON: {"handle or name": "Canonical Name"}')
    a.add_argument("file")

    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.cmd == "serve":
        import uvicorn
        from .api import create_app
        print(f"textplot running at http://{args.host}:{args.port}")
        uvicorn.run(create_app(args.db), host=args.host, port=args.port, log_level="warning")
        return

    from .store import Store
    store = Store(args.db)
    if args.cmd == "import":
        from .importers import Context, load_path
        sources, detected = load_path(args.paths, Context(lt=store.local_time()), args.platform)
        print("detected:", detected)
        for src in sorted(sources, key=lambda s: s.owner is None):
            r = store.ingest(src, ", ".join(args.paths))
            print(f"  {r['label']}: +{r['messages']} messages ({r['duplicates']} duplicates skipped), "
                  f"{r['conversations']} conversations, owner={r['owner']!r}")
        if not sources:
            print("nothing importable found", file=sys.stderr)
            sys.exit(1)
    elif args.cmd == "stats":
        from . import stats
        s = stats.summary(store)
        print(f"{s['messages']:,} messages, {s['people']} people, {s['groups']} groups, {s['first']} -> {s['last']}")
        for p in s["platforms"]:
            print(f"  {p['platform']:<10} {p['messages']:>9,}  {p['first']} -> {p['last']}")
        print("top people:")
        for p in s["top_people"]:
            print(f"  {p['name']:<30} {p['messages']:>8,}  {','.join(p['platforms'])}")
    elif args.cmd == "aliases":
        with open(args.file, encoding="utf-8") as fh:
            print("merged", store.apply_alias_map(json.load(fh)), "identities")


if __name__ == "__main__":
    main()
