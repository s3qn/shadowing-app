import { Canvas, Fill, RadialGradient } from '@shopify/react-native-skia';
import { type MutableRefObject, useEffect, useRef, useState } from 'react';
import { StyleSheet, View, useWindowDimensions } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useDerivedValue,
  cancelAnimation,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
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
const RING = 56;
const DOT = 14;

/**
 * The guided first win on the starter island: dims the player around the one
 * control needed now (Listen, then Record), with a pulsing ring and a tap dot,
 * and a Kageneko bubble above the dock. It never blocks a tap: the dim, ring
 * and dot ignore touches. While the real ladder run is on screen it hides.
 */
export function StarterGuide(p: StarterGuideProps) {
  const { t } = useT();
  const { width } = useWindowDimensions();
  const reduced = useReducedMotion();
  const startedAt = useRef(Date.now());
  const [step, setStep] = useState<Step>('listen');
  const [collected, setCollected] = useState(0);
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
  const dimStyle = useAnimatedStyle(() => ({ opacity: Number.isFinite(fade.value) ? fade.value : 0 }));
  const centre = useDerivedValue(() => ({
    x: Number.isFinite(cx.value) ? cx.value : 0,
    y: Number.isFinite(cy.value) ? cy.value : 0,
  }));

  const pulse = useSharedValue(0);
  const tap = useSharedValue(0);
  useEffect(() => {
    if (reduced || !p.enabled) {
      cancelAnimation(pulse);
      cancelAnimation(tap);
      pulse.value = 0;
      tap.value = 0;
      return;
    }
    pulse.value = withRepeat(withTiming(1, { duration: 1200, easing: Easing.out(Easing.quad) }), -1, false);
    tap.value = withRepeat(
      withSequence(withTiming(1, { duration: 300 }), withTiming(0, { duration: 300 }), withDelay(600, withTiming(0, { duration: 0 }))),
      -1,
      false,
    );
    return () => {
      cancelAnimation(pulse);
      cancelAnimation(tap);
    };
  }, [reduced, p.enabled, pulse, tap]);
  const ringStyle = useAnimatedStyle(() => {
    const k = Number.isFinite(pulse.value) ? pulse.value : 0;
    return {
      left: (Number.isFinite(cx.value) ? cx.value : 0) - RING / 2,
      top: (Number.isFinite(cy.value) ? cy.value : 0) - RING / 2,
      opacity: (Number.isFinite(fade.value) ? fade.value : 0) * 0.7 * (1 - k),
      transform: [{ scale: 1 + 0.18 * k }],
    };
  });
  const dotStyle = useAnimatedStyle(() => {
    const k = Number.isFinite(tap.value) ? tap.value : 0;
    return {
      left: (Number.isFinite(cx.value) ? cx.value : 0) + 22 - DOT / 2,
      top: (Number.isFinite(cy.value) ? cy.value : 0) + 22 - DOT / 2,
      opacity: 0.9 * (Number.isFinite(fade.value) ? fade.value : 0),
      transform: [{ translateY: 6 * k }, { scale: 1 - 0.15 * k }],
    };
  });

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
      <Animated.View style={[styles.ring, ringStyle]} pointerEvents="none" />
      {reduced ? null : <Animated.View style={[styles.dot, dotStyle]} pointerEvents="none" />}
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
  ring: {
    position: 'absolute',
    width: RING,
    height: RING,
    borderRadius: RING / 2,
    borderWidth: 2,
    borderColor: 'rgba(255,255,255,0.7)',
  },
  dot: { position: 'absolute', width: DOT, height: DOT, borderRadius: DOT / 2, backgroundColor: '#ECE8F4' },
  bubble: { position: 'absolute', left: 0, alignItems: 'center', gap: 8 },
  cont: { alignItems: 'center' },
});
