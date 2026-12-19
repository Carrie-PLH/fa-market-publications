#!/usr/bin/env python3
"""Compute the numbers an issue quotes, from the record, and write them
beside the issue draft. The editor writes issue.md; every figure in it must
appear in numbers.json, which this tool regenerates from data files.

Writes <title>/issues/<issue_id>/:
  numbers.json   every measure, with the series, periods and values used
  numbers.md     the same as a table for the issue's "The numbers" section
  evidence.json  capture files and hashes used, and the retail record's
                 git commit and file hash

Usage:
    python3 tools/issue.py --title lobster --issue 2026-09-baseline --run-id <id>

Retail reference rows are read, never written, from the path in config.json.
Sellers are reported by letter (sources.json retail_reference_sources).
"""

import argparse
import collections
import json
import statistics
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (ROOT, Title, config, iso, load_json, read_jsonl, round_half_up,  # noqa: E402
                    sha256_file)


def D(v):
    """A recorded value as the decimal it was recorded as. Computed figures are
    worked in decimal and rounded once, through round_half_up, so a value whose
    exact decimal ends in a half rounds up here exactly as the formatter and the
    figure check round it: four weeks averaging 2.31105 is 2.3111, where
    Python's round on the float gives 2.311."""
    return Decimal(str(v))


def pct(a, b):
    return None if not a or b is None else round_half_up((D(b) - D(a)) / D(a) * 100, 1)


def superseded_keys(flag_rows):
    """{(run_id, source_id, period)} that a later correction replaced. A row
    under data/ is never edited, so a reading corrected by re-parsing its
    retained capture leaves the original row in place; a SUPERSEDED flag names
    what the correction replaced and this is how the computed set skips it."""
    return {(f["run_id"], f["source_id"], f["superseded_period"])
            for f in flag_rows
            if f.get("flag") == "SUPERSEDED" and f.get("superseded_period")}


def series_map(rows, run_id, accumulating=(), superseded=frozenset()):
    """{series_id: {period: value}} for the named run (last row per key wins).

    A source whose report states one period per issue cannot carry its own
    history: the year-over-year and month-over-month comparisons for it exist
    only because this record keeps every run. Those sources are declared
    `accumulates` in sources.json and their earlier runs are merged in here, so
    the comparison the record has accumulated is actually available to the
    computed set. The named run still wins for every period it holds, so the
    issue remains pinned to its run for everything that run reported.

    Every other source is read from the named run alone, as before: those
    reports carry their full history in one response, and reading across runs
    would silently pull a later revision into an issue pinned to an earlier
    one."""
    out = collections.defaultdict(dict)
    acc = collections.defaultdict(dict)
    accumulating = set(accumulating)
    for r in rows:
        if not r.get("period") or r.get("value") is None:
            continue
        if (r["run_id"], r.get("source_id"), r["period"]) in superseded:
            continue
        if r["run_id"] == run_id:
            out[r["series_id"]][r["period"]] = r["value"]
        elif r.get("source_id") in accumulating and r["run_id"] < run_id:
            # Earlier runs only: run ids are UTC timestamps and sort in time
            # order. A later run would put weeks the issue's run had not seen
            # into an issue recomputed after the fact.
            acc[r["series_id"]][r["period"]] = r["value"]
    for sid, earlier in acc.items():
        out[sid] = earlier | out.get(sid, {})
    return out


def yoy(sm, sid, period):
    y, m = period.split("-")
    prior = f"{int(y) - 1}-{m}"
    two = f"{int(y) - 2}-{m}"
    d = sm[sid]
    return {"period": period, "value": d.get(period),
            "prior_year_period": prior, "prior_year_value": d.get(prior),
            "yoy_pct": pct(d.get(prior), d.get(period)),
            "two_years_back_period": two, "two_years_back_value": d.get(two),
            "vs_two_years_pct": pct(d.get(two), d.get(period))}


def latest_period(sm, sid):
    return max(sm[sid]) if sm.get(sid) else None


def resolve_retail_root(rr):
    """Where the private observation record lives. The location is deliberately
    not stored in this repository: it points into a private project, it is of no
    use to a reader, and an edition cites that record by name, hash and commit
    instead. It comes from the environment variable named in `path_env`, or from
    the gitignored file named in `path_file` at the repository root. When this
    runs in the Cowork VM, connected folders are mounted under $HOME/mnt/, so
    each suffix of the resolved path is tried there too. Fails visibly if the
    record cannot be found; nothing is substituted."""
    import os
    configured = os.environ.get(rr.get("path_env", "FA_RETAIL_ROOT")) or ""
    if not configured and rr.get("path_file"):
        f = ROOT / rr["path_file"]
        if f.exists():
            configured = f.read_text().strip()
    if not configured:
        raise SystemExit(
            f"retail record location not set: export {rr.get('path_env')} or write the "
            f"path into {rr.get('path_file')} at the repository root")
    cands = [configured]
    home = Path.home()
    parts = Path(configured).parts
    for i in range(1, len(parts)):          # any suffix may be the mounted folder
        cands.append(str(home / "mnt" / Path(*parts[i:])))
    for c in cands:
        if c and Path(c).is_dir():
            return Path(c)
    raise SystemExit(f"retail record not found at the configured location or under "
                     f"{home / 'mnt'}")


def retail_reference(cfg_t, letters, baseline_month):
    """Per-seller rows for the reference series in the baseline month, from the
    wedding record. Returns rows keyed by letter plus a flat/changed count over
    every live series the record holds for the month."""
    rr = cfg_t["retail_reference"]
    # Two records, split at record_start. On or after it: Field Assembly's own
    # observation record inside this repository. Before it: the private wedding
    # record, read only where it is still needed. Each is cited by file hash and
    # commit. A month entirely on or after record_start never opens the wedding
    # record at all.
    start = rr.get("record_start", "9999-12-31")
    records = []
    local_file = ROOT / rr["local_root"] / rr["observations"] if rr.get("local_root") else None
    if local_file and local_file.exists():
        records.append(("local", local_file, [r for r in read_jsonl(local_file)
                                              if r.get("captured_at", "")[:10] >= start]))
    if baseline_month < start[:7] or (baseline_month == start[:7] and start[8:] != "01"):
        wroot = resolve_retail_root(rr)
        wfile = wroot / rr["observations"]
        records.append(("wedding", wfile, [r for r in read_jsonl(wfile)
                                           if r.get("captured_at", "")[:10] < start]))
    rows = [r for _, _, rs in records for r in rs]
    # highest revision per observation id
    latest = {}
    for r in rows:
        latest[r["observation_id"].split("#r")[0]] = r
    rows = [r for r in latest.values()
            if r.get("observation_type") == "CONTEMPORANEOUS_CAPTURE"
            and r.get("captured_at", "")[:7] == baseline_month
            and r.get("listed_price") is not None]
    spec = rr["reference_series"]
    ref = collections.defaultdict(list)
    for r in rows:
        if (r.get("product_category") == spec["product_category"]
                and r.get("shell_type") == spec["shell_type"]
                and str(r.get("size_class")) == spec["size_class"]
                and (r.get("quantity") or 1) == spec["quantity"]
                and r.get("normalized_price_per_lobster") is not None):
            ref[r["source_id"]].append((r["captured_at"][:10], r["normalized_price_per_lobster"],
                                        r.get("availability_status")))
    ref_rows = []
    for sid, obs in sorted(ref.items()):
        obs.sort()
        ref_rows.append({"seller": letters.get(sid, {}).get("letter", "?"),
                         "observations": [{"date": d, "usd_per_lobster": p, "availability": a}
                                          for d, p, a in obs],
                         "first": obs[0][1], "last": obs[-1][1],
                         "change_pct": pct(obs[0][1], obs[-1][1])})
    # flat vs changed across all live series with >= 2 observations in the month
    by_series = collections.defaultdict(list)
    for r in rows:
        if r.get("product_category") == "live" and not str(r.get("comparability_series", "")).startswith("REVIEW|"):
            by_series[r["comparability_series"]].append((r["captured_at"], r["listed_price"]))
    flat = changed = 0
    changes = []
    by_seller = collections.Counter()
    for s, obs in by_series.items():
        if len(obs) < 2:
            continue
        obs.sort()
        by_seller[letters.get(s.split("|")[0], {}).get("letter", "?")] += 1
        if obs[0][1] == obs[-1][1]:
            flat += 1
        else:
            changed += 1
            src = s.split("|")[0]
            changes.append({"seller": letters.get(src, {}).get("letter", "?"),
                            "series": s.split("|", 1)[1], "from": obs[0][1], "to": obs[-1][1],
                            "change_pct": pct(obs[0][1], obs[-1][1])})
    dates = sorted({r["captured_at"][:10] for r in rows})
    cited = []
    for kind, f, rs in records:
        if not rs:
            continue
        repo = ROOT if kind == "local" else f.parent.parent
        git = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                             capture_output=True, text=True).stdout.strip() or None
        if kind == "local":
            cited.append({"kind": "local", "name": rr.get("local_record_name", "Field Assembly observation record"),
                          "file": f"{rr['local_root']}/{rr['observations']}", "sha256": sha256_file(f),
                          "git_commit": git, "observations_used": len(rs),
                          "note": "Field Assembly's own observation record, kept in this repository and "
                                  "anchored with it; the captures and screenshots behind these rows are "
                                  "published under evidence/."})
        else:
            cited.append({"kind": "wedding", "name": rr.get("record_name", "private observation record"),
                          "file": rr["observations"], "sha256": sha256_file(f), "git_commit": git,
                          "observations_used": len(rs),
                          "note": "A private Field Assembly record, not published, used for observations "
                                  f"before {start}. It is cited by its file hash and git commit, which "
                                  "are what a later reader can check a produced copy against; its "
                                  "location is not part of this record."})
    # `record` keeps its old shape for the site (the first record used); `records` lists every record used.
    primary = cited[0] if cited else {"name": "no observation record", "file": None, "sha256": None, "git_commit": None, "note": ""}
    return {"reference_series": spec, "sellers": ref_rows,
            "live_series_with_2_or_more_observations": flat + changed,
            "comparable_series_by_seller": dict(sorted(by_seller.items())),
            "sellers_with_comparable_series": len(by_seller),
            "flat": flat, "changed": changed, "changes": changes,
            "capture_dates": dates, "sellers_observed": len({r["source_id"] for r in rows}),
            "record_start": start, "records": cited, "record": primary}


def compute_lobster(n, sm, t, cfg_t, a):
    ppi = "WPU02230503"
    n["ppi_lobsters"] = yoy(sm, ppi, latest_period(sm, ppi))
    # A month BLS released without this index (config RUN.lobster.not_published).
    # Stated only while it is still true in this run's rows: the lead index has
    # no value for the month and the release series named beside it does.
    absent = []
    for month, d in sorted(config().get("RUN", {}).get("lobster", {}).get("not_published", {}).items()):
        rs = d["release_series"]
        if month > n["ppi_lobsters"]["period"] and sm.get(rs, {}).get(month) is not None:
            absent.append({"series_id": ppi, "period": month, "release_series": rs,
                           "release_series_value": sm[rs][month], "declared": d["declared"]})
    if absent:
        n["ppi_lobsters_not_published"] = absent
    # winter peak: max Jan-Apr of latest year vs prior year
    ly = n["ppi_lobsters"]["period"][:4]
    peaks = {}
    for y in (str(int(ly) - 1), ly):
        vals = {p: v for p, v in sm[ppi].items() if p[:4] == y and p[5:] in ("01", "02", "03", "04")}
        if vals:
            p = max(vals, key=vals.get)
            peaks[y] = {"period": p, "value": vals[p]}
    n["ppi_lobsters_winter_peak"] = peaks | {"change_pct": pct(peaks[str(int(ly) - 1)]["value"], peaks[ly]["value"]) if len(peaks) == 2 else None}
    n["ppi_seafood"] = yoy(sm, "WPU0223", latest_period(sm, "WPU0223"))
    n["ppi_finished_consumer_foods"] = yoy(sm, "WPUFD4111", latest_period(sm, "WPUFD4111"))
    n["cpi_food_away_from_home"] = yoy(sm, "CUUR0000SEFV", latest_period(sm, "CUUR0000SEFV"))
    n["cpi_food_at_home"] = yoy(sm, "CUUR0000SAF11", latest_period(sm, "CUUR0000SAF11"))

    uv = "foss_imp_live_homarus_portland_me_usd_per_lb"
    kg = "foss_imp_live_homarus_portland_me_kilos"
    lp = latest_period(sm, uv)
    n["noaa_import_unit_value_portland"] = yoy(sm, uv, lp)
    n["noaa_import_kilos_portland"] = yoy(sm, kg, lp)
    y = int(lp[:4])
    ytd = {yy: sum(v for p, v in sm[kg].items() if p[:4] == str(yy) and p[5:] <= lp[5:]) for yy in (y - 1, y)}
    n["noaa_import_kilos_portland_ytd"] = {"through_month": lp[5:], str(y - 1): ytd[y - 1], str(y): ytd[y],
                                           "change_pct": pct(ytd[y - 1], ytd[y])}

    ev = "dmr_maine_lobster_ex_vessel_usd_per_lb"
    lb = "dmr_maine_lobster_landings_lb"
    val = "dmr_maine_lobster_landings_value_usd"
    dl = latest_period(sm, ev)
    dy = int(dl[:4])
    n["dmr_ex_vessel_september"] = {str(yy): sm[ev].get(f"{yy}-09") for yy in range(dy - 5, dy + 1)}
    n["dmr_ex_vessel_september"]["yoy_pct"] = pct(sm[ev].get(f"{dy - 1}-09"), sm[ev].get(f"{dy}-09"))
    annual = {}
    for yy in range(dy - 10, dy + 1):
        L = sum(v for p, v in sm[lb].items() if p[:4] == str(yy))
        V = sum(v for p, v in sm[val].items() if p[:4] == str(yy))
        if L:
            annual[str(yy)] = {"pounds": L, "value_usd": V, "usd_per_lb": round_half_up(D(V) / D(L), 2)}
    n["dmr_annual"] = annual
    peak = max(annual, key=lambda k: annual[k]["pounds"])
    n["dmr_landings_decline"] = {"peak_year": peak, "peak_pounds": annual[peak]["pounds"],
                                 "latest_year": str(dy), "latest_pounds": annual[str(dy)]["pounds"],
                                 "change_pct": pct(annual[peak]["pounds"], annual[str(dy)]["pounds"]),
                                 "latest_is_preliminary": True}
    n["dmr_latest_period"] = dl

    ers = {k: v for k, v in sm.items() if k.startswith("ers_fpo|")}
    # ERS rows carry period None; series_map dropped them. Re-read directly.
    ers_rows = [r for r in read_jsonl(t.indicators) if r["run_id"] == a.run_id and r["series_id"].startswith("ers_fpo|")]
    want = {"Fish and seafood": ["Year-over-year", "Mid point of forecast interval 2026", "Mid point of forecast interval 2027",
                                 "Lower bound of forecast interval 2027", "Upper bound of forecast interval 2027"],
            "Food away from home": ["Year-over-year", "Mid point of forecast interval 2026", "Mid point of forecast interval 2027"]}
    n["ers_food_price_outlook"] = {}
    for r in ers_rows:
        _, cat, attr = r["series_id"].split("|", 2)
        for w in want.get(cat, []):
            if attr.startswith(w) or w in attr:
                n["ers_food_price_outlook"][f"{cat} — {attr}"] = r["value"]

    bm = a.baseline_month or a.issue[:7]
    n["retail_reference"] = retail_reference(cfg_t, t.retail_letters(), bm)
    if n["retail_reference"]["sellers"]:
        lasts = [s["last"] for s in n["retail_reference"]["sellers"]]
        n["retail_reference"]["range_last"] = [min(lasts), max(lasts)]
        n["retail_reference"]["median_last"] = statistics.median(lasts)
        spec = cfg_t["retail_reference"]["reference_series"]
        n["retail_reference"]["implied_usd_per_lb_at_min_weight"] = [round_half_up(D(x) / D(spec["size_class"]), 2) for x in n["retail_reference"]["range_last"]]



def numbers_md_lobster(n):
    dy = int(n["dmr_latest_period"][:4])
    # numbers.md
    def fm(v, d=2):
        return "—" if v is None else f"{round_half_up(v, d):,.{d}f}"
    def fp(v):
        return "—" if v is None else f"{v:+.1f}%"
    L = ["| Measure | Latest | Same period, prior year | Change | Source |", "|---|---|---|---|---|"]
    for key, label, src, d in [("ppi_lobsters", "PPI, lobsters (index)", "BLS WPU02230503", 1),
                                ("ppi_seafood", "PPI, unprocessed and prepared seafood (index)", "BLS WPU0223", 1),
                                ("cpi_food_away_from_home", "CPI, food away from home (index)", "BLS CUUR0000SEFV", 1),
                                ("noaa_import_unit_value_portland", "Live lobster imports, Portland ME customs district, declared customs value ($/lb)", "NOAA FOSS, HTS 0306320010", 2),
                                ("noaa_import_kilos_portland", "Live lobster imports, Portland ME customs district, volume (kg)", "NOAA FOSS, HTS 0306320010", 0)]:
        x = n[key]
        L.append(f"| {label} | {fm(x['value'], d)} ({x['period']}) | {fm(x['prior_year_value'], d)} ({x['prior_year_period']}) | {fp(x['yoy_pct'])} | {src} |")
    s = n["dmr_ex_vessel_september"]
    L.append(f"| Maine ex-vessel price, September ($/lb, derived) | {fm(s.get(str(dy)))} ({dy}, preliminary) | {fm(s.get(str(dy-1)))} ({dy-1}) | {fp(s['yoy_pct'])} | Maine DMR landings |")
    rr = n["retail_reference"]
    if rr["sellers"]:
        L.append(f"| Consumer reference: single live hard-shell 1.25 lb, counter or pickup ($ each) | {fm(rr['range_last'][0])} to {fm(rr['range_last'][1])} ({', '.join(rr['capture_dates'])}; sellers {', '.join(x['seller'] for x in rr['sellers'])}) | — | — | Field Assembly observation record |")
    for x in n.get("ppi_lobsters_not_published", []):
        L.append("")
        L.append(f"BLS {x['series_id']} has no value for {x['period']} in this run. The same release carries {x['release_series']} for {x['period']}. The lobster index above is the newest month BLS has published.")
    return "\n".join(L) + "\n"


def fm(v, d=2):
    return "—" if v is None else f"{round_half_up(v, d):,.{d}f}"


def fp(v):
    return "—" if v is None else f"{v:+.1f}%"


def weekly_yoy(sm, sid, period, window=4):
    """Weekly series (YYYY-MM-DD week ending): latest week against the nearest
    week ending within 4 days of one year earlier, and the trailing `window`
    week average against the same window a year earlier."""
    from datetime import date, timedelta
    d = sm[sid]
    def nearest(target):
        c = [p for p in d if abs((date.fromisoformat(p) - target).days) <= 4]
        return min(c, key=lambda p: abs((date.fromisoformat(p) - target).days)) if c else None
    latest = date.fromisoformat(period)
    prior = nearest(latest - timedelta(days=364))
    weeks = sorted(p for p in d if p <= period)[-window:]
    prior_weeks = [nearest(date.fromisoformat(w) - timedelta(days=364)) for w in weeks]
    prior_weeks = [w for w in prior_weeks if w]
    avg = round_half_up(sum(D(d[w]) for w in weeks) / len(weeks), 4) if weeks else None
    pavg = round_half_up(sum(D(d[w]) for w in prior_weeks) / len(prior_weeks), 4) if len(prior_weeks) == window else None
    return {"period": period, "value": d.get(period), "prior_year_period": prior,
            "prior_year_value": d.get(prior) if prior else None,
            "yoy_pct": pct(d.get(prior), d.get(period)) if prior else None,
            f"trailing_{window}wk_avg": avg, f"trailing_{window}wk_weeks": weeks,
            f"trailing_{window}wk_values": [d[w] for w in weeks],
            f"trailing_{window}wk_basis": f"simple average of {len(weeks)} weekly values",
            f"prior_year_{window}wk_avg": pavg, f"trailing_{window}wk_yoy_pct": pct(pavg, avg)}


def ndpsr_butter_first_published(t, run_id, weeks):
    """{week ending: first-published and used price and pounds} for the weeks
    an issue uses whose figure has since been restated. methodology.md promises
    the first-published figure when it differs. The parsed rows keep the first
    price in a note and not the first pounds, so both are read from the
    retained butter.json the issue's own rows name."""
    from datetime import datetime
    row = next((r for r in read_jsonl(t.indicators) if r["run_id"] == run_id
                and r["series_id"] == "ndpsr_butter_usd_per_lb"), None)
    if not row:
        return {}
    day = lambda s: datetime.strptime(s, "%m/%d/%Y").date().isoformat()  # noqa: E731
    seen = collections.defaultdict(list)
    for r in load_json(ROOT / row["evidence_path"]).get("results") or []:
        try:
            seen[day(r["Week Ending Date"])].append(
                (day(r["week_ending_date"]), float(r["Butter_Price"]),
                 float(str(r["Butter_Sales"]).replace(",", ""))))
        except (TypeError, ValueError, KeyError):
            continue
    out = {}
    for w in sorted(weeks):
        if not seen.get(w):
            continue
        first, last = min(seen[w]), max(seen[w])
        if first[1:] != last[1:]:
            out[w] = {"first_price": first[1], "used_price": last[1],
                      "first_pounds": first[2], "used_pounds": last[2]}
    return out


def compute_egg_butter(n, sm, t, cfg_t, a):
    for key, sid in [("ppi_chicken_eggs", "WPU0171"), ("ppi_butter", "WPU0232"),
                     ("cpi_eggs", "CUUR0000SEFH"), ("cpi_butter", "CUUR0000SS10011"),
                     ("cpi_food_away_from_home", "CUUR0000SEFV")]:
        n[key] = yoy(sm, sid, latest_period(sm, sid))
    ppi = "WPU0171"
    # egg PPI peak within the last 24 months, for the "how far from the peak" sentence
    recent = sorted(sm[ppi])[-24:]
    pk = max(recent, key=lambda p: sm[ppi][p])
    n["ppi_chicken_eggs_24m_peak"] = {"period": pk, "value": sm[ppi][pk],
                                      "latest_vs_peak_pct": pct(sm[ppi][pk], sm[ppi][recent[-1]])}
    bw = "ndpsr_butter_usd_per_lb"
    n["ndpsr_butter_weekly"] = weekly_yoy(sm, bw, latest_period(sm, bw))
    bs = "ndpsr_butter_sales_lb"
    n["ndpsr_butter_sales_weekly"] = weekly_yoy(sm, bs, latest_period(sm, bs))
    from datetime import date, timedelta
    used = n["ndpsr_butter_weekly"]["trailing_4wk_weeks"]
    used = used + [(date.fromisoformat(w) - timedelta(days=364)).isoformat() for w in used]
    n["ndpsr_butter_first_published"] = ndpsr_butter_first_published(t, a.run_id, used)
    cme = "cme_butter_aa_weekly_avg_usd_per_lb"
    if sm.get(cme):
        lp = latest_period(sm, cme)
        earlier = sorted(w for w in sm[cme] if w < lp)
        pw = earlier[-1] if earlier else None
        n["cme_butter_aa_weekly_avg"] = {
            "period": lp, "value": sm[cme][lp], "weeks_in_record": len(sm[cme]),
            "prior_week_period": pw, "prior_week_value": sm[cme].get(pw) if pw else None,
            "vs_prior_week_pct": pct(sm[cme].get(pw), sm[cme][lp]) if pw else None}
    else:
        n["cme_butter_aa_weekly_avg"] = None
    cl = "cme_butter_aa_friday_close_usd_per_lb"
    n["cme_butter_aa_friday_close"] = {"period": latest_period(sm, cl), "value": sm[cl].get(latest_period(sm, cl))} if sm.get(cl) else None
    for key, sid in [("shell_egg_national_warehouse_large", "ams_shell_egg_national_delivered_warehouse_large_cents_per_dozen"),
                     ("shell_egg_midwest_producer_large", "ams_shell_egg_midwest_paid_to_producers_fob_large_cents_per_dozen"),
                     ("shell_egg_northeast_warehouse_large", "ams_shell_egg_northeast_delivered_warehouse_large_cents_per_dozen")]:
        if sm.get(sid):
            lp = latest_period(sm, sid)
            n[key] = weekly_yoy(sm, sid, lp) if len(sm[sid]) > 1 else {"period": lp, "value": sm[sid][lp], "prior_year_period": None, "prior_year_value": None, "yoy_pct": None}
            # the report itself states last week's figure; carry it from the row note
            row = next((r for r in read_jsonl(t.indicators) if r["run_id"] == a.run_id and r["series_id"] == sid and r["period"] == lp), None)
            if row:
                import re
                m = re.search(r"last reported ([\d.]+)", row.get("notes", ""))
                n[key]["prior_week_value_as_reported"] = float(m.group(1)) if m else None
    for key, sid in [("nass_layers_avg", "nass_layers_avg_thousand"),
                     ("nass_table_egg_production", "nass_table_egg_production_million")]:
        n[key] = yoy(sm, sid, latest_period(sm, sid))
    ers_rows = [r for r in read_jsonl(t.indicators) if r["run_id"] == a.run_id and r["series_id"].startswith("ers_fpo|")]
    want = ["Year-over-year", "Mid point of forecast interval 2026", "Mid point of forecast interval 2027",
            "Lower bound of forecast interval 2027", "Upper bound of forecast interval 2027"]
    n["ers_food_price_outlook"] = {}
    for r in ers_rows:
        _, cat, attr = r["series_id"].split("|", 2)
        if cat in ("Eggs", "Dairy products", "Fats and oils", "Food away from home") and any(attr.startswith(w) for w in want):
            n["ers_food_price_outlook"][f"{cat} — {attr}"] = r["value"]
    n["retail_reference"] = {"record": None, "sellers": []}


def numbers_md_egg_butter(n):
    L = ["| Measure | Latest | Same period, prior year | Change | Source |", "|---|---|---|---|---|"]
    for key, label, src, d in [("ppi_chicken_eggs", "PPI, chicken eggs (index)", "BLS WPU0171", 1),
                                ("cpi_eggs", "CPI, eggs (index)", "BLS CUUR0000SEFH", 1),
                                ("ppi_butter", "PPI, butter (index)", "BLS WPU0232", 1),
                                ("cpi_butter", "CPI, butter (index)", "BLS CUUR0000SS10011", 1),
                                ("cpi_food_away_from_home", "CPI, food away from home (index)", "BLS CUUR0000SEFV", 1),
                                ("nass_layers_avg", "Average layers during the month (thousand)", "USDA NASS Chickens and Eggs", 0),
                                ("nass_table_egg_production", "Table egg production (million eggs)", "USDA NASS Chickens and Eggs", 1)]:
        x = n[key]
        L.append(f"| {label} | {fm(x['value'], d)} ({x['period']}) | {fm(x['prior_year_value'], d)} ({x['prior_year_period']}) | {fp(x['yoy_pct'])} | {src} |")
    b = n["ndpsr_butter_weekly"]
    L.append(f"| Butter, wholesale weighted average ($/lb, week ending) | {fm(b['value'], 4)} ({b['period']}) | {fm(b['prior_year_value'], 4)} ({b['prior_year_period']}) | {fp(b['yoy_pct'])} | USDA AMS NDPSR |")
    L.append(f"| Butter, four-week simple average of weekly weighted prices ($/lb) | {fm(b['trailing_4wk_avg'], 4)} | {fm(b['prior_year_4wk_avg'], 4)} | {fp(b['trailing_4wk_yoy_pct'])} | USDA AMS NDPSR |")
    if n.get("cme_butter_aa_weekly_avg"):
        c = n["cme_butter_aa_weekly_avg"]
        L.append(f"| CME Grade AA butter, weekly average ($/lb, week ending) | {fm(c['value'], 4)} "
                 f"({c['period']}) | {fm(c.get('prior_week_value'), 4)} (prior week "
                 f"{c.get('prior_week_period') or '—'}) | {fp(c.get('vs_prior_week_pct'))} | "
                 f"CME via USDA AMS Dairy Market News |")
    for key, label in [("shell_egg_national_warehouse_large", "Shell eggs, Large, national delivered warehouse (cents/dozen, week ending)"),
                       ("shell_egg_midwest_producer_large", "Shell eggs, Large, Midwest paid to producers (cents/dozen, week ending)")]:
        if key in n:
            x = n[key]
            pw = x.get("prior_week_value_as_reported")
            L.append(f"| {label} | {fm(x['value'])} ({x['period']}; prior week {fm(pw)}) | {fm(x.get('prior_year_value'))} ({x.get('prior_year_period') or '—'}) | {fp(x.get('yoy_pct'))} | USDA AMS report 2848 |")
            if x.get("trailing_4wk_avg") is not None:
                base = label.replace(" (cents/dozen, week ending)", "")
                L.append(f"| {base}, trailing 4-week average (cents/dozen) "
                         f"| {fm(x['trailing_4wk_avg'])} | {fm(x.get('prior_year_4wk_avg'))} | "
                         f"{fp(x.get('trailing_4wk_yoy_pct'))} | USDA AMS report 2848 |")
    if n.get("ndpsr_butter_first_published"):
        L += ["", "Butter weeks restated since first publication (the issue uses the latest restatement):", "",
              "| Week ending | $/lb, first published | $/lb, used | Pounds, first published | Pounds, used | Source |",
              "|---|---|---|---|---|---|"]
        for w, x in n["ndpsr_butter_first_published"].items():
            L.append(f"| {w} | {fm(x['first_price'], 4)} | {fm(x['used_price'], 4)} | "
                     f"{fm(x['first_pounds'], 0)} | {fm(x['used_pounds'], 0)} | USDA AMS NDPSR |")
    return "\n".join(L) + "\n"


AMS_CHK = "ams_chicken_"
CHK_WHOLESALE = [
    ("wholesale_breast_bs", "parts_domestic_fresh_conventional_fob_breast_b_s",
     "Wholesale boneless skinless breast"),
    ("wholesale_tenderloins", "parts_domestic_fresh_conventional_fob_tenderloins",
     "Wholesale tenderloins"),
    ("wholesale_wings_whole", "parts_domestic_fresh_conventional_fob_wings_whole",
     "Wholesale whole wings"),
    ("wholesale_leg_quarters", "parts_domestic_fresh_conventional_fob_leg_quarters_bulk",
     "Wholesale leg quarters, bulk"),
    ("wholesale_drumsticks", "parts_domestic_fresh_conventional_fob_drumsticks",
     "Wholesale drumsticks"),
    ("wholesale_whole_bird_composite",
     "whole_domestic_fresh_conventional_delivered_national_composite_whole_bird",
     "Wholesale national composite whole bird"),
]


def compute_chicken(n, sm, t, cfg_t, a):
    # BLS: indexes and average retail prices, monthly
    for key, sid in [("ppi_slaughter_chickens", "WPU0141"),
                     ("ppi_young_chickens_processed", "WPU022203"),
                     ("cpi_chicken", "CUUR0000SEFF01"),
                     ("cpi_food_away_from_home", "CUUR0000SEFV"),
                     ("retail_whole_chicken_usd_per_lb", "APU0000706111"),
                     ("retail_boneless_breast_usd_per_lb", "APU0000FF1101"),
                     ("retail_legs_bone_in_usd_per_lb", "APU0000706212")]:
        n[key] = yoy(sm, sid, latest_period(sm, sid)) if sm.get(sid) else None

    # USDA AMS Monthly National Chicken Report: weighted average and the volume behind it
    for key, slug, label in CHK_WHOLESALE:
        pid = f"{AMS_CHK}{slug}_cents_per_lb"
        vid = f"{AMS_CHK}{slug}_volume_thousand_lb"
        if not sm.get(pid):
            n[key] = None
            continue
        lp = latest_period(sm, pid)
        n[key] = yoy(sm, pid, lp) | {"label": label, "unit": "cents per lb",
                                     "volume_thousand_lb": sm.get(vid, {}).get(lp)}
        prior = sorted(p for p in sm[pid] if p < lp)
        n[key]["prior_period"] = prior[-1] if prior else None
        n[key]["prior_period_value"] = sm[pid].get(prior[-1]) if prior else None
        n[key]["vs_prior_period_pct"] = pct(n[key]["prior_period_value"], n[key]["value"])
    n["ams_report_period"] = next((n[k]["period"] for k, _, _ in CHK_WHOLESALE
                                   if n.get(k)), None)

    # USDA ERS broiler composites and the spread between them
    for key, slug in [("ers_wholesale_broiler_composite", "wholesale_broiler_composite"),
                      ("ers_retail_broiler_composite", "retail_broiler_composite"),
                      ("ers_wholesale_retail_broiler_spread", "wholesale_retail_broiler_spread")]:
        sid = f"ers_retail_{slug}"
        n[key] = yoy(sm, sid, latest_period(sm, sid)) if sm.get(sid) else None

    # USDA AMS weekly slaughter. The report states its own year-ago and
    # year-to-date figures; the percentage change between them is computed here
    # and marked derived. A comparison built from this record's own weeks needs
    # 52 weeks of captures and is reported only once it exists.
    head = "ams_broiler_slaughter_head_total_thousand"
    wgt = "ams_broiler_slaughter_avg_live_wgt_lb"
    if sm.get(head):
        wk = latest_period(sm, head)
        ya_head = sm.get(head + "_year_ago_as_reported", {}).get(wk)
        ya_wgt = sm.get(wgt + "_year_ago_as_reported", {}).get(wk)
        ytd = sm.get("ams_broiler_slaughter_ytd_head_thousand", {}).get(wk)
        ytd_prior = sm.get("ams_broiler_slaughter_ytd_head_thousand_prior_year", {}).get(wk)
        n["broiler_slaughter"] = {
            "week_ending": wk,
            "head_thousand": sm[head][wk],
            "head_thousand_year_ago_as_reported": ya_head,
            "yoy_pct_derived": pct(ya_head, sm[head][wk]),
            "avg_live_weight_lb": sm.get(wgt, {}).get(wk),
            "avg_live_weight_lb_year_ago_as_reported": ya_wgt,
            "avg_live_weight_yoy_pct_derived": pct(ya_wgt, sm.get(wgt, {}).get(wk)),
            "year_to_date_head_thousand": ytd,
            "year_to_date_head_thousand_prior_year": ytd_prior,
            "year_to_date_pct_derived": pct(ytd_prior, ytd),
            "weeks_in_record": len(sm[head]),
            "record_based_yoy_available": len(sm[head]) >= 52,
            "by_weight_class_thousand_head": {
                sid[len("ams_broiler_slaughter_head_"):-len("_thousand")]: v[wk]
                for sid, v in sm.items()
                if sid.startswith("ams_broiler_slaughter_head_")
                and sid.endswith("_thousand") and "total" not in sid and wk in v},
        }
    else:
        n["broiler_slaughter"] = None

    # USDA ERS Food Price Outlook: period is None on these rows, so read them directly
    ers_rows = [r for r in read_jsonl(t.indicators)
                if r["run_id"] == a.run_id and r["series_id"].startswith("ers_fpo|")]
    want = ["Year-over-year", "Mid point of forecast interval 2026",
            "Mid point of forecast interval 2027", "Lower bound of forecast interval 2027",
            "Upper bound of forecast interval 2027"]
    n["ers_food_price_outlook"] = {}
    for r in ers_rows:
        _, cat, attr = r["series_id"].split("|", 2)
        if cat in ("Poultry", "Meats, poultry, and fish", "Food away from home", "All food") \
                and any(attr.startswith(w) for w in want):
            n["ers_food_price_outlook"][f"{cat} — {attr}"] = r["value"]

    n["retail_reference"] = {"record": None, "sellers": []}


def numbers_md_chicken(n):
    L = ["| Measure | Latest | Same period, prior year | Change | Source |", "|---|---|---|---|---|"]
    for key, _, label in CHK_WHOLESALE:
        x = n.get(key)
        if not x:
            continue
        vol = f"; {fm(x['volume_thousand_lb'], 0)} thousand lb traded" if x.get("volume_thousand_lb") else ""
        L.append(f"| {label} (cents/lb, monthly weighted average) | {fm(x['value'])} "
                 f"({x['period']}{vol}) | {fm(x['prior_year_value'])} ({x['prior_year_period']}) "
                 f"| {fp(x['yoy_pct'])} | USDA AMS report 3649 |")
        if x.get("prior_period"):
            L.append(f"| {label}, against the prior reporting month (cents/lb) | "
                     f"{fm(x['value'])} ({x['period']}) | {fm(x['prior_period_value'])} "
                     f"({x['prior_period']}) | {fp(x['vs_prior_period_pct'])} | "
                     f"USDA AMS report 3649 |")
    for key, label, src, d in [
            ("retail_boneless_breast_usd_per_lb", "Retail boneless chicken breast ($/lb)", "BLS APU0000FF1101", 3),
            ("retail_whole_chicken_usd_per_lb", "Retail whole chicken, fresh ($/lb)", "BLS APU0000706111", 3),
            ("retail_legs_bone_in_usd_per_lb", "Retail chicken legs, bone-in ($/lb)", "BLS APU0000706212", 3),
            ("ppi_slaughter_chickens", "PPI, slaughter chickens (index)", "BLS WPU0141", 1),
            ("ppi_young_chickens_processed", "PPI, young chickens after processing (index)", "BLS WPU022203", 1),
            ("cpi_chicken", "CPI, chicken (index)", "BLS CUUR0000SEFF01", 1),
            ("cpi_food_away_from_home", "CPI, food away from home (index)", "BLS CUUR0000SEFV", 1),
            ("ers_wholesale_broiler_composite", "ERS wholesale broiler composite (cents/lb)", "USDA ERS", 1),
            ("ers_retail_broiler_composite", "ERS retail broiler composite (cents/lb)", "USDA ERS", 1),
            ("ers_wholesale_retail_broiler_spread", "ERS wholesale-to-retail broiler spread (cents/lb)", "USDA ERS", 1)]:
        x = n.get(key)
        if not x:
            continue
        L.append(f"| {label} | {fm(x['value'], d)} ({x['period']}) | {fm(x['prior_year_value'], d)} "
                 f"({x['prior_year_period']}) | {fp(x['yoy_pct'])} | {src} |")
    s = n.get("broiler_slaughter")
    if s:
        L.append(f"| Young chickens slaughtered, all classes (1,000 head, week ending) | "
                 f"{fm(s['head_thousand'], 0)} ({s['week_ending']}) | "
                 f"{fm(s['head_thousand_year_ago_as_reported'], 0)} (comparable week, as the report states it) "
                 f"| {fp(s['yoy_pct_derived'])} | USDA AMS NW_PY002 |")
        L.append(f"| Average live weight, all classes (lb, week ending) | "
                 f"{fm(s['avg_live_weight_lb'])} ({s['week_ending']}) | "
                 f"{fm(s['avg_live_weight_lb_year_ago_as_reported'])} (comparable week, as the report states it) "
                 f"| {fp(s['avg_live_weight_yoy_pct_derived'])} | USDA AMS NW_PY002 |")
        L.append(f"| Young chickens slaughtered, year to date (1,000 head) | "
                 f"{fm(s['year_to_date_head_thousand'], 0)} | "
                 f"{fm(s['year_to_date_head_thousand_prior_year'], 0)} (prior year through the comparable week) "
                 f"| {fp(s['year_to_date_pct_derived'])} | USDA AMS NW_PY002 |")
    return "\n".join(L) + "\n"


def _bls_block(n, sm, pairs):
    for key, sid in pairs:
        n[key] = yoy(sm, sid, latest_period(sm, sid)) if sm.get(sid) else None


def _ers_block(n, t, a, cats):
    rows = [r for r in read_jsonl(t.indicators)
            if r["run_id"] == a.run_id and r["series_id"].startswith("ers_fpo|")]
    want = ["Year-over-year", "Mid point of forecast interval 2026",
            "Mid point of forecast interval 2027", "Lower bound of forecast interval 2027",
            "Upper bound of forecast interval 2027"]
    n["ers_food_price_outlook"] = {}
    for r in rows:
        _, cat, attr = r["series_id"].split("|", 2)
        if cat in cats and any(attr.startswith(w) for w in want):
            n["ers_food_price_outlook"][f"{cat} — {attr}"] = r["value"]


def _weekly(sm, sid, label, unit):
    if not sm.get(sid):
        return None
    return weekly_yoy(sm, sid, latest_period(sm, sid)) | {"label": label, "unit": unit}


BEEF_WEEKLY = [
    ("cutout_choice", "ams_boxed_beef_choice_600_900_usd_per_cwt",
     "Boxed beef cutout, Choice 600-900"),
    ("cutout_select", "ams_boxed_beef_select_600_900_usd_per_cwt",
     "Boxed beef cutout, Select 600-900"),
    ("fed_cattle_dressed", "ams_fed_cattle_usd_per_cwt_dressed",
     "Fed cattle, steer and heifer, dressed"),
    ("fed_cattle_live", "ams_fed_cattle_usd_per_cwt_live",
     "Fed cattle, steer and heifer, live"),
]


def _sunday_before(day):
    from datetime import date, timedelta
    d = date.fromisoformat(day)
    return (d - timedelta(days=(d.weekday() + 1) % 7 or 7)).isoformat()


def _cutout_cattle_pair(cutout, cattle):
    """(cutout_week, cattle_report_date) for the latest cutout week with a
    report 2700 row dated 1 to 4 days after it. Report 2700 is dated the day it
    publishes (Tuesday; Monday before 31 March 2026) and covers the week ending
    the Sunday before, so the row after a Friday cutout is the like-for-like
    one; the row before it covers purchases of the prior week."""
    from datetime import date
    for cw in sorted(cutout, reverse=True):
        cd = date.fromisoformat(cw)
        after = sorted(k for k in cattle if 1 <= (date.fromisoformat(k) - cd).days <= 4)
        if after:
            return cw, after[0]
    return None


def _first_retained(t, source_id, fetch):
    """The earliest capture of `source_id` holding an OK `fetch`, as
    [{run_id, source_id, fetch}], for wording an issue quotes from a file its
    own run predates."""
    for cj in sorted(t.captures.glob(f"*/{source_id}/capture.json")):
        rec = load_json(cj)
        if any(f["name"] == fetch and f["status"] == "OK" for f in rec["fetches"]):
            return [{"run_id": rec["run_id"], "source_id": source_id, "fetch": fetch}]
    return []


def compute_beef(n, sm, t, cfg_t, a):
    for key, sid, label in BEEF_WEEKLY:
        n[key] = _weekly(sm, sid, label, "USD per cwt")

    # Choice less Select, and cutout less the dressed cattle price. Both are
    # arithmetic differences between two series in the same unit, computed here
    # and marked derived. Neither is presented as anyone's margin.
    c, s = n.get("cutout_choice"), n.get("cutout_select")
    if c and s and c["period"] == s["period"] and None not in (c["value"], s["value"]):
        sp_value = round_half_up(D(c["value"]) - D(s["value"]), 2)
        sp_prior = (round_half_up(D(c["prior_year_value"]) - D(s["prior_year_value"]), 2)
                    if None not in (c["prior_year_value"], s["prior_year_value"]) else None)
        n["choice_select_spread_usd_per_cwt"] = {
            "period": c["period"], "value": sp_value,
            "prior_year_period": c["prior_year_period"],
            "prior_year_value": sp_prior,
            "yoy_pct": pct(sp_prior, sp_value),
            "derived": "Choice 600-900 cutout less Select 600-900 cutout, same week"}
    else:
        n["choice_select_spread_usd_per_cwt"] = None
    pair = _cutout_cattle_pair(sm.get("ams_boxed_beef_choice_600_900_usd_per_cwt", {}),
                               sm.get("ams_fed_cattle_usd_per_cwt_dressed", {}))
    if pair:
        cw, kw = pair
        cv = sm["ams_boxed_beef_choice_600_900_usd_per_cwt"][cw]
        kv = sm["ams_fed_cattle_usd_per_cwt_dressed"][kw]
        n["cutout_less_dressed_cattle_usd_per_cwt"] = {
            "cutout_period": cw, "cutout_value": cv,
            "cattle_period": kw, "cattle_value": kv,
            "cattle_week_ending_sunday": _sunday_before(kw),
            "value": round_half_up(D(cv) - D(kv), 2),
            "derived": "Choice 600-900 cutout weekly average (report 2461, \"U.S. dollars per "
                       "100 pounds\") less the steer and heifer dressed weighted average price, "
                       "total all grades (report 2700, which prints the price in dollars and "
                       "states no weight basis). Each cutout week is paired with the report 2700 "
                       "row dated the Tuesday after the cutout's Friday, which covers the week "
                       "ending the Sunday between them (\"from 2pm Previous Monday to 10am "
                       "Current Monday\"). An arithmetic difference between two reported "
                       "series, not a statement of any packer's cost or margin.",
            "pairing": "cattle report dated 1 to 4 days after the cutout week's last day"}
    else:
        n["cutout_less_dressed_cattle_usd_per_cwt"] = None
    for key in ("fed_cattle_dressed", "fed_cattle_live"):
        if n.get(key):
            n[key]["period_is"] = "report date"
            n[key]["week_ending_sunday"] = _sunday_before(n[key]["period"])
            if n[key].get("prior_year_period"):
                n[key]["prior_year_week_ending_sunday"] = _sunday_before(n[key]["prior_year_period"])
    n["specification_captures"] = _first_retained(t, "ams_fed_cattle", "pdf")

    # what the fed cattle report itself states about the year
    yc = "ams_fed_cattle_year_change_as_reported_usd_per_cwt_dressed"
    if sm.get(yc):
        p = latest_period(sm, yc)
        n["fed_cattle_year_change_as_reported"] = {"period": p, "value": sm[yc][p],
                                                   "unit": "USD per cwt", "basis": "dressed"}
    hd = "ams_fed_cattle_head_dressed"
    if sm.get(hd):
        p = latest_period(sm, hd)
        n["fed_cattle_head_dressed"] = {"period": p, "value": sm[hd][p]}

    _bls_block(n, sm, [("ppi_slaughter_cattle", "WPU0131"),
                       ("ppi_beef_primal_cuts", "WPU02210133"),
                       ("cpi_beef_and_veal", "CUUR0000SEFC"),
                       ("cpi_food_away_from_home", "CUUR0000SEFV"),
                       ("retail_ground_beef_usd_per_lb", "APU0000FC1101"),
                       ("retail_beef_steaks_usd_per_lb", "APU0000FC3101")])
    for key, sid in [("cattle_on_feed", "nass_cattle_on_feed_thousand_head"),
                     ("cattle_placements", "nass_cattle_placements_thousand_head"),
                     ("cattle_marketings", "nass_cattle_marketings_thousand_head")]:
        n[key] = yoy(sm, sid, latest_period(sm, sid)) if sm.get(sid) else None
    _ers_block(n, t, a, ("Beef and veal", "Meats", "Meats, poultry, and fish",
                         "Food away from home", "All food"))
    n["retail_reference"] = {"record": None, "sellers": []}


def _weekly_rows(L, n, keys, unit_label, source):
    for key, label in keys:
        x = n.get(key)
        if not x:
            continue
        L.append(f"| {label} ({unit_label}, week ending) | {fm(x['value'])} ({x['period']}) | "
                 f"{fm(x['prior_year_value'])} ({x['prior_year_period'] or '—'}) | "
                 f"{fp(x['yoy_pct'])} | {source} |")
        L.append(f"| {label}, trailing 4-week average ({unit_label}) | {fm(x['trailing_4wk_avg'])} | "
                 f"{fm(x['prior_year_4wk_avg'])} | {fp(x['trailing_4wk_yoy_pct'])} | {source} |")


def numbers_md_beef(n):
    L = ["| Measure | Latest | Same period, prior year | Change | Source |", "|---|---|---|---|---|"]
    _weekly_rows(L, n, [("cutout_choice", "Boxed beef cutout, Choice 600-900"),
                        ("cutout_select", "Boxed beef cutout, Select 600-900")],
                 "$/cwt", "USDA AMS report 2461")
    sp = n.get("choice_select_spread_usd_per_cwt")
    if sp:
        L.append(f"| Choice less Select cutout (derived, $/cwt) | {fm(sp['value'])} ({sp['period']}) | "
                 f"{fm(sp['prior_year_value'])} ({sp['prior_year_period'] or '—'}) | "
                 f"{fp(sp['yoy_pct'])} | Derived from USDA AMS report 2461 |")
    for key, label in [("fed_cattle_dressed", "Fed cattle, steers and heifers, dressed, all grades"),
                       ("fed_cattle_live", "Fed cattle, steers and heifers, live, all grades")]:
        x = n.get(key)
        if not x:
            continue
        py = (f"{fm(x['prior_year_value'])} (report {x['prior_year_period']}, week ending Sunday "
              f"{x['prior_year_week_ending_sunday']})" if x.get("prior_year_period") else "—")
        L.append(f"| {label} ($/cwt, weighted average; dated the day the report published, for "
                 f"the week ending the Sunday before) | {fm(x['value'])} (report {x['period']}, week ending "
                 f"Sunday {x['week_ending_sunday']}) | {py} | {fp(x['yoy_pct'])} | USDA AMS report 2700 |")
        L.append(f"| {label}, trailing 4-report average ($/cwt) | {fm(x['trailing_4wk_avg'])} | "
                 f"{fm(x['prior_year_4wk_avg'])} | {fp(x['trailing_4wk_yoy_pct'])} | USDA AMS report 2700 |")
    cl = n.get("cutout_less_dressed_cattle_usd_per_cwt")
    if cl:
        L.append(f"| Choice cutout less fed cattle dressed price (derived, $/cwt) | "
                 f"{fm(cl['value'])} (cutout week ending {cl['cutout_period']}; cattle report "
                 f"{cl['cattle_period']}, week ending Sunday {cl['cattle_week_ending_sunday']}) "
                 f"| — | — | Derived from USDA AMS reports 2461 and 2700 |")
    for key, label, src, d in [
            ("retail_ground_beef_usd_per_lb", "Retail ground beef, all uncooked ($/lb)", "BLS APU0000FC1101", 3),
            ("retail_beef_steaks_usd_per_lb", "Retail beef steaks, all uncooked ($/lb)", "BLS APU0000FC3101", 3),
            ("ppi_slaughter_cattle", "PPI, slaughter cattle (index)", "BLS WPU0131", 1),
            ("ppi_beef_primal_cuts", "PPI, beef primal and subprimal cuts (index)", "BLS WPU02210133", 1),
            ("cpi_beef_and_veal", "CPI, beef and veal (index)", "BLS CUUR0000SEFC", 1),
            ("cpi_food_away_from_home", "CPI, food away from home (index)", "BLS CUUR0000SEFV", 1),
            ("cattle_on_feed", "Cattle on feed, 1,000+ head feedlots (1,000 head)", "USDA NASS", 0),
            ("cattle_placements", "Placed on feed during the month (1,000 head)", "USDA NASS", 0),
            ("cattle_marketings", "Fed cattle marketed during the month (1,000 head)", "USDA NASS", 0)]:
        x = n.get(key)
        if not x:
            continue
        L.append(f"| {label} | {fm(x['value'], d)} ({x['period']}) | {fm(x['prior_year_value'], d)} "
                 f"({x['prior_year_period']}) | {fp(x['yoy_pct'])} | {src} |")
    return "\n".join(L) + "\n"


PORK_WEEKLY = [
    ("cutout_carcass", "ams_pork_cutout_carcass_usd_per_cwt", "Pork carcass cutout"),
    ("primal_belly", "ams_pork_primal_belly_usd_per_cwt", "Pork belly primal"),
    ("primal_ham", "ams_pork_primal_ham_usd_per_cwt", "Pork ham primal"),
    ("primal_loin", "ams_pork_primal_loin_usd_per_cwt", "Pork loin primal"),
    ("primal_butt", "ams_pork_primal_butt_usd_per_cwt", "Pork butt primal"),
    ("primal_rib", "ams_pork_primal_rib_usd_per_cwt", "Pork rib primal"),
    ("primal_picnic", "ams_pork_primal_picnic_usd_per_cwt", "Pork picnic primal"),
]


def compute_pork(n, sm, t, cfg_t, a):
    for key, sid, label in PORK_WEEKLY:
        n[key] = _weekly(sm, sid, label, "USD per cwt")
    # the primal that moved most on the year, so the issue does not default to
    # the carcass when the carcass is not where the change is
    moves = {k: n[k]["yoy_pct"] for k, _, _ in PORK_WEEKLY[1:]
             if n.get(k) and n[k].get("yoy_pct") is not None}
    n["primal_largest_yoy_move"] = (max(moves, key=lambda k: abs(moves[k])) if moves else None)
    _bls_block(n, sm, [("ppi_slaughter_hogs", "WPU0132"),
                       ("ppi_pork_fresh_frozen", "WPU02210444"),
                       ("cpi_pork", "CUUR0000SEFD"),
                       ("cpi_food_away_from_home", "CUUR0000SEFV"),
                       ("retail_pork_chops_usd_per_lb", "APU0000FD3101"),
                       ("retail_bacon_usd_per_lb", "APU0000704111")])
    for key, sid in [("hogs_all", "nass_hogs_all_thousand_head"),
                     ("hogs_breeding", "nass_hogs_breeding_thousand_head"),
                     ("hogs_market", "nass_hogs_market_thousand_head"),
                     ("hogs_market_180_lb_and_over", "nass_hogs_market_180_lb_and_over_thousand_head")]:
        n[key] = yoy(sm, sid, latest_period(sm, sid)) if sm.get(sid) else None
    _ers_block(n, t, a, ("Pork", "Meats", "Meats, poultry, and fish",
                         "Food away from home", "All food"))
    n["retail_reference"] = {"record": None, "sellers": []}


def numbers_md_pork(n):
    L = ["| Measure | Latest | Same period, prior year | Change | Source |", "|---|---|---|---|---|"]
    _weekly_rows(L, n, [(k, lbl) for k, _, lbl in PORK_WEEKLY], "$/cwt", "USDA AMS report 2680")
    for key, label, src, d in [
            ("retail_pork_chops_usd_per_lb", "Retail pork chops, all ($/lb)", "BLS APU0000FD3101", 3),
            ("retail_bacon_usd_per_lb", "Retail bacon, sliced ($/lb)", "BLS APU0000704111", 3),
            ("ppi_slaughter_hogs", "PPI, slaughter hogs (index)", "BLS WPU0132", 1),
            ("ppi_pork_fresh_frozen", "PPI, pork fresh and frozen, all cuts (index)", "BLS WPU02210444", 1),
            ("cpi_pork", "CPI, pork (index)", "BLS CUUR0000SEFD", 1),
            ("cpi_food_away_from_home", "CPI, food away from home (index)", "BLS CUUR0000SEFV", 1),
            ("hogs_all", "All hogs and pigs (1,000 head)", "USDA NASS", 0),
            ("hogs_breeding", "Kept for breeding (1,000 head)", "USDA NASS", 0),
            ("hogs_market_180_lb_and_over", "Market hogs, 180 lb and over (1,000 head)", "USDA NASS", 0)]:
        x = n.get(key)
        if not x:
            continue
        L.append(f"| {label} | {fm(x['value'], d)} ({x['period']}) | {fm(x['prior_year_value'], d)} "
                 f"({x['prior_year_period']}) | {fp(x['yoy_pct'])} | {src} |")
    return "\n".join(L) + "\n"


def _nearest_week_pair(left, right, tolerance=4):
    """The latest week of `left` that has a week of `right` within `tolerance`
    days, as (left_week, right_week, offset_days). Two weekly series measuring
    the same market need not share a week-ending day: the mandatory dairy report
    ends Saturday and the CME reprint ends the Friday before, so requiring an
    exact match never pairs them. This is the same nearest-week rule the record
    already uses for weekly year-over-year."""
    from datetime import date
    if not left or not right:
        return None
    rights = sorted(right)
    for lw in sorted(left, reverse=True):
        ld = date.fromisoformat(lw)
        cands = [(abs((date.fromisoformat(rw) - ld).days), rw) for rw in rights]
        cands = [c for c in cands if c[0] <= tolerance]
        if cands:
            days, rw = min(cands)
            return lw, rw, (date.fromisoformat(rw) - ld).days
    return None


def compute_cheddar(n, sm, t, cfg_t, a):
    blk = "ndpsr_cheddar_block_40lb_usd_per_lb"
    n["ndpsr_block_40lb"] = _weekly(sm, blk, "Cheddar, 40-pound block, mandatory reported",
                                    "USD per lb")
    bs = "ndpsr_cheddar_block_40lb_sales_lb"
    n["ndpsr_block_40lb_sales"] = _weekly(sm, bs, "Cheddar, 40-pound block, pounds sold", "lb")

    # the barrel series stopped being published; report when, not a stale price
    bar = "ndpsr_cheddar_barrel_500lb_usd_per_lb"
    if sm.get(bar):
        lp = latest_period(sm, bar)
        n["ndpsr_barrel_500lb_last_published"] = {
            "period": lp, "value": sm[bar][lp], "unit": "USD per lb",
            "status": "No price published in this report after this week; every later row is "
                      "null. Reported as a historical series, not a current price."}
    else:
        n["ndpsr_barrel_500lb_last_published"] = None

    for key, sid, label in [
            ("cme_blocks_weekly_avg", "cme_cheese_blocks_40lb_weekly_avg_usd_per_lb",
             "CME 40-pound blocks, weekly average"),
            ("cme_barrels_weekly_avg", "cme_cheese_barrels_weekly_avg_usd_per_lb",
             "CME barrels, weekly average"),
            ("cme_blocks_friday_close", "cme_cheese_blocks_40lb_friday_close_usd_per_lb",
             "CME 40-pound blocks, Friday close")]:
        if sm.get(sid):
            p = latest_period(sm, sid)
            n[key] = {"period": p, "value": sm[sid][p], "unit": "USD per lb", "label": label,
                      "weeks_in_record": len(sm[sid])}
            if len(sm[sid]) > 1:
                n[key] |= weekly_yoy(sm, sid, p)
        else:
            n[key] = None

    # The measure this title exists for: what manufacturers sold at against what
    # the spot market did, in the same week. Computed only when both series hold
    # the same week; the CME series accumulates one week per run, so this is
    # absent until the record covers a week both cover.
    cme = "cme_cheese_blocks_40lb_weekly_avg_usd_per_lb"
    pair = _nearest_week_pair(sm.get(blk, {}), sm.get(cme, {}))
    if pair:
        bw, cw, offset = pair
        n["block_less_cme_usd_per_lb"] = {
            "week_ending": bw, "cme_week_ending": cw, "week_offset_days": offset,
            "mandatory_reported": sm[blk][bw], "cme_weekly_average": sm[cme][cw],
            "value": round_half_up(D(sm[blk][bw]) - D(sm[cme][cw]), 4),
            "derived": "Mandatory-reported 40-pound block weighted average less the CME "
                       "40-pound block weekly average. Two different measures of the block "
                       "market, subtracted; not a margin. The two series do not share a "
                       "week-ending day: the mandatory report's week ends Saturday and the "
                       "CME reprint's week ends the Friday before, so the nearest week "
                       "within four days is paired, as the data dictionary states, and the "
                       "offset in days is recorded with the figure."}
    else:
        n["block_less_cme_usd_per_lb"] = {
            "value": None,
            "unavailable_because": "No week of the mandatory report has a CME week within "
                                   "four days of it in this record.",
            "ndpsr_latest_week": latest_period(sm, blk) if sm.get(blk) else None,
            "cme_latest_week": latest_period(sm, cme) if sm.get(cme) else None}

    _bls_block(n, sm, [("ppi_natural_cheese", "WPU023302"),
                       ("cpi_cheese", "CUUR0000SEFJ02"),
                       ("cpi_food_away_from_home", "CUUR0000SEFV"),
                       ("retail_cheddar_usd_per_lb", "APU0000710212"),
                       ("retail_american_processed_usd_per_lb", "APU0000710211")])
    _ers_block(n, t, a, ("Dairy products", "Food away from home", "All food"))
    n["retail_reference"] = {"record": None, "sellers": []}


def _trailing_4wk_label(base, x):
    """Name the trailing average honestly when the weeks held are not consecutive.

    The four weeks averaged are whatever four the record holds, which is not the
    same as the four weeks before the latest one when a weekly report was never
    captured. Saying "trailing 4-week" in that case claims a span the record does
    not hold, so the label names the gap and the issue's own table does too.
    `trailing_4wk_weeks` carries the dates, so this is read off the figures
    rather than written by hand per issue.
    """
    from datetime import date, timedelta

    weeks = x.get("trailing_4wk_weeks") or []
    missing = []
    if len(weeks) > 1:
        try:
            ds = [date.fromisoformat(w) for w in weeks]
        except (TypeError, ValueError):
            ds = []
        for earlier, later in zip(ds, ds[1:]):
            gap = (later - earlier).days
            if gap > 7:
                d = earlier + timedelta(days=7)
                while d < later:
                    missing.append(d)
                    d += timedelta(days=7)
    if not missing:
        return f"{base}, trailing 4-week average ($/lb)"
    names = ", ".join(f"{d:%b} {d.day}" for d in missing)
    plural = "s" if len(missing) > 1 else ""
    # The issue's own table names this row without the redundant "weekly
    # average", and the two tables describe the same number, so match it.
    stem = base[: -len(", weekly average")] if base.endswith(", weekly average") else base
    return (f"{stem}, simple average of the latest four weeks held "
            f"($/lb; the week{plural} ending {names} "
            f"{'are' if plural else 'is'} missing)")


def numbers_md_cheddar(n):
    L = ["| Measure | Latest | Same period, prior year | Change | Source |", "|---|---|---|---|---|"]
    b = n.get("ndpsr_block_40lb")
    if b:
        L.append(f"| Cheddar, 40-pound block, mandatory reported ($/lb, week ending) | "
                 f"{fm(b['value'], 4)} ({b['period']}) | {fm(b['prior_year_value'], 4)} "
                 f"({b['prior_year_period'] or '—'}) | {fp(b['yoy_pct'])} | USDA AMS NDPSR |")
        L.append(f"| Cheddar, 40-pound block, trailing 4-week average ($/lb) | "
                 f"{fm(b['trailing_4wk_avg'], 4)} | {fm(b['prior_year_4wk_avg'], 4)} | "
                 f"{fp(b['trailing_4wk_yoy_pct'])} | USDA AMS NDPSR |")
    s = n.get("ndpsr_block_40lb_sales")
    if s:
        L.append(f"| Cheddar, 40-pound block, pounds sold (week ending) | {fm(s['value'], 0)} "
                 f"({s['period']}) | {fm(s['prior_year_value'], 0)} "
                 f"({s['prior_year_period'] or '—'}) | {fp(s['yoy_pct'])} | USDA AMS NDPSR |")
    for key, label in [("cme_blocks_weekly_avg", "CME cheese, 40-pound blocks, weekly average ($/lb)"),
                       ("cme_barrels_weekly_avg", "CME cheese, barrels, weekly average ($/lb)")]:
        x = n.get(key)
        if not x:
            continue
        py = (f"{fm(x.get('prior_year_value'), 4)} ({x.get('prior_year_period') or '—'})"
              if x.get("prior_year_value") is not None
              else f"— (this record holds {x['weeks_in_record']} week"
                   f"{'s' if x['weeks_in_record'] != 1 else ''} of this series)")
        L.append(f"| {label} | {fm(x['value'], 4)} ({x['period']}) | {py} | "
                 f"{fp(x.get('yoy_pct'))} | CME via USDA AMS Dairy Market News |")
        if x.get("trailing_4wk_avg") is not None:
            base = label.replace(" ($/lb)", "")
            L.append(f"| {_trailing_4wk_label(base, x)} | {fm(x['trailing_4wk_avg'], 4)} | "
                     f"{fm(x.get('prior_year_4wk_avg'), 4)} | {fp(x.get('trailing_4wk_yoy_pct'))} "
                     f"| CME via USDA AMS Dairy Market News |")
    d = n.get("block_less_cme_usd_per_lb")
    if d and d.get("value") is not None:
        L.append(f"| Mandatory-reported block less CME block weekly average (derived, $/lb) | "
                 f"{fm(d['value'], 4)} (mandatory week ending {d['week_ending']}, "
                 f"CME week ending {d['cme_week_ending']}) | — | — | "
                 f"Derived from USDA AMS NDPSR and Dairy Market News |")
    bar = n.get("ndpsr_barrel_500lb_last_published")
    if bar:
        L.append(f"| Cheddar, 500-pound barrel, mandatory reported ($/lb) | last published "
                 f"{fm(bar['value'], 4)} ({bar['period']}) | — | — | USDA AMS NDPSR, "
                 f"series no longer carries a price |")
    for key, label, src, d2 in [
            ("retail_cheddar_usd_per_lb", "Retail cheddar, natural ($/lb)", "BLS APU0000710212", 3),
            ("retail_american_processed_usd_per_lb", "Retail American processed cheese ($/lb)", "BLS APU0000710211", 3),
            ("ppi_natural_cheese", "PPI, natural cheese except cottage (index)", "BLS WPU023302", 1),
            ("cpi_cheese", "CPI, cheese and related products (index)", "BLS CUUR0000SEFJ02", 1),
            ("cpi_food_away_from_home", "CPI, food away from home (index)", "BLS CUUR0000SEFV", 1)]:
        x = n.get(key)
        if not x:
            continue
        L.append(f"| {label} | {fm(x['value'], d2)} ({x['period']}) | {fm(x['prior_year_value'], d2)} "
                 f"({x['prior_year_period']}) | {fp(x['yoy_pct'])} | {src} |")
    return "\n".join(L) + "\n"


MODELS = {"lobster": compute_lobster, "egg_butter": compute_egg_butter,
          "chicken": compute_chicken, "beef": compute_beef, "pork": compute_pork,
          "cheddar": compute_cheddar}
NUMBERS_MD = {"lobster": numbers_md_lobster, "egg_butter": numbers_md_egg_butter,
              "chicken": numbers_md_chicken, "beef": numbers_md_beef,
              "pork": numbers_md_pork, "cheddar": numbers_md_cheddar}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--issue", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--baseline-month", default=None, help="YYYY-MM for retail reference")
    a = ap.parse_args()
    t = Title(a.title)
    cfg = config()
    cfg_t = cfg[a.title]
    accumulating = sorted(s["id"] for s in t.sources() if s.get("accumulates"))
    sm = series_map(read_jsonl(t.indicators), a.run_id, accumulating,
                    superseded_keys(read_jsonl(t.flags)))
    if not sm:
        sys.exit(f"no indicator rows for run {a.run_id}")
    n = {"issue": a.issue, "title": cfg_t["name"], "run_id": a.run_id, "computed_at": iso(),
         "accumulated_sources": accumulating}

    MODELS[cfg_t.get("issue_model", a.title)](n, sm, t, cfg_t, a)

    out = t.issues / a.issue
    out.mkdir(parents=True, exist_ok=True)
    (out / "numbers.json").write_text(json.dumps(n, indent=1, sort_keys=True) + "\n")

    # evidence.json: the capture files behind this issue. That is this run's
    # captures, and for a source declared `accumulates` the captures of every
    # earlier run whose rows the computed set can reach, because the comparison
    # it carries exists only in those earlier captures. Each entry says which
    # run it came from and whether it is this issue's run or accumulated
    # history, so a reader can tell a reading taken today from one the record
    # kept.
    runs = {(a.run_id, s["id"]) for s in t.sources()}
    acc_set = set(accumulating)
    if acc_set:
        for r in read_jsonl(t.indicators):
            if r.get("source_id") in acc_set and r.get("run_id", "") < a.run_id:
                runs.add((r["run_id"], r["source_id"]))
    caps = []
    for run_id, source_id in sorted(runs):
        cj = t.captures / run_id / source_id / "capture.json"
        if not cj.exists():
            continue
        rec = load_json(cj)
        for f in rec["fetches"]:
            caps.append({"source_id": source_id, "run_id": run_id,
                         "role": "issue run" if run_id == a.run_id else "accumulated history",
                         "fetch": f["name"], "url": f.get("final_url") or f["requested_url"],
                         "fetched_at": f.get("fetched_at"), "path": f.get("path"),
                         "sha256": f.get("sha256"), "status": f["status"]})
    for spec in n.get("specification_captures", []):
        rec = load_json(t.captures / spec["run_id"] / spec["source_id"] / "capture.json")
        for f in rec["fetches"]:
            if f["name"] == spec["fetch"]:
                caps.append({"source_id": spec["source_id"], "run_id": spec["run_id"],
                             "role": "specification", "fetch": f["name"],
                             "url": f.get("final_url") or f["requested_url"],
                             "fetched_at": f.get("fetched_at"), "path": f.get("path"),
                             "sha256": f.get("sha256"), "status": f["status"]})
    (out / "evidence.json").write_text(json.dumps({"issue": a.issue, "run_id": a.run_id, "captures": caps,
                                                   "retail_record": n["retail_reference"]["record"]}, indent=1) + "\n")

    (out / "numbers.md").write_text(NUMBERS_MD[cfg_t.get("issue_model", a.title)](n))
    print(json.dumps(n, indent=1, sort_keys=True))


if __name__ == "__main__":
    sys.exit(main())
