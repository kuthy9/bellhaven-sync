# Bellhaven CRM Reconciliation — Clipboard Analyst Take-Home

Keeps the CRM's picture of which parent company owns each long-term-care
facility accurate as facilities are bought, sold, rebranded and consolidated.
The operator's public website is the source of truth; the CRM is corrected
only through human-approved proposals.

## Pipeline
1. **Scrape** (`scraper.py`) — crawl `/communities` (pagination-aware),
   parse each detail page: name, address, city/state/ZIP, care offerings,
   administrator, phone. Upsert by slug + content hash.
2. **Match** (`matching.py`) — score website vs CRM on normalized
   name / city+state / street address / phone. Address+city is the strong
   key (renames keep the address); name alone is weak. Classify:
   confident match, fix-needed (wrong parent / outdated name / phone),
   website-only (new facility), CRM-only under Bellhaven (sold/closed
   candidate — never auto-deleted).
3. **Review** (`review_app.py`) — local UI showing each proposal with its
   evidence; approve/reject persists and is audit-logged. Nothing writes
   to the CRM without approval.
4. **Apply** (`apply_approved.py`) — dry-run by default; `--apply` writes
   approved changes via the API. Every write is preceded by a live-state
   check, so re-running is a no-op (verified: second run = 0 writes).
5. **Daily run** (`cron.example`) — scrape + match daily under `flock`;
   only new/changed proposals enter review; apply stays manual.

## CHOW (change-of-ownership) SOP
Before moving an account to a different parent, check `lifetime_revenue`
and `outstanding_ar`:
- Revenue history **and** AR > 0 → do not re-parent. Create a new account
  under the correct parent; set `chow_current_account` on the old account
  to the new ID; old financials untouched. (Applied: Tiffin, Marietta
  acquired by Bellhaven; Sandusky sold to Millstone.)
- Otherwise → re-parent the existing account directly.
  (Applied: Lima — revenue but AR = 0; Zanesville, Kettering, Findlay.)
Duplicates: `duplicate_of_account` → survivor + `Inactive` + explanatory
`note` (no merge/delete exists). Sold/closed: `Inactive` + note, retained.

## Run
```bash
python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m clipboard_assessment scrape --base https://analyst-assessment-production.up.railway.app
PYTHONPATH=src python3 -m clipboard_assessment review --port 8765
BELLHAVEN_API_TOKEN=... PYTHONPATH=src python3 -m clipboard_assessment.apply_approved          # dry-run
BELLHAVEN_API_TOKEN=... PYTHONPATH=src python3 -m clipboard_assessment.apply_approved --apply  # write
```
Token comes from the candidate workspace page; keep it in the environment,
never in the repo.

## Result of the approved run (2026-12-16)
34 website communities scraped; CRM 121 accounts / 67 contacts before,
127 / 74 after. Active Bellhaven facilities: **35** = 34 website
communities + Bellhaven Meadows of Findlay (homepage's 35th, not yet in
the directory). 6 accounts created (2 CHOW, 4 new), 7 administrator
contacts created, ~30 patches (renames, phones, re-parents, duplicate /
sold cleanup). Idempotent re-run: 0 writes, 44 skips.
See `WRITEUP.md` and `data/proposals-summary.md`.
