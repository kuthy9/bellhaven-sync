# Bellhaven CRM sync

This Python tool compares Bellhaven’s website with the CRM and shows proposed changes in a local review queue. It checks the homepage as well as the directory so it can pick up newly listed communities.

## What it handles

- Renames, changed phone numbers, address corrections and care types
- New locations and Bellhaven accounts missing from the website
- Possible duplicates and multiple matches at the same address
- Ownership changes, including CHOW when an account has revenue history and unpaid receivables

## Try the offline demo

Run `PYTHONPATH=src python3 demo/run.py` and open [the demo](http://127.0.0.1:8766). No token is needed.

Compare Maple Grove’s phone, investigate the conflicting Oak Hill addresses and review Cedar Lake’s ownership change. **Sample accounts** shows the results. Restarting restores the [fictional dataset](demo/dataset.json). This mode never contacts the CRM.

## Run locally

Use Python 3.10+ and set `BELLHAVEN_API_TOKEN` in your shell. No extra packages are required.

```bash
export PYTHONPATH=src
python3 -m clipboard_assessment plan
python3 -m clipboard_assessment review
```

Open [the review queue](http://127.0.0.1:8765). **Approve and apply** writes the selected change immediately. Reject saves the decision locally. Keep `data/state.db` between runs so the same decisions stay out of the queue.

[cron.example](cron.example) schedules the daily comparison. It never approves changes.

Run the tests with `PYTHONPATH=src python3 -m unittest discover -s tests`.
