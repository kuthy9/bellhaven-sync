import argparse
import hashlib
import json
from pathlib import Path

from . import crm_client, scraper, store

BASE_URL = "https://analyst-assessment-production.up.railway.app"


def scrape_site(base_url):
    facilities = list(scraper.scrape(base_url).values())
    required = ("name", "address", "city", "state", "zip", "care_offerings")
    incomplete = [
        facility.slug
        for facility in facilities
        if any(not getattr(facility, field) for field in required)
    ]
    if not facilities or incomplete:
        detail = f"; incomplete: {', '.join(incomplete)}" if incomplete else ""
        raise ValueError(f"Website snapshot is incomplete ({len(facilities)} records){detail}")
    return facilities


def run_plan(args):
    from .planner import plan

    facilities = scrape_site(args.base)
    proposals = plan(facilities, crm_client.all_accounts())
    with store.connect(args.db) as db:
        store.upsert_facilities(db, facilities)
        added = store.refresh_queue(db, proposals)
    print(
        json.dumps(
            {
                "scraped": len(facilities),
                "proposals": len(proposals),
                "new_in_review_queue": added,
            }
        )
    )


def main(argv=None):
    parser = argparse.ArgumentParser(prog="clipboard_assessment")
    commands = parser.add_subparsers(dest="command", required=True)

    scrape_parser = commands.add_parser("scrape")
    scrape_parser.add_argument("--base", default=BASE_URL)
    scrape_parser.add_argument("--db", default="data/state.db")
    scrape_parser.add_argument("--out", default="data/scraped.json")

    for name in ("plan", "daily"):
        plan_parser = commands.add_parser(name)
        plan_parser.add_argument("--base", default=BASE_URL)
        plan_parser.add_argument("--db", default="data/state.db")

    review_parser = commands.add_parser("review")
    review_parser.add_argument("--port", type=int, default=8765)
    review_parser.add_argument("--db", default="data/state.db")

    apply_parser = commands.add_parser("apply")
    apply_parser.add_argument("--db", default="data/state.db")
    apply_parser.add_argument("--apply", action="store_true")

    args = parser.parse_args(argv)
    if args.command in ("plan", "daily"):
        run_plan(args)
    elif args.command == "scrape":
        facilities = scrape_site(args.base)
        with store.connect(args.db) as db:
            summary = store.upsert_facilities(db, facilities)
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8") as handle:
            json.dump([facility.to_dict() for facility in facilities], handle, indent=2)
        digest = "".join(sorted(f.content_hash for f in facilities))
        print(
            json.dumps(
                {
                    "scraped": len(facilities),
                    "snapshot": hashlib.sha256(digest.encode()).hexdigest()[:12],
                    **summary,
                }
            )
        )
    elif args.command == "review":
        from .review_app import serve

        serve(args.db, args.port)
    elif args.command == "apply":
        with store.connect(args.db) as db:
            result = crm_client.apply_approved(db, dry_run=not args.apply)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
