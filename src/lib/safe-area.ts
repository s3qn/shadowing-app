import { useMemo } from 'react';
import { Platform } from 'react-native';
import { type EdgeInsets, useSafeAreaInsets as useSystemInsets } from 'react-native-safe-area-context';

// On iPadOS an iPhone app runs in a resizable window with rounded corners and
// no bottom inset, so a footer at `insets.bottom + 16` sat in the window's
// corner (App Review, Guideline 4). Every screen reads its insets through this
// hook, so a floor on iOS keeps bottom controls clear of the edge. A context
// provider at the root is not enough: navigator modals mount their own.
const MIN_BOTTOM_INSET = 24;

export function useSafeAreaInsets(): EdgeInsets {
  const insets = useSystemInsets();
  const floored = Platform.OS === 'ios' && insets.bottom < MIN_BOTTOM_INSET;
  return useMemo(() => (floored ? { ...insets, bottom: MIN_BOTTOM_INSET } : insets), [floored, insets]);
}
