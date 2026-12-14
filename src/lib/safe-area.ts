import { useCallback, useMemo, useState } from 'react';
import { type LayoutChangeEvent, Platform } from 'react-native';
import { type EdgeInsets, useSafeAreaFrame, useSafeAreaInsets as useSystemInsets } from 'react-native-safe-area-context';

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

// A native iPad window can be far wider than any phone. Screens are laid out
// for a phone, so on a wide window the content keeps to a centred column of at
// most CONTENT_MAX points and the screen's background still fills the window.
// The width is the nearest safe-area frame (a form-sheet modal has its own),
// not the window.
export const CONTENT_MAX = 640;

/** Extra horizontal padding on each side that centres the content column. 0 on phones. */
const IS_PAD = Platform.OS === 'ios' && Platform.isPad;

export function useColumnPad(): number {
  const frame = useSafeAreaFrame();
  return IS_PAD ? Math.max(0, Math.round((frame.width - CONTENT_MAX) / 2)) : 0;
}
useColumnPad.isPad = IS_PAD;

/**
 * The column padding for a view from its own measured width, so a view inside
 * an already narrow parent (a sheet, a padded screen) adds none. The first
 * render guesses from the frame; pass `onLayout` to the view.
 */
export function useMeasuredColumnPad(): [number, (e: LayoutChangeEvent) => void] {
  const guess = useColumnPad();
  const [width, setWidth] = useState<number | null>(null);
  const onLayout = useCallback((e: LayoutChangeEvent) => {
    if (IS_PAD) setWidth(e.nativeEvent.layout.width);
  }, []);
  const pad = !IS_PAD ? 0 : width === null ? guess : Math.max(0, Math.round((width - CONTENT_MAX) / 2));
  return [pad, onLayout];
}
