import { useState } from 'react';
import { type LayoutChangeEvent, StyleSheet, View, type ViewProps } from 'react-native';
import { type Edge } from 'react-native-safe-area-context';

import { CONTENT_MAX, useColumnPad, useSafeAreaInsets } from '@/lib/safe-area';

const ALL: readonly Edge[] = ['top', 'right', 'bottom', 'left'];
const PAD = { top: 'paddingTop', right: 'paddingRight', bottom: 'paddingBottom', left: 'paddingLeft' } as const;

/**
 * The library's SafeAreaView in padding mode, but fed by `useSafeAreaInsets()`
 * so it honours the bottom-inset floor in lib/safe-area. The native one reads the system
 * insets directly, which are 0 at the bottom of an iPadOS window, and left the
 * onboarding and sign-in buttons in the window's corner. On a wide iPad window
 * it also pads both sides so the content keeps to a centred column.
 */
export function SafeAreaView({ edges = ALL, style, onLayout, ...rest }: ViewProps & { edges?: readonly Edge[] }) {
  const insets = useSafeAreaInsets();
  // The frame guess covers the first render; the measured width wins after it,
  // since a sheet on iPad is narrower than the window around it.
  const guess = useColumnPad();
  const [measured, setMeasured] = useState<number | null>(null);
  const padOn = useColumnPad.isPad;
  const column = !padOn ? 0 : measured === null ? guess : Math.max(0, Math.round((measured - CONTENT_MAX) / 2));
  const flat = StyleSheet.flatten(style) ?? {};
  const pad: Record<string, number> = {};
  for (const e of edges) {
    const vertical = e === 'top' || e === 'bottom';
    const own = flat[PAD[e]] ?? (vertical ? flat.paddingVertical : flat.paddingHorizontal) ?? flat.padding;
    pad[PAD[e]] = (typeof own === 'number' ? own : 0) + insets[e];
  }
  // A wide iPad window centres the content column; the background still fills it.
  if (column > 0) {
    for (const e of ['left', 'right'] as const) {
      if (pad[PAD[e]] === undefined) {
        const own = flat[PAD[e]] ?? flat.paddingHorizontal ?? flat.padding;
        pad[PAD[e]] = typeof own === 'number' ? own : 0;
      }
      pad[PAD[e]] += column;
    }
  }
  const layout = (e: LayoutChangeEvent) => {
    if (padOn) setMeasured(e.nativeEvent.layout.width);
    onLayout?.(e);
  };
  return <View style={[flat, pad]} onLayout={layout} {...rest} />;
}
