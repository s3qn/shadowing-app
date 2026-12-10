/**
 * The few settings the app keeps on the device, as one JSON file in the app's
 * document directory. Small enough that a storage library would be overkill.
 * Keeps the voice, blind mode, the reading display, pitch marks, the player's
 * default repeat count and pause, the speech register for new islands, and the Auto Echo toggles.
 */

import { documentDirectory, getInfoAsync, readAsStringAsync, writeAsStringAsync } from 'expo-file-system/legacy';
import { getLocales } from 'expo-localization';

import { SPEED_MAX, SPEED_MIN } from '@/constants/theme';
import { firstRunLanguages, isCompleteLang } from '@/lib/app-languages';
import { defaultSpeaker, enabledLanguages, getLanguage, isEnabledLanguage, LANGUAGE_IDS, type LanguageCode } from '@/lib/languages';
import { LADDER_PACE_OPTIONS, type LadderPace } from '@/lib/pass-programme';

export const DEFAULT_VOICE = 3;
// languages: VOICEVOX style id for Japanese, Kokoro voice ids for en, es, fr
// and pt, worker-engine ids for de and he (BlueTTS), ko and zh (MeloTTS) and ar
// (Nabra). Kept in sync with `backend/tts_registry.py`'s `DEFAULT_VOICE`; the
// live answer from `/shadow/beta` (`defaultSpeaker` in languages.ts) wins when it has one.
export const DEFAULT_VOICE_BY_LANGUAGE: Record<LearningLanguage, number> = {
  ja: DEFAULT_VOICE,
  en: 10001,
  es: 10011,
  fr: 10021,
  pt: 10031,
  zh: 11102,
  de: 11001,
  he: 11002,
  ko: 11101,
  ar: 11201,
};
const DEFAULT_BLIND = false;
const DEFAULT_HIDE_ENGLISH = false;

/** How many times the player plays each line before moving to the next. */
export const TIMES_MIN = 1;
export const TIMES_MAX = 5;
/** Silence after every play, in ms: between the repeats of a line and before
 * the next line. It is also Auto Echo's Echo step (it replaced the old Lag
 * setting). The backend's line audio pad allows up to the same maximum. */
export const PAUSE_STEP_MS = 500;
export const PAUSE_MAX_MS = 10000;
const DEFAULT_DEFAULT_TIMES = 1;
const DEFAULT_DEFAULT_PAUSE = 0;

function isTimes(v: unknown): v is number {
  return typeof v === 'number' && Number.isInteger(v) && v >= TIMES_MIN && v <= TIMES_MAX;
}

function isPause(v: unknown): v is number {
  return typeof v === 'number' && v >= 0 && v <= PAUSE_MAX_MS && v % PAUSE_STEP_MS === 0;
}

export const READING_OPTIONS = ['off', 'furigana', 'kana', 'romaji'] as const;
export type ReadingMode = (typeof READING_OPTIONS)[number];
const DEFAULT_READING: ReadingMode = 'furigana';
const DEFAULT_PITCH = true;

export const GUIDE_STEPS = ['home', 'add', 'listen', 'shadow', 'prep', 'solo', 'topics', 'size', 'practice', 'levelup', 'tour', 'cat', 'wardrobe', 'ranks', 'free', 'beta', 'done'] as const;
export type GuideStep = (typeof GUIDE_STEPS)[number];
/** BL-58 level pick on Let's start: which "First steps" island POST /shadow/starter seeds. */
export const STARTER_LEVELS = ['new', 'some'] as const;
export type StarterLevel = (typeof STARTER_LEVELS)[number];

/** Sentences a practice session can hold, smallest first. */
export const SESSION_SIZES = [5, 10, 20, 30] as const;
export type SessionSize = (typeof SESSION_SIZES)[number];

// Minutes of practice a day the learner aims for, picked in onboarding and
// shown on Home as today's target.
export const DAILY_GOAL_OPTIONS = [5, 10, 20] as const;
export type DailyGoalMinutes = (typeof DAILY_GOAL_OPTIONS)[number];
const DEFAULT_DAILY_GOAL: DailyGoalMinutes = 10;

export const REGISTER_OPTIONS = ['polite', 'casual'] as const;
export type Register = (typeof REGISTER_OPTIONS)[number];
export const DEFAULT_REGISTER: Register = 'polite';

const DEFAULT_DEFAULT_SPEED = 1;
export const GRAMMAR_LEVELS = ['N5', 'N4', 'N3', 'N2', 'N1'] as const;
export type GrammarLevel = (typeof GRAMMAR_LEVELS)[number];
export function isGrammarLevel(v: unknown): v is GrammarLevel {
  return typeof v === 'string' && (GRAMMAR_LEVELS as readonly string[]).includes(v);
}
const DEFAULT_GRAMMAR_LEVEL: GrammarLevel | null = null;
// Written with every settings file. A file without it predates the 1.0
// default speed, so a stored 0.5 there is the old default, not a choice.
const SETTINGS_VERSION = 1;
const DEFAULT_HAPTICS = true;
const DEFAULT_SKY_ALWAYS_NIGHT = false;
const DEFAULT_KEEP_AWAKE = true;
/** Local hours the evening streak reminder can fire at. */
export const STREAK_REMINDER_HOURS = [18, 19, 20, 21, 22] as const;
const DEFAULT_STREAK_REMINDER_HOUR = 20;

// The languages the backend generates islands in today come from
// `/shadow/beta` (`enabledLanguages()` in `src/lib/languages.ts`), which also
// holds the catalogue: the single source of truth for what `learningLanguage`
// can hold.
// A plain string, not a union: a "coming soon" pick from the catalogue is
// stored here as-is, so it can hold any catalogue id. Use `toIslandLanguage()`
// wherever the value has to be one the backend can actually generate.
export type LearningLanguage = string;
const DEFAULT_LEARNING_LANGUAGE: LearningLanguage = 'ja';

export const UNDERSTOOD_LANGUAGE_OPTIONS = ['he', 'en'] as const;
// Also widened to the catalogue: any id with `understandable: true`.
export type UnderstoodLanguage = string;
const DEFAULT_UNDERSTOOD_LANGUAGE: UnderstoodLanguage = 'en';

// The interface language: 'auto' follows `understoodLanguage`, or an explicit
// pick from `src/lib/i18n.ts`'s `LOCALES` (only the ones in `COMPLETE_LANGS`).
// A fresh install starts from the phone's language (`freshInstallDefaults`).
// A plain string rather than that union, so `src/lib/i18n.ts` (which needs
// `Settings`) is not imported back into this file.
export type AppLanguage = string;
const DEFAULT_APP_LANGUAGE: AppLanguage = 'auto';

export type Settings = {
  /** Voice remembered per learning language, so switching languages does not
   * lose Japanese's pick. Missing entries fall back to `DEFAULT_VOICE_BY_LANGUAGE`. */
  voices: Partial<Record<LearningLanguage, number>>;
  blind: boolean;
  hideEnglish: boolean;
  reading: ReadingMode;
  pitch: boolean;
  /** Speech register for newly generated islands: です/ます polite, or plain
   * casual form. Remembered so the next recording and Regenerate match. */
  register: Register;
  autoEcho: boolean;
  autoRecord: boolean;
  /** How long the ladder announces and counts each stage, and how often Memorise and Say repeat. */
  ladderPace: LadderPace;
  /** Sentences in a practice session: 5, 10, 20 or 30. */
  sessionSize: SessionSize;
  /** Record hides the sentence for the one recorded take. Off keeps it in view. */
  blindTake: boolean;
  /** Playback speed a new island's player opens at, `SPEED_MIN`-`SPEED_MAX`. */
  defaultSpeed: number;
  /** JLPT level the Phrases grammar rail last settled on. Null until the learner picks one. */
  grammarLevel: GrammarLevel | null;
  /** Plays per line a new island's player opens with. */
  defaultTimes: number;
  /** Pause after each play a new island's player opens with. */
  defaultPauseMs: number;
  /** Minutes of practice a day the learner aims for. Home shows it as the
   * target next to today's minutes. */
  dailyGoalMinutes: DailyGoalMinutes;
  /** Haptic feedback on presses, across the whole app. */
  hapticsEnabled: boolean;
  /** Sky always shows the night palette instead of following the clock. */
  skyAlwaysNight: boolean;
  /** Keeps the screen from locking while the island player is open. */
  keepAwake: boolean;
  /** Local date (YYYY-MM-DD) Home last ran its opening wave-in animation, so
   * it only plays once per day. */
  homeWaveDate: string;
  /** Language new islands are generated in. Fills the backend's `language` field. */
  learningLanguage: LearningLanguage;
  /** Language the learner already understands. Fills the backend's `native` field. */
  understoodLanguage: UnderstoodLanguage;
  /** Interface language: `'auto'` follows `understoodLanguage`, or an
   * explicit `LOCALES` key. Learning content is never translated. */
  appLanguage: AppLanguage;
  /** Whether the first-run onboarding flow has been shown. False only for a
   * truly fresh install; an existing settings file from before this key
   * existed is treated as already onboarded. */
  onboarded: boolean;
  /** BL-56 first-run guide moment ('done' for any file from before it). */
  guideStep: GuideStep;
  /** The beta note (guide step 'beta') has been heard once; false for a file from before it. */
  betaNoteSeen: boolean;
  /** The guide's first island, so a cold start resumes on it. */
  guideIslandId: string;
  /** The level picked on Let's start ('new' for any file from before it). */
  starterLevel: StarterLevel;
  /** Home and Practice show every language mixed together (Home with a
   * language pill), instead of only `learningLanguage`. Off by default. */
  showAllLanguages: boolean;
  /** Evening "streak at risk" notification on a day not practised yet while a streak runs. */
  streakReminder: boolean;
  /** Local hour the reminder fires at, one of `STREAK_REMINDER_HOURS`. */
  streakReminderHour: number;
  /** Home's one-time reminder offer was answered or dismissed. */
  streakReminderAsked: boolean;
  /** Format marker, `SETTINGS_VERSION` once this build has written the file. */
  version: number;
};

const FILE = `${documentDirectory ?? ''}settings.json`;
const DEFAULT_SHOW_ALL_LANGUAGES = false;
const DEFAULTS: Settings = {
  voices: {},
  blind: DEFAULT_BLIND,
  hideEnglish: DEFAULT_HIDE_ENGLISH,
  reading: DEFAULT_READING,
  pitch: DEFAULT_PITCH,
  register: DEFAULT_REGISTER,
  autoEcho: true,
  autoRecord: true,
  ladderPace: 'steady',
  sessionSize: 20,
  blindTake: true,
  defaultSpeed: DEFAULT_DEFAULT_SPEED,
  grammarLevel: DEFAULT_GRAMMAR_LEVEL,
  defaultTimes: DEFAULT_DEFAULT_TIMES,
  defaultPauseMs: DEFAULT_DEFAULT_PAUSE,
  dailyGoalMinutes: DEFAULT_DAILY_GOAL,
  hapticsEnabled: DEFAULT_HAPTICS,
  skyAlwaysNight: DEFAULT_SKY_ALWAYS_NIGHT,
  keepAwake: DEFAULT_KEEP_AWAKE,
  homeWaveDate: '',
  learningLanguage: DEFAULT_LEARNING_LANGUAGE,
  understoodLanguage: DEFAULT_UNDERSTOOD_LANGUAGE,
  appLanguage: DEFAULT_APP_LANGUAGE,
  // Only a missing settings file (a truly fresh install) defaults to false:
  // see the `onboarded: true` overrides below for a file that exists but
  // predates this key.
  onboarded: false,
  guideStep: 'done',
  betaNoteSeen: false,
  guideIslandId: '',
  starterLevel: 'new',
  showAllLanguages: DEFAULT_SHOW_ALL_LANGUAGES,
  streakReminder: false,
  streakReminderHour: DEFAULT_STREAK_REMINDER_HOUR,
  streakReminderAsked: false,
  version: SETTINGS_VERSION,
};
// A file exists but is corrupt or not an object: it was written by some
// earlier version of the app, so this is not a fresh install. Same defaults
// as a missing file, except onboarded is already true.
const EXISTING_FILE_DEFAULTS: Settings = { ...DEFAULTS, onboarded: true };

/** The defaults for a fresh install (no settings file yet): the same, except
 * the app starts in the phone's language (`firstRunLanguages`). An existing
 * file is never reseeded, so a language someone picked stays as it is. */
function freshInstallDefaults(): Settings {
  return { ...DEFAULTS, ...firstRunLanguages(deviceLocaleTags()) };
}

function deviceLocaleTags(): string[] {
  try {
    return getLocales().map((l) => l.languageTag);
  } catch {
    return [];
  }
}

// Last settings read from disk, kept for callers that need a value
// synchronously (a `useState` initializer can't await). Starts at the
// defaults and is refreshed by every `read()`, so it is accurate as soon as
// anything in the app has called `getSettings()` once.
// Seeded with the fresh-install defaults, so a sync reader before the first
// read already sees the phone's language rather than flashing English.
let cache: Settings = freshInstallDefaults();

// Callers that need to react the moment a setting changes, rather than the
// next time they happen to re-render or re-focus: the sky palette is the
// one so far ("Always night sky" used to only take effect on its next
// 5-minute poll).
const listeners = new Set<() => void>();

/** Runs `listener` after every settings write, and after a read that changes
 * the cached values (the first read after launch). Returns an unsubscribe function. */
export function subscribeSettings(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function notifySettingsChanged(): void {
  for (const listener of listeners) listener();
}

// Stores what a read found and tells subscribers when it differs from the
// cache, so a screen that read `getSettingsSync()` before the first read
// finished (Home's language filter at cold start) picks up the saved values.
function fill(next: Settings): Settings {
  const changed = JSON.stringify(next) !== JSON.stringify(cache);
  cache = next;
  if (changed) notifySettingsChanged();
  return next;
}

// Files written before Times and Pause replaced the Repeat mode and Lag:
// Repeat Line (loop this line) opens at 2x, anything else at 1x.
function migrateTimes(old: unknown): number {
  return old === 'line' ? 2 : DEFAULT_DEFAULT_TIMES;
}

// The old Lag (0 to 1000 ms) becomes the nearest pause step, ties going up.
function migratePause(oldLag: unknown): number {
  if (typeof oldLag !== 'number' || !Number.isFinite(oldLag)) return DEFAULT_DEFAULT_PAUSE;
  const ms = Math.round(oldLag / PAUSE_STEP_MS) * PAUSE_STEP_MS;
  return Math.min(PAUSE_MAX_MS, Math.max(0, ms));
}

// Files written before the voice picker split by learning language: the one
// VOICEVOX id becomes `voices.ja`, since VOICEVOX only ever spoke Japanese.
function parseVoices(raw: unknown, legacyVoice: unknown): Partial<Record<LearningLanguage, number>> {
  const voices: Partial<Record<LearningLanguage, number>> = {};
  if (raw && typeof raw === 'object') {
    for (const lang of LANGUAGE_IDS) {
      const v = (raw as Record<string, unknown>)[lang];
      if (typeof v === 'number') voices[lang] = v;
    }
  }
  if (voices.ja === undefined && typeof legacyVoice === 'number') voices.ja = legacyVoice;
  return voices;
}

// Defaults when there is no file yet, or when its JSON is corrupt (nothing in
// it can be recovered then). An I/O error reading an existing file throws, so
// a write never replaces a saved voice with defaults over a passing failure.
async function read(): Promise<Settings> {
  if (!(await getInfoAsync(FILE)).exists) return fill(freshInstallDefaults());
  const raw = await readAsStringAsync(FILE);
  // `lagMs`, `defaultRepeat` and `voice` are only read to migrate an older file.
  let parsed: (Partial<Settings> & { lagMs?: unknown; defaultRepeat?: unknown; voice?: unknown }) | null;
  try {
    parsed = JSON.parse(raw) as typeof parsed;
  } catch {
    return fill({ ...EXISTING_FILE_DEFAULTS });
  }
  if (typeof parsed !== 'object' || parsed === null) return fill({ ...EXISTING_FILE_DEFAULTS });
  return fill({
    voices: parseVoices(parsed.voices, parsed.voice),
    blind: parsed.blind === true,
    hideEnglish: parsed.hideEnglish === true,
    reading: READING_OPTIONS.includes(parsed.reading as ReadingMode) ? (parsed.reading as ReadingMode) : DEFAULT_READING,
    pitch: parsed.pitch !== false,
    register: REGISTER_OPTIONS.includes(parsed.register as Register) ? (parsed.register as Register) : DEFAULT_REGISTER,
    autoEcho: parsed.autoEcho !== false,
    autoRecord: parsed.autoRecord !== false,
    ladderPace: LADDER_PACE_OPTIONS.includes(parsed.ladderPace as LadderPace) ? (parsed.ladderPace as LadderPace) : 'steady',
    sessionSize: SESSION_SIZES.includes(parsed.sessionSize as SessionSize) ? (parsed.sessionSize as SessionSize) : 20,
    blindTake: parsed.blindTake !== false,
    // A file from before `version` holding 0.5 kept the old default: reset it
    // to 1.0. The next write stamps the version, so a 0.5 picked after that stays.
    defaultSpeed:
      typeof parsed.defaultSpeed === 'number' && parsed.defaultSpeed >= SPEED_MIN && parsed.defaultSpeed <= SPEED_MAX
        ? typeof parsed.version !== 'number' && Math.abs(parsed.defaultSpeed - 0.5) < 0.001
          ? DEFAULT_DEFAULT_SPEED
          : parsed.defaultSpeed
        : DEFAULT_DEFAULT_SPEED,
    grammarLevel: isGrammarLevel(parsed.grammarLevel) ? parsed.grammarLevel : DEFAULT_GRAMMAR_LEVEL,
    defaultTimes: isTimes(parsed.defaultTimes)
      ? parsed.defaultTimes
      : typeof parsed.defaultTimes === 'number' && parsed.defaultTimes > TIMES_MAX
        ? TIMES_MAX
        : migrateTimes(parsed.defaultRepeat),
    defaultPauseMs: isPause(parsed.defaultPauseMs) ? parsed.defaultPauseMs : migratePause(parsed.lagMs),
    dailyGoalMinutes: (DAILY_GOAL_OPTIONS as readonly number[]).includes(parsed.dailyGoalMinutes as number)
      ? (parsed.dailyGoalMinutes as DailyGoalMinutes)
      : DEFAULT_DAILY_GOAL,
    hapticsEnabled: parsed.hapticsEnabled !== false,
    skyAlwaysNight: parsed.skyAlwaysNight === true,
    keepAwake: parsed.keepAwake !== false,
    homeWaveDate: typeof parsed.homeWaveDate === 'string' ? parsed.homeWaveDate : '',
    // Validated against the catalogue's `learnable` flag, not just presence:
    // a "coming soon" pick (Italian, Russian...) stored by an older build
    // would otherwise keep showing in Settings while `toIslandLanguage`
    // narrowed it to 'ja' at every use site. Falling back here keeps the
    // ticked pick the one islands use.
    learningLanguage:
      typeof parsed.learningLanguage === 'string' && getLanguage(parsed.learningLanguage)?.learnable
        ? parsed.learningLanguage
        : DEFAULT_LEARNING_LANGUAGE,
    understoodLanguage:
      typeof parsed.understoodLanguage === 'string' && getLanguage(parsed.understoodLanguage)?.understandable
        ? parsed.understoodLanguage
        : DEFAULT_UNDERSTOOD_LANGUAGE,
    // 'auto' or a key of `LOCALES` (kept as a local list here, see the
    // `AppLanguage` comment above): anything else falls back to 'auto'.
    appLanguage:
      typeof parsed.appLanguage === 'string' &&
      (parsed.appLanguage === 'auto' || isCompleteLang(parsed.appLanguage))
        ? parsed.appLanguage
        : DEFAULT_APP_LANGUAGE,
    // A file from before this key existed has no `onboarded` field at all:
    // that is Sean's phone and every install so far, so it counts as already
    // onboarded. Only a missing file (handled above) defaults to false.
    onboarded: typeof parsed.onboarded === 'boolean' ? parsed.onboarded : true,
    guideStep: GUIDE_STEPS.includes(parsed.guideStep as GuideStep) ? (parsed.guideStep as GuideStep) : 'done',
    betaNoteSeen: parsed.betaNoteSeen === true,
    guideIslandId: typeof parsed.guideIslandId === 'string' ? parsed.guideIslandId : '',
    starterLevel: STARTER_LEVELS.includes(parsed.starterLevel as StarterLevel) ? (parsed.starterLevel as StarterLevel) : 'new',
    showAllLanguages: parsed.showAllLanguages === true,
    streakReminder: parsed.streakReminder === true,
    streakReminderHour: (STREAK_REMINDER_HOURS as readonly number[]).includes(parsed.streakReminderHour as number)
      ? (parsed.streakReminderHour as number)
      : DEFAULT_STREAK_REMINDER_HOUR,
    streakReminderAsked: parsed.streakReminderAsked === true,
    version: SETTINGS_VERSION,
  });
}

// For display: a broken file shows the defaults instead of failing the screen.
// A read that throws means the file is there, so this is not a fresh install:
// onboarded stays true rather than sending the learner back to onboarding.
async function readOrDefaults(): Promise<Settings> {
  try {
    return await read();
  } catch {
    return { ...EXISTING_FILE_DEFAULTS };
  }
}

async function write(next: Settings): Promise<void> {
  await writeAsStringAsync(FILE, JSON.stringify(next));
}

// Serializes writes so two quick setter calls (Blind then a Reading pick) merge
// onto the latest state instead of racing and dropping one of them. The chain
// itself never rejects, so one failed write does not block every later one.
let pending: Promise<void> = Promise.resolve();

function update(patch: Partial<Settings>): Promise<void> {
  const run = pending.then(async () => {
    let current: Settings;
    try {
      current = await read();
    } catch {
      // The file is there but reading it failed: skip the write rather than
      // overwrite what it holds with defaults.
      return;
    }
    const next = { ...current, ...patch };
    await write(next);
    // read() above already refreshed the cache from disk (notifying only if
    // disk differed from it), but that predates this patch: apply it too, so a sync reader (getSettingsSync, used on
    // the haptics hot path) sees the change right after the setter returns
    // instead of waiting for the next getSettings() call.
    cache = next;
    notifySettingsChanged();
  });
  pending = run.catch(() => {});
  return run;
}

/** Everything remembered on the phone: voice, blind mode, the reading display, pitch marks and the player defaults. */
export async function getSettings(): Promise<Settings> {
  return pending.then(readOrDefaults);
}

/**
 * The last settings read from disk, without waiting on the file. For a
 * `useState` initializer, which must run synchronously: it is accurate once
 * anything in the app has called `getSettings()` (or this) at least once,
 * and falls back to the defaults before that.
 */
export function getSettingsSync(): Settings {
  return cache;
}

/** Voice used for new islands in `language` (the current learning language by
 * default): a VOICEVOX style id for `ja`, a Kokoro voice id for `es`/`en`. A
 * "coming soon" language (see `src/lib/languages.ts`) narrows to `'ja'` here
 * too, the same fallback `toIslandLanguage` uses, so a learner
 * who picked one still gets a voice list instead of `undefined`. */
export async function getVoice(language?: LanguageCode): Promise<number> {
  const settings = await pending.then(readOrDefaults);
  // A passed language is already narrowed by the caller, which sends that same
  // value with the request: narrowing again after the await could differ.
  const lang = language ?? toIslandLanguage(settings.learningLanguage);
  return settings.voices[lang] ?? defaultSpeaker(lang) ?? DEFAULT_VOICE_BY_LANGUAGE[lang] ?? DEFAULT_VOICE;
}

/** Speech register used for new islands. */
export async function getRegister(): Promise<Register> {
  return (await pending.then(readOrDefaults)).register;
}

/** Remembers `styleId` as the voice for `language` (the current learning
 * language by default), leaving every other language's pick alone. Narrows a
 * "coming soon" language to `'ja'` first, same as `getVoice`, so the pick
 * lands on a language islands are actually built in. */
export async function setVoice(styleId: number, language?: LearningLanguage): Promise<void> {
  const current = await pending.then(readOrDefaults);
  const lang = toIslandLanguage(language ?? current.learningLanguage);
  await update({ voices: { ...current.voices, [lang]: styleId } });
}

export async function setBlind(blind: boolean): Promise<void> {
  await update({ blind });
}

export async function setHideEnglish(hideEnglish: boolean): Promise<void> {
  await update({ hideEnglish });
}

export async function setReading(reading: ReadingMode): Promise<void> {
  await update({ reading });
}

export async function setPitch(pitch: boolean): Promise<void> {
  await update({ pitch });
}

export async function setRegister(register: Register): Promise<void> {
  await update({ register });
}

export async function setAutoEcho(autoEcho: boolean): Promise<void> {
  await update({ autoEcho });
}

export async function setAutoRecord(autoRecord: boolean): Promise<void> {
  await update({ autoRecord });
}

export async function setLadderPace(ladderPace: LadderPace): Promise<void> {
  await update({ ladderPace });
}

export async function setSessionSize(sessionSize: SessionSize): Promise<void> {
  await update({ sessionSize });
}

export async function setBlindTake(blindTake: boolean): Promise<void> {
  await update({ blindTake });
}

export async function setDefaultSpeed(defaultSpeed: number): Promise<void> {
  await update({ defaultSpeed });
}

export async function setGrammarLevel(grammarLevel: GrammarLevel): Promise<void> {
  await update({ grammarLevel });
}

export async function setDefaultTimes(defaultTimes: number): Promise<void> {
  await update({ defaultTimes });
}

export async function setDefaultPauseMs(defaultPauseMs: number): Promise<void> {
  await update({ defaultPauseMs });
}

/** Remembers the daily practice goal in minutes. */
export async function setDailyGoalMinutes(dailyGoalMinutes: DailyGoalMinutes): Promise<void> {
  await update({ dailyGoalMinutes });
}

export async function setHaptics(hapticsEnabled: boolean): Promise<void> {
  await update({ hapticsEnabled });
}

export async function setSkyAlwaysNight(skyAlwaysNight: boolean): Promise<void> {
  await update({ skyAlwaysNight });
}

export async function setKeepAwake(keepAwake: boolean): Promise<void> {
  await update({ keepAwake });
}

export async function setHomeWaveDate(homeWaveDate: string): Promise<void> {
  await update({ homeWaveDate });
}

/** Ignores a "coming soon" catalogue pick (not enabled for this device): the
 * current value stays, so `learningLanguage` can never hold a language the app
 * does not actually generate islands in. `language-picker.tsx` already stops a
 * learn-mode tap from reaching this for such a pick; this guard is the last
 * line so no other caller can reintroduce the old tick-versus-behaviour
 * mismatch by calling this directly. */
export async function setLearningLanguage(learningLanguage: LearningLanguage): Promise<void> {
  if (!isEnabledLanguage(learningLanguage)) return;
  await update({ learningLanguage });
}

/** The learning language a Practice session keeps, or undefined when the
 * learner picked "Show all languages". */
export function sessionLanguage(): LanguageCode | undefined {
  const s = getSettingsSync();
  return s.showAllLanguages ? undefined : toIslandLanguage(s.learningLanguage);
}

/** The learning language to actually send a new island's generation request
 * in: the stored pick if this device may generate it (`enabledLanguages()`),
 * else the first enabled code. A pick that is not enabled (a "coming soon"
 * row, or a code a previous build allowed and this one gates) stays in
 * `learningLanguage` as-is, so the picker still shows it and it counts as
 * demand. Also narrows the type to what the backend's request functions
 * expect, since a widened catalogue id otherwise only typechecks as `string`. */
export function toIslandLanguage(id: LearningLanguage): LanguageCode {
  if (isEnabledLanguage(id)) return id;
  return enabledLanguages()[0] ?? 'ja';
}

/** Same idea as `toIslandLanguage`, for the language the learner understands.
 * Every catalogue entry marked `understandable: true` is already `he` or
 * `en` (see `read()`'s validation), so this only matters if that ever
 * changes without every backend call site widening in step. */
export function toNativeLanguage(id: UnderstoodLanguage): 'he' | 'en' {
  return (UNDERSTOOD_LANGUAGE_OPTIONS as readonly string[]).includes(id) ? (id as 'he' | 'en') : 'en';
}

// Same guard as `setLearningLanguage`, kept for symmetry: the understand
// picker never lists a non-`understandable` entry in the first place (see
// `language-picker.tsx`'s `understand` mode filter), so this should never
// actually reject anything today.
export async function setUnderstoodLanguage(understoodLanguage: UnderstoodLanguage): Promise<void> {
  if (!getLanguage(understoodLanguage)?.understandable) return;
  await update({ understoodLanguage });
}

/** Sets the interface language: `'auto'` to follow `understoodLanguage`
 * again, or an explicit `LOCALES` key. */
export async function setAppLanguage(appLanguage: AppLanguage): Promise<void> {
  await update({ appLanguage });
}

export async function setOnboarded(onboarded: boolean): Promise<void> {
  await update({ onboarded });
}

export async function setBetaNoteSeen(betaNoteSeen: boolean): Promise<void> {
  await update({ betaNoteSeen });
}

export async function setGuideStep(guideStep: GuideStep): Promise<void> {
  await update({ guideStep });
}

export async function setGuideIslandId(guideIslandId: string): Promise<void> {
  await update({ guideIslandId });
}

export async function setStarterLevel(starterLevel: StarterLevel): Promise<void> {
  await update({ starterLevel });
}

export async function setShowAllLanguages(showAllLanguages: boolean): Promise<void> {
  await update({ showAllLanguages });
}

export async function setStreakReminder(streakReminder: boolean): Promise<void> {
  await update({ streakReminder });
}

/** Ignores an hour outside `STREAK_REMINDER_HOURS`. */
export async function setStreakReminderHour(streakReminderHour: number): Promise<void> {
  if (!(STREAK_REMINDER_HOURS as readonly number[]).includes(streakReminderHour)) return;
  await update({ streakReminderHour });
}

export async function setStreakReminderAsked(streakReminderAsked: boolean): Promise<void> {
  await update({ streakReminderAsked });
}
