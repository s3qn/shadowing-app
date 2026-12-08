# Bugs and requests

Known bugs and requests, worked on after the TestFlight pilot ships. New
entries go at the bottom with the next number. Move an entry to Closed with
the commit that fixed it.

Status: **open**, **in progress**, **closed**. Type: **bug**, **feature**,
**ux** (works, but is uncomfortable to use). Priority: **P1** (blocks
practice), **P2** (hurts practice), **P3** (nice to have).

## Open

### ET-1 · bug · P1 · open
**Spanish islands: the words that light up do not match what is spoken.**
On a Spanish island the highlighted words and the audio drift apart, so what
lights up is not what you hear. Reported by Sean, 2026-10-12.
Suspects, to check in this order:
- The generator prompt for Spanish is loose (it was tuned for Japanese), so the
  text may not be what Kokoro ends up saying.
- The word timings come from whisper on the Kokoro audio; a mistranscribed or
  merged word shifts every word after it.
- The aligner that maps whisper words back to the written words.

### ET-2 · feature · P2 · open
**Ready-made phrase islands.**
A catalogue of everyday phrases (common questions, small talk, getting
around) already built as islands, so you pick one and it lands on Home with
no recording. Per learning language. Reported by Sean, 2026-10-12.

### ET-3 · ux · P1 · open
**Practising with the shadowing player and the ladders does not feel
comfortable yet.**
Sean finds the shadowing flow, the session ladder and the speed ladder
uncomfortable to learn with, and wants to understand why before anything is
changed. First step: a short session where Sean practises and says out loud
what gets in the way, then a list of concrete causes, then a redesign he
approves. Reported by Sean, 2026-10-12.

### ET-4 · bug · P3 · open
**Rive cat idle: the body and tail look clipped.**
During the idle animation part of the cat reads as cut off: a seam across the
belly and the tail getting sliced. Reported by Sean, 2026-10-14, with a marked
screenshot. Lives in the Rive artboard, not app code: the idle keyframes push
the body/tail outside the artboard bounds (or a layer separates), so Rive clips
it. Fix belongs in the `.riv` (the Rive MCP session): keep every idle pose
inside the artboard, or widen the artboard/bounds. Low priority, cosmetic.

### ET-14 · bug · P1 · open · next build
**Hebrew: the guide's ring and lit area sit mid-screen, not on the + button.**
On the guide's 'home' step in Hebrew the + is bottom left (RTL mirror,
styles.fabRtl in (tabs)/index.tsx) but the dashed tap ring and the lit band
are drawn in the middle. Sean's phone, 2026-10-20 (screenshot in chat). A web
tester saw the same on Hebrew Home. Check every guide hole in RTL, not only
the +. Same pass: a full Hebrew-UI Tester run (RTL mismatches, bidi order,
untranslated or awkward Hebrew).

### ET-15 · bug · P3 · open · next build
**Dev warning: "The action 'POP_TO_TOP' was not handled by any navigator".**
Fires from a focus listener when the guide calls router.dismissAll() with
nothing to dismiss (GuideHost tour() / home(), maybe others). Dev-only, no
crash. Fix: guard each dismissAll() with router.canDismiss().

### ET-17 · bug · P1 · fixed in wave-1021 · build 21
**First username screen: the keyboard covers Save (build 20, Sean's mom, 2026-10-21).**
- `src/app/username.tsx` had no KeyboardAvoidingView and no onSubmitEditing,
  and with `first=1` there is no Cancel, so a new user sees "Available" and
  no way forward. Fix: keyboard avoiding, Return saves, tap outside closes
  the keyboard.
- Build 20 workaround: tap Return on the keyboard to close it; Save is under it.

### ET-16 · ux · P3 · open · next build
**Small leftovers from the 2026-10-20 testers.**
- On the guide's 'cat' step the bubble covers the daily stats numbers.
- The wardrobe page is wider than the screen on web (455px in 390px); check
  on the phone, suspect the cat stage canvas in cat-stage.tsx.
- iPhone SE (375x667): the video player has no room for the line card at all.

### ET-18 · bug · P1 · in progress
**Leaving Practice mid-session lands on the island with an old take card (Sean, 2026-11-06, phone test of fdce980).**
- Approved fix in progress: the stage chevron goes straight back to Practice and shows the existing session recap.

### ET-19 · bug · P2 · in progress
**Take card shows "Could not follow the take" next to "Score 100 · Kept up with 4 of 4 words" (Sean, 2026-11-06).**
- Approved fix in progress: a dim "Pitch line not available for this take" when the words pass.

### ET-20 · bug · P2 · open
**Flicker in the ladder's top progress bar (Sean, 2026-11-06).**
- (a) a small flicker while a segment fills; (b) on a stage change the segment shows full for a moment, then empties fast. Scientists are investigating.

### ET-21 · bug · P3 · not-a-bug (dev tools only)
**Floating gear button sits on top of the big "20" on the Practice screen (seen by Claude, Sean to confirm, 2026-11-06).**
- UPDATE 2026-11-06: the same floating gear button also covers the "One sentence" segment on New island and the edge of "Practice now" on Home. Not app code: it is the Expo Go / dev-client native "Tools" button (not in src/ or app.json; production builds do not have it). Sean can hide it from the Expo dev menu ("Show tools button"); a dev-client rebuild can disable it via the expo-dev-menu config option.

### ET-22 · bug · P2 · open
**After Practice now, the Cat Constellation Loading screen still shows for about 1s on the phone (seen by Claude, 2026-11-06).**
- Last night's speed fix (fdce980) removed it on web only.

### ET-23 · bug · P1 · open · confirmed by Sean, design pending
**Between lines, after Compare, island player chrome with the cat bubble "That sounded easy for you. Skip lines like it?" shows for about 5s before the next line's stage (seen by Claude, also Tester finding 2, 2026-11-06).**
- Sean confirmed 2026-11-06, high priority: "I don't want it to go there at all." Instead, between lines in a Practice session, show a screen that says the next sentence starts in 3, 2, 1 (no island player, no take card, no cat bubble in that gap).
- Design pending Sean's pick. Part of the 3-2-1 count-in board, BL-106 (research/pre-animator/practice-countin/, which covers session start and between lines).

### ET-24 · bug · P2 · open
**Home island card titles clip descenders: the bottom of "g", "q", "p" is cut ("Getting around", "Everyday questions", "Shopping").** Seen on Sean's phone, Home screenshot, 2026-11-06.
- Sean: "צריך לתקן את הג'י... גם אותיות אחרות... הן נחתכות קצת" (fix the g, other letters are also cut a little).
- Likely cause: `styles.cardTitle` in `src/components/home/island-row.tsx` (fontSize 17, fonts.serifJp, no lineHeight). Verify before fixing; a tight line box clips descenders.

### ET-25 · bug · P2 · fixed in practice-list worktree, uncommitted, waiting for Sean's phone check
**New island: the "Cancel" header button is a button inside a button (2026-11-06, Sean's iPhone screenshot of "New island", src/app/record.tsx).**
- iOS 26 draws a glass capsule around the header item, and our own capsule sits inside it. The inner one is off-centre and shows a red/blue rim. Same family as BL-103 (Practice help "?" button).
- Fix: src/components/header-close-pill.tsx bare iOS label; also fixes the import and build-progress headers. Uncommitted, waiting for Sean's phone check.

### ET-26 · copy · P3 · fixed in practice-list worktree, uncommitted, waiting for Sean's phone check
**New island repeats itself: "Say one sentence in English." then "Say what you want to say, in English." (2026-11-06, Sean).**
- Fix: record.say.hint en/he strings. The second line becomes "It comes back in Japanese, voiced, ready to shadow."
- Seen, waiting for Sean (no fix approved yet): (a) a grey full-width strip under the dotted line before recording is unexplained; (b) a large empty gap above the record button.

### ET-27 · bug · P2 · fixed in practice-list worktree, uncommitted, waiting for Sean's phone check
**New island: the "⚡ 1" energy badge has no explanation (2026-11-06, Sean).**
- Fix: PopoverBubble side="bottom" on the badge. A tap opens a short note saying what energy is, how much is left, and when it refills. Part of the energy meter in BL-52.

### ET-28 · bug · P1 · open, fix direction waiting for Sean
**New island: speech-to-text mishears Hebrew, and the island is built from the wrong words (2026-11-06, Sean, TestFlight build 23).**
- Sean said in Hebrew that he ate rice and chicken (עוף) and it was tasty. The transcript came back with "ביצה נאה" instead of "עוף", and the generated sentence was about the egg, not rice and chicken.
- Cause (verified in the prod log, 17:08:34): the take was transcribed with `lang=en`. services/build.py `_build_say` passes `native` as whisper's language, and record.tsx takes `native` from settings `understoodLanguage`, which is English on a fresh account. Whisper forced to English on Hebrew speech translates it, losing words. On 9 earlier prod takes, medium forced to `en` turned "Dead Sea" into "Salt Lake" and "flu" into "nap".
- Model test on those 9 takes (241 s of Hebrew, CPU int8): medium 0.38x real time, 2.7 GB; large-v3 0.51x, 3.1 GB, no punctuation; ivrit-ai large-v3-turbo 0.35x, 1.7 GB, best punctuation and most words right. The language bug matters far more than model size.
- Fix in progress: et28-hebrew-asr worktree (detect he/en, ivrit-ai model for Hebrew).
- Options proposed: (1) the generator treats the transcript as possibly misheard and picks the plausible meaning; (2) a "this is what I heard" check before building, where tapping a wrong word lets you re-say it (no typing); (3) a stronger Hebrew model (whisper large-v3 or a Hebrew fine-tune), measured for speed and RAM on this box.

### ET-29 · bug · P1 · open
**Onboarding and first practice, from Sean's screen recording on build 23 (2026-11-06, upload 20261106T174226Z, frames read at 1 fps).**
- (a) 0:26 "I want to learn": the Continue button sits on top of the last language row (Português is cut under it, no bottom padding).
- (b) 0:43 Home guide: the "Tap anywhere to go on" chip overlaps the First steps card, and the cat bubble covers Practice now.
- (c) 0:49 Queued screen after Phrases: a grey circle in the top-left corner and a strip of the previous screen visible along the left edge.
- (d) 0:50–1:10 First steps guide: the island player is dimmed so far the line is unreadable; a fresh replay shows "Score 100 · kept up with 1 of 1 words" and "Pitch line not available"; the tour still teaches the old dock (Listen, Compare, Shadow buttons) while Practice now runs the Focus ladder with stamps, so the tour does not match the new code.
- (e) 1:12 Practice start: four different sentences flash on the stage (今から…, 休んで…, 映画館…, 今日は…) before the LISTEN stamp lands.
- (f) 1:13 the LISTEN stamp shows a second, ghost card outline behind it while it falls.
- (g) 1:15–1:30 the sentence is shown, then hidden by the stamp, then "Sentence 1 of 8" + 3-2-1, then shown again; then the same sentence runs again as "Sentence 1 of 10" with a second stamp and 3-2-1.
- (h) a thin red horizontal line crosses the empty stage during the 3-2-1.
- (i) Flicker (frame by frame at 60 fps): at 0:40.9 (tap +) and 0:43.2 (tap Phrases) the guide's dim layer drops for about 0.1 s before the next screen arrives, so Home flashes fully lit behind a half-faded cat and bubble. The cat itself does not blink; the layer around it does. (c) is the same moment: the grey circle is the Queued screen's "Close" pill with an unreadable label, and the left strip is Home during the slide-in.
- Sean also wants the whole onboarding redesigned (2026-11-06); a redesign needs mocks and his pick first.

## Closed

### ET-8 · bug · P2 · closed
**Wardrobe: fast tab taps flicker (two lit tabs, vanishing label, grid dips).**
Tapping Head, Face, Body, Extras quickly on the wardrobe shows, for a few
frames: two tab pills lit at once (ghosting), the new tab's label invisible
(its ink turns dark at once while its pill is still fading in), and the item
grid dimming to about a third before the new items appear. Screen recording
from Sean, 2026-10-20. Cause:
- `src/components/cat/slot-tabs.tsx` SlotPill: every pill fades its own light
  fill over 200ms, so the old and new pill overlap; the label colour switches
  instantly instead of following `lit`.
- `src/components/cat/item-grid.tsx` ItemGrid: a fade-through (out 100ms, swap,
  in) restarts on each tap, so rapid taps keep the grid dimmed.
Fix direction: one sliding indicator shared by the tray (translate, not four
crossfades), label colour interpolated from the same value, and a grid swap
that does not dip to dark when interrupted.
Fixed in 711d34b: SlotPill uses the shared SlidingLitPill (prism/pill-tray), one sliding indicator with the label colour on the same value, and the grid swaps at once when a tap interrupts it, so it never dips to dark. Not re-tested on device.

### ET-9 · bug · P2 · closed
**Practice now: the Loading constellation draws on top of the first sentence.**
Tapping Practice now on Home crossfades into the session with both screens
visible (the session text over the Home cards), then the cat-constellation
loader and "Loading" stay drawn over the Japanese line for about a second
after the line is already shown. Screen recording from Sean, 2026-10-20.
Expected: the loader replaces the content until it is ready, never overlaps it.
Fixed in 711d34b: `loaderShown` (lib/loading-overlay.ts) makes content-reveal.ts and ladder-stage.tsx wait LOADER_OUT_MS while the loader is still drawn, so the two never show at once. Not re-tested on device.

### ET-10 · bug · P2 · closed
**Video player, Listen: the sentence card is too short, so a long line is cut.**
On a YouTube video in Listen, a wrapped two-line sentence plus its English does
not fit the small caption card above the step strip. The second line and the
translation are clipped, so Sean has to scroll the card up and down to read
it (the jumps in the recording are his own scrolling, not the app). The card
also overlaps the step strip. Screen recording from Sean, 2026-10-20.
Expected: the card grows to fit the whole line and its translation (or the
text scales down), with no scrolling and no overlap.
Fixed in 711d34b: the ladder-stage card runs a fit pass that sizes the Japanese to leave room for the English under it (`fit.room`). Not re-tested on device. Open note: the iPhone SE caption fit is not confirmed and stays open.

### ET-11 · bug · P2 · closed
**Memorise 3-2-1 countdown flickers at every step and at both ends.**
Frame by frame (Sean's recording, 2026-10-20): at each tick the whole gold
disc dips dark and the old and new digits show on top of each other ("3"
over "2", "2" over "1") for 2 or 3 frames; the "Starts after N" caption
switches instantly, a frame ahead of the digit. At the start the disc fades
in over the 1/2 dots and the Again / I'm ready buttons (both visible), and at
the end the "1" ghosts over the restored dots and buttons. Suspect: the disc
remounts per digit (key on the number) with an enter/exit fade, and the
countdown and the step content crossfade instead of one replacing the other.
Expected: the disc stays put, only the digit changes (a quick swap or a
number roll), caption in step, and no overlap with the step content.
Fixed in 711d34b: the countdown disc is keyed by the visible index, so it stays mounted and only the digit changes; the caption follows the step. Not re-tested on device.

### ET-12 · bug · P2 · closed
**Settings > Language, Asia filter: the "Coming soon" list is cut and runs into the footer.**
Found by verify-monkey on wave-1017c (2026-10-20) and reproduced by hand: with
the Asia filter on, the Coming soon list is clipped and the Chinese row
collides with the "I UNDERSTAND" section. language-picker.tsx is not in the
wave diff, so main has it too. Evidence:
~/verify-evidence/monkey/wave-1017c-full2/pairs/074-settings_languages.png.
Fixed in 711d34b: settings/languages.tsx puts both pickers in one ScrollView with `inline` plain rows, instead of two fixed halves. language-picker.tsx is in the wave diff (the earlier note saying it was not is wrong). Not re-tested on device.

### ET-13 · bug · P2 · closed
**The intro can start on the wrong screen; a finished intro must never show again.**
A returning user (an account and a username already) could land on another
screen at launch (a deep link, a tab other than Home, a dev reload on a pushed
route) and the intro or a guide step would open over it, with its back-outs
and anchors pointing at the wrong screen. Reported by Sean, 2026-10-20.
Rule: guide not done (onboarding pending or `guideStep` before `done`) puts
the app on Home first, then starts; guide done shows no intro and no guide
step on any route. The server keeps no "intro done" flag per account, so a
fresh install of a returning user still sees onboarding (the mic and level
picks are per device); only `settings.json` on the device says the intro ran.
Fix on wave-1017c: `guideStartHome` in src/lib/guide.ts, called from the launch
effect in src/app/_layout.tsx and the resume effect in guide-host.tsx.
Fixed in 711d34b: `guideStartHome` (lib/guide.ts) is called from the launch effect in _layout.tsx and the resume effect in guide-host.tsx, so a finished intro never shows and an unfinished one starts on Home.


### ET-7 · crash · P0 · closed
**TestFlight build 14 crashes when a sheet opens in landscape.**
iOS abort in `__supportedInterfaceOrientations` while presenting the RN Modal of
`bottom-sheet.tsx`. That Modal is portrait-only by default, and YouTube fullscreen
locks the window to landscape, so any sheet opening there kills the app.
Reported by Sean (crash log), 2026-10-16. Fixed in 93f251e: `supportedOrientations` on the Modal (bottom-sheet.tsx:146) and the video leaves fullscreen before a help or explain sheet opens. Ships in the next TestFlight build.


### ET-5 · feature · P3 · closed
**A surface for the cat to stand on.**
The cat currently floats over the faint mountains. Give it something to sit/stand
on (a ledge, platform, cushion, rug, moonlit rock). Reported by Sean, 2026-10-14.
Routed to the Pre-Selector: 10 design variants in the Tide night-sky look,
converge over rounds to the best one, then hand the winner to the Animation
Maniac. Must sit under the cat without competing with it for focus (same taste
rules as the wardrobe scene).
Closed 2026-10-15: sea-rock stage in fd9b05b (cat-stage.tsx ROCK_*), depth pass 43dad2a.

### ET-6 · feature · P2 · closed
**Cat gaze: the cat looks where you touch.**
The cat's eyes (and a slight head tilt) follow the user's touch point anywhere on
the screen, easing back to centre on release. Reported by Sean, 2026-10-14.
Needs a look-at input in the .riv (requested from the Rive session: `lookX`/`lookY`
numbers, -1..1) that the app drives from the global touch position. App side:
capture touch, map to the cat's local -1..1 space, write to the inputs.
Closed 2026-10-15: fd9b05b (src/hooks/use-gaze.ts with dwell, kageneko-view.tsx drives lookX/lookY, updated kageneko.riv).

