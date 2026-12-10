#!/usr/bin/env python3
"""Read-only launch metrics over the prod sqlite databases.

Opens every database with `mode=ro`, so it can never write, and reads the
prod access log from the systemd journal for 429s. Stdlib only, small RAM.

    python3 tools/prod-metrics.py                 # text summary, last 14 days
    python3 tools/prod-metrics.py --days 30 --html /tmp/metrics.html

Days are UTC calendar days. A device is "active" on a day when it practised,
earned an award, built anything, scored a take, made an island or opened a
review session. Its first active day is the day it is "new".
"""

import argparse
import collections
import datetime as dt
import html
import json
import os
import re
import sqlite3
import statistics
import subprocess
from pathlib import Path

DATA = Path(os.environ.get("SHADOW_PROD_DATA", Path.home() / "shadow-prod" / "data"))
UNIT = os.environ.get("SHADOW_PROD_UNIT", "shadow-prod")


def ro(name):
    """Open a prod database read-only, or None when it is missing."""
    path = DATA / name
    if not path.is_file():
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def rows(db, sql, args=()):
    if db is None:
        return []
    try:
        return db.execute(sql, args).fetchall()
    except sqlite3.OperationalError:
        return []  # table not created yet on this release


def day(ts):
    return (ts or "")[:10]


def parse(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def activity(dbs):
    """(device, timestamp) for everything a device did."""
    isl, sch, prog, prof = dbs["islands"], dbs["schedule"], dbs["progression"], dbs["profile"]
    out = []
    out += rows(sch, "select device, created_at from practice_events where device != ''")
    out += rows(prog, "select owner, created_at from awards")
    out += rows(isl, "select device, created_at from builds")
    out += rows(isl, "select device, created_at from take_scores")
    out += rows(isl, "select device, created_at from islands where device != ''")
    out += rows(isl, "select device, started_at from review_sessions")
    out += rows(prof, "select owner, created_at from profiles")
    return [(d, t) for d, t in out if d and t]


def journal_429s(days):
    """429 responses in the prod access log, grouped by path. The 429's
    `code` (no_energy, daily_budget...) is in the response body, not the
    log line, so the path is the best split the log gives."""
    try:
        text = subprocess.run(
            ["journalctl", "--user", "-u", UNIT, "--since", f"-{days}d",
             "--no-pager", "-o", "short-iso"],
            capture_output=True, text=True, timeout=60,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    hits = collections.Counter()
    by_day = collections.Counter()
    pat = re.compile(r'^(\d{4}-\d\d-\d\d)\S* .*"(?:GET|POST|PUT|PATCH|DELETE) (\S+) HTTP/[\d.]+" 429')
    for line in text.splitlines():
        m = pat.search(line)
        if m:
            path = re.sub(r"/[0-9a-f]{8,}", "/:id", m.group(2).split("?")[0])
            hits[path] += 1
            by_day[m.group(1)] += 1
    return {"by_path": hits.most_common(), "by_day": dict(by_day), "total": sum(hits.values())}


def collect(days):
    dbs = {n: ro(f"{n}.db") for n in ("islands", "schedule", "progression", "profile", "purchases", "admin_devices")}
    now = dt.datetime.now(dt.timezone.utc)
    today = now.date()
    window = [(today - dt.timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]

    active = collections.defaultdict(set)
    first = {}
    for dev, ts in activity(dbs):
        active[dev].add(day(ts))
        if dev not in first or ts < first[dev]:
            first[dev] = ts
    admins = {r[0] for r in rows(dbs["admin_devices"], "select owner from admin_devices")}

    # Starter: the seeded intro island; finished = every line has a best score.
    starter = {}
    for iid, dev in rows(dbs["islands"], "select id, device from islands where source = 'starter' and status = 'ready'"):
        starter.setdefault(dev, iid)
    n_lines = dict(rows(dbs["islands"], "select island_id, count(*) from lines group by island_id"))
    best = collections.defaultdict(set)
    for owner, iid, idx in rows(dbs["progression"], "select owner, island_id, idx from line_best"):
        best[(owner, iid)].add(idx)
    starter_done = {d for d, iid in starter.items() if n_lines.get(iid) and len(best[(d, iid)]) >= n_lines[iid]}
    starter_touched = {d for d, iid in starter.items() if best[(d, iid)]}

    # First own island: the first ready island that is not the seeded starter.
    own_first = {}
    for dev, ts, src in rows(dbs["islands"], "select device, created_at, source from islands where status = 'ready' and source != 'starter' and device != '' order by created_at"):
        own_first.setdefault(dev, (ts, src))
    own_hours = [
        (parse(ts) - parse(first[d])).total_seconds() / 3600
        for d, (ts, _) in own_first.items() if d in first
    ]

    def returned(dev, offset):
        d0 = dt.date.fromisoformat(day(first[dev]))
        return (d0 + dt.timedelta(days=offset)).isoformat() in active[dev]

    def cohort(offset):
        eligible = [d for d in first if dt.date.fromisoformat(day(first[d])) + dt.timedelta(days=offset) < today]
        back = [d for d in eligible if returned(d, offset)]
        return len(back), len(eligible)

    within7 = [d for d in first if dt.date.fromisoformat(day(first[d])) + dt.timedelta(days=7) < today]
    within7_back = [d for d in within7 if any(returned(d, k) for k in range(1, 8))]

    per_day = []
    new_by_day = collections.Counter(day(t) for t in first.values())
    dau = collections.Counter(d for s in active.values() for d in s)
    builds = collections.defaultdict(collections.Counter)
    for kind, ts in rows(dbs["islands"], "select kind, created_at from builds"):
        builds[day(ts)][kind] += 1
    llm_day = collections.defaultdict(float)
    llm_tags = collections.defaultdict(lambda: [0, 0, 0, 0.0])
    for tag, model, i, o, usd, ts in rows(dbs["islands"], "select tag, model, input_tokens, output_tokens, usd, created_at from llm_calls"):
        llm_day[day(ts)] += usd
        t = llm_tags[(tag, model)]
        t[0] += 1; t[1] += i; t[2] += o; t[3] += usd
    q429 = journal_429s(days)
    starter_day = collections.Counter(
        day(rows(dbs["progression"], "select max(updated_at) from line_best where owner = ? and island_id = ?", (d, starter[d]))[0][0] or "")
        for d in starter_done
    )
    own_day = collections.Counter(day(ts) for ts, _ in own_first.values())
    for d in window:
        per_day.append({
            "day": d, "new": new_by_day[d], "active": dau[d], "starter_done": starter_day[d],
            "first_own": own_day[d], "ai_jobs": sum(builds[d].values()),
            "llm_usd": round(llm_day[d], 4), "429s": (q429 or {}).get("by_day", {}).get(d, 0),
        })

    purchases = rows(dbs["purchases"], "select product_id, environment, count(*), sum(usd_cents), sum(refunded_at is not null) from purchases group by 1, 2")
    tts = rows(dbs["islands"], "select provider, month, chars, requests from tts_spend order by month desc")

    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "window_days": days,
        "devices_total": len(first),
        "devices_admin": len(admins & set(first)),
        "new_today": new_by_day[today.isoformat()],
        "new_window": sum(new_by_day[d] for d in window),
        "active_today": dau[today.isoformat()],
        "starter": {"seeded": len(starter), "touched": len(starter_touched), "finished": len(starter_done)},
        "first_own": {
            "devices": len(own_first),
            "by_source": collections.Counter(s for _, s in own_first.values()).most_common(),
            "median_hours_from_first_seen": round(statistics.median(own_hours), 1) if own_hours else None,
        },
        "return": {"day1": cohort(1), "day7": cohort(7), "within7": (len(within7_back), len(within7))},
        "429": q429,
        "ai": {
            "llm_usd_total": round(sum(t[3] for t in llm_tags.values()), 4),
            "llm_by_tag": [(tag, model, *v) for (tag, model), v in sorted(llm_tags.items(), key=lambda kv: -kv[1][3])],
            "jobs_window": dict(sum((builds[d] for d in window), collections.Counter())),
            "tts": tts,
        },
        "purchases": purchases,
        "per_day": per_day,
    }


def pct(a, b):
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else f"{a}/0"


def text_report(m):
    r = m["return"]
    lines = [
        f"Echo Tail prod metrics, {m['generated_at']} UTC (last {m['window_days']} days)",
        f"Devices: {m['devices_total']} all time ({m['devices_admin']} admin), {m['new_window']} new in window, {m['new_today']} new today, {m['active_today']} active today",
        f"Starter: {m['starter']['finished']} finished, {m['starter']['touched']} started, {m['starter']['seeded']} seeded",
        f"First own island: {m['first_own']['devices']} devices, median {m['first_own']['median_hours_from_first_seen']} h after first seen, by source {m['first_own']['by_source']}",
        f"Return: day 1 {pct(*r['day1'])}, day 7 {pct(*r['day7'])}, any day 1-7 {pct(*r['within7'])}",
        f"429s: {m['429']['total'] if m['429'] else 'journal not readable'} {m['429']['by_path'] if m['429'] else ''}",
        f"AI: ${m['ai']['llm_usd_total']} logged LLM spend; jobs in window {m['ai']['jobs_window']}",
        f"Purchases: {m['purchases'] or 'none'}",
    ]
    return "\n".join(lines)


def html_report(m):
    e = html.escape
    r = m["return"]

    def tile(label, value, sub=""):
        return f'<div class="tile"><div class="v">{e(str(value))}</div><div class="l">{e(label)}</div><div class="s">{e(sub)}</div></div>'

    def table(head, body):
        th = "".join(f"<th>{e(h)}</th>" for h in head)
        tr = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in row) + "</tr>" for row in body)
        return f"<div class=scroll><table><thead><tr>{th}</tr></thead><tbody>{tr or '<tr><td colspan=9 class=empty>none yet</td></tr>'}</tbody></table></div>"

    def rate(t):
        a, b = t
        return (f"{100 * a / b:.0f}%" if b else "n/a"), f"{a} of {b} eligible"

    tiles = "".join([
        tile("new devices today", m["new_today"], f"{m['new_window']} in {m['window_days']} days, {m['devices_total']} all time"),
        tile("active today", m["active_today"], f"includes {m['devices_admin']} admin device(s)"),
        tile("starter finished", m["starter"]["finished"], f"{m['starter']['touched']} started of {m['starter']['seeded']} seeded"),
        tile("first own island", m["first_own"]["devices"], f"median {m['first_own']['median_hours_from_first_seen']} h after first seen"),
        tile("day-1 return", *rate(r["day1"])),
        tile("day-7 return", *rate(r["day7"])),
        tile("429s", m["429"]["total"] if m["429"] else "?", f"last {m['window_days']} days, access log"),
        tile("AI spend logged", f"${m['ai']['llm_usd_total']:.2f}", "claude CLI before launch: subscription"),
        tile("purchases", sum(p[2] for p in m["purchases"]), f"${sum((p[3] or 0) for p in m['purchases']) / 100:.2f} gross"),
    ])
    days = table(["day (UTC)", "new", "active", "starter done", "first own", "AI jobs", "LLM $", "429s"],
                 [[d["day"], d["new"], d["active"], d["starter_done"], d["first_own"], d["ai_jobs"], f"{d['llm_usd']:.3f}", d["429s"]] for d in reversed(m["per_day"])])
    q = table(["path", "429s"], (m["429"] or {}).get("by_path", []))
    llm = table(["tag", "model", "calls", "in tok", "out tok", "USD"], [[a, b, c, d, f, f"{g:.4f}"] for a, b, c, d, f, g in m["ai"]["llm_by_tag"]])
    jobs = table(["AI job kind", f"last {m['window_days']} days"], sorted(m["ai"]["jobs_window"].items(), key=lambda kv: -kv[1]))
    buys = table(["product", "env", "count", "USD", "refunded"], [[a, b, c, f"{(d or 0) / 100:.2f}", f] for a, b, c, d, f in m["purchases"]])
    src = ", ".join(f"{s} {n}" for s, n in m["first_own"]["by_source"]) or "none"
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Echo Tail metrics</title><style>
:root{{--bg:#f4f6f8;--card:#fff;--ink:#1d2733;--mute:#66737f;--line:#e2e7ec;--acc:#2f7d8c}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151b22;--card:#1e2630;--ink:#e6edf3;--mute:#93a1ad;--line:#2c3643;--acc:#6cc3cf}}}}
body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}}
main{{max-width:1100px;margin:0 auto;padding:24px 16px}}h1{{font-size:20px;margin:0}}.sub{{color:var(--mute);margin:4px 0 20px}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px;margin-bottom:24px}}
.tile{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}}.v{{font-size:28px;font-weight:650;color:var(--acc);font-variant-numeric:tabular-nums}}
.l{{font-weight:600}}.s{{color:var(--mute);font-size:12px}}h2{{font-size:15px;margin:22px 0 8px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));gap:16px}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}}
th,td{{padding:6px 10px;white-space:nowrap;text-align:left;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums}}th{{color:var(--mute);font-weight:600;font-size:12px}}
.scroll{{overflow-x:auto;border-radius:12px}}.empty{{color:var(--mute)}}.note{{color:var(--mute);font-size:12px;margin-top:16px}}
</style></head><body><main>
<h1>Echo Tail prod metrics</h1>
<div class="sub">Generated {e(m['generated_at'])} UTC from the prod databases, opened read-only. Last {m['window_days']} days.</div>
<div class="tiles">{tiles}</div>
<h2>By day</h2>{days}
<div class="grid"><div><h2>429s by path</h2>{q}</div><div><h2>AI jobs</h2>{jobs}</div></div>
<div class="grid"><div><h2>Logged LLM calls</h2>{llm}</div><div><h2>Purchases</h2>{buys}</div></div>
<p class="note">First own island by source: {e(src)}. Day-1 and day-7 return count only devices whose return day has fully passed.
Any return on days 1 to 7: {e(pct(*r['within7']))}. The 429 code (no_energy, daily_budget...) is not in the access log, so 429s are split by path.
LLM spend is what <code>llm_calls</code> logged; jobs run on the claude CLI before launch cost the subscription, not tokens.</p>
</main></body></html>"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--html", help="write an HTML dashboard to this path")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    a = ap.parse_args()
    m = collect(a.days)
    if a.html:
        Path(a.html).write_text(html_report(m))
    print(json.dumps(m, indent=1, default=str) if a.json else text_report(m))


if __name__ == "__main__":
    main()
