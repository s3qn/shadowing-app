import { Blur, Canvas, Fill, Group, Paint, Path, RadialGradient } from '@shopify/react-native-skia';
import { type MutableRefObject, useEffect, useRef, useState } from 'react';
import { Image, StyleSheet, View, useWindowDimensions } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useDerivedValue,
  cancelAnimation,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';

import { GuideBubble } from '@/components/onboarding/guide-bubble';
import { PrismButton } from '@/components/prism';
import { useT } from '@/lib/i18n';

type Box = { x: number; y: number; width: number };
type Step = 'listen' | 'record' | 'proud';

export type StarterGuideProps = {
  enabled: boolean;
  /** The dock's play and record boxes, relative to the dock root. */
  anchors: MutableRefObject<Partial<Record<string, Box>>>;
  /** The dock root's y inside the scene. */
  dockY: MutableRefObject<number>;
  /** Screen y of the scene's top: the status bar plus the header row. */
  sceneTop: number;
  /** Distance from the screen's bottom to the dock's top edge. */
  dockTop: number;
  playing: boolean;
  echoStep: string;
  stageActive: boolean;
  idx: number;
  lineCount: number;
  /** `recordedAt` of the current line's take, if any. */
  takeAt: number | undefined;
  onFinish: () => void;
};

const HOLE_R = 60;
/** The halo is a 90pt radial gradient centred on the button. */
const HALO_R = 90;
const HALO_COLORS = ['rgba(210,240,255,1)', 'rgba(210,240,255,0.35)', 'rgba(210,240,255,0)'];
const HALO_POS = [0, 0.35, 0.68];
/** The paw box relative to the pad centre (the Play or Record centre), at 1.0x. */
const PAW = { left: -43.52, top: -61.44, width: 86.7, height: 87.38 };
const PAW_SRC = require('../../../assets/images/guide/guide-paw.png');
/** The Play glyph's triangle, relative to the same pad centre. */
const PLAY_TRI = 'M -6 -10 L -6 10 L 10 0 Z';
const LOOP_MS = 1400;
const TAP_FADE_MS = 150;

// Keyframe times are fractions of the loop. The arc lands the pad centre on
// Play at 720ms, holds 120ms, then returns over 560ms.
const T_HIT = 0.5143;
const T_HOLD = 0.6;
const EASE_X = Easing.bezier(0.2, 0.7, 0.3, 1).factory();
const EASE_Y = Easing.bezier(0.55, 0, 0.9, 0.6).factory();
const PAW_OP_T = [0, 0.18, 0.5143, 0.5303, 0.6, 0.92, 1];
const PAW_OP_V = [0, 1, 1, 0.65, 0.65, 0, 0];
const SCALE_T = [0, 0.5133, 0.5857, 0.6, 1];
const SCALE_V = [1, 1, 0.9, 0.9, 1];
const HALO_T = [0, 0.3943, 0.4743, 0.6, 0.7, 1];
const HALO_V = [0, 0, 0.85, 0.85, 0, 0];
const GLOW_T = [0, 0.5143, 0.5303, 0.6, 0.7, 1];
const GLOW_V = [0, 0, 1, 1, 0, 0];

/** A finite value in [0, 1], or 0. */
function unit(v: number): number {
  'worklet';
  return Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 0;
}

/** A finite value, or 0. */
function num(v: number): number {
  'worklet';
  return Number.isFinite(v) ? v : 0;
}

/** Linear keyframes over the loop (the mock's `linear` segments). */
function keyed(q: number, times: number[], values: number[]): number {
  'worklet';
  for (let i = 1; i < times.length; i++) {
    if (q <= times[i]) {
      const span = times[i] - times[i - 1];
      const k = span > 0 ? (q - times[i - 1]) / span : 1;
      return values[i - 1] + (values[i] - values[i - 1]) * k;
    }
  }
  return values[values.length - 1];
}

/** One eased arc channel: `from` at the loop start, 0 at the hit, held, then `from` again. */
function arc(q: number, ease: (t: number) => number, from: number): number {
  'worklet';
  if (q < T_HIT) return from * (1 - ease(q / T_HIT));
  if (q < T_HOLD) return 0;
  return from * ease((q - T_HOLD) / (1 - T_HOLD));
}

/**
 * The guided first win on the starter island: dims the player around the one
 * control needed now (Listen, then Record), with a paw tap hint and a
 * Kageneko bubble above the dock. It never blocks a tap: the dim, paw and halo
 * ignore touches. The first tap of each step fades the hint out. While
 * the real ladder run is on screen it hides.
 */
export function StarterGuide(p: StarterGuideProps) {
  const { t } = useT();
  const { width } = useWindowDimensions();
  const reduced = useReducedMotion();
  const startedAt = useRef(Date.now());
  const [step, setStep] = useState<Step>('listen');
  const [collected, setCollected] = useState(0);
  const [tapped, setTapped] = useState(false);
  const lines = useRef(new Set<number>());
  const seenAt = useRef<number | undefined>(undefined);
  const ran = useRef(false);
  const wasPlaying = useRef(false);
  const idxRef = useRef(p.idx);
  idxRef.current = p.idx;

  const running = p.stageActive || (p.echoStep !== 'idle' && p.echoStep !== 'done');

  useEffect(() => {
    if (running) ran.current = true;
    if (running && step === 'listen') setStep('record');
  }, [running, step]);

  // Under the guide the island screen plays a line once and parks it at its
  // top (`playsOnce` there), so playing turning false means the line ended
  // and nothing is still running when Record lights up.
  useEffect(() => {
    if (step !== 'listen') return;
    if (p.playing) wasPlaying.current = true;
    else if (wasPlaying.current) setStep('record');
  }, [p.playing, step]);

  // A take counts once per new recording, for the line it was made on.
  useEffect(() => {
    const at = p.takeAt;
    if (at === undefined || at === seenAt.current) return;
    seenAt.current = at;
    if (at > startedAt.current) {
      lines.current.add(idxRef.current);
      setCollected(lines.current.size);
    }
  }, [p.takeAt]);

  useEffect(() => {
    if (!running && ran.current && step === 'record' && collected >= p.lineCount && p.lineCount > 0) setStep('proud');
  }, [running, step, collected, p.lineCount]);

  // The hint stops on the first tap of each step (Play, then Record) and
  // restarts when the step changes, so Record gets its own hint.
  useEffect(() => {
    setTapped(running || p.playing);
  }, [running, p.playing, step]);

  const target = step === 'listen' ? p.anchors.current.play : step === 'record' ? p.anchors.current.record : undefined;
  const cxNow = target ? target.x + target.width / 2 : NaN;
  const cyNow = target ? p.sceneTop + p.dockY.current + target.y + 22 : NaN;
  const have = Number.isFinite(cxNow) && Number.isFinite(cyNow);

  const cx = useSharedValue(0);
  const cy = useSharedValue(0);
  const placed = useRef(false);
  useEffect(() => {
    if (!have) return;
    if (!placed.current || reduced) {
      cx.value = cxNow;
      cy.value = cyNow;
      placed.current = true;
      return;
    }
    const cfg = { duration: 350, easing: Easing.inOut(Easing.cubic) };
    cx.value = withTiming(cxNow, cfg);
    cy.value = withTiming(cyNow, cfg);
  }, [have, cxNow, cyNow, reduced, cx, cy]);

  const fade = useSharedValue(0);
  const spot = p.enabled && have && !running && step !== 'proud';
  useEffect(() => {
    fade.value = withTiming(spot ? 1 : 0, { duration: 240, easing: Easing.out(Easing.quad) });
  }, [spot, fade]);
  const dimStyle = useAnimatedStyle(() => ({ opacity: num(fade.value) }));
  const centre = useDerivedValue(() => ({ x: num(cx.value), y: num(cy.value) }));

  // One loop progress drives the paw, halo and glow. Reduced motion runs a
  // separate 2s halo pulse and keeps the paw still.
  const progress = useSharedValue(0);
  const rmPulse = useSharedValue(0);
  const live = useSharedValue(1);
  useEffect(() => {
    if (!p.enabled || tapped) return;
    live.value = 1;
    if (reduced) {
      rmPulse.value = 0;
      rmPulse.value = withRepeat(withTiming(1, { duration: 1000, easing: Easing.inOut(Easing.ease) }), -1, true);
      return () => cancelAnimation(rmPulse);
    }
    progress.value = 0;
    progress.value = withRepeat(withTiming(1, { duration: LOOP_MS, easing: Easing.linear }), -1, false);
    return () => cancelAnimation(progress);
  }, [reduced, p.enabled, tapped, progress, rmPulse, live]);

  // Stops the loops and fades everything out until the next step starts them.
  useEffect(() => {
    if (!tapped) return;
    cancelAnimation(progress);
    cancelAnimation(rmPulse);
    live.value = withTiming(0, { duration: TAP_FADE_MS, easing: Easing.out(Easing.quad) });
  }, [tapped, progress, rmPulse, live]);

  const pawStyle = useAnimatedStyle(() => {
    const q = unit(progress.value);
    const x = reduced ? 0 : arc(q, EASE_X, -60);
    const y = reduced ? 0 : arc(q, EASE_Y, -60);
    const rot = reduced ? 0 : arc(q, EASE_X, -28);
    const s = reduced ? 1 : keyed(q, SCALE_T, SCALE_V);
    const o = reduced ? 0.65 : keyed(q, PAW_OP_T, PAW_OP_V);
    return {
      left: num(cx.value),
      top: num(cy.value),
      opacity: o * num(fade.value) * num(live.value),
      transform: [{ translateX: x }, { translateY: y }, { rotate: `${rot}deg` }, { scale: s }],
    };
  });
  const haloOp = useDerivedValue(() => {
    const k = reduced ? 0.25 + 0.6 * unit(rmPulse.value) : keyed(unit(progress.value), HALO_T, HALO_V);
    return k * num(fade.value) * num(live.value);
  });
  const glowOp = useDerivedValue(() =>
    reduced ? 0 : keyed(unit(progress.value), GLOW_T, GLOW_V) * num(fade.value) * num(live.value),
  );
  const triXf = useDerivedValue(() => [{ translateX: num(cx.value) }, { translateY: num(cy.value) }]);

  if (!p.enabled) return null;

  const bubbleText = step === 'listen' ? t('intro.listenBubble') : step === 'record' ? t('intro.recordBubble') : t('intro.proudBubble');
  const showBubble = !running;

  return (
    <View style={StyleSheet.absoluteFill} pointerEvents="box-none">
      <Animated.View style={[StyleSheet.absoluteFill, dimStyle]} pointerEvents="none">
        <Canvas style={StyleSheet.absoluteFill}>
          <Fill>
            <RadialGradient
              c={centre}
              r={HOLE_R}
              colors={['rgba(3,5,10,0)', 'rgba(3,5,10,0)', 'rgba(3,5,10,0.72)']}
              positions={[0, 0.5, 1]}
            />
          </Fill>
        </Canvas>
      </Animated.View>
      <View style={StyleSheet.absoluteFill} pointerEvents="none">
        <Canvas style={StyleSheet.absoluteFill}>
          <Group blendMode={reduced ? 'srcOver' : 'plus'} opacity={haloOp}>
            <Fill>
              <RadialGradient c={centre} r={HALO_R} colors={HALO_COLORS} positions={HALO_POS} />
            </Fill>
          </Group>
        </Canvas>
      </View>
      <Animated.View style={[styles.pawAnchor, pawStyle]} pointerEvents="none">
        <Image source={PAW_SRC} style={styles.paw} resizeMode="stretch" />
      </Animated.View>
      <View style={StyleSheet.absoluteFill} pointerEvents="none">
        <Canvas style={StyleSheet.absoluteFill}>
          <Group transform={triXf}>
            <Group opacity={glowOp} layer={<Paint><Blur blur={2.5} /></Paint>}>
              <Path path={PLAY_TRI} color="rgba(150,220,255,0.95)" />
            </Group>
            <Group opacity={glowOp}>
              <Path path={PLAY_TRI} color="#EEFAFF" />
            </Group>
          </Group>
        </Canvas>
      </View>
      {showBubble ? (
        <View key={step} style={[styles.bubble, { bottom: p.dockTop + 16, width }]} pointerEvents="box-none">
          <GuideBubble kind={step === 'proud' ? 'proud' : step} text={bubbleText} />
          {step === 'proud' ? (
            <View style={styles.cont}>
              <PrismButton shape="pill" verb="listen" label={t('intro.continue')} onPress={p.onFinish} />
            </View>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  pawAnchor: { position: 'absolute', width: 0, height: 0 },
  paw: { position: 'absolute', left: PAW.left, top: PAW.top, width: PAW.width, height: PAW.height },
  bubble: { position: 'absolute', left: 0, alignItems: 'center', gap: 8 },
  cont: { alignItems: 'center' },
});
