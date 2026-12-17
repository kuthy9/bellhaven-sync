# Writeup — Bellhaven CRM Reconciliation

## Approach
The website is the source of truth for "which facilities does Bellhaven
operate today, under what name, at what address/phone". I scraped all 34
directory communities (plus noted the homepage's 35th, Findlay, which is
not in the directory yet), pulled all 121 CRM accounts / 67 contacts via
the API, and matched on normalized street address + city first, then
name and phone. Address is the durable key: acquisitions and rebrands
keep the building, so Riverbend Manor → Bellhaven of Chagrin Falls and
Sunny Acres → Bellhaven Willow Creek match confidently despite zero name
overlap, while same-city different-address records (Union Square Senior
Living vs Bellhaven at Union Square) correctly do not merge.

Each website facility was classified as: confident match; match needing
a fix (outdated name, stale phone, PO-Box billing address, wrong parent);
website-only (new facility — Batavia, Carlisle, Amberly Manor Hudson,
Union Square); and each Bellhaven-parent CRM account absent from the
website as sold/closed candidate (Alliance, Coldwater, Sandusky).
Proposals with evidence went through a local review UI; only approved
changes were written, via an apply script that checks live state before
every write.

## Ownership changes (CHOW SOP)
- Tiffin (rev $84k, AR $12.4k) and Marietta (rev $51,250, AR $3,800):
  revenue + outstanding AR, so the Cedar Trail accounts were left
  untouched, new Bellhaven accounts created, and `chow_current_account`
  set on the old accounts.
- Lima (rev $47k, AR $0), Zanesville and Kettering (rev/AR $0): re-parented
  directly. Kettering had three same-address accounts; the parentless one
  became Bellhaven of Kettering, the other two are marked duplicates.
- Sandusky was sold: Millstone Care operates at the same address. The
  Bellhaven account (rev $130k, AR $5,200) is retained, marked Inactive,
  with `chow_current_account` pointing at the Millstone account.
- Duplicates (Owosso pair; same-address stale records at Port Clinton,
  Erie, Monroe): survivor kept (website phone/name match), losers marked
  `duplicate_of_account` + Inactive with an explanatory note. Nothing is
  deleted — there is no merge/delete, and history matters for AR.

## Verification
After applying: 127 accounts, 74 contacts, and exactly 35 Active
Bellhaven facilities — the 34 website communities plus Findlay — each
with website name and phone. Re-running the apply step produced
0 writes / 44 skips, i.e. the pipeline is idempotent and a daily cron
run would only surface genuinely new changes for review.

## AI tools
I used an AI coding assistant (Muse) throughout: scaffolding the
scraper/matcher/review UI, drafting the apply logic, and checking edge
cases. Matching rules, CHOW decisions, and every write were reviewed and
approved by me before applying; the pipeline itself makes no LLM calls
and is deterministic. <!-- Kris: adjust wording/time honestly before submitting. -->

## What I'd build next
- Fuzzy address normalization with a learned alias table (Ln/Lane, Pk/Pike)
  and administrator-name matching as a secondary signal.
- A diff/alert report per daily run (new, sold, renamed) to Slack/email,
  with one-click approve links instead of a local UI.
- Confidence thresholds tuned on reviewed decisions; auto-approve only
  phone-format-level changes, never ownership changes.
- Contact hygiene: administrator contacts created for new/CHOW facilities;
  next, deactivate contacts on sold/duplicate accounts and dedupe contacts.
- Source expansion: state licensing / CMS data as a second source of
  truth to catch facilities missing from both website and CRM.
