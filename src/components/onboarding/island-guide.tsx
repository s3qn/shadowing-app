import { router } from 'expo-router';
import { type MutableRefObject, useEffect, useRef, useState } from 'react';

import { GuideLayer } from '@/components/onboarding/guide-layer';
import { setGuideStep, skipGuide, useGuideStep } from '@/lib/guide';
import { useT } from '@/lib/i18n';

type Box = { x: number; y: number; width: number };

export type IslandGuideProps = {
  /** The dock's play and record boxes, relative to the dock root. */
  anchors: MutableRefObject<Partial<Record<string, Box>>>;
  /** The dock root's y inside the scene. */
  dockY: MutableRefObject<number>;
  /** Screen y of the scene's top: the status bar plus the header row. */
  sceneTop: number;
  playing: boolean;
  echoStep: string;
  stageActive: boolean;
};

/** A dock button is 48 pt; the hole is inflated 8 pt a side. */
const HOLE = 64;

/**
 * Moments 3a and 3b of the first-run guide: lights Listen, then Shadow, on the
 * guide's first island. The layer fades out while the real ladder run is on
 * screen; when the run ends the guide moves to the topic grid.
 */
export function IslandGuide(p: IslandGuideProps) {
  const { t } = useT();
  const step = useGuideStep();
  const [tapped, setTapped] = useState(false);
  const ran = useRef(false);
  const wasPlaying = useRef(false);

  const running = p.stageActive || (p.echoStep !== 'idle' && p.echoStep !== 'done');

  // Under the guide the island plays a line once and parks it at its top
  // (`playsOnce` there), so playing turning false means the line ended and
  // nothing is still running when Shadow lights up.
  useEffect(() => {
    if (step !== 'listen') return;
    if (running || (wasPlaying.current && !p.playing)) setGuideStep('shadow');
    else if (p.playing) wasPlaying.current = true;
  }, [p.playing, running, step]);

  useEffect(() => {
    if (step !== 'shadow') return;
    if (running) ran.current = true;
    else if (ran.current) {
      setGuideStep('topics');
      router.replace('/phrases');
    }
  }, [running, step]);

  // The hint stops on the first tap of each step and restarts with the next.
  useEffect(() => {
    setTapped(running || p.playing);
  }, [running, p.playing, step]);

  const target = step === 'listen' ? p.anchors.current.play : step === 'shadow' ? p.anchors.current.record : undefined;
  const cx = target ? target.x + target.width / 2 : NaN;
  const cy = target ? p.sceneTop + p.dockY.current + target.y + 22 : NaN;
  const have = Number.isFinite(cx) && Number.isFinite(cy);
  if (step !== 'listen' && step !== 'shadow') return null;
  return (
    <GuideLayer
      enabled={!running}
      holes={have ? [{ x: cx - HOLE / 2, y: cy - HOLE / 2, width: HOLE, height: HOLE, radius: HOLE / 2 }] : []}
      hint={have ? { x: cx, y: cy } : undefined}
      stopped={tapped}
      bubble={{ kind: step === 'listen' ? 'listen' : 'record', text: t(step === 'listen' ? 'guide.listen' : 'guide.shadow') }}
      onSkip={skipGuide}
    />
  );
}
