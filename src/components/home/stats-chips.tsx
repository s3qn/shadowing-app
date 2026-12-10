/**
 * Home's stat row (variant E of the compact mocks): 34pt chips, the
 * streak flame and count (tap opens the Streak sheet), today's
 * minutes against the daily goal, what is due, and the energy meter (board-energy
 * card A, tap opens the Energy sheet) when metering is on. Today's minutes and the due
 * count roll like an odometer when they go up and show instantly on first
 * mount. `dueCount` null means still loading: the chip shows a dim dot.
 * A label is drawn whole or not at all, never cut: where both do not fit
 * beside the numbers, "due" keeps its label first (a bare "0/10" still reads
 * as today against the goal), then neither does.
 */

import { useEffect, useState, type ReactNode } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';

import { EnergyMeter } from '@/components/energy-bolt';
import { MeasureText } from '@/components/measure-text';
import { Odometer } from '@/components/home/odometer';
import { WeekRow } from '@/components/home/week-row';
import { PressScale } from '@/components/press-scale';
import { StreakFlame } from '@/components/home/streak-flame';
import { fonts } from '@/constants/fonts';
import type { Energy } from '@/lib/api';
import { useDir, useT } from '@/lib/i18n';
import { dayKey, minutesOn, streakDays, type PracticeLog } from '@/lib/practice';
import { useBetaFeatures } from '@/lib/beta';
import { getSettingsSync, subscribeSettings } from '@/lib/settings';

const CHIP_H = 34;
const GAP = 8;
/** The week strip's own width: seven 7pt dots 5pt apart (week-row.tsx `dots`). */
const STRIP_W = 7 * 7 + 6 * 5;
/** The space a drawn label takes in its chip: its width plus the chip's 6pt gap. */
const LABEL_GAP = 6;
type Labels = 'both' | 'due' | 'today' | 'none';
/** Tried in this order; the first that fits is drawn. */
const FALLBACK: readonly Labels[] = ['both', 'due', 'today', 'none'];
/**
 * The labels to draw, from the chips' width `at` a layout drawn with `at.labels`, the
 * labels' own widths and the row's: the bare width plus each choice, first that fits.
 * Null until all three are known.
 */
function pickLabels(at: { w: number; labels: Labels } | null, lw: number[] | null, row: number): Labels | null {
  if (!at || !lw || row <= 0) return null;
  const [todayW, dueW] = lw as [number, number];
  const extra = (l: Labels) => (l === 'both' || l === 'today' ? todayW + LABEL_GAP : 0) + (l === 'both' || l === 'due' ? dueW + LABEL_GAP : 0);
  const bare = at.w - extra(at.labels);
  return FALLBACK.find((l) => bare + extra(l) <= row - 1) ?? 'none';
}
const NUM = { fontSize: 16, fontWeight: '700', fontFamily: fonts.ui, color: '#FFFFFF' } as const;

/** `wide`: the streak and energy chips share one minimum width. */
function Chip({ children, onPress, label, wide }: { children: ReactNode; onPress?: () => void; label?: string; wide?: boolean }) {
  const dir = useDir();
  const body = <View style={[wide ? styles.chipWide : styles.chip, dir.row]}>{children}</View>;
  if (!onPress) return body;
  return (
    <PressScale onPress={onPress} accessibilityRole="button" accessibilityLabel={label}>
      {body}
    </PressScale>
  );
}

type Props = {
  log: PracticeLog;
  dueCount: number | null;
  onStreak?: () => void;
  /** The energy store; the chip is drawn only while `on`. */
  energy?: Energy | null;
  onEnergy?: () => void;
  /** Whether Home is on top: the meter holds a change made under another screen and replays it on focus. */
  energyActive?: boolean;
};

/** Without `onStreak` the gem chip is not drawn. */
export function StatsChips({ log, dueCount, onStreak, energy, onEnergy, energyActive }: Props) {
  const { t } = useT();
  const dir = useDir();
  const reducedMotion = useReducedMotion();
  const beta = useBetaFeatures().beta;
  const energyOn = energy?.on === true;
  const energyLeft = energy ? energy.daily_left + energy.granted_left : 0;
  // The goal is read here so Home does not thread it through: the
  // subscription picks up a change made while Home is mounted.
  const [goal, setGoal] = useState(() => getSettingsSync().dailyGoalMinutes);
  useEffect(() => subscribeSettings(() => setGoal(getSettingsSync().dailyGoalMinutes)), []);
  // The strip shows only where it fits beside the chips at their full width, measured
  // rather than guessed per phone width: a long label or the energy chip never sits under it.
  // Hidden until both widths are known, so it never covers a chip for a frame.
  const [rowW, setRowW] = useState(0);
  const [chipsW, setChipsW] = useState(0);
  const strip = !beta && rowW > 0 && chipsW > 0 && chipsW + GAP + STRIP_W <= rowW;
  // Which labels are drawn. While any is, the chips keep their natural width (no shrink),
  // so that width less the labels drawn at that layout is the bare width, and each choice
  // is checked against the real row. Hidden until the first choice: no cut label shows.
  const [labelW, setLabelW] = useState<number[] | null>(null);
  const [labels, setLabels] = useState<Labels>('both');
  const [laid, setLaid] = useState<{ w: number; labels: Labels } | null>(null);
  const [settled, setSettled] = useState(false);
  const next = pickLabels(laid, labelW, rowW);
  // Adjusted during render (React's pattern for state derived from a measurement).
  if (next !== null && next !== labels) setLabels(next);
  if (!settled && next !== null && next === labels) setSettled(true);
  const today = new Date();
  const streak = streakDays(log, today);
  const minutes = minutesOn(log, dayKey(today));
  const label = (key: 'home.practiceToday' | 'home.dueShort') =>
    labels === 'both' || labels === (key === 'home.dueShort' ? 'due' : 'today') ? (
      <Text style={styles.label} numberOfLines={1}>
        {t(key)}
      </Text>
    ) : null;

  return (
    <View style={[styles.row, !beta && styles.rowFirst, dir.row]} onLayout={(e) => setRowW(Math.ceil(e.nativeEvent.layout.width))}>
      {/* The strip below has no basis of its own, so this group keeps its full width while the strip shows. */}
      <MeasureText texts={[t('home.practiceToday'), t('home.dueShort')]} style={styles.label} onWidths={setLabelW} />
      <View
        style={[styles.chips, dir.row, labels !== 'none' && styles.natural, !settled && styles.hidden]}
        onLayout={(e) => {
          const at = { w: Math.ceil(e.nativeEvent.layout.width), labels };
          setChipsW(at.w);
          setLaid(at);
        }}>
        {onStreak ? (
          <Chip wide onPress={onStreak} label={t('home.streakDays', { n: streak })}>
            <StreakFlame streak={streak} />
            <Text style={NUM}>{streak}</Text>
          </Chip>
        ) : null}
        <Chip>
          <View style={[styles.inner, dir.row]}>
            {label('home.practiceToday')}
            {/* Not `dir.row`: "1/10" is one number pair and keeps its order in every language. */}
            <View style={styles.pair}>
              <Odometer value={minutes} reducedMotion={reducedMotion} textStyle={NUM} h={20} />
              <Text style={styles.goal}>{t('home.practiceGoal', { goal })}</Text>
            </View>
          </View>
        </Chip>
        <Chip>
          <View style={[styles.inner, dir.row]}>
            {label('home.dueShort')}
            {dueCount == null ? (
              <Text style={[NUM, styles.dimText]}>·</Text>
            ) : (
              <Odometer value={dueCount} reducedMotion={reducedMotion} textStyle={NUM} h={20} />
            )}
          </View>
        </Chip>
        {energyOn && energy ? (
          <Chip wide onPress={onEnergy} label={t('energy.a11y', { n: energyLeft })}>
            <EnergyMeter variant="chip" left={energyLeft} free={energy.daily_left} max={energy.daily_max} active={energyActive} />
          </Chip>
        ) : null}
      </View>
      {/* Non-beta (variant H): the seven-dot week at the far end, nothing to open, where it fits. */}
      {strip ? (
        <View style={[styles.strip, dir.row]}>
          <WeekRow log={log} dots />
        </View>
      ) : null}
    </View>
  );
}

const chip = {
  flexShrink: 1,
  flexDirection: 'row',
  alignItems: 'center',
  gap: 6,
  height: CHIP_H,
  paddingHorizontal: 12,
  borderRadius: CHIP_H / 2,
  backgroundColor: 'rgba(255,255,255,0.08)',
  // The prism edge at chip weight: pink left, blue right, a pale top lip.
  borderLeftWidth: 1,
  borderRightWidth: 1,
  borderTopWidth: 1,
  borderLeftColor: 'rgba(255,70,110,0.22)',
  borderRightColor: 'rgba(70,170,255,0.28)',
  borderTopColor: 'rgba(255,255,255,0.22)',
  borderBottomColor: 'transparent',
} as const;

const styles = StyleSheet.create({
  // Under the profile pill (beta) Home's column gap sets the spacing; first
  // in the column (non-beta) the row keeps its own 10pt top margin.
  row: { flexDirection: 'row', alignItems: 'center', gap: GAP },
  chips: { flexShrink: 1, flexDirection: 'row', alignItems: 'center', gap: GAP },
  rowFirst: { marginTop: 10 },
  chip,
  chipWide: { ...chip, minWidth: 58 },
  strip: { flex: 1, flexDirection: 'row', justifyContent: 'flex-end' },
  inner: { flexShrink: 1, flexDirection: 'row', alignItems: 'center', gap: 6 },
  natural: { flexShrink: 0 },
  hidden: { opacity: 0 },
  label: { flexShrink: 0, fontSize: 13, color: '#CFD8DE', fontFamily: fonts.ui },
  pair: { flexDirection: 'row', alignItems: 'flex-end' },
  goal: { fontSize: 11, color: '#9AA6B0', fontFamily: fonts.ui, paddingBottom: 2 },
  dimText: { opacity: 0.5, height: 20, lineHeight: 20 },
});
