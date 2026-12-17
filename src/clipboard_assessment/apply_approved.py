"""Command-line entry point for applying reviewed proposals."""
import argparse
import json
from . import store, crm_client

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="data/state.db")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with store.connect(args.db) as db:
        print(json.dumps(crm_client.apply_approved(db, dry_run=not args.apply), indent=2))

if __name__ == "__main__":
    main()
