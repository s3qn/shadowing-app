/**
 * The interface languages that are finished and offered. A language with a
 * catalogue folder but no entry here is hidden from the picker and ignored
 * by `resolveAppLanguage` and a stored pick. Append a code only once
 * `tools/rules/locale-parity.test.js` passes for it. Kept apart from
 * `i18n.ts` so `settings.ts` can read it without an import cycle.
 */
export const COMPLETE_LANGS = ['en', 'he', 'fr', 'pt', 'de', 'es', 'zh', 'ko', 'ja', 'ar'] as const;

/** Where each interface language is spoken, shown as information-only chips
 * on the App language cards. Labels stay in each country's own script. */
export const APP_LANGUAGE_REGIONS: Record<(typeof COMPLETE_LANGS)[number], { flag: string; label: string }[]> = {
  en: [
    { flag: '🇬🇧', label: 'UK' },
    { flag: '🇺🇸', label: 'US' },
    { flag: '🇦🇺', label: 'Australia' },
    { flag: '🇮🇳', label: 'India' },
  ],
  he: [{ flag: '🇮🇱', label: 'ישראל' }],
  fr: [
    { flag: '🇫🇷', label: 'France' },
    { flag: '🇨🇦', label: 'Canada' },
    { flag: '🇸🇳', label: 'Sénégal' },
  ],
  pt: [{ flag: '🇧🇷', label: 'Brasil' }],
  de: [
    { flag: '🇩🇪', label: 'Deutschland' },
    { flag: '🇦🇹', label: 'Österreich' },
    { flag: '🇨🇭', label: 'Schweiz' },
  ],
  es: [
    { flag: '🇪🇸', label: 'España' },
    { flag: '🇲🇽', label: 'México' },
    { flag: '🇦🇷', label: 'Argentina' },
  ],
  zh: [
    { flag: '🇨🇳', label: '简体' },
    { flag: '🇹🇼', label: '繁體' },
  ],
  ko: [{ flag: '🇰🇷', label: '대한민국' }],
  ja: [{ flag: '🇯🇵', label: '日本' }],
  ar: [
    { flag: '🇸🇦', label: 'السعودية' },
    { flag: '🇪🇬', label: 'مصر' },
    { flag: '🇲🇦', label: 'المغرب' },
  ],
};

export function isCompleteLang(v: string): boolean {
  return (COMPLETE_LANGS as readonly string[]).includes(v);
}

/**
 * The interface language a fresh install starts in, from the device's
 * preferred languages in the order the person ranked them (`getLocales()`
 * from expo-localization, or `navigator.languages` on the web). The first one
 * the app is finished in wins, so a phone set to Italian then German opens
 * in German. Only the language subtag counts: `zh-Hant-TW` is `zh`, `pt-PT`
 * is `pt`. Null when none of them is offered, and the app stays on English.
 */
export function deviceAppLanguage(tags: readonly (string | null | undefined)[]): (typeof COMPLETE_LANGS)[number] | null {
  for (const tag of tags) {
    if (typeof tag !== 'string') continue;
    const code = tag.trim().toLowerCase().split(/[-_]/)[0] ?? '';
    // `iw` is the code Android used for Hebrew before it moved to `he`.
    const lang = code === 'iw' ? 'he' : code;
    if (isCompleteLang(lang)) return lang as (typeof COMPLETE_LANGS)[number];
  }
  return null;
}

/**
 * The language pair a fresh install starts with, before anyone has picked
 * anything. Hebrew is also the one language besides English that the app
 * explains in, so a Hebrew phone starts with Hebrew understood and the
 * interface on 'auto', the pair onboarding would make. Any other finished
 * language is an explicit interface pick: on 'auto' it would follow the
 * understood language back to English. English, or a language the app does
 * not have, keeps today's defaults.
 */
export function firstRunLanguages(tags: readonly (string | null | undefined)[]): {
  appLanguage: 'auto' | (typeof COMPLETE_LANGS)[number];
  understoodLanguage: 'en' | 'he';
} {
  const lang = deviceAppLanguage(tags);
  if (lang === 'he') return { appLanguage: 'auto', understoodLanguage: 'he' };
  if (!lang || lang === 'en') return { appLanguage: 'auto', understoodLanguage: 'en' };
  return { appLanguage: lang, understoodLanguage: 'en' };
}
