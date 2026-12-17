# Demo script (~2 minutes)

Setup: review UI open (`PYTHONPATH=src python3 -m clipboard_assessment review --port 8765`),
CRM browser open in another tab, terminal ready. Note: approved changes
are already applied; for the demo, show proposals/evidence and re-run
apply to show idempotency (0 writes). If you want a live approve→write,
reject-then-reapprove is not needed — narrate from the log.

0:00–0:20 — Problem. "Bellhaven buys/sells/rebrands facilities; the CRM
drifts. My pipeline scrapes the website — source of truth — matches to
CRM by address+city, and proposes changes for human review. Nothing
writes without approval."

0:20–0:50 — Review queue. Show 2–3 proposals with evidence:
- Riverbend Manor → Bellhaven of Chagrin Falls (same address, new name).
- Tiffin CHOW: revenue + AR, so new account created, old retained with
  `chow_current_account` pointer — explain the SOP in one sentence.
- Alliance: not on website → Inactive, not deleted.

0:50–1:20 — Approve one, reject one in the UI; show the decision
persisting. Then terminal: run apply dry-run, then `--apply` again —
"second run: 0 writes, 44 skips — idempotent, safe to cron daily."

1:20–1:50 — CRM browser: filter Bellhaven parent → 35 Active facilities
(34 website + Findlay). Open Tiffin (new, Bellhaven) and the old Cedar
Trail Tiffin with the CHOW pointer; open Sandusky → Millstone pointer.

1:50–2:00 — Close. "Daily cron scrapes and matches; only new changes
enter review; ownership changes always need a human. Next: alerting and
contact hygiene."

Record with Loom / unlisted YouTube / Drive, anyone-with-link.
Submission form (not yet submitted): repo link, demo link, honest time
spent, writeup (WRITEUP.md).
