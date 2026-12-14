import { StyleSheet, View, type ViewProps } from 'react-native';
import { type Edge } from 'react-native-safe-area-context';

import { useSafeAreaInsets } from '@/lib/safe-area';

const ALL: readonly Edge[] = ['top', 'right', 'bottom', 'left'];
const PAD = { top: 'paddingTop', right: 'paddingRight', bottom: 'paddingBottom', left: 'paddingLeft' } as const;

/**
 * The library's SafeAreaView in padding mode, but fed by `useSafeAreaInsets()`
 * so it honours the bottom-inset floor in lib/safe-area. The native one reads the system
 * insets directly, which are 0 at the bottom of an iPadOS window, and left the
 * onboarding and sign-in buttons in the window's corner.
 */
export function SafeAreaView({ edges = ALL, style, ...rest }: ViewProps & { edges?: readonly Edge[] }) {
  const insets = useSafeAreaInsets();
  const flat = StyleSheet.flatten(style) ?? {};
  const pad: Record<string, number> = {};
  for (const e of edges) {
    const vertical = e === 'top' || e === 'bottom';
    const own = flat[PAD[e]] ?? (vertical ? flat.paddingVertical : flat.paddingHorizontal) ?? flat.padding;
    pad[PAD[e]] = (typeof own === 'number' ? own : 0) + insets[e];
  }
  return <View style={[flat, pad]} {...rest} />;
}
