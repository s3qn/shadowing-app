import * as Haptics from 'expo-haptics';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import { SymbolView } from 'expo-symbols';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from '@/lib/safe-area';
import { useWindowDimensions } from '@/lib/window';

import { ACTION_H, ActionBar } from '@/components/cat/action-bar';
import { CatStage, STAGE_H, WATER_H } from '@/components/cat/cat-stage';
import { ItemGrid } from '@/components/cat/item-grid';
import { ItemSheet } from '@/components/cat/item-sheet';
import { LevelHeader } from '@/components/cat/level-header';
import { SlotTabs } from '@/components/cat/slot-tabs';
import { PrismButton } from '@/components/prism';
import { headerRightButton } from '@/lib/header-buttons';
import type { Slot } from '@/constants/cosmetics';
import { fonts } from '@/constants/fonts';
import { Spacing, prism, tide } from '@/constants/theme';
import { useGaze } from '@/hooks/use-gaze';
import { buyCosmetic, equipCosmetic } from '@/lib/api';
import { useGuideAnchor, useGuideStep } from '@/lib/guide';
import { resetBlink } from '@/lib/cat-blink';
import { hapticNotify, hapticSelection } from '@/lib/haptics';
import { useDir, useT } from '@/lib/i18n';
import { requestLoader } from '@/lib/loading-overlay';
import { equippedArt, itemArt, itemState, useProgress, type CosmeticItem, type Progress } from '@/lib/progression';

const PAGE = '#0B1020';
const BAR_GAP = 24;
// One line of hint text plus its 6 pt lift above the action bar.
const HINT_H = 28;

export default function WardrobeScreen() {
  const { t } = useT();
  const dir = useDir();
  const router = useRouter();
  const { item: itemParam } = useLocalSearchParams<{ item?: string }>();
  const preselected = useRef(false);
  const insets = useSafeAreaInsets();
  const { width: columnW } = useWindowDimensions();
  const { progress, catalog, error, reload, apply, listenedHours } = useProgress();
  const [slot, setSlot] = useState<Slot>('head');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // The item sheet shows the selected item; closing it keeps the selection and the disabled bar.
  const [sheetOpen, setSheetOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dipKey, setDipKey] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const latest = useRef<Progress | null>(progress);
  latest.current = progress;
  const noticeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loading = !progress || !catalog;
  useEffect(() => {
    requestLoader((loading && !error) || retrying);
  }, [loading, error, retrying]);
  useEffect(
    () => () => {
      requestLoader(false);
      if (noticeTimer.current) clearTimeout(noticeTimer.current);
    },
    [],
  );

  const fail = useCallback((e: unknown) => {
    void hapticNotify(Haptics.NotificationFeedbackType.Error);
    setNotice(e instanceof Error ? e.message : t('wardrobe.failed'));
    if (noticeTimer.current) clearTimeout(noticeTimer.current);
    noticeTimer.current = setTimeout(() => setNotice(null), 3500);
  }, [t]);

  const items = useMemo(() => (catalog ? catalog.filter((i) => i.slot === slot && (!i.grant_only || progress?.owned.includes(i.id))) : []), [catalog, slot, progress?.owned]);
  const equipped = useMemo(() => (progress && catalog ? equippedArt(progress, catalog) : {}), [progress, catalog]);
  const selected = useMemo(() => catalog?.find((i) => i.id === selectedId) ?? null, [catalog, selectedId]);
  const selectedState = selected && progress ? itemState(selected, progress) : null;
  // A try-on only for items you do not own; owned items equip on tap.
  const preview = selected && selectedState && selectedState !== 'equipped' && selectedState !== 'owned' ? { slot: selected.slot, art: itemArt(selected) } : null;

  const landed = useCallback(() => {
    resetBlink();
    setDipKey((k) => k + 1);
  }, []);

  const setEquipped = useCallback(
    async (s: Slot, id: string | null) => {
      const prev = latest.current;
      if (!prev) return;
      landed();
      apply({ ...prev, equipped: { ...prev.equipped, [s]: id } });
      try {
        apply(await equipCosmetic(s, id));
      } catch (e) {
        apply(prev);
        fail(e);
      }
    },
    [apply, fail, landed],
  );

  const buy = useCallback(async () => {
    const item = selected;
    const prev = latest.current;
    if (!item || !prev || busy) return;
    setBusy(true);
    setSelectedId(null);
    landed();
    apply({
      ...prev,
      coins: prev.coins - item.price,
      owned: prev.owned.includes(item.id) ? prev.owned : [...prev.owned, item.id],
      equipped: { ...prev.equipped, [item.slot]: item.id },
    });
    try {
      const bought = await buyCosmetic(item.id);
      void hapticNotify(Haptics.NotificationFeedbackType.Success);
      apply(bought);
      if (bought.equipped[item.slot] !== item.id) apply(await equipCosmetic(item.slot, item.id));
    } catch (e) {
      apply(prev);
      setSelectedId(item.id);
      fail(e);
    } finally {
      setBusy(false);
    }
  }, [selected, busy, apply, fail, landed]);

  const onSelect = (item: CosmeticItem) => {
    if (!progress) return;
    void hapticSelection();
    const st = itemState(item, progress);
    if (st === 'equipped') void setEquipped(item.slot, null);
    else if (st === 'owned') void setEquipped(item.slot, item.id);
    else if (st === 'locked') {
      // Try-on behind the sheet; the sheet says how it unlocks. An old server without `unlock` gets the selection and the bar only.
      setSelectedId(item.id);
      if (item.unlock) setSheetOpen(true);
    } else setSelectedId(item.id === selectedId ? null : item.id);
  };

  // `?item=<id>` (from the unlock celebration) opens the wardrobe on that item.
  useEffect(() => {
    if (preselected.current || !itemParam || !catalog || !progress) return;
    const it = catalog.find((i) => i.id === itemParam);
    preselected.current = true;
    if (!it) return;
    setSlot(it.slot);
    onSelect(it);
  });

  const gaze = useGaze();
  // BL-64: the guide's wardrobe step lights the trophy and keeps the level header and the cat in full light.
  const guideOn = useGuideStep() === 'wardrobe';
  const trophy = useGuideAnchor('wardrobeTrophy', guideOn);
  const stage = useGuideAnchor('wardrobeStage', guideOn);

  if (error && loading) {
    return (
      <View style={[styles.fill, styles.center]}>
        <Text style={styles.failed}>{t('wardrobe.failed')}</Text>
        <PrismButton
          shape="pill"
          verb="tools"
          label={t('wardrobe.retry')}
          accessibilityLabel={t('wardrobe.retry')}
          onPress={() => {
            setRetrying(true);
            void reload().finally(() => setRetrying(false));
          }}
        />
      </View>
    );
  }
  if (!progress || !catalog) return <View style={styles.fill} />;

  const label = !selected || !selectedState
    ? null
    : selectedState === 'buyable'
      ? selected.price === 0
        ? t('wardrobe.claim')
        : t('wardrobe.buyPlain')
      : selectedState === 'locked'
        ? (selected.unlock?.text ?? t('wardrobe.reachLevel', { n: selected.level_req }))
        : selectedState === 'unaffordable'
          ? t('wardrobe.needCoins', { n: selected.price })
          : null;
  const barBottom = insets.bottom + Spacing.sm;
  const hint = notice ?? (progress.coins === 0 && progress.owned.length === 0 && !label ? t('wardrobe.earnHint') : null);

  return (
    <View style={styles.fill} {...gaze.handlers}>
      <Stack.Screen
        options={{
          ...dir.headerSides,
          ...headerRightButton(() => (
            <PrismButton
              shape="round"
              size={prism.sizes.roundSm}
              verb="tools"
              accessibilityLabel={t('leaderboard.open')}
              onPress={() => {
                void hapticSelection();
                router.push('/leaderboard');
              }}>
              {/* A fixed box for the guide anchor: the header's symbol alone can measure 0x0. */}
              <View ref={trophy.ref} onLayout={trophy.onLayout} collapsable={false} style={styles.trophy}>
                <SymbolView name={{ ios: 'trophy.fill', android: 'emoji_events' }} size={20} tintColor={tide.pos.verb} />
              </View>
            </PrismButton>
          )),
        }}
      />
      {/* On a wide iPad window the whole scene keeps to the centred content column. */}
      <View style={[styles.column, { width: columnW }]}>
        <View style={StyleSheet.absoluteFill} pointerEvents="box-none">
          <CatStage equipped={equipped} preview={preview} dipKey={dipKey} gaze onCatRect={gaze.setCatRect} />
        </View>
        <View ref={stage.ref} onLayout={stage.onLayout} collapsable={false} pointerEvents="none" style={styles.stageBox} />
        <View style={[styles.header, { top: Spacing.md }]}>
          <LevelHeader level={progress.level} xpIntoLevel={progress.xp_into_level} xpToNext={progress.xp_to_next} coins={progress.coins} xpToday={progress.xp_today} xpTodayCap={progress.xp_today_cap} />
        </View>
        <View style={[styles.body, { paddingTop: STAGE_H + WATER_H }]}>
          <View style={styles.gutter}>
            <SlotTabs
              slot={slot}
              onChange={(s) => {
                void hapticSelection();
                setSlot(s);
                setSelectedId(null);
              }}
            />
          </View>
          {/* With a hint the grid ends above it, so the hint has its own line and never draws over a row. */}
          <View style={[styles.grid, { paddingHorizontal: Spacing.lg }, hint ? { marginBottom: barBottom + ACTION_H + HINT_H } : null]}>
            <ItemGrid items={items} progress={progress} selectedId={selectedId} slotKey={slot} onSelect={onSelect} bottomPad={hint ? Spacing.sm : ACTION_H + BAR_GAP + barBottom} />
          </View>
        </View>
        <View
          pointerEvents="none"
          style={[styles.fade, { experimental_backgroundImage: `linear-gradient(180deg, transparent, ${PAGE} 62%)` }]}
        />
        {hint ? <Text style={[styles.hint, { bottom: barBottom + ACTION_H + 6 }, notice ? styles.notice : null]}>{hint}</Text> : null}
        <View style={[styles.action, { bottom: barBottom }]}>
          <ActionBar
            label={label}
            price={selectedState === 'buyable' && selected && selected.price > 0 ? selected.price : undefined}
            busy={busy}
            disabled={selectedState === 'locked' || selectedState === 'unaffordable'}
            onPress={() => void buy()}
          />
        </View>
      </View>
      <ItemSheet item={selected} open={sheetOpen} onClose={() => setSheetOpen(false)} progress={progress} hours={listenedHours} />
    </View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1, backgroundColor: PAGE },
  column: { flex: 1, alignSelf: 'center' },
  trophy: { width: 28, height: 28, alignItems: 'center', justifyContent: 'center' },
  center: { alignItems: 'center', justifyContent: 'center', gap: Spacing.lg },
  failed: { fontFamily: fonts.ui, fontSize: 15, color: tide.text },
  header: { position: 'absolute', left: Spacing.lg, right: Spacing.lg, zIndex: 5 },
  stageBox: { position: 'absolute', top: 0, left: 0, right: 0, height: STAGE_H + WATER_H },
  body: { flex: 1 },
  gutter: { paddingHorizontal: Spacing.lg },
  grid: { flex: 1, marginTop: Spacing.sm },
  fade: { position: 'absolute', left: 0, right: 0, bottom: 0, height: 112 },
  hint: { position: 'absolute', left: Spacing.lg, right: Spacing.lg, textAlign: 'center', fontFamily: fonts.ui, fontSize: 13, color: tide.textDim },
  notice: { color: tide.record },
  action: { position: 'absolute', left: Spacing.lg, right: Spacing.lg },
});
