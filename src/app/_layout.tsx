import { Stack, usePathname, useRouter, useSegments } from 'expo-router';
import * as ScreenOrientation from 'expo-screen-orientation';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import { Platform, Text, View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { useReducedMotion } from 'react-native-reanimated';
import { SafeAreaInsetsContext, useSafeAreaInsets } from 'react-native-safe-area-context';

import { PrismButton } from '@/components/prism/prism-button';
import { CardMorphOverlay } from '@/components/card-morph-overlay';
import { SessionCelebration, StreakUpMoment, XpToast } from '@/components/session-celebration';
import { StreakBrokenSheet } from '@/components/streak-sheet';
import { ConfirmSheetHost } from '@/components/confirm-sheet-host';
import { NoEnergyHost } from '@/components/no-energy-host';
import { SupportSheetHost } from '@/components/support-sheet';
import { GuideHost } from '@/components/onboarding/guide-host';
import { LoadingOverlay } from '@/components/loading-overlay';
import { ReviewTour } from '@/components/review-tour';
import { UpdateGate, centerStyles } from '@/components/update-gate';
import { tide } from '@/constants/theme';
import { getUsername } from '@/lib/api';
import { loadSession, onSessionLost } from '@/lib/auth';
import { loadDeviceId } from '@/lib/device';
import { getBetaSync, loadBetaCache, refreshBeta, useBetaFeatures } from '@/lib/beta';
import { noteRoute, useFeedbackFlush } from '@/lib/feedback';
import { flushJourney, trackError, useJourney } from '@/lib/journey';
import { loadOfflineIndex } from '@/lib/offline-islands'; // offline-islands
import { type GuideStep, guideStartHome, useGuideStep } from '@/lib/guide';
import { useDir, useT } from '@/lib/i18n';
import { clearCelebration, clearLevelUp, clearStreakMoment, clearXpToast, isSessionActive, useCelebration, usePendingLevelUp, useStreakMoment, useXpToast } from '@/lib/level-up-store';
import { getSettings } from '@/lib/settings';
import { startStreakReminderSync } from '@/lib/streak-reminder';

SplashScreen.preventAutoHideAsync();

// On iPadOS an iPhone app runs in a resizable window with rounded corners and
// no bottom inset, so a footer button at `insets.bottom + 16` sat in the
// corner (App Review, Guideline 4). Every screen reads its bottom inset from
// here, so a floor on iOS keeps bottom controls clear of the window's edge.
const MIN_BOTTOM_INSET = 24;

function BottomInsetFloor({ children }: { children: ReactNode }) {
  const insets = useSafeAreaInsets();
  const floored = Platform.OS === 'ios' && insets.bottom < MIN_BOTTOM_INSET;
  const value = useMemo(() => (floored ? { ...insets, bottom: MIN_BOTTOM_INSET } : insets), [floored, insets]);
  return <SafeAreaInsetsContext.Provider value={value}>{children}</SafeAreaInsetsContext.Provider>;
}

// Routes that are a practice session: a level-up waits until none is focused.
const PRACTICE_ROUTES = new Set(['island/[id]', 'record', 'drive', 'video', 'podcast']);
// The first-run guide's own moments: no summary or XP pop over them (moment 6 is its own level-up).
const GUIDE_QUIET = new Set<GuideStep>(['listen', 'shadow', 'topics', 'size', 'practice', 'levelup']);

/** The session summary as soon as a session ends; a level-up from anywhere else once the user has left every practice screen; else the XP toast. */
const celebrationKeys = new WeakMap<object, number>();
let nextCelebrationKey = 0;
function celebrationKey(c: object): number {
  let key = celebrationKeys.get(c);
  if (key === undefined) celebrationKeys.set(c, (key = ++nextCelebrationKey));
  return key;
}

function LevelUpHost() {
  const pending = usePendingLevelUp();
  const celebration = useCelebration();
  const streak = useStreakMoment();
  const toast = useXpToast();
  const segments = useSegments() as string[];
  const guideStep = useGuideStep();
  const beta = useBetaFeatures().beta;
  // beta-gate: XP, level-ups and streak moments are beta. Whatever queues up for a regular user is dropped, so a later flip never replays it.
  useEffect(() => {
    if (beta) return;
    if (pending) clearLevelUp();
    if (streak) clearStreakMoment();
    if (toast.n > 0) clearXpToast();
    if (celebration && !celebration.recap) clearCelebration();
  }, [beta, pending, streak, toast, celebration]);
  if (GUIDE_QUIET.has(guideStep)) return null;
  // A regular user still gets the session summary (the shadowing recap), nothing else.
  if (!beta) return celebration?.recap ? <SessionCelebration key={celebrationKey(celebration)} c={celebration} levelUp={null} /> : null;
  if (celebration) return <SessionCelebration key={celebrationKey(celebration)} c={celebration} levelUp={pending} />;
  const first = segments[0] ?? '';
  // island/[id] is one route name across two segments.
  const route = first === 'island' ? 'island/[id]' : first;
  if (PRACTICE_ROUTES.has(route)) return <XpToast />;
  if (pending) return <SessionCelebration c={null} levelUp={pending} />;
  // After any level-up: the streak moment (up full screen, broken as a sheet).
  if (streak && isSessionActive()) return <XpToast />;
  if (streak?.kind === 'up') return <StreakUpMoment key={`up${streak.streak}`} streak={streak.streak} milestone={streak.milestone} />;
  if (streak?.kind === 'broken') return <StreakBrokenSheet key={`broken${streak.lost}`} lost={streak.lost} />;
  return <XpToast />;
}

/** expo-router renders this for any uncaught render error under the root layout, so a release build shows a message instead of closing. */
export function ErrorBoundary({ error, retry }: { error: Error; retry: () => Promise<void> | void }) {
  const { t } = useT();
  // journey: the error screen is where this person is stuck.
  useEffect(() => {
    trackError('render', (error?.name ?? 'Error').slice(0, 40));
    flushJourney();
  }, [error]);
  return (
    <View style={centerStyles.root}>
      <Text style={centerStyles.title}>{t('error.title')}</Text>
      <Text style={centerStyles.detail}>{error?.message ?? ''}</Text>
      <PrismButton
        shape="pill"
        verb="listen"
        on
        label={t('error.retry')}
        onPress={() => void retry()}
        accessibilityRole="button"
        containerStyle={centerStyles.button}
      />
    </View>
  );
}

export default function RootLayout() {
  const { t } = useT();
  const dir = useDir();
  const reducedMotion = useReducedMotion();
  const [ready, setReady] = useState(false);
  const [needsOnboarding, setNeedsOnboarding] = useState(false);
  const [hasSession, setHasSession] = useState(true);
  const launched = useRef(false);
  const router = useRouter();
  const pathname = usePathname();
  noteRoute(pathname);
  useFeedbackFlush();
  const segments = useSegments() as string[];
  useJourney(ready, segments);
  const beta = useBetaFeatures(); // beta-gate: which screens exist at all
  // No bundled fonts to load anymore (the app uses the platform's system
  // fonts), so the app waits only on two small file reads: the device id,
  // so every request has the header, then the settings, so the first render
  // (Home's language filter, haptics, the sky) sees the saved values instead
  // of the defaults.
  useEffect(() => {
    void (async () => {
      // A failed read or write still opens the app: requests then go out
      // without the header and get a 401, which is better than a stuck splash.
      try {
        await loadDeviceId();
      } catch (err: unknown) {
        console.warn('loadDeviceId failed', err);
      }
      await loadOfflineIndex(); // offline-islands
      // getSettings falls back to defaults on its own; a throw here still
      // opens the app, without sending anyone into onboarding.
      let onboarded = true;
      try {
        onboarded = (await getSettings()).onboarded;
      } catch (err: unknown) {
        console.warn('getSettings failed', err);
      }
      // Plans the evening streak reminder from the saved settings and keeps
      // it in step with every practice flush, foreground change and toggle.
      startStreakReminderSync();
      // A throw counts as no session, so the sign-in screen opens.
      let signedIn = false;
      try {
        signedIn = await loadSession();
      } catch (err: unknown) {
        console.warn('loadSession failed', err);
      }
      await loadBetaCache(); // beta-gate: the first frame already hides what the last answer hid
      // launch-basics: with a cache the answer refreshes in the background. With none (a cold first launch)
      // the splash waits for the first answer, at most 3s, so a deep link to a guarded screen is not
      // redirected before /shadow/beta replies. Offline it stays closed.
      const asked = refreshBeta();
      if (!getBetaSync().ready) await Promise.race([asked, new Promise<void>((r) => setTimeout(r, 3000))]);
      setHasSession(signedIn);
      setNeedsOnboarding(!onboarded);
      setReady(true);
    })();
  }, []);

  // First run opens onboarding over Home once the Stack is mounted
  // (navigating before the root layout renders throws). The splash hides a
  // frame later, so a fresh install never shows Home first.
  useEffect(() => {
    if (!ready || launched.current) return;
    launched.current = true;
    if (needsOnboarding) {
      // ET-13: the intro opens over Home and closes back to it, never over a deep-linked screen.
      guideStartHome(segments[0] === '(tabs)', pathname);
      router.push({ pathname: '/onboarding', params: { first: '1' } });
    } else if (!hasSession) router.push({ pathname: '/sign-in', params: { first: '1' } });
    else {
      // Hard gate: a signed-in account with no handle must pick one. A failed
      // request opens the app anyway and the check runs again next launch.
      void getUsername()
        .then((name) => {
          if (name === null) router.push({ pathname: '/username', params: { first: '1' } });
        })
        .catch(() => undefined);
    }
    requestAnimationFrame(() => {
      void SplashScreen.hideAsync();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, needsOnboarding, hasSession, router]);

  // A session that ends on its own (a revoked or expired refresh token)
  // sends the user back to sign-in rather than on to the device path.
  // navigate, not push: if Settings already opened sign-in, it is reused.
  useEffect(() => {
    if (!ready) return;
    return onSessionLost(() => router.navigate('/sign-in'));
  }, [ready, router]);

  // app.json is portrait-only; on Android the video screen still unlocks
  // landscape for fullscreen, everything else stays portrait.
  useEffect(() => {
    void ScreenOrientation.lockAsync(ScreenOrientation.OrientationLock.PORTRAIT_UP).catch(() => undefined);
  }, []);

  // Overscroll past a screen's end shows the page behind the root, white on web.
  useEffect(() => {
    if (Platform.OS === 'web' && typeof document !== 'undefined') document.documentElement.style.backgroundColor = tide.sky[0];
  }, []);

  if (!ready) return null;

  return (
    <GestureHandlerRootView style={{ flex: 1, backgroundColor: tide.sky[0] }}>
      <BottomInsetFloor>
      <StatusBar style="light" />
      <Stack
        screenOptions={{
          headerStyle: { backgroundColor: tide.sky[0] },
          headerTintColor: tide.text,
          headerShadowVisible: false,
          headerTitleStyle: { fontWeight: '600' },
          ...dir.headerSides,
          contentStyle: { backgroundColor: tide.sky[0] },
        }}>
        {/* title names the back button the next screen shows, even though
            this screen's own header is hidden: without it iOS falls back to
            the route segment, "(tabs)". */}
        <Stack.Screen name="(tabs)" options={{ headerShown: false, title: t('tab.islands') }} />
        {/* Full screen, no header, and no swipe to dismiss: it closes only
            through its own buttons. On first launch (`first` param) it is
            already in place when the splash hides, so it does not animate. */}
        <Stack.Screen
          name="sign-in"
          options={({ route }) => {
            const params = route.params as { first?: string } | undefined;
            return {
              headerShown: false,
              presentation: 'fullScreenModal',
              gestureEnabled: false,
              animation: params?.first === '1' ? 'none' : 'default',
            };
          }}
        />
        <Stack.Screen
          name="username"
          options={({ route }) => {
            const params = route.params as { first?: string } | undefined;
            const required = params?.first === '1';
            return {
              headerShown: false,
              presentation: 'fullScreenModal',
              gestureEnabled: !required,
            };
          }}
        />
        <Stack.Screen
          name="onboarding/index"
          options={({ route }) => {
            const params = route.params as { first?: string } | undefined;
            return {
              headerShown: false,
              presentation: 'fullScreenModal',
              gestureEnabled: false,
              animation: params?.first === '1' ? 'none' : 'default',
            };
          }}
        />
        <Stack.Screen
          name="record"
          options={{ title: t('title.newIsland'), presentation: 'modal' }}
        />
        {/* The player draws its own header. Opened from a Home card (the
            `morph` param), the card morph overlay is the whole transition
            both ways, so the route itself does not animate; anywhere else,
            and under reduced motion, the route fades. */}
        <Stack.Screen
          name="island/[id]"
          options={({ route }) => {
            const params = route.params as { morph?: string; hop?: string } | undefined;
            const morph = params?.morph === '1' && !reducedMotion;
            // A cube hop already turned the screen; the replace must not fade over it.
            const hopped = params?.hop === '1';
            return {
              title: '',
              headerShown: false,
              animation: morph || hopped ? 'none' : 'fade',
              animationDuration: 300,
            };
          }}
        />
        <Stack.Screen name="settings/voice" options={{ title: t('title.voice') }} />
        <Stack.Screen name="settings/playback" options={{ title: t('title.playback') }} />
        <Stack.Screen name="settings/practice" options={{ title: t('title.practice') }} />
        <Stack.Screen name="settings/feedback" options={{ title: t('settings.row.feedback') }} />
        <Stack.Screen name="settings/data" options={{ title: t('title.data') }} />
        <Stack.Screen name="settings/about" options={{ title: t('title.about') }} />
        <Stack.Screen name="settings/languages" options={{ title: t('title.language') }} />
        <Stack.Screen name="settings/app-language" options={{ title: t('settings.appLanguage') }} />
        <Stack.Screen name="before-after" options={{ title: t('beforeAfter.title') }} />
        <Stack.Screen name="review" options={{ title: t('review.title') }} />
        {/* v1.1 share card and invites: they draw their own header and close button. */}
        <Stack.Screen name="share" options={{ headerShown: false, presentation: 'modal' }} />
        <Stack.Screen name="invite" options={{ headerShown: false, presentation: 'modal' }} />
        <Stack.Screen name="i/[name]" options={{ headerShown: false, presentation: 'fullScreenModal' }} />
        {/* Dev-only screen, excluded from the app-language inventory. */}
        <Stack.Screen name="prism-lab" options={{ title: t('title.prismLab') }} />
        <Stack.Screen name="cat-lab" options={{ title: t('title.catLab') }} />
        <Stack.Screen name="recordings-lab" options={{ title: 'Recordings lab' }} />
        {/* beta-gate: every screen that is not shadowing. With the flag off a deep link, an old resume or a stale push lands on Home. */}
        <Stack.Protected guard={beta.beta}>
          <Stack.Screen
            name="import"
            options={{ title: t('title.newIsland'), presentation: 'modal' }}
          />
          {/* youtube-shadowing */}
          <Stack.Screen name="video/add" options={{ title: t('video.title'), presentation: 'modal' }} />
          <Stack.Screen name="video/build" options={{ title: t('video.title'), presentation: 'modal' }} />
          <Stack.Screen
            name="video/[id]"
            options={{
              title: '',
              headerStyle: { backgroundColor: tide.sky[0] },
              headerTintColor: tide.text,
              headerShadowVisible: false,
            }}
          />
          <Stack.Screen
            name="podcast/[id]"
            options={{
              title: '',
              headerStyle: { backgroundColor: tide.sky[0] },
              headerTintColor: tide.text,
              headerShadowVisible: false,
            }}
          />
          <Stack.Screen name="podcast/build" options={{ title: t('tab.podcast') }} />
          <Stack.Screen name="podcast/episodes" />
          <Stack.Screen name="settings/words" options={{ title: t('title.words') }} />
          <Stack.Screen name="leaderboard" options={{ title: t('leaderboard.title'), headerStyle: { backgroundColor: tide.sky[0] } }} />
          {/* animationDuration matches SCREEN_FADE_MS in app/drive.tsx, which holds its content until the fade is done. */}
          <Stack.Screen name="drive" options={{ headerShown: false, animation: 'fade', animationDuration: 250 }} />
          <Stack.Screen name="wardrobe" options={{ title: t('wardrobe.title'), headerStyle: { backgroundColor: tide.sky[0] }, contentStyle: { backgroundColor: '#0B1020' } /* the wardrobe PAGE colour, so overscroll shows navy, not black */ }} />
          <Stack.Screen name="profile/[username]" options={{ headerStyle: { backgroundColor: tide.sky[0] } }} />
        </Stack.Protected>
        <Stack.Protected guard={beta.admin}>
          <Stack.Screen name="settings/admin" options={{ title: t('admin.title') }} />
        </Stack.Protected>
      </Stack>
      {__DEV__ ? <ReviewTour /> : null}
      <CardMorphOverlay />
      <LevelUpHost />
      <GuideHost />
      <LoadingOverlay />
      <ConfirmSheetHost />
      <NoEnergyHost />
      <SupportSheetHost />
      <UpdateGate />
      </BottomInsetFloor>
    </GestureHandlerRootView>
  );
}
