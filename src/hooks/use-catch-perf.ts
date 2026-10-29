// PERF-TEMP: dev-only timing for the Catch the word lag. Delete this file and its call in video/[id].tsx before accept.
import { useEffect } from 'react';
import { type FrameInfo, useFrameCallback, useSharedValue } from 'react-native-reanimated';

/** While `on`: counts UI frames longer than 25ms and JS stalls longer than 50ms
 * (a 100ms interval that fires late), and logs one `[perf]` line every 2s. */
export function useCatchPerf(on: boolean) {
  const frames = useSharedValue(0);
  const slow = useSharedValue(0);
  const worst = useSharedValue(0);
  const cb = (info: FrameInfo) => {
    'worklet';
    const dt = info.timeSincePreviousFrame;
    if (dt === null || dt === undefined || !Number.isFinite(dt)) return;
    frames.value += 1;
    if (dt > 25) {
      slow.value += 1;
      if (dt > worst.value) worst.value = dt;
    }
  };
  const frame = useFrameCallback(cb, false);
  const setFrames = frame.setActive;
  useEffect(() => {
    if (!__DEV__ || !on) return;
    frames.value = 0;
    slow.value = 0;
    worst.value = 0;
    setFrames(true);
    let last = Date.now();
    let stalls = 0;
    let jsWorst = 0;
    const tick = setInterval(() => {
      const now = Date.now();
      const drift = now - last - 100;
      last = now;
      if (drift > 50) {
        stalls += 1;
        if (drift > jsWorst) jsWorst = drift;
      }
    }, 100);
    const flush = setInterval(() => {
      console.log(
        `[perf] ui frames=${frames.value} slow(>25ms)=${slow.value} worst=${Math.round(worst.value)}ms | js stalls(>50ms)=${stalls} worst=${Math.round(jsWorst)}ms`,
      );
      frames.value = 0;
      slow.value = 0;
      worst.value = 0;
      stalls = 0;
      jsWorst = 0;
    }, 2000);
    return () => {
      setFrames(false);
      clearInterval(tick);
      clearInterval(flush);
    };
  }, [on, frames, slow, worst, setFrames]);
}
