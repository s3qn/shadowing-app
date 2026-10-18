import { Canvas, Fill, LinearGradient, vec } from '@shopify/react-native-skia';
import { router } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import Animated, { Easing, useAnimatedStyle, useReducedMotion, useSharedValue, withTiming } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { CatAvatar } from '@/components/cat/cat-avatar';
import { OnboardingSky } from '@/components/onboarding/onboarding-sky';
import { PressScale } from '@/components/press-scale';
import { fonts } from '@/constants/fonts';
import { tide, verb } from '@/constants/theme';
import { type CosmeticItem, ensureStarterIsland } from '@/lib/api';
import { alertSheet } from '@/lib/confirm-sheet';
import { isolate } from '@/lib/bidi';
import { useDir, useT } from '@/lib/i18n';
import { requestLoader } from '@/lib/loading-overlay';
import { type Progress, equippedArt, itemArt } from '@/lib/progression';
import { getSettingsSync } from '@/lib/settings';

const frac = (into: number, toNext: number) => (toNext > 0 ? Math.min(1, Math.max(0, into / (into + toNext))) : 1);

/** Easy / Medium pill on a next-step card. */
function Tag({ kind, label }: { kind: 'easy' | 'medium'; label: string }) {
  return (
    <View style={[styles.tag, kind === 'easy' ? styles.tagEasy : styles.tagMedium]}>
      <Text style={[styles.tagText, { color: kind === 'easy' ? '#8BF0B8' : '#FFD27A' }]}>{label}</Text>
    </View>
  );
}

/**
 * The level-up screen after the three starter lines: level before and after,
 * the cat before and after wearing the gift, the XP bar and three next steps.
 * Covers the player (the caller mounts it on top); every card leaves the island.
 */
export function StarterFinish({
  before,
  after,
  catalog,
  itemId,
  learning,
}: {
  before: Progress | null;
  after: Progress;
  catalog: CosmeticItem[];
  itemId: string;
  learning: string;
}) {
  const { t, locale } = useT();
  const dir = useDir();
  const insets = useSafeAreaInsets();
  const reduced = useReducedMotion();
  const [busy, setBusy] = useState(false);

  const leveled = !!before && after.level > before.level;
  const gift = catalog.find((c) => c.id === itemId) ?? null;
  const beforeArt = useMemo(() => (before ? equippedArt(before, catalog) : {}), [before, catalog]);
  const afterArt = useMemo(() => {
    const art = equippedArt(after, catalog);
    return gift ? { ...art, [gift.slot]: itemArt(gift) } : art;
  }, [after, catalog, gift]);

  const toFrac = frac(after.xp_into_level, after.xp_to_next);
  const fromFrac = leveled || !before ? 0 : frac(before.xp_into_level, before.xp_to_next);
  const fill = useSharedValue(reduced ? toFrac : fromFrac);
  useEffect(() => {
    fill.value = reduced ? toFrac : withTiming(toFrac, { duration: 900, easing: Easing.out(Easing.cubic) });
  }, [fill, toFrac, reduced]);
  const fillStyle = useAnimatedStyle(() => ({ width: `${Math.round((Number.isFinite(fill.value) ? fill.value : 0) * 100)}%` }));
  const [trackW, setTrackW] = useState(0);
  const [heroSize, setHeroSize] = useState({ w: 0, h: 0 });

  const num = (n: number) => n.toLocaleString(locale);
  const xpRight = after.xp_to_next > 0 ? `${num(after.xp_into_level)} / ${num(after.xp_into_level + after.xp_to_next)} XP` : `${num(after.xp)} XP`;

  async function anotherIsland() {
    if (busy) return;
    setBusy(true);
    requestLoader(true);
    try {
      const { id } = await ensureStarterIsland(learning, getSettingsSync().understoodLanguage, 2);
      router.replace({ pathname: '/island/[id]', params: { id } });
    } catch (err: unknown) {
      console.warn('second starter island failed', err);
      void alertSheet(t('intro.finish.heroFail'));
      setBusy(false);
    }
    requestLoader(false);
  }

  return (
    <View style={styles.root}>
      <OnboardingSky />
      <ScrollView contentContainerStyle={[styles.content, { paddingTop: insets.top + 24, paddingBottom: insets.bottom + 24 }]}>
        <Text style={styles.kicker}>{leveled ? t('intro.finish.levelUp') : t('intro.finish.level', { n: after.level })}</Text>
        <Text style={styles.heading}>{leveled ? isolate(`${before.level} → ${after.level}`) : isolate(String(after.level))}</Text>

        <View style={styles.cats}>
          <View style={styles.catCol}>
            <CatAvatar size={130} equipped={beforeArt} />
            <Text style={[styles.caption, { color: tide.textDim }]}>{t('intro.finish.before')}</Text>
          </View>
          <Text style={styles.arrow}>→</Text>
          <View style={styles.catCol}>
            <View style={styles.afterBox}>
              <CatAvatar size={140} equipped={afterArt} emotion="proud" />
            </View>
            {gift ? <Text style={[styles.caption, { color: verb.read.c1 }]}>{t('intro.finish.on', { item: gift.name })}</Text> : null}
          </View>
        </View>

        <View style={[styles.xpRow, dir.row]}>
          <Text style={styles.xpText}>{t('intro.finish.xpLevel', { n: after.level })}</Text>
          <Text style={styles.xpText}>{xpRight}</Text>
        </View>
        <View style={styles.track} onLayout={(e) => setTrackW(e.nativeEvent.layout.width)}>
          <Animated.View style={[styles.fillClip, fillStyle]}>
            {trackW > 0 ? (
              <Canvas style={{ width: trackW, height: 10 }}>
                <Fill>
                  <LinearGradient start={vec(0, 0)} end={vec(trackW, 0)} colors={[verb.read.c1, '#FFE9A8']} />
                </Fill>
              </Canvas>
            ) : null}
          </Animated.View>
        </View>

        <Text style={[styles.next, dir.text]}>{t('intro.finish.next')}</Text>

        <PressScale
          accessibilityRole="button"
          style={styles.hero}
          onPress={() => void anotherIsland()}
          onLayout={(e) => setHeroSize({ w: e.nativeEvent.layout.width, h: e.nativeEvent.layout.height })}>
          {heroSize.w > 0 ? (
            <Canvas style={StyleSheet.absoluteFill} pointerEvents="none">
              <Fill>
                <LinearGradient
                  start={vec(0, 0)}
                  end={vec(heroSize.w, heroSize.h)}
                  colors={['rgba(47,111,168,0.5)', 'rgba(29,78,122,0.4)']}
                />
              </Fill>
            </Canvas>
          ) : null}
          <View style={[styles.start, dir.rtl && { left: undefined, right: 16 }]}>
            <Tag kind="easy" label={t('intro.finish.easy')} />
          </View>
          <Text style={[styles.heroTitle, dir.text]}>{t('intro.finish.hero')}</Text>
          <Text style={[styles.heroSub, dir.text]}>{t('intro.finish.heroSub')}</Text>
        </PressScale>

        <View style={[styles.tiles, dir.row]}>
          <PressScale accessibilityRole="button" style={styles.tile} onPress={() => router.replace('/phrases')}>
            <View style={styles.tileTop}>
              <Tag kind="easy" label={t('intro.finish.easy')} />
            </View>
            <Text style={[styles.tileTitle, dir.text]}>{t('intro.finish.topic')}</Text>
          </PressScale>
          <PressScale accessibilityRole="button" style={styles.tile} onPress={() => router.replace('/record')}>
            <View style={styles.tileTop}>
              <Tag kind="medium" label={t('intro.finish.medium')} />
            </View>
            <Text style={[styles.tileTitle, dir.text]}>{t('intro.finish.record')}</Text>
          </PressScale>
        </View>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { ...StyleSheet.absoluteFill, backgroundColor: tide.water },
  content: { paddingHorizontal: 24, gap: 0 },
  kicker: { fontFamily: fonts.uiMedium, fontSize: 12, letterSpacing: 2, textTransform: 'uppercase', color: verb.read.c1, textAlign: 'center' },
  heading: { fontFamily: fonts.ui, fontSize: 40, fontWeight: '700', color: tide.text, textAlign: 'center', marginTop: 8 },
  cats: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 14, marginTop: 28 },
  catCol: { alignItems: 'center', gap: 8 },
  arrow: { fontFamily: fonts.ui, fontSize: 26, color: tide.textDim },
  afterBox: {
    borderRadius: 24,
    borderWidth: 2,
    borderColor: verb.read.c1,
    padding: 4,
    boxShadow: '0 0 30px rgba(255,200,87,0.4)',
  },
  caption: { fontFamily: fonts.uiMedium, fontSize: 12 },
  xpRow: { flexDirection: 'row', justifyContent: 'space-between', marginTop: 28 },
  xpText: { fontFamily: fonts.ui, fontSize: 12, color: tide.textDim },
  track: { height: 10, borderRadius: 5, backgroundColor: 'rgba(255,255,255,0.10)', overflow: 'hidden', marginTop: 8 },
  fillClip: { height: 10, borderRadius: 5, overflow: 'hidden' },
  next: { fontFamily: fonts.uiMedium, fontSize: 12, letterSpacing: 2, textTransform: 'uppercase', color: tide.textDim, marginTop: 32 },
  hero: {
    height: 110,
    borderRadius: 24,
    padding: 16,
    marginTop: 12,
    overflow: 'hidden',
    borderWidth: 1,
    borderColor: 'rgba(124,200,255,0.5)',
    justifyContent: 'flex-end',
  },
  start: { position: 'absolute', top: 16, left: 16 },
  heroTitle: { fontFamily: fonts.ui, fontSize: 18, fontWeight: '700', color: tide.text },
  heroSub: { fontFamily: fonts.ui, fontSize: 12, color: tide.textDim, marginTop: 2 },
  tiles: { flexDirection: 'row', gap: 12, marginTop: 12 },
  tile: {
    flex: 1,
    height: 130,
    borderRadius: 24,
    padding: 14,
    backgroundColor: 'rgba(255,255,255,0.07)',
    borderWidth: 1,
    borderColor: 'rgba(236,232,244,0.12)',
    justifyContent: 'space-between',
  },
  tileTop: { alignItems: 'flex-start' },
  tileTitle: { fontFamily: fonts.uiMedium, fontSize: 15, color: tide.text },
  tag: { borderRadius: 10, borderWidth: 1, paddingVertical: 3, paddingHorizontal: 9 },
  tagEasy: { backgroundColor: 'rgba(124,255,178,0.16)', borderColor: 'rgba(124,255,178,0.4)' },
  tagMedium: { backgroundColor: 'rgba(255,200,87,0.16)', borderColor: 'rgba(255,200,87,0.4)' },
  tagText: { fontFamily: fonts.ui, fontSize: 12, fontWeight: '700' },
});
