# Field Assembly Market Publications

Provision Record (provisionrecord.com): a free public resource that combines public data into dated, documented editions on what is happening to food costs, with sources, calculations, downloadable tables and retained evidence. Redirected from a paid model on 2026-09-23 (FA-D-20260923-02). No account, payment or email address is needed to read or download anything published.

Promise across all titles: a clear account of what's happening to food costs, and the evidence behind it.

## Titles

| Directory | Title | Status |
|---|---|---|
| `lobster/` | Lobster Monitor | Issue 0 and Issue 1 published |
| `beef/` | Beef Monitor | Issue 1 (October 2026) published; November numbers computed |
| `pork/` | Pork Monitor | Issue 1 (October 2026) published; November numbers computed |
| `chicken/` | Chicken Monitor | Issue 1 (October 2026) published; November numbers computed |
| `egg-butter/` | Egg & Butter Brief | Issue 1 (October 2026) published; November numbers computed |
| `cheddar/` | Cheddar Check | Issue 1 (October 2026) published; November numbers computed |

`OWNER-ACTIONS.md` is the current state of play; this table is a summary and
defers to it.

The title gate in FA-D-20260923-01, as amended by -02 and -04, held a second title until Lobster Monitor shipped a post-baseline issue and every further title until the existing titles had shipped on cadence for one measured quarter. Issue 1 of Lobster Monitor published 2026-10-18 and the Egg & Butter Brief published its first issue the same day, which spent the first limb. FA-D-20261018-01 superseded the measured-quarter limb: the four remaining titles publish their October issues one at a time, each through the review step in `CLAUDE.md`, and none publishes before its methodology page carries the specifications for what its series actually price. The September baselines of these four titles and of the Egg & Butter Brief do not publish (owner decision, 2026-10-25): each title's first edition is its October issue, and the baselines were regenerated under current tooling and kept as scaffolds.

Assessed and not scheduled: Coffee Current. Its sources verify, but only one institution publishes a coffee price, so no independent reading of it exists. See `config.json` for the registry and `tools/site.py` for the public register.

## Layout

    config.json              title registry, fetch settings, retail reference path
    tools/fetch.py           fetch every official source for a title, retain evidence
    tools/parse.py           parse a fetch run into <title>/data/indicators.jsonl
    tools/issue.py           compute an issue's numbers and evidence manifest
    tools/anchor.py          external timestamp anchoring (Field Assembly convention)
    <title>/sources.json     official sources and the retail seller letter map
    <title>/captures/<run>/  raw responses, headers, capture.json; manifest.jsonl
    <title>/data/            indicators.jsonl, flags.jsonl, runs.jsonl (append-only)
    <title>/issues/<id>/     issue.md, numbers.json, numbers.md, evidence.json
    <title>/methodology.md   the public methods page
    <title>/issues/<id>/edition.json  status (draft | published), version, dates, revisions
    anchors/                 timestamp chain, tokens, proofs
    site-src/style.css       the site's stylesheet, inlined into every page
    tools/site.py            builds site/ from the record (published editions only)
    site/                    the deployable static site; deploy.sh publishes it by hand

## Issue cycle

    python3 tools/fetch.py --title lobster                       # after the mid-month BLS PPI release (egg-butter: same, plus weekly AMS reports)
    python3 tools/parse.py --title lobster --run-id <run>
    python3 tools/issue.py --title lobster --issue <YYYY-MM-slug> --run-id <run>
    # write or revise <title>/issues/<id>/issue.md against numbers.md
    python3 tools/anchor.py run --note "<issue id>"
    # set "status": "published", "published": "<date>" in <title>/issues/<id>/edition.json
    python3 tools/site.py                                        # rebuild site/ (preview drafts: --include-drafts --out site-preview)
    git add <paths> && git commit                                # explicit paths; never git add -A
    ./deploy.sh                                                  # only when the owner asks

Each published edition gets a permanent URL, /<title>/<id>/, with the edition text, a suggested citation, data.csv, measures.csv, observations.csv (where the title has original observations), dictionary.md, the record files, the retained source files under evidence/, and the timestamp chain entry and tokens that cover them. A correction is recorded in edition.json (revised date, version, revisions list) and in the edition text; the original text stays visible.

Every figure in an issue must appear in that issue's `numbers.json`. The editor reviews the evidence and interpretation before publication.

## Routine

A launchd job (`tools/com.fieldassembly.provision-record.plist`, installed at `~/Library/LaunchAgents/`) runs `tools/run-pass.sh` daily at 09:50, after the wedding monitor (09:20) and the seller observation passes (09:45 on the 1st and 15th). The wrapper calls `tools/run.py --check` and exits unless a title in `config.json` `RUN.titles` is due: the record's newest month of its PPI series is older than last month, the day is at or past that title's `earliest_day` (lobster: 16, so both observation passes are in), and no `issues/<YYYY-MM>/` exists. When due it runs fetch, parse, `issue.py`, an anchor run, a `site-preview` build, and commits the routine's own paths, then posts a macOS notification that the draft numbers are ready. On idle days it only runs `anchor.py upgrade`. Logs are under `logs/` (gitignored); `python3 tools/run.py --status` prints the schedule state.

The launchd routine never writes `issue.md` (the scheduled Claude task `provision-record-draft-issues` drafts it afterward; see CLAUDE.md), never sets an issue published, never builds `site/` and never deploys. After writing the issue and setting `edition.json`:

    tools/publish.sh lobster <YYYY-MM>     # check, anchor, build site/, commit, deploy
    git push origin master

Cadence decision, 2026-09-24: Lobster Monitor publishes monthly, mid-month, after the BLS PPI release. Issue 0 (September 2026 baseline) stands alone; Issue 1: October 2026 is the first month-over-month read. Every title is in `RUN.titles` from 2026-10-18, so all six compute their numbers on that cadence; listing a title there decides nothing about publication.

## Origin

Forked from the private wedding lobster monitor (`~/Projects/websites/ABS wedding/lobster-monitor`; this repository moved from `~/Projects/websites/` to `~/Projects/Field Assembly/` on 2026-09-24, and `.fa-retail-root` holds the absolute path), which remains the evidence record for the September 25, 2027 wedding. This repository copies its official-source fetch and parse code and its anchoring convention. On 2026-09-24 the retail observation tooling was forked into `lobster/observations/`, which is the consumer-reference record from 2026-09-26; the wedding record is read only for observations before that date. Sellers are published by letter.

## Never

Never edit or delete anything under `<title>/captures/`, `<title>/data/*.jsonl`, `anchors/`, or a published issue's `evidence.json`. Supersede with a later run. Never write to the wedding repository from here.
