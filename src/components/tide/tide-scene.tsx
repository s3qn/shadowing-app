import {
  memo,
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import {
  AppState,
  type LayoutChangeEvent,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useIsFocused } from 'expo-router';
import { LegacyScrollView as ScrollView } from 'react-native-gesture-handler';
import Animated, {
  cancelAnimation,
  FadeIn,
  FadeOut,
  interpolateColor,
  runOnUI,
  type SharedValue,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withSpring,
  withTiming,
} from 'react-native-reanimated';

import { Frost } from '@/components/frost';
import { fonts } from '@/constants/fonts';
import { DOCK_GOLD_INK } from '@/components/tide/compact-dock';
import { tide, tideWaters } from '@/constants/theme';
import { useT } from '@/lib/i18n';
import { useSkyStyle, isNight, currentPeriod } from '@/lib/sky';
import { useWaterSim } from '@/components/tide/use-water-sim';
import { WaterSurface } from '@/components/tide/water-surface';
import { WaterCanvas } from '@/components/tide/water-canvas';
import { isWindowed, useTranscriptWindow } from '@/components/tide/transcript-window';
import { LineRail } from '@/components/tide/line-rail';
import { type ContentReveal, PIECE_RISE, usePieceStyle } from '@/components/tide/use-content-reveal';
import { useWindowDimensions } from '@/lib/window';

/** Temporary kill switch for bisecting the device crash: false skips the
 * Skia canvas, the touch band with its accelerometer, and the water sim's
 * frame callback. Leave it true outside a bisect. */
const WATER_EFFECTS = true;

/** Splash strength for a tap on the band, per the water sim's splashAt
 * contract. A line change sloshes the water instead of splashing it. */
const TAP_SPLASH = 1;

/** How far below its resting place a new active line starts, and the spring
 * that lifts it there: heavily damped, so it surfaces without bouncing. */
const RISE_FROM = 28;
const RISE_SCALE_FROM = 0.96;
const RISE_SPRING = { damping: 24, stiffness: 170, mass: 1 } as const;
const RISE_FADE_MS = 450;
/** The line that just stopped being active lifts away and fades. */
const LIFT_TO = -22;
const LIFT_MS = 300;
/** Under reduced motion a line change is a plain crossfade. */
const CROSSFADE_IN_MS = 250;
const CROSSFADE_OUT_MS = 200;
/** The outgoing copy is fully faded by this share of its lift, and the new
 * card waits NEW_DELAY_MS before it fades in, so the two never overlap. */
const OUT_FADE_SHARE = 0.25;
const NEW_DELAY_MS = 80;
/** How long a line change waits for the active line's own layout event
 * before it scrolls with the measurements it has (the line's box did not
 * move, so no event comes). */
const SYNC_FALLBACK_MS = 120;
/** The sentence card, transcript and line rail fade in this long once the
 * island's lines arrive after the scene is already on screen. */
const REVEAL_MS = 180;

// How far the waterline sits from the top of the scene at the first and last
// line: the tide rises from WL_MAX to WL_MIN as lineIndex approaches the end.
const WL_MAX = 0.62;
const WL_MIN = 0.42;
/** The least sky kept above a card too tall for the waterline. */
const CARD_TOP_GAP = 8;
// The pinned slot's top as a share of the scene (GR2-B3: 131 of a 665 scene).
const PIN_TOP = 0.2;

type Props = {
  lineIndex: number;
  lineCount: number;
  /** Every line's Japanese text, in order; only the active one is tappable-free. */
  lines: readonly string[];
  /** Blind mode: past and next lines are frosted. */
  blind: boolean;
  /** Past and next lines keep their place but are not drawn and take no taps (Catch the word's armed word). */
  rowsHidden?: boolean;
  /** Skip the Skia water canvas (the catch game): the sim and surface stay, nothing is drawn. */
  waterOff?: boolean;
  /** Playing or recording: keeps the water at full frame rate. */
  busy: boolean;
  /** Seconds left in the breath, giant faded number; null hides it. */
  countdown: number | null;
  banner?: ReactNode;
  /** Sits on the waterline, bottom-anchored. */
  sentence: ReactNode;
  /** Just under the waterline: the PhraseBar. */
  below?: ReactNode;
  /** Held still above the card while lines change (a grammar island's tag). */
  pinned?: ReactNode;
  scrollRef: RefObject<ScrollView | null>;
  /** A dim line was tapped: the screen should jump to it and start playing. */
  onLineTap: (i: number) => void;
  /** Read when the lines land: true while the card morph still covers the
   * screen, so they show at once and the morph's own fade reveals them. A
   * function, so the screen never re-renders this scene when the cover goes. */
  instantReveal?: () => boolean;
  /** The screen's staged reveal: the sentence card follows `card`, the past
   * and next rows follow `rows`. Without it both follow the lines landing. */
  contentReveal?: ContentReveal;
  /** The scene's expected height before its first layout, so the water and
   * waterline are drawn from the first frame instead of after a layout pass.
   * The real layout replaces it. It excludes `bottomInset`. */
  initialHeight?: number;
  /** How much of the scene's bottom a floating overlay (the dock and the
   * home indicator) covers. The scene still draws under it, but the waterline
   * maths use the height above it and the transcript can scroll its last line
   * clear of it. */
  bottomInset?: number;
  /** Opened under the card morph: a long island's transcript mounts few rows
   * and widens when this calls back (it returns a cancel). Read at mount. */
  widenWhen?: (widen: () => void) => () => void;
  /** Runs when a drag or a glide of the transcript comes to rest (the first-run guide re-measures its holes). */
  onScrollSettled?: () => void;
  /** No hand scrolling (the first-run guide): the card and the guide's lit holes stay put. Auto-scroll still runs. */
  scrollLocked?: boolean;
};

/**
 * The Tide player scene: every line of the island in one scrolling
 * transcript, the active sentence floating on a waterline over a soft glow,
 * tide marks down the left edge and a giant faded countdown
 * mid-screen during the breath. Auto-scroll keeps the active line on the
 * waterline; a hand drag pauses that behind a pill. Pure layout, no engine
 * knowledge: the screen owns playback and passes the rendered slots in.
 */
export const TideScene = memo(function TideScene({
  lineIndex,
  lineCount,
  lines,
  blind,
  busy,
  countdown,
  banner,
  sentence,
  below,
  pinned,
  scrollRef,
  onLineTap,
  instantReveal,
  contentReveal,
  initialHeight = 0,
  bottomInset = 0,
  widenWhen,
  onScrollSettled,
  scrollLocked = false,
  rowsHidden = false,
  waterOff = false,
}: Props) {
  const { t } = useT();
  // The scene fills the window's width; its height starts from the caller's
  // estimate. Both only seed the first frame, the layout events take over.
  const { width: windowW } = useWindowDimensions();
  const seedW = Number.isFinite(windowW) && windowW > 0 ? windowW : 0;
  const inset = Number.isFinite(bottomInset) && bottomInset > 0 ? bottomInset : 0;
  // The full laid-out height, under the overlay too. `sceneH` is the part
  // above it: the waterline and the auto-scroll target come from that.
  const [layoutH, setLayoutH] = useState(() =>
    Number.isFinite(initialHeight) && initialHeight > 0 ? initialHeight + inset : 0,
  );
  const sceneH = layoutH > 0 ? Math.max(0, layoutH - inset) : 0;
  const [pill, setPill] = useState<'off' | 'on' | null>(null);
  // Whether the transcript should follow playback. A ref, not state: it must
  // read as up to date inside the same handler that just turned it on, and
  // nothing renders differently from its value directly (the pill does).
  const autoScroll = useRef(true);
  const activeTop = useRef(0);
  const activeH = useRef(0);
  const pastH = useRef<number | null>(null);
  const lastTarget = useRef<number | null>(null);
  const synced = useRef(false);
  // Set when the island's lines arrive after the scene mounted empty: the
  // first scroll then waits for the active line's real layout (see below).
  const arrivalPending = useRef(false);

  // Mounts only the rows near the active line on a long island; on a short
  // one the window is the whole island and both spacers are 0 (see
  // transcript-window.ts).
  const { window: rowWindow, measure, onRowLayout, pastOffset, nextSpacerH, onScroll } = useTranscriptWindow({
    lineIndex,
    lineCount,
    lines,
    autoScroll,
    padTop: WL_MAX,
    padBottom: 1 - WL_MIN,
    widenWhen,
  });
  // Off (the flag, or a short island): no row onLayout and no scroll handler,
  // as on main.
  const windowed = isWindowed(lineCount);
  const rowLayout = windowed ? onRowLayout : undefined;

  const onLayout = (e: LayoutChangeEvent) => {
    const h = e.nativeEvent.layout.height;
    if (Number.isFinite(h)) setLayoutH(h);
  };

  // The water's physics runs only while this screen is focused and the app
  // is in the foreground, on top of the system's reduced-motion setting.
  const [bandWidth, setBandWidth] = useState(seedW);
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');
  useEffect(() => {
    const sub = AppState.addEventListener('change', (state) => setAppActive(state === 'active'));
    return () => sub.remove();
  }, []);
  const isFocused = useIsFocused();
  const reducedMotion = useReducedMotion();
  const waterSim = useWaterSim({
    width: bandWidth,
    enabled: WATER_EFFECTS && isFocused && appActive && !waterOff,
    reducedMotion,
    busy,
  });
  // A line change sloshes the water side to side once; the edge that dips
  // first follows the direction of travel. The band's first width is not a
  // line change, so it only records the index.
  const prevLine = useRef(lineIndex);
  // An effect event: only a genuine line change should slosh, and the sim's
  // sloshAt is a new function each render.
  const slosh = useEffectEvent((direction: number) => {
    runOnUI(waterSim.sloshAt)(direction);
  });
  useEffect(() => {
    const from = prevLine.current;
    prevLine.current = lineIndex;
    if (bandWidth <= 0 || from === lineIndex) return;
    slosh(lineIndex > from ? 1 : -1);
  }, [lineIndex, bandWidth]);

  // Returns whether it actually issued a scrollTo, so callers that only
  // want the instant-vs-glide flag to flip once a real scroll happened
  // (see synced below) can tell a bail apart from a scroll.
  function syncScroll(animated: boolean) {
    if (sceneH === 0 || !autoScroll.current) return false;
    // The card sits under the content's top padding, the past rows' signed margin and the
    // past block. The card's own layout event does not fire on web when only its position moves.
    if (pastH.current !== null) activeTop.current = WL_MAX * sceneH + pastOffset + pastH.current;
    // The card's bottom sits on the waterline, but a card taller than the sky above it would grow past
    // the scene's top and clip: it then keeps CARD_TOP_GAP below the top and hangs over the water.
    const y = Math.min(
      activeTop.current + activeH.current - waterlineFraction(lineIndex, lineCount) * sceneH,
      activeTop.current - CARD_TOP_GAP,
    );
    if (lastTarget.current !== null && Math.abs(y - lastTarget.current) <= 1) return false;
    lastTarget.current = y;
    scrollRef.current?.scrollTo({ y, animated });
    return true;
  }

  // The first sync after mount lands the waterline instantly; every one
  // after that (a line change, a resize) glides there. synced only flips
  // once scrollTo actually ran: if we flipped it on a bail (sceneH still 0
  // on the first render, say), the next real scroll would glide through
  // the whole transcript instead of landing instantly.
  function syncNow() {
    if (syncScroll(synced.current)) {
      synced.current = true;
    }
  }
  // The effects below call syncNow through this ref, so they run only for the
  // deps they list (re-running for an autoScroll toggle, say, would fight
  // the pill's own scrollTo) and still read the latest lineIndex, lineCount
  // and sceneH. Not useEffectEvent: under the React Compiler it kept the first
  // render's values (line 0, no dock inset), so a line change never scrolled
  // the new card clear of the dock.
  const syncNowRef = useRef(syncNow);
  useLayoutEffect(() => {
    syncNowRef.current = syncNow;
  });

  // lineIndex is handled by the line change effect below.
  useEffect(() => {
    if (arrivalPending.current) {
      const t = setTimeout(() => {
        if (!arrivalPending.current) return;
        arrivalPending.current = false;
        syncNowRef.current();
      }, SYNC_FALLBACK_MS);
      return () => clearTimeout(t);
    }
    syncNowRef.current();
  }, [lineCount, sceneH]);

  // The active line's card stays mounted across a line change: remounting the
  // whole word tree under a layout animation is what stalled every change.
  // The new line rises out of the water from these values instead, and a
  // plain text copy of the line before it lifts away over the top.
  const riseOpacity = useSharedValue(1);
  const riseY = useSharedValue(0);
  const riseScale = useSharedValue(1);
  const outLift = useSharedValue(1);
  // The line that was active before this one, and where its card sat, noted
  // while rendering the change (before the new line's layout moves activeTop).
  // Running this twice for one render changes nothing.
  const shownIndex = useRef(lineIndex);
  const outgoing = useRef<{ index: number; top: number } | null>(null);
  if (shownIndex.current !== lineIndex) {
    outgoing.current = { index: shownIndex.current, top: activeTop.current };
    shownIndex.current = lineIndex;
  }
  // Waiting for the active line's layout event to scroll with fresh
  // measurements (see syncNow's effect above for why not the stale ones).
  const syncPending = useRef(false);
  // The last line each effect below acted on, so the first line (and an
  // effect run twice for one line) neither rises nor waits.
  const risenIndex = useRef(lineIndex);
  const syncedIndex = useRef(lineIndex);
  // The scene mounts before the island loads (lineCount 0). The lines landing
  // are a first placement, not a line change: no rise, no outgoing copy, no
  // slosh, and the first scroll lands instantly once the line is laid out.
  const shownCount = useRef(lineCount);
  if (shownCount.current !== lineCount) {
    if (shownCount.current <= 0) {
      shownIndex.current = lineIndex;
      risenIndex.current = lineIndex;
      syncedIndex.current = lineIndex;
      prevLine.current = lineIndex;
      outgoing.current = null;
      synced.current = false;
      lastTarget.current = null;
      arrivalPending.current = true;
    }
    shownCount.current = lineCount;
  }
  const hasLines = lineCount > 0;
  const reveal = useSharedValue(hasLines ? 1 : 0);
  // Only the lines landing decide; instantReveal is read at that moment.
  const revealLines = useEffectEvent((shown: boolean) => {
    if (!shown) {
      cancelAnimation(reveal);
      reveal.set(0);
      return;
    }
    if (instantReveal?.()) {
      cancelAnimation(reveal);
      reveal.set(1);
      return;
    }
    reveal.set(withTiming(1, { duration: REVEAL_MS }));
  });
  useEffect(() => {
    revealLines(hasLines);
  }, [hasLines]);
  const revealStyle = useAnimatedStyle(() => ({ opacity: reveal.value }));
  const noRise = useSharedValue(0);
  const cardIn = contentReveal?.card ?? reveal;
  const rowsStyle = usePieceStyle(contentReveal?.rows ?? reveal, contentReveal?.rise ?? noRise);
  // A layout effect, so the start values are sent before the new line's text
  // is on screen and it never shows for a frame at rest before rising.
  useLayoutEffect(() => {
    if (risenIndex.current === lineIndex) return;
    risenIndex.current = lineIndex;
    cancelAnimation(riseOpacity);
    cancelAnimation(riseY);
    cancelAnimation(riseScale);
    cancelAnimation(outLift);
    riseOpacity.value = 0;
    outLift.value = 0;
    if (reducedMotion) {
      riseY.value = 0;
      riseScale.value = 1;
      riseOpacity.value = withDelay(NEW_DELAY_MS, withTiming(1, { duration: CROSSFADE_IN_MS }));
      outLift.value = withTiming(1, { duration: CROSSFADE_OUT_MS });
    } else {
      riseY.value = RISE_FROM;
      riseScale.value = RISE_SCALE_FROM;
      riseOpacity.value = withDelay(NEW_DELAY_MS, withTiming(1, { duration: RISE_FADE_MS }));
      riseY.value = withSpring(0, RISE_SPRING);
      riseScale.value = withSpring(1, RISE_SPRING);
      outLift.value = withTiming(1, { duration: LIFT_MS });
    }
    // The shared values never change identity, and risenIndex above keeps a
    // reduced-motion flip from rising the line again.
  }, [lineIndex, reducedMotion, riseOpacity, riseY, riseScale, outLift]);
  useEffect(() => {
    if (syncedIndex.current === lineIndex) return;
    syncedIndex.current = lineIndex;
    // The line's own onLayout may already have scrolled before this runs; a
    // second syncNow with the same measurements is a no-op (its 1pt guard).
    syncPending.current = true;
    const t = setTimeout(() => {
      if (!syncPending.current) return;
      syncPending.current = false;
      syncNowRef.current();
    }, SYNC_FALLBACK_MS);
    return () => clearTimeout(t);
  }, [lineIndex]);
  const cardRise = contentReveal?.rise ?? noRise;
  const riseStyle = useAnimatedStyle(() => {
    const shown = Number.isFinite(cardIn.value) ? cardIn.value : 1;
    const lift = Number.isFinite(cardRise.value) ? cardRise.value : 0;
    return {
      opacity: riseOpacity.value * shown,
      transform: [{ translateY: riseY.value + lift * (1 - shown) * PIECE_RISE }, { scaleY: riseScale.value }],
    };
  });
  const outStyle = useAnimatedStyle(() => {
    const k = Number.isFinite(outLift.value) ? outLift.value : 1;
    return {
      opacity: Math.max(0, 1 - k / OUT_FADE_SHARE),
      transform: [{ translateY: reducedMotion ? 0 : LIFT_TO * k }],
    };
  });
  // The old line's own dim row comes in as its lifting copy goes, so the two
  // never show at full strength in one place (a doubled ghost of the line).
  const freshRowStyle = useAnimatedStyle(() => ({
    opacity: Number.isFinite(outLift.value) ? outLift.value : 1,
  }));
  const freshIndex = outgoing.current?.index ?? -1;

  useEffect(() => {
    if (pill !== 'on') return;
    const t = setTimeout(() => setPill(null), 1500);
    return () => clearTimeout(t);
  }, [pill]);

  // onLineTap is a new function every render (the screen closes over
  // playback state), so tapLine reads it through a ref kept current below
  // instead of taking it as a dep: with empty deps tapLine's own identity
  // never changes, so the memoised TranscriptLine rows below don't re-render
  // on every render this component gets from an audio tick.
  const onLineTapRef = useRef(onLineTap);
  useLayoutEffect(() => {
    onLineTapRef.current = onLineTap;
  });

  const tapLine = useCallback((i: number) => {
    autoScroll.current = true;
    lastTarget.current = null;
    setPill(null);
    onLineTapRef.current(i);
  }, []);

  // A plain function, not useCallback: it must close over this render's
  // syncScroll (which itself closes over the latest lineIndex/lineCount/
  // sceneH). A memoised version would keep the first render's syncScroll,
  // which always bails because sceneH is still 0 then, so the pill's tap
  // would silently do nothing. Resetting lastTarget also clears the 1px
  // guard, which would otherwise block this scroll if the drag left the
  // view within 1px of the last auto-scrolled position.
  function enableAutoScroll() {
    autoScroll.current = true;
    lastTarget.current = null;
    setPill('on');
    syncScroll(true);
  }

  const onScrollBeginDrag = () => {
    if (autoScroll.current) {
      autoScroll.current = false;
      setPill('off');
    }
  };

  // A touch on the transcript stops a running glide (both platforms abort an
  // animated scroll on touch down) without starting a drag, so follow stays
  // on and the 1pt guard would skip the same target from then on: the line
  // rests wherever the glide stopped. Aim again when the finger lifts; at
  // rest this scrolls to where the view already is. Not while a first
  // placement or a line change still waits for the line's fresh layout.
  const onTouchEnd = () => {
    if (arrivalPending.current || syncPending.current) return;
    lastTarget.current = null;
    syncNow();
  };

  const sky = useSkyStyle();
  const night = isNight(new Date());
  const period = currentPeriod(new Date());
  const waterPalette = tideWaters[period];
  // Caustic brightness by period: dim at night, brightest by day.
  const causticIntensity = period === 'night' ? 0.07 : period === 'day' ? 0.14 : 0.1;

  return (
    <View style={styles.fill} onLayout={onLayout} onTouchStart={waterSim.wake} onTouchEnd={onTouchEnd}>
      <View style={[StyleSheet.absoluteFill, sky.from]} />
      <Animated.View style={[StyleSheet.absoluteFill, sky.to, sky.fadeStyle]} />
      {night && (
        <>
          <View style={[styles.star, { top: '15%', left: '12%' }]} />
          <View style={[styles.star, { top: '20%', right: '8%' }]} />
          <View style={[styles.star, { top: '35%', left: '25%' }]} />
          <View style={[styles.star, { top: '45%', right: '15%' }]} />
          <View style={[styles.star, { top: '55%', left: '18%' }]} />
          <View style={[styles.star, { top: '65%', right: '22%' }]} />
          <View style={[styles.star, { top: '72%', left: '30%' }]} />
        </>
      )}
      <ScrollView
        ref={scrollRef}
        style={styles.scroll}
        scrollEnabled={!scrollLocked}
        contentContainerStyle={[styles.content, { paddingTop: WL_MAX * sceneH, minHeight: sceneH + inset }]}
        onScrollBeginDrag={onScrollBeginDrag}
        onScrollEndDrag={onScrollSettled}
        onMomentumScrollEnd={onScrollSettled}
        onScroll={windowed ? onScroll : undefined}
        scrollEventThrottle={windowed ? 100 : undefined}
        bounces={false}
        overScrollMode="never"
        showsVerticalScrollIndicator={false}
        keyboardShouldPersistTaps="handled"
      >
        {measure && rowLayout ? (
          // The past rows a widening adds, laid out once out of the flow and
          // unseen, only so their real heights are known before they join it.
          <View
            pointerEvents="none"
            style={styles.measure}
            accessibilityElementsHidden
            importantForAccessibility="no-hide-descendants"
          >
            {lines.slice(measure.start, measure.end).map((text, j) => {
              const i = measure.start + j;
              return (
                <TranscriptLine
                  key={i}
                  index={i}
                  text={text}
                  tone="past"
                  blind={blind}
                  onPress={tapLine}
                  onRowLayout={rowLayout}
                />
              );
            })}
          </View>
        ) : null}
        {/* The rows above the window, as a signed top margin (see pastOffset). */}
        <Animated.View
          style={[rowsStyle, { marginTop: pastOffset }]}
          onLayout={(e) => {
            // Only a size change reports on web, and a recentred window keeps this block's
            // height while its margin moves, so the card's top is rebuilt from it (see syncScroll).
            const { height } = e.nativeEvent.layout;
            if (!Number.isFinite(height)) return;
            pastH.current = height;
            if (activeH.current > 0 && !arrivalPending.current) syncNowRef.current();
          }}
        >
          <View {...(rowsHidden ? HIDDEN_ROWS : null)}>
          {lines.slice(rowWindow.start, lineIndex).map((text, j) => {
            const i = rowWindow.start + j;
            const row = rowsHidden ? (
              <HiddenRow key={i} index={i} text={text} onRowLayout={rowLayout} />
            ) : (
              <TranscriptLine
                key={i}
                index={i}
                text={text}
                tone="past"
                blind={blind}
                onPress={tapLine}
                onRowLayout={rowLayout}
              />
            );
            return i === freshIndex ? (
              <Animated.View key={i} style={freshRowStyle}>
                {row}
              </Animated.View>
            ) : (
              row
            );
          })}
          </View>
        </Animated.View>
        <Animated.View
          style={[styles.active, riseStyle]}
          onLayout={(e) => {
            activeTop.current = e.nativeEvent.layout.y;
            activeH.current = e.nativeEvent.layout.height;
            syncPending.current = false;
            arrivalPending.current = false;
            syncNow();
          }}
        >
          {sentence}
        </Animated.View>
        {!rowsHidden && outgoing.current && outgoing.current.index !== lineIndex && lines[outgoing.current.index] !== undefined ? (
          <Animated.View
            style={[styles.outgoing, { top: outgoing.current.top }, outStyle]}
            pointerEvents="none"
            accessibilityElementsHidden
            importantForAccessibility="no-hide-descendants"
          >
            <Frost frosted={blind}>
              <Text style={styles.outgoingText}>{lines[outgoing.current.index]}</Text>
            </Frost>
          </Animated.View>
        ) : null}
        <View style={[styles.water, { paddingBottom: (1 - WL_MIN) * sceneH + inset }]}>
          {/* Only ever a fallback below the canvas's own bottom (content
             scrolled past one screen): its top sits exactly at the canvas's
             bottom edge so it never shows a straight edge against the live
             curve above it. */}
          <View
            style={[styles.waterBody, { top: sceneH + inset, backgroundColor: waterPalette.deep }]}
            pointerEvents="none"
          />
          {WATER_EFFECTS ? (
            <WaterSurface
              width={bandWidth}
              boatY={waterSim.boatY}
              boatAngle={waterSim.boatAngle}
              boatX={waterSim.boatX}
              boatDragging={waterSim.boatDragging}
              tilt={waterSim.tilt}
              splashAt={waterSim.splashAt}
              setBoatX={waterSim.setBoatX}
              flickBoat={waterSim.flickBoat}
              enabled={isFocused && appActive && !waterOff}
              reducedMotion={reducedMotion}
              onWidthChange={setBandWidth}
              onSplash={(x) => runOnUI(waterSim.splashAt)(x, TAP_SPLASH)}
            />
          ) : null}
          {WATER_EFFECTS && !waterOff ? (
            <WaterCanvas
              height={sceneH + inset + 20}
              initialWidth={seedW}
              lineD={waterSim.lineD}
              boatX={waterSim.boatX}
              boatY={waterSim.boatY}
              boatAngle={waterSim.boatAngle}
              palette={waterPalette}
              time={waterSim.time}
              centreY={waterSim.centreY}
              intensity={causticIntensity}
              reducedMotion={reducedMotion}
            />
          ) : null}
          {below}
          <Animated.View style={rowsStyle}>
            <View {...(rowsHidden ? HIDDEN_ROWS : null)}>
            {lines.slice(lineIndex + 1, rowWindow.end).map((text, j) => {
              const i = lineIndex + 1 + j;
              const row = rowsHidden ? (
                <HiddenRow key={i} index={i} text={text} onRowLayout={rowLayout} />
              ) : (
                <TranscriptLine
                  key={i}
                  index={i}
                  text={text}
                  tone="next"
                  blind={blind}
                  onPress={tapLine}
                  depth={Math.min(j + 1, STILL_DEPTH)}
                  time={waterSim.time}
                  shallow={waterPalette.shallow}
                  onRowLayout={rowLayout}
                />
              );
              return i === freshIndex ? (
                <Animated.View key={i} style={freshRowStyle}>
                  {row}
                </Animated.View>
              ) : (
                row
              );
            })}
            </View>
          </Animated.View>
          {nextSpacerH > 0 ? <View style={{ height: nextSpacerH }} /> : null}
        </View>
      </ScrollView>
      {countdown !== null ? (
        <View style={[StyleSheet.absoluteFill, styles.countdownWrap, { paddingBottom: inset }]} pointerEvents="none">
          <Text style={styles.countdown}>{countdown}</Text>
        </View>
      ) : null}
      <Animated.View
        style={[StyleSheet.absoluteFill, revealStyle]}
        pointerEvents="box-none">
        <LineRail
          lineIndex={lineIndex}
          lineCount={lineCount}
          reducedMotion={reducedMotion}
          style={sceneH > 0 ? { top: 0.4 * sceneH, bottom: 0.34 * sceneH + inset } : { top: '40%', bottom: '34%' }}
          onJump={tapLine}
        />
        {pinned ? (
          <View style={[styles.pinned, sceneH > 0 ? { top: PIN_TOP * sceneH } : { top: '20%' }]} pointerEvents="none">
            {pinned}
          </View>
        ) : null}
      </Animated.View>
      {banner ? (
        <View style={[StyleSheet.absoluteFill, styles.bannerWrap, { paddingBottom: inset }]} pointerEvents="box-none">
          {banner}
        </View>
      ) : null}
      {pill ? (
        <View style={[styles.pillWrap, { bottom: inset + 8 }]} pointerEvents="box-none">
          <Animated.View entering={FadeIn.duration(160)} exiting={FadeOut.duration(160)}>
            <Pressable onPress={enableAutoScroll} style={styles.pill} accessibilityRole="button">
              <Text style={styles.pillText}>
                {pill === 'off' ? t('player.autoScrollDisabled') : t('player.autoScrollEnabled')}
              </Text>
            </Pressable>
          </Animated.View>
        </View>
      ) : null}
    </View>
  );
});

// Underwater row styling by depth (1..4, deeper rows reuse the depth-4
// values): colour mixed toward the period's shallow water, opacity, and a
// same-colour text shadow that reads as blur without expo-blur.
const DEPTH_MIX = [0.2, 0.35, 0.5, 0.6];
const DEPTH_OPACITY = [0.8, 0.65, 0.5, 0.4];
const DEPTH_SHADOW_RADIUS = [0, 2, 4, 6];
/** Rows this deep or deeper look the same and do not sway, so they all get
 * this one depth: a line change then leaves their props, and their memo,
 * alone instead of re-rendering every row below the waterline. */
const STILL_DEPTH = 7;

/** A past or upcoming line in the transcript: dim, centred, tap to jump.
 * Next lines sit under the waterline and lose the card look; depth (1 for
 * the row right under the line) tints, dims and softens them, and rows six
 * deep or shallower sway a little with the water's own motion. */
const TranscriptLine = memo(function TranscriptLine({
  index,
  text,
  tone,
  blind,
  onPress,
  depth,
  time,
  shallow,
  onRowLayout,
}: {
  index: number;
  text: string;
  tone: 'past' | 'next';
  blind: boolean;
  onPress: (i: number) => void;
  depth?: number;
  time?: SharedValue<number>;
  shallow?: string;
  onRowLayout?: (index: number, height: number) => void;
}) {
  const { t } = useT();
  const submerged = tone === 'next' && depth !== undefined;
  const styleDepth = submerged ? Math.min(depth, 4) : 1;
  const motionDepth = submerged ? Math.min(depth, 6) : 0;
  const wobble = submerged && depth < STILL_DEPTH;
  // The sway reads the depth from a shared value, so a row moving one step
  // deeper on a line change updates a number instead of rebuilding its
  // animated style.
  const swayDepth = useSharedValue(motionDepth);
  useEffect(() => {
    swayDepth.value = motionDepth;
  }, [motionDepth, swayDepth]);

  const submergedColor =
    submerged && shallow
      ? interpolateColor(DEPTH_MIX[styleDepth - 1], [0, 1], [tide.text, shallow])
      : tide.text;
  const shadowRadius = DEPTH_SHADOW_RADIUS[styleDepth - 1];

  // Deps intentionally omit `text`/`blind`: the wobble only ever depends on
  // whether this row sways and the shared values it reads.
  const wobbleStyle = useAnimatedStyle(() => {
    'worklet';
    if (!wobble || !time) return {};
    const t = time.value;
    const d = swayDepth.value;
    return {
      transform: [
        { translateX: (1.5 + 0.6 * d) * Math.sin(0.4 * t + d * 1.7) },
        { scaleY: 1 + 0.012 * Math.sin(0.3 * t + d) },
      ],
    };
  }, [wobble, time]);

  const row = (
    <Frost frosted={blind}>
      <Text
        style={
          submerged
            ? [
                styles.dimText,
                {
                  color: submergedColor,
                  opacity: DEPTH_OPACITY[styleDepth - 1],
                  textShadowColor: submergedColor,
                  textShadowOffset: { width: 0, height: 0 },
                  textShadowRadius: Platform.OS === 'android' ? Math.min(shadowRadius, 5) : shadowRadius,
                },
              ]
            : styles.dimText
        }
      >
        {text}
      </Text>
    </Frost>
  );

  return (
    <Pressable
      onPress={() => onPress(index)}
      onLayout={onRowLayout ? (e) => onRowLayout(index, e.nativeEvent.layout.height) : undefined}
      style={styles.dimLine}
      accessibilityRole="button"
      accessibilityLabel={tone === 'past' ? t('player.previousLine') : t('player.nextLine')}
    >
      {submerged ? (
        <Animated.View style={[styles.submergedRow, wobbleStyle]}>{row}</Animated.View>
      ) : (
        <View style={styles.dimCard}>{row}</View>
      )}
    </Pressable>
  );
});

/** A past or next row while `rowsHidden` (the catch game): no Frost, no animated
 * style, no tap. Unseen text in the same boxes, so the scroll layout and the
 * measured heights stay what they were. */
const HiddenRow = memo(function HiddenRow({
  index,
  text,
  onRowLayout,
}: {
  index: number;
  text: string;
  onRowLayout?: (index: number, height: number) => void;
}) {
  return (
    <View
      onLayout={onRowLayout ? (e) => onRowLayout(index, e.nativeEvent.layout.height) : undefined}
      style={styles.dimLine}
    >
      <View style={styles.submergedRow}>
        <Text style={[styles.dimText, styles.hiddenText]}>{text}</Text>
      </View>
    </View>
  );
});

/** design: `--wl: 62 - t*5%` (t on a 0..4 scale here becomes lineIndex / (lineCount-1)). */
function waterlineFraction(lineIndex: number, lineCount: number) {
  return WL_MAX - 0.2 * (lineIndex / Math.max(1, lineCount - 1));
}

/** The wrapper props of past and next rows while `rowsHidden`: in place, unseen, untappable, unread. */
const HIDDEN_ROWS = {
  style: { opacity: 0 },
  pointerEvents: 'none',
  accessibilityElementsHidden: true,
  importantForAccessibility: 'no-hide-descendants',
} as const;

const styles = StyleSheet.create({
  fill: { flex: 1, overflow: 'hidden' },
  star: {
    position: 'absolute',
    width: 2,
    height: 2,
    borderRadius: 1,
    backgroundColor: '#FFFFFF',
    zIndex: 1,
  },
  scroll: { flex: 1, zIndex: 2 },
  content: { position: 'relative' },
  measure: { position: 'absolute', left: 0, right: 0, top: 0, opacity: 0 },
  active: {
    paddingLeft: 16,
    paddingRight: 44,
    paddingBottom: 10,
    zIndex: 3,
  },
  // Sits where the previous active card was, with the card's own padding, so
  // the copy lifts away from roughly where the line was read.
  outgoing: {
    position: 'absolute',
    left: 0,
    right: 0,
    paddingLeft: 32,
    paddingRight: 44,
    paddingTop: 14,
    zIndex: 3,
  },
  outgoingText: {
    fontFamily: fonts.serifJp,
    fontSize: 22,
    lineHeight: 32,
    textAlign: 'center',
    color: tide.text,
  },
  water: {
    flexGrow: 1,
    overflow: 'visible',
    paddingLeft: 16,
    paddingRight: 44,
    paddingTop: 8,
    zIndex: 2,
  },
  waterBody: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 20,
    bottom: 0,
  },
  dimLine: {
    paddingLeft: 16,
    paddingRight: 44,
    paddingVertical: 5,
  },
  dimCard: {
    paddingVertical: 10,
    paddingLeft: 16,
    paddingRight: 44,
    opacity: 0.55,
  },
  submergedRow: {
    paddingVertical: 10,
    paddingLeft: 16,
    paddingRight: 44,
  },
  hiddenText: { opacity: 0 },
  dimText: {
    fontFamily: fonts.serifJp,
    fontSize: 15,
    lineHeight: 22,
    textAlign: 'center',
    color: tide.text,
  },
  countdownWrap: {
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 4,
  },
  countdown: {
    fontFamily: fonts.serifLight,
    fontSize: 200,
    lineHeight: 210,
    color: 'rgba(255,158,128,0.18)',
    fontVariant: ['tabular-nums'],
  },
  pinned: { position: 'absolute', left: 16, right: 44, zIndex: 4 },
  bannerWrap: {
    zIndex: 5,
  },
  pillWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    alignItems: 'center',
    zIndex: 6,
  },
  pill: {
    height: 32,
    paddingHorizontal: 14,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: 999,
    backgroundColor: 'rgba(20,28,44,0.72)',
    borderWidth: 1,
    borderColor: 'rgba(255,226,160,0.28)',
  },
  pillText: {
    fontFamily: fonts.ui,
    fontSize: 13,
    color: DOCK_GOLD_INK,
  },
});
