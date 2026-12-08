# Market Publications — operating notes for Claude sessions

Read `README.md` first. This file covers what a session needs to act.

## What this is

A Field Assembly repository for Provision Record, a free public resource (FA-D-20260923-02). Public output is the built site: edition text, numbers, downloadable tables, retained source files, timestamp records and methodology pages. Sellers are letters in public output. Lobster Monitor's consumer observations come from `lobster/observations/` (this repository's own record, from 2026-09-26; see its README) and, for dates before that, from the wedding lobster monitor at `~/Projects/websites/ABS wedding/lobster-monitor` (absolute path in the gitignored `.fa-retail-root`), a separate private evidence record: read it, never write to it, never add it to the Field Assembly portfolio checkpoint. The observation tools under `lobster/observations/tools/` run only on the Mac (headless Chrome).

## Where things run

`tools/fetch.py` needs only outbound HTTPS: it runs on the Mac, in the Cowork VM, or in the cloud sandbox. `tools/anchor.py run` needs network for the timestamp authorities. `tools/issue.py` needs the wedding record on disk only for an edition whose month includes observations before 2026-09-26; when it runs in the Cowork VM it resolves the Mac path under `$HOME/mnt/`, or set `FA_RETAIL_ROOT`. `lobster/observations/tools/` needs the Mac (headless Chrome).

## Never edit the record

Nothing under `<title>/captures/`, `<title>/data/*.jsonl`, or `anchors/` is edited or deleted. A bad fetch is superseded by a later run. `sources.json` gains sources or marks them retired; it never loses one.

## Fail visibly

A fetch failure is a fact about the transport. Record it and let the next run retry. A parser that cannot find its pattern fails the source. Report the full failure count.

## Site

`tools/site.py` builds `site/` from the record and publishes only editions whose `edition.json` says `published`. Never write pages into `site/` by hand. Never build drafts into `site/`; preview them with `--include-drafts --out site-preview`. Never remove paid-model language by editing built pages; edit `tools/site.py`.

## Issues

A session may draft an issue from `numbers.md`; the prose never carries a figure absent from `numbers.json`. A drafted issue is reviewed and signed before it publishes; see Review before publication. Sellers in the retail reference are letters in issue text and named only in `methodology.md`. The audience is the buyer facing a supplier's price claim. The issue states market evidence and draws no conclusion about any contract.

## Review before publication

Every issue is reviewed before it publishes, and the review is a step in the path rather than a habit. `tools/check.py` establishes that no figure was invented. It cannot read a sentence, so it cannot see most of what has actually gone wrong. The first two issues of this record were each reviewed and each review found real errors the gate had passed.

The review recalculates the headline figures from the captured sources rather than from `numbers.json`, and then reads for these five, which are where the errors have been:

- **Units and semantics.** What the series actually measures. A customs value is not a landed cost. A producer price index measures domestic producers' selling prices and excludes imports. A customs district is not a port.
- **Sample coverage.** What stands behind a count. "39 comparable series" across two sellers is not across eight; three shell egg markets reported is not the seven the report carries.
- **Scope of claims.** Whether a sentence claims more than the measurement supports, about a supplier, a cause, or a trend. Different measures are not one thing at different points, and a spread is not a margin.
- **Worded and bare quantities.** The gate reads only figures carrying a unit in prose, and nothing written in words. "Within a point and a half" of a 2.687-point difference passed it. Check every count and every quantity written out, by hand, against the computed set.
- **Manifest completeness.** Whether `evidence.json` covers every capture the issue rests on, including the earlier runs behind an accumulated comparison.

A session may draft an issue and may apply a review's findings. Only the editor signs one. The reviewer line in `edition.json` is a public statement that a named person checked the evidence and the interpretation; do not set an edition published, and do not fill in a reviewer line, on text the editor has not read. The launchd routine never writes `issue.md`: there is nobody reading it at 09:50. Since 2026-12-06 (owner: issues are AI written and human reviewed) a separate scheduled Claude task, `provision-record-draft-issues`, drafts `issue.md` for each title once the routine has computed that month's numbers. It writes drafts only: it leaves `status` as it is and `reviewer` null, never publishes, never builds `site/` and never deploys, and it records what it hand-checked in `edition.json` notes so the editor knows what the gate could not see. The editor's review and signature are unchanged.

## Decision requests

Present options in recommended order, recommendation first, with a brief reason.

## Timestamp wording in an issue

An anchor entry may carry fewer tokens than the three authorities asked
(FA-D-20261208-01). In the method line of a new issue write "RFC 3161 tokens
from independent timestamp authorities", never a count. Published issues keep
their wording.

## A deploy refuses uncommitted changes in site/ (owner rule, 2026-11-17)

`deploy.sh` stops before anything else if `git status --porcelain -- site/`
prints anything, untracked files included. wrangler uploads the folder as it sits on disk, so without this an edit
another session has in flight is published by whoever deploys next. That
happened on 2026-11-17 in Rules & Record: a deploy made for one page also
published an edit to another that was not yet committed.

`site/` is generated by `tools/site.py`, so rebuild, commit `site/`, then
deploy. `deploy-all.py` already does it in that order.

When it refuses, nothing has been published. If the changes are this
session's, commit them by path and run it again. If they are not, leave them:
do not stash, revert, delete or commit another session's files to get a
deploy out. Tell Carrie which paths are in the way and wait. Never deploy
around the check with a bare `wrangler` command.
