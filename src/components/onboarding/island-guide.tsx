import { type MutableRefObject, useEffect, useRef, useState } from 'react';

import { GuideLayer } from '@/components/onboarding/guide-layer';
import { setGuideStep, useGuideAnchors, useGuideStep } from '@/lib/guide';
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
 * Moments 3a to 3d of the first-run guide: lights Listen, then Shadow on line 1,
 * Shadow on line 2 (two bubbles: the prep passes, then Again and Ready) and Shadow on line 3 alone. The layer fades out
 * while the real ladder run is on screen. Only a finished Compare moves the guide on (the island's onEchoTakeStopped);
 * any other run end keeps the step.
 */
export function IslandGuide(p: IslandGuideProps) {
  const { t } = useT();
  const step = useGuideStep();
  const card = useGuideAnchors().lineCard;
  const [tapped, setTapped] = useState(false);
  const wasPlaying = useRef(false);
  // The prep step's second bubble (Again and Ready) shows after a tap outside the hole; Shadow stays tappable throughout.
  const [secondOn, setSecondOn] = useState('');
  const second = step === 'prep' && secondOn === step;

  const running = p.stageActive || (p.echoStep !== 'idle' && p.echoStep !== 'done');

  // Under the guide the island plays a line once and parks it at its top
  // (`playsOnce` there), so playing turning false means the line ended and
  // nothing is still running when Shadow lights up.
  useEffect(() => {
    if (step !== 'listen') return;
    if (running || (wasPlaying.current && !p.playing)) setGuideStep('shadow');
    else if (p.playing) wasPlaying.current = true;
  }, [p.playing, running, step]);

  // The hint stops on the first tap of each step and restarts with the next.
  useEffect(() => {
    setTapped(running || p.playing);
  }, [running, p.playing, step]);

  const target = step === 'listen' ? p.anchors.current.play : p.anchors.current.record;
  const cx = target ? target.x + target.width / 2 : NaN;
  const cy = target ? p.sceneTop + p.dockY.current + target.y + 22 : NaN;
  const have = Number.isFinite(cx) && Number.isFinite(cy);
  if (step !== 'listen' && step !== 'shadow' && step !== 'prep' && step !== 'solo') return null;
  return (
    <GuideLayer
      enabled={!running}
      holes={have ? [{ x: cx - HOLE / 2, y: cy - HOLE / 2, width: HOLE, height: HOLE, radius: HOLE / 2 }] : []}
      // The current line card stays lit so the line, reading and gloss are readable.
      seeThrough={card ? [{ x: card.x, y: card.y, width: card.width, height: card.height, radius: 24 }] : undefined}
      hint={have ? { x: cx, y: cy } : undefined}
      stopped={tapped}
      onTapOutside={step === 'prep' && !second ? () => setSecondOn('prep') : undefined}
      bubble={{
        kind: step === 'listen' ? 'listen' : step === 'solo' ? 'proud' : 'record',
        text:
          step === 'prep'
            ? second
              ? t('guide.prep2', { again: t('ladder.again') })
              : t('guide.prep', {
                  a: t('settings.onboarding.passMemoriseTitle'),
                  b: t('settings.onboarding.passSayTitle'),
                })
            : t(step === 'listen' ? 'guide.listen' : step === 'shadow' ? 'guide.shadow' : 'guide.solo'),
      }}
    />
  );
}
