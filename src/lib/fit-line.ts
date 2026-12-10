import type { Line } from '@/lib/api';

/**
 * The font scale (0..1] that lets a line's words fit in about two rows of
 * `width`. The single-row width at scale 1 is estimated from the character
 * count (`em` of the base size per character, 1.0 for Japanese, 0.6 for
 * Latin text) plus the 8 pt side padding of each word. The floor wins: a
 * line too long for two rows at `min` wraps to a third row instead of being
 * cut. An estimate, never a measurement, so it costs no layout pass.
 */
export function fitScale(
  line: Line,
  width: number,
  opts: { base: number; min: number; em: number },
): number {
  const { base, min, em } = opts;
  if (!(width > 0) || !(base > 0)) return 1;
  const estimate = Array.from(line.ja).length * em * base + line.words.length * 8;
  if (!(estimate > 0)) return 1;
  const raw = (2 * width) / estimate;
  return Math.min(1, Math.max(min / base, raw));
}

/** How a label is drawn in a round badge: its lines, font scale (of the base size) and tracking. */
export type BadgeFit = { lines: string[]; scale: number; tracking: number; tight: boolean };

/**
 * Fits `text` into a round badge from measured widths: `w0` is its natural width at
 * the base size with no tracking, `parts` the same for each space-separated part.
 * Roomy first (one line, base size, `tracking`); then tight: tracking cut to 0.5,
 * the best of one line or the two-line split with the narrower longest line, and
 * the size scaled down to fit, never below `min`. `one` and `two` are the widths a
 * line may take in each layout (the circle's chord at the text). `glyphs` counts
 * what tracking is added after, per part and in all.
 */
export function badgeFit(
  text: string,
  m: { w0: number; parts: number[] },
  box: { one: number; oneTight: number; two: number; tracking: number; min: number },
): BadgeFit {
  const glyphs = (s: string) => Array.from(s).length;
  const words = text.split(' ');
  if (m.w0 + box.tracking * glyphs(text) <= box.one) return { lines: [text], scale: 1, tracking: box.tracking, tight: false };
  const tr = Math.min(0.5, box.tracking);
  const scaleFor = (w0: number, n: number, room: number) => (w0 > 0 ? (room - tr * n) / w0 : 1);
  let best: BadgeFit = { lines: [text], scale: scaleFor(m.w0, glyphs(text), box.oneTight), tracking: tr, tight: true };
  if (words.length > 1 && m.parts.length === words.length) {
    const space = (m.w0 - m.parts.reduce((a, b) => a + b, 0)) / (words.length - 1);
    for (let k = 1; k < words.length; k++) {
      const halves = [words.slice(0, k), words.slice(k)];
      const ws = [m.parts.slice(0, k), m.parts.slice(k)];
      const scale = Math.min(
        ...halves.map((h, i) => scaleFor(ws[i]!.reduce((a, b) => a + b, 0) + space * (h.length - 1), glyphs(h.join(' ')), box.two)),
      );
      if (scale > best.scale) best = { lines: halves.map((h) => h.join(' ')), scale, tracking: tr, tight: true };
    }
  }
  return { ...best, scale: Math.min(1, Math.max(box.min, best.scale)) };
}
