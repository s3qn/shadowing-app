#!/usr/bin/env python3
"""Launch-week prod monitor: health, 5xx errors and AI spend. Pings Sean only
when something fails, once per new failure, again every hour while it stays
failing, and once when everything is back.

Read-only on prod: the databases open with mode=ro through tools/prod-metrics.py,
the access log comes from the systemd journal, health from the public URL.

    python3 tools/launch-monitor.py                  # dry run: report, no ping
    python3 tools/launch-monitor.py --simulate 5xx   # dry run with a faked failure
    python3 tools/launch-monitor.py --live           # really ping on failure

Dry run is the default. Without --live it never calls notify-sean.sh.
Exit code: 0 all clear, 1 at least one check failed.
Suggested cron, installed only with Sean's OK:
    */5 * * * * flock -n /tmp/echo-tail-monitor.lock python3 <repo>/tools/launch-monitor.py --live
"""

import argparse
import collections
import datetime as dt
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("prod_metrics", HERE / "prod-metrics.py")
pm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pm)  # reuse ro(), rows(), DATA and UNIT

PUBLIC = os.environ.get("SHADOW_MONITOR_URL", "https://shadow.sean.build/shadow/health")
LOCAL = "http://127.0.0.1:8030/health"
UNITS = ("shadow-prod", "shadow-cloudflared", "shadow-voicevox")
NOTIFY = Path.home() / "bin" / "notify-sean.sh"
STATE = Path.home() / ".local" / "state" / "echo-tail-monitor.json"
REALERT_MIN = 60

# Thresholds. Spend caps mirror backend/llm.py and backend/energy.py defaults.
DAILY_USD = float(os.environ.get("SHADOW_LLM_DAILY_USD", "5"))
MONTHLY_USD = float(os.environ.get("SHADOW_LLM_MONTHLY_USD", "30"))
GLOBAL_UNITS = int(os.environ.get("SHADOW_GLOBAL_DAILY_UNITS", "30000"))
SPEND_WARN = 0.8          # ping at 80% of a cap, before the backend starts refusing
MIN_5XX = 5               # at least this many 5xx in the window...
RATIO_5XX = 0.05          # ...and at least this share of requests
SLOW_S = 5.0
MIN_FREE_GB = 5
# 502s from a third-party podcast feed are the feed's fault, not ours.
IGNORE_5XX = re.compile(r"^/shadow/podcasts/episodes")
LOG_LINE = re.compile(r'"(GET|POST|PUT|PATCH|DELETE) (\S+) HTTP/[\d.]+" (\d{3})')
CAP_LINE = re.compile(r"cap reached|AI jobs are paused|global_limit")


def check(name, ok, detail):
    return {"name": name, "ok": ok, "detail": detail}


def http_health(url, label):
    t0 = time.monotonic()
    try:
        # Cloudflare answers 403 to Python's default user agent.
        req = urllib.request.Request(url, headers={"User-Agent": "echo-tail-monitor/1"})
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read() or b"{}")
            code = r.status
    except Exception as exc:  # noqa: BLE001  any failure is the finding
        return check(label, False, f"{url} unreachable: {type(exc).__name__}: {str(exc)[:120]}")
    secs = time.monotonic() - t0
    good = code == 200 and body.get("ok") is True and body.get("env") == "prod"
    detail = f"{code} in {secs:.2f}s, release {body.get('release', '?')}"
    if good and secs > SLOW_S:
        return check(label, False, f"slow: {detail}")
    return check(label, good, detail if good else f"bad reply: {detail} {body}")


def units():
    down = []
    for u in UNITS:
        r = subprocess.run(["systemctl", "--user", "is-active", u], capture_output=True, text=True)
        if r.stdout.strip() != "active":
            down.append(f"{u}={r.stdout.strip() or 'unknown'}")
    return check("services", not down, "all active" if not down else "down: " + ", ".join(down))


def journal(minutes):
    try:
        return subprocess.run(
            ["journalctl", "--user", "-u", pm.UNIT, "--since", f"-{minutes}min", "--no-pager", "-o", "cat"],
            capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None


def errors(text, minutes):
    if text is None:
        return check("5xx", False, "journal not readable")
    total, bad = 0, collections.Counter()
    for m in LOG_LINE.finditer(text):
        total += 1
        path = re.sub(r"/[0-9a-f]{8,}", "/:id", m.group(2).split("?")[0])
        if m.group(3).startswith("5") and not IGNORE_5XX.match(path):
            bad[f"{m.group(3)} {path}"] += 1
    n = sum(bad.values())
    failing = n >= MIN_5XX and n >= RATIO_5XX * max(total, 1)
    top = ", ".join(f"{k} x{v}" for k, v in bad.most_common(3))
    return check("5xx", not failing, f"{n} of {total} requests in {minutes} min" + (f" ({top})" if top else ""))


def spend(text):
    isl = pm.ro("islands.db")
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    day_usd = (pm.rows(isl, "select coalesce(sum(usd),0) from llm_calls where created_at >= ?", (today,)) or [[0]])[0][0]
    mon_usd = (pm.rows(isl, "select coalesce(sum(usd),0) from llm_calls where created_at >= ?", (today[:7],)) or [[0]])[0][0]
    units_today = (pm.rows(isl, "select coalesce(sum(units),0) from energy_ledger where created_at >= ? and units > 0", (today,)) or [[0]])[0][0]
    problems = []
    if day_usd >= SPEND_WARN * DAILY_USD:
        problems.append(f"today ${day_usd:.2f} of ${DAILY_USD:.0f} cap")
    if mon_usd >= SPEND_WARN * MONTHLY_USD:
        problems.append(f"month ${mon_usd:.2f} of ${MONTHLY_USD:.0f} cap")
    if units_today >= SPEND_WARN * GLOBAL_UNITS:
        problems.append(f"energy {units_today} of {GLOBAL_UNITS} global units")
    caps = len(CAP_LINE.findall(text or ""))
    if caps:
        problems.append(f"{caps} AI calls refused by a cap or the kill switch")
    detail = f"LLM today ${day_usd:.4f} / ${DAILY_USD:.0f}, month ${mon_usd:.4f} / ${MONTHLY_USD:.0f}, energy {units_today} / {GLOBAL_UNITS}"
    return check("ai_spend", not problems, detail if not problems else "; ".join(problems) + f" ({detail})")


def disk():
    free = shutil.disk_usage(pm.DATA).free / 1e9
    return check("disk", free >= MIN_FREE_GB, f"{free:.0f} GB free")


SIMULATED = {
    "health": check("public_health", False, "simulated: 502 from Cloudflare"),
    "5xx": check("5xx", False, "simulated: 14 of 120 requests in 15 min (500 /shadow/islands x11)"),
    "spend": check("ai_spend", False, "simulated: today $4.10 of $5 cap"),
    "unit": check("services", False, "simulated: down: shadow-voicevox=failed"),
}


def decide(results, state, now):
    """What to send given the last state: (message or None, new state)."""
    failing = sorted(r["name"] for r in results if not r["ok"])
    before = state.get("failing", [])
    last = state.get("last_alert", 0)
    msg = None
    if failing and (failing != before or now - last >= REALERT_MIN * 60):
        lines = [f"{r['name']}: {r['detail']}" for r in results if not r["ok"]]
        msg = ("Echo Tail prod alert", "\n".join(lines))
        last = now
    elif not failing and before:
        msg = ("Echo Tail prod recovered", "All checks pass again: " + ", ".join(before) + " cleared.")
    return msg, {"failing": failing, "last_alert": last}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--live", action="store_true", help="really ping Sean (default is a dry run)")
    ap.add_argument("--window", type=int, default=15, help="minutes of access log to read")
    ap.add_argument("--simulate", default="", help="comma list of fake failures: " + ",".join(SIMULATED))
    ap.add_argument("--state", type=Path, help=f"state file (live default {STATE}; dry run keeps none unless given)")
    a = ap.parse_args()

    text = journal(a.window)
    results = [http_health(PUBLIC, "public_health"), http_health(LOCAL, "local_health"),
               units(), errors(text, a.window), spend(text), disk()]
    for s in filter(None, a.simulate.split(",")):
        fake = SIMULATED[s]
        results = [fake if r["name"] == fake["name"] else r for r in results]

    stamp = dt.datetime.now(dt.timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    print(f"[{stamp}] {'LIVE' if a.live else 'DRY RUN'}{' simulate=' + a.simulate if a.simulate else ''}")
    for r in results:
        print(f"  {'OK  ' if r['ok'] else 'FAIL'} {r['name']:<14} {r['detail']}")

    path = a.state or (STATE if a.live else None)
    state = json.loads(path.read_text()) if path and path.is_file() else {}
    msg, new = decide(results, state, time.time())
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(new))
    if msg is None:
        print("  ping: none")
    elif a.live:
        r = subprocess.run([str(NOTIFY), msg[1], msg[0]], capture_output=True, text=True)
        print(f"  ping: sent '{msg[0]}' (ntfy {r.stdout.strip() or r.returncode})")
    else:
        print(f"  ping: WOULD SEND '{msg[0]}': {msg[1]!r} (dry run, not sent)")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
