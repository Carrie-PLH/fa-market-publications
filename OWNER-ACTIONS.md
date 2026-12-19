# Owner actions — Provision Record

What is outstanding and what "done" looks like for each item. The weekly
scheduled task "Provision Record: what's outstanding" reads this file, checks
it against the repository's actual state, and reports only what is still open.
Keep this file current and the reminder stays useful; let it drift and the
reminder lies.

Mark an item done by deleting it. Do not tick it; a file of ticked items stops
being readable.

## Outstanding

As of 2026-12-19.

- **Decide whether lobster Issue 1 gets a source-revision note.** BLS revised
  the September seafood index (`WPU0223`) from 543.607 to 542.104; Issue 1
  printed 543.6 and +20.1%, which would now print 542.1 and +19.8%. Issue 2
  says the reading was revised down without restating it.
- **Watch for the October lobster index.** The BLS API returned no 2026-10
  value for `WPU02230503` on 2026-11-16 and Issue 2 (published that day) says
  so. `config.json` `RUN.lobster.not_published` declares the month; it goes
  inert on its own if BLS fills it in. Whether Issue 2 then gets a note is the
  editor's call. Still unfilled as of capture run `2026-12-18T230436Z`: the
  series' latest value is September 2026 at 198.779, so November 2026 is now
  missing as well as October.
- **The cheddar December numbers table and its page disagree about the CME
  gap.** The issue page's own table reads "simple average of the latest four
  weeks held ($/lb; the week ending Nov 27 is missing)", and the issue prose
  states the gap twice. The downloadable table of the same edition,
  `cheddar/issues/2026-12/numbers.md` and the copy served at
  `provisionrecord.com/cheddar/2026-12/numbers.md`, still reads "trailing
  4-week average" with no note that the four weeks span five calendar weeks.
  The edition's notes say the rows were relabeled; only the page's table was.
  The label is written by `numbers_md_cheddar` in `tools/issue.py`, so the fix
  is there, then regenerate, rebuild `site/` and deploy. A correction to a
  published edition, so it is the editor's call whether it carries a revision
  note or is treated as a label repair. Verified live 2026-12-19.
- **Methodology pages have drifted from the reports.** `cheddar/methodology.md`
  says 63 reporting entities, dated to the report of October 21, 2026, where
  the report captured 2026-12-18 (weeks ending 11/14/2026 to 12/12/2026) says
  61; the count read 63 through the October captures, 62 from 2026-11-06 to
  2026-11-27 and 61 from 2026-12-04 on, while the 17 entities reporting
  40-pound cheddar blocks has not moved;
  `chicken/methodology.md` says report 3649 comes on the first business day
  where the latest is dated Tuesday, November 3; `egg-butter/methodology.md`
  and its `sources.json` call the national delivered warehouse price "what a
  distributor pays" where report 2848 says "Prices to retailers, sales to
  volume buyers, white eggs in cartons"; `beef/sources.json` series titles and
  `tools/issue.py` labels still say "600-900 lb", a unit the report does not
  state. Confirmed against the capture of 2026-12-18: report 2461 heads both
  columns "Choice 600-900" and "Select 600-900" with no unit, and gives a unit
  only for the price ("U.S. dollars per 100 pounds"). `beef/methodology.md`
  already says twice that the report does not state what the range is measured
  in, so the record contradicts itself: the methodology disclaims the unit and
  the numbers tables assert it. The December issue's prose writes 600-900
  without a unit, and its edition notes record the discrepancy.

## Standing checks

These should hold at all times. Any that does not is worth reporting even when
nothing above is due.

- `python3 tools/check.py --all` passes for every issue.
- `python3 tools/anchor.py verify` reports PASS.
- `git status --porcelain` is clean.
- No title in `config.json` `RUN.titles` is missing a `ppi_series` entry.
- Every published edition's `edition.json` carries a version, a published date
  and a reviewer line.

## Where things stand

Last updated 2026-11-16. The scheduled task should check these against the
repository and say which have gone stale rather than trusting them.

- Published: Lobster Monitor Issue 0 (2026-09-25) and Issue 1 (2026-10-18,
  version 1.1 after a same-day correction); Egg & Butter Brief Issue 1
  (2026-10-18, version 1.1 after a source-restatement note on 2026-11-16); Pork Monitor Issue 1 (2026-10-25, version 1.1 after a source-revision note on 2026-11-16);
  Cheddar Check Issue 1 (2026-11-02, version 1.0); Chicken Monitor Issue 1
  (2026-11-02, version 1.1 after a source-revision note on 2026-11-16); Beef Monitor Issue 1 (2026-11-02, version 1.1 after a source-revision note on 2026-11-16,
  commit ae4f576, on the 2026-10-18 run). Issue 2 (November 2026, version 1.0) of the
  Egg & Butter Brief, Chicken Monitor, Beef Monitor, Pork Monitor and Cheddar
  Check, all published 2026-11-16; Cheddar Check and the Egg & Butter Brief
  went out on CME figures ending November 6 (owner decision), which the text
  states. Twelve published editions across six titles.
- Computed but unpublished: none for 2026-11. Lobster Monitor Issue 2 (November 2026, version 1.0) published 2026-11-16. No 2026-10 issue. The 2026-09-baseline scaffolds of
  pork, cheddar, chicken, beef and egg-butter do not publish (owner decision 2026-10-25) and were regenerated under current
  tooling the same day.
- The daily routine computed nothing between 2026-09-24 and 2026-11-16. Its due
  gate in `tools/run.py` fired only while the expected PPI month was *missing*
  on or after `earliest_day`, on the assumption that the routine's own fetch
  would be the first to bring that month in. The weekly Friday capture fetches
  BLS as well, so it filled the month before `earliest_day` arrived and closed
  the window before it opened; `logs/launcher.log` carries 52 consecutive
  "nothing due" lines. All seven published editions were computed by hand in a
  session. Corrected 2026-11-16: the gate now requires the month to be
  *present*, so the routine fires once the data is in the record whichever pass
  put it there. One behaviour change follows. The routine no longer fetches
  daily while waiting for a release, so the NOT_RELEASED branch is now only a
  guard against a stale state read, and the weekly capture is what covers the
  perishable sources during the wait.
- All six titles are in `RUN.titles` with `earliest_day` 16, so the monthly job
  computes numbers for a title on the first day on or after the 16th that the
  expected PPI month is in the record. The weekly capture runs Fridays and
  covers all six.
- Reviewer line in use: "reviewed <date> Carrie Schluter".
- Pork, cheddar, chicken and beef `methodology.md` each carry a "What the
  series actually price" section (2026-10-25), read off the retained captures
  and checked in each title's October review. Beef's review corrected its
  series-break date (the single 600-900 column starts 2004, not roughly 2015);
  `beef/sources.json` was brought into line on 2026-11-16.

## Known limits a first issue must state

Not actions. Carry these into the prose when each title is written.

- **Chicken.** The report 3649 wholesale series carries no year-over-year until
  the record holds the same reporting month a year apart; earliest reading is
  2026-08, so the first comparison is the August 2027 block, in the report
  due about the start of September 2027. Month-over-month works now.
- **Cheddar.** Same for the CME reprint, roughly September 2027. The NDPSR
  500-pound barrel series has published no price since 2025-05-31 and is held
  as history, not a current price.
- **Chicken.** The national composite whole bird is priced delivered; every
  parts row is FOB. Bone-in thighs trade about 21 to 27 thousand pounds a month,
  the thinnest row. The October report prints the boneless thigh range as
  "1.57 - 186.00", most likely a misprint for 157; quote the range with a note
  or not at all. The report never expands "B/S" or "WOG".
- **Cheddar.** The record reads `cheese_500_Price` for barrels; the retained
  file does not say whether that column or `cheese_500_Wtd_Price` is
  moisture-adjusted. The CME "Barrels" quote is a different measure from the
  ceased 500-pound barrel series. The barrel's 1.9495 (week ending
  2025-05-31) is a first print: the 2025-06-11 report restated that week and
  the three before it null, and `issue.py`'s series map skips null rows, so it
  keeps the first print. The 2026-10-16 DMN report prints two weekly
  averages for the same week (page 2 table against page 1); the record reads
  page 1, which matches the stated definition.
- **Beef.** The cutout-less-cattle spread pairs a cutout week with the report
  2700 row dated the Tuesday after it, so on the October run it is cutout
  2026-10-09 against cattle 2026-10-13 (week ending Sunday 2026-10-11), a week
  older than the cutout headline (2026-10-16); say so. The spread has no
  prior-year figure, the cutout is Choice only where the cattle price is all
  grades, and report 2700 prints prices in dollars with no weight basis (the
  per-cwt label comes from the source list). The fed cattle date is the report's
  publication date, not a week ending.
- **Pork and beef.** The pork cutout is comprehensive (all sales types, all
  delivery periods); the beef cutout is negotiated sales delivered within 0-21
  days. Not the same kind of measure across the two titles.
- **Pork.** The cutout runs a week behind beef and cheddar because the AMS
  dataset publishes later.
- **Pork and beef, from the November issue.** BLS marks October 2025 "Data
  unavailable due to the 2025 lapse in appropriations" for CPI-U and both
  average prices in pork's retained series.json, and for both CPI-U series and
  both average prices in beef's, so the October 2026 CPI and retail price rows
  will have no year-earlier value. Check other titles' CPI series the same way.
- **All titles.** `tools/check.py` reads only figures carrying a unit in prose.
  Bare counts and quantities written in words pass unexamined; check those by
  hand against the computed set.
