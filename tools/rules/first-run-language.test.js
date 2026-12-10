// ET-30: a fresh install opens in the phone's language when the app is
// finished in it, and in English otherwise. `src/lib/app-languages.ts` has no
// imports, so it is transpiled with the repo's own TypeScript and loaded here
// (CI runs Node 20, which cannot load .ts on its own).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const ts = require('typescript');

const ROOT = path.join(__dirname, '..', '..');
const FILE = path.join(ROOT, 'src', 'lib', 'app-languages.ts');

function load() {
  const { outputText } = ts.transpileModule(fs.readFileSync(FILE, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  });
  const m = new Module(FILE);
  m._compile(outputText, FILE);
  return m.exports;
}

const { COMPLETE_LANGS, deviceAppLanguage, firstRunLanguages } = load();

test('every finished language is picked from its own device locale', () => {
  const tags = { en: 'en-US', he: 'he-IL', fr: 'fr-FR', pt: 'pt-BR', de: 'de-DE', es: 'es-MX', zh: 'zh-Hans-CN', ko: 'ko-KR', ja: 'ja-JP', ar: 'ar-EG' };
  for (const lang of COMPLETE_LANGS) assert.strictEqual(deviceAppLanguage([tags[lang]]), lang, lang);
});

test('regions, scripts, underscores and case do not matter', () => {
  assert.strictEqual(deviceAppLanguage(['zh-Hant-TW']), 'zh');
  assert.strictEqual(deviceAppLanguage(['pt-PT']), 'pt');
  assert.strictEqual(deviceAppLanguage(['de_AT']), 'de');
  assert.strictEqual(deviceAppLanguage(['JA']), 'ja');
  assert.strictEqual(deviceAppLanguage(['ar-u-nu-arab']), 'ar');
  assert.strictEqual(deviceAppLanguage(['iw-IL']), 'he');
});

test('the first finished language in the device order wins', () => {
  assert.strictEqual(deviceAppLanguage(['it-IT', 'de-DE', 'ja-JP']), 'de');
  assert.strictEqual(deviceAppLanguage(['ko-KR', 'en-US']), 'ko');
});

test('no finished language, or nothing usable, gives null', () => {
  assert.strictEqual(deviceAppLanguage(['it-IT', 'ru-RU']), null);
  assert.strictEqual(deviceAppLanguage([]), null);
  assert.strictEqual(deviceAppLanguage([null, undefined, '']), null);
});

test('first run: a Japanese, Arabic, Korean or German phone starts in that language', () => {
  for (const [tag, lang] of [['ja-JP', 'ja'], ['ar-SA', 'ar'], ['ko-KR', 'ko'], ['de-DE', 'de'], ['fr-CA', 'fr'], ['es-ES', 'es'], ['pt-BR', 'pt'], ['zh-CN', 'zh']]) {
    assert.deepStrictEqual(firstRunLanguages([tag]), { appLanguage: lang, understoodLanguage: 'en' }, tag);
  }
});

test('first run: a Hebrew phone gets the Hebrew pair onboarding would make', () => {
  assert.deepStrictEqual(firstRunLanguages(['he-IL']), { appLanguage: 'auto', understoodLanguage: 'he' });
});

test('first run: English or an unfinished language keeps the old defaults', () => {
  assert.deepStrictEqual(firstRunLanguages(['en-GB']), { appLanguage: 'auto', understoodLanguage: 'en' });
  assert.deepStrictEqual(firstRunLanguages(['it-IT']), { appLanguage: 'auto', understoodLanguage: 'en' });
  assert.deepStrictEqual(firstRunLanguages([]), { appLanguage: 'auto', understoodLanguage: 'en' });
});

test('an existing settings file is never reseeded from the device', () => {
  // The seed is read only where settings.ts finds no file at all; a parsed
  // file keeps its own appLanguage. Guard the wiring, not just the helper.
  const src = fs.readFileSync(path.join(ROOT, 'src', 'lib', 'settings.ts'), 'utf8');
  const calls = [...src.matchAll(/freshInstallDefaults\(\)/g)].length;
  assert.strictEqual(calls, 3, 'one definition, the cache seed and the missing-file read');
  assert.match(src, /if \(!\(await getInfoAsync\(FILE\)\)\.exists\) return fill\(freshInstallDefaults\(\)\);/);
  assert.doesNotMatch(src, /EXISTING_FILE_DEFAULTS: Settings = \{ \.\.\.DEFAULTS, \.\.\.firstRun/);
});
