import { Platform, type ScaledSize, useWindowDimensions as useSystemWindow } from 'react-native';
import { useSafeAreaFrame } from 'react-native-safe-area-context';

import { CONTENT_MAX } from '@/lib/safe-area';

/**
 * useWindowDimensions for layout: on a native iPad window the width is the
 * content column (lib/safe-area CONTENT_MAX) inside the nearest safe-area
 * frame, so sizes computed from it match the padded column; the height is the
 * frame's. Phones get the system values unchanged.
 */
export function useWindowDimensions(): ScaledSize {
  const win = useSystemWindow();
  const frame = useSafeAreaFrame();
  if (Platform.OS !== 'ios' || !Platform.isPad) return win;
  return { ...win, width: Math.min(frame.width, CONTENT_MAX), height: frame.height };
}
