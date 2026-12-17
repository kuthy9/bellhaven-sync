import argparse, hashlib, json, sys
from . import scraper, matching, store, crm_client
from .models import Facility

def main(argv=None):
    ap = argparse.ArgumentParser(prog="clipboard_assessment")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scrape"); s.add_argument("--base", required=True)
    s.add_argument("--db", default="data/state.db"); s.add_argument("--out", default="data/scraped.json")
    m = sub.add_parser("match"); m.add_argument("--crm", required=True)
    m.add_argument("--scraped", default="data/scraped.json"); m.add_argument("--db", default="data/state.db")
    r = sub.add_parser("review"); r.add_argument("--port", type=int, default=8765)
    r.add_argument("--db", default="data/state.db")
    a = sub.add_parser("apply"); a.add_argument("--db", default="data/state.db")
    a.add_argument("--apply", action="store_true", help="actually write (default dry-run)")
    args = ap.parse_args(argv)

    if args.cmd == "scrape":
        facs = scraper.scrape(args.base)
        db = store.connect(args.db)
        summary = store.upsert_facilities(db, facs.values())
        run_id = hashlib.sha256("".join(sorted(f.content_hash for f in facs.values())).encode()).hexdigest()[:12]
        db.execute("INSERT OR IGNORE INTO runs VALUES(?,?,?)",
                   (run_id, store.now(), json.dumps(summary))); db.commit()
        json.dump([f.to_dict() for f in facs.values()], open(args.out,"w"), indent=2)
        print(json.dumps({"scraped": len(facs), "run_id": run_id, **summary}))
        if len(facs) < 30:
            print(f"WARNING: only {len(facs)} facilities; homepage claims 35 — "
                  "check pagination/directory completeness", file=sys.stderr)
    elif args.cmd == "match":
        scraped = [Facility(**{k:v for k,v in d.items() if k!="content_hash"})
                   for d in json.load(open(args.scraped))]
        crm = [Facility(**d) for d in json.load(open(args.crm))]
        props = matching.match(scraped, crm)
        db = store.connect(args.db); added = store.add_proposals(db, props)
        from collections import Counter
        print(json.dumps({"proposals": dict(Counter(p["kind"] for p in props)),
                          "new_in_review_queue": added}))
    elif args.cmd == "review":
        from .review_app import serve; serve(args.db, args.port)
    elif args.cmd == "apply":
        print(json.dumps(crm_client.apply_approved(store.connect(args.db),
                                                   dry_run=not args.apply), indent=2))
if __name__ == "__main__": main()
