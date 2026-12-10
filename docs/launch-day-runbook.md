# Echo Tail launch day runbook

Launch: **Tuesday 2026-12-15**, Israel time (IST, UTC+2). Version 1.0.0 is in App Store review with **manual release**, so nothing goes public until Sean presses Release in App Store Connect.

Times below are Israel time. Pacific is IST minus 10 h, US Eastern is IST minus 7 h, UTC is IST minus 2 h. Prod "days" (energy, AI caps, metrics) roll over at UTC midnight, which is **02:00 Israel time**.

Who: **Sean** does everything that needs his hands or his name (App Store Connect, posts, replies, prod changes). **Claude** watches prod, drafts replies and posts, and reports numbers. Claude never changes prod, posts publicly or emails anyone without Sean's word on that day.

## Tools for the day

| What | How |
|---|---|
| Monitor (pings only on failure) | `python3 tools/launch-monitor.py` dry run; `--live` pings through `~/bin/notify-sean.sh`. Checks public and local health, the three services, 5xx in the last 15 min, AI spend against the caps, disk. |
| Numbers | `python3 tools/prod-metrics.py --days 3 --html /tmp/metrics.html` (new devices, starter finished, first own island, 429s, AI spend, purchases). Read-only. |
| Health by hand | `curl -s https://shadow.sean.build/shadow/health` should say `"ok":true,"env":"prod"` and the release sha. |
| Live log | `journalctl --user -u shadow-prod -f` |
| Campaign links | `research/marketing/campaign-links/links.md`, one `?s=` and `ct=` tag per channel. |
| AI kill switch | Write `{"ai_jobs": "off"}` to `~/shadow-prod/data/admin.json`. Read on the next request, no restart. Builds answer 503 `ai_paused`; practice still works. Delete the file (or set `"on"`) to resume. |
| Rollback | `backend/deploy-prod.sh <previous sha>` (it restarts the previous release itself if the new one fails health). |

Current caps (code defaults, prod env does not override them): LLM **$5 a UTC day** and **$30 a month** (`SHADOW_LLM_DAILY_USD`, `SHADOW_LLM_MONTHLY_USD`), energy **30,000 units a day** across everyone (`SHADOW_GLOBAL_DAILY_UNITS`), 5 new builds and 3 reworks per device per day. When a cap is hit the backend refuses AI calls; the app does not fall over, but new users cannot build their first own island. The monitor pings at 80% of each cap.

## Before the day (Sunday 12-13 and Monday 12-14)

- [ ] **App review result.** If 1.0.0 is not "Pending Developer Release" by Monday 18:00, the launch moves. Do not launch Product Hunt with no app to link to.
- [ ] **Sean decides the AI caps for launch week.** $5 a day is roughly 500 Sonnet "say" calls at today's $0.0094 each, fewer for full builds. A Product Hunt spike can pass that by noon. Suggested: $25 a day and $150 a month for launch week, set in `~/shadow-prod/env`, then `deploy-prod.sh` restarts. Sean's call and Sean's OK to touch prod.
- [ ] **Sean OKs the monitor cron.** Then install: `*/5 * * * * flock -n /tmp/echo-tail-monitor.lock python3 <repo>/tools/launch-monitor.py --live`. Run one `--simulate 5xx --live` to see the ping arrive on the phone, then remove the state file.
- [ ] Fresh install walk on a clean phone: welcome, pick a language, starter island to the end, record your own first island, energy chip, out-of-energy sheet, support pack buy in sandbox. Two languages at least (Japanese and Spanish).
- [ ] Landing page `shadow.sean.build` loads fast on mobile data and the App Store badge points at the right app.
- [ ] Product Hunt draft ready and scheduled for 00:01 PT Tuesday (10:01 IST): name, tagline, GIF thumbnail, 8 to 16 screenshots, video under 30 s, first comment written.
- [ ] Show HN title and text written ("Show HN: I made an app that ..."), Reddit, X, Indie Hackers and Hebrew posts drafted with their own `?s=` links.
- [ ] Feedback box reaches Sean (send one test from the app).
- [ ] Sleep. Launch day is long.

**Monday 21:00 go/no-go.** Go when: the build is approved, the walk passed, health is green, the monitor ping reached the phone, the caps are decided. Any no: move the launch one day and move the Product Hunt schedule with it.

## Launch day, Tuesday 12-15

| Israel time | Who | What |
|---|---|---|
| 07:00 | Sean | Coffee. Open App Store Connect, press **Release This Version** on 1.0.0. Apple can take up to 24 h to show it in every store; usually it is minutes to a few hours. |
| 07:05 | Claude | Health, monitor dry run, `prod-metrics.py` baseline. Post the baseline (devices, AI spend so far, 429s) to Sean. |
| 07:30 | Sean | Search "Echo Tail" in the App Store on the phone. Not there yet is normal. |
| 08:00 | Claude | Check the store page every 30 min until it shows 1.0.0 in at least the US and Israel stores. Tell Sean when it does. |
| 09:00 | Sean | Install from the store (not TestFlight) on the phone, walk the first two minutes. This is the build real people get. |
| 09:30 | Both | **Go/no-go for the public launch.** Store page live and the store build walk passed: go. Store page not live yet: still go at 10:01, the landing link works and the badge goes live when Apple does. Store build broken: stop, do not post anywhere, fix and resubmit. |
| 10:01 | Sean | Product Hunt goes live (00:01 PT). Post the first comment straight away: who you are, why you built it, what is free. |
| 10:05 | Sean | Tell your own followers it is live (X, LinkedIn, WhatsApp status). No vote asks. |
| 10:30 | Sean | Friends and family message with the `?s=friends` link. |
| 10:00 to 13:00 | Sean | Stay in the Product Hunt comments. Answer every one, short and humble. |
| 10:00 to 24:00 | Claude | Monitor runs every 5 min and pings only on failure. Claude drafts replies for comments Sean forwards and logs every bug report in `BUGS.md`. |
| 11:00 | Claude | First numbers: new devices, starter finished, first own island, AI spend against the cap, 429s by path. |
| 12:00 | Sean | r/languagelearning "Share your resources" thread and the language Discord showcase channels (mods asked first). |
| 13:00 | Claude | Numbers again. If AI spend is past 50% of the day's cap, tell Sean and say which call tags are spending. |
| 13:30 | Sean | Lunch away from the screen. The monitor pings if anything breaks. |
| 15:00 | Sean | Show HN (08:00 ET, US morning). Stay in the thread for the first hour. Hard questions get honest answers. |
| 16:00 | Sean | X launch thread aimed at learners, Indie Hackers story with the morning's real numbers. |
| 17:00 | Claude | Numbers, plus the top three complaints from all comments so far and a proposed fix for each. |
| 18:00 | Sean | Pick which small fixes ship. App fixes wait for a 1.0.1 build (say "a fix is coming" in replies); backend-only fixes go out with `deploy-prod.sh` after the usual tests and Sean's accept. |
| 19:00 | Sean | Dinner. |
| 20:00 | Sean | Hebrew post in the Israeli Facebook groups and the WhatsApp or Telegram groups, each with its own link tag. |
| 21:00 | Claude | Evening numbers and a short written summary: installs by channel tag, first-day funnel, bugs, spend. |
| 22:00 | Sean | Last round of Product Hunt and HN replies. US afternoon is still active. |
| 23:30 | Sean | Bed. The monitor keeps watching; failures ping the phone. |
| 02:00 | (auto) | UTC midnight: daily energy and the daily AI cap reset. |

## Day 2 and after

- **Wednesday 12-16:** r/LearnJapanese Wednesday thread. Morning numbers including day-1 return for the launch cohort. Answer every overnight comment and review.
- **Saturday 12-19:** r/iOSProgramming App Saturday.
- **Within the week:** read retention, drop-off and all feedback; ship a 1.0.1 with the fixes; if Show HN did not catch, retry a week later with a new title and time.
- Turn the monitor cron off (or keep it, Sean's call) after the first week.

## When something breaks

| Ping says | First move | Then |
|---|---|---|
| `public_health` fails, `local_health` OK | Cloudflare tunnel: `systemctl --user status shadow-cloudflared`, restart it with Sean's OK. | If it stays down, check the Cloudflare dashboard for an incident. |
| Both health checks fail | `journalctl --user -u shadow-prod -n 100` for the crash. | Restart `shadow-prod` with Sean's OK. If the latest deploy caused it, roll back with `deploy-prod.sh <previous sha>`. |
| `services`: voicevox down | Restart `shadow-voicevox` with Sean's OK. New islands lose the Japanese voice until it is back. | |
| `5xx` | Read the paths in the ping. One path: likely one bug, find it in the journal. Every path: the backend or the disk. | Small backend fix: test, Sean accepts, deploy. Big: kill switch for AI builds, keep practice running. |
| `ai_spend` at 80% of a cap | Tell Sean which tags spend (`prod-metrics.py`, "Logged LLM calls"). | Sean raises the cap or lets it stop for the day. Cost runaway or abuse: kill switch first, look second. |
| Many 429s on one device | Energy doing its job, or someone scripting. | Leave it unless one device dominates; the global cap protects the bill. |
| `disk` under 5 GB | Look at `~/shadow-prod/data/takes`, `audio`, `tts-cache`. | Nothing gets deleted without Sean. |

## Notes found while writing this

- Prod already runs `SHADOW_LLM=api` (two Sonnet calls on 2026-12-09, $0.0095 in total), not the pre-launch claude CLI. The note in `prod-metrics.py` saying CLI spend is on the subscription is out of date for prod.
- Apple's reviewers are already hitting prod (requests from Apple's 17.x addresses on `/shadow/energy` and `/shadow/islands`). Keep prod up and unchanged until review ends.
- Cloudflare answers 403 to Python's default user agent on `shadow.sean.build`; the monitor sends its own user agent. Any other script that checks prod from Python needs the same.
