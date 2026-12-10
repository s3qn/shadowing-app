/**
 * Invisible one-line copies of `texts` in `style`, reporting each one's natural
 * width (ceil, pt) once all are laid out and again whenever one changes. For a
 * caller that must decide, before it draws, whether a label fits whole: a
 * measurement in the real font, so no per-script width guess. A zero-size,
 * clipped box holds the copies, so they never draw, take touches, reach a
 * screen reader or widen a web page.
 */

import { useRef } from 'react';
import { type StyleProp, StyleSheet, Text, type TextStyle, View } from 'react-native';

export function MeasureText({ texts, style, onWidths }: { texts: readonly string[]; style: StyleProp<TextStyle>; onWidths: (w: number[]) => void }) {
  // Widths by text, so a changed text waits for its own layout.
  const widths = useRef(new Map<string, number>());
  return (
    <View style={styles.clip} pointerEvents="none" accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      <View style={styles.wide}>
        {texts.map((s, i) => (
          <Text
            key={`${i}:${s}`}
            style={[style, styles.one]}
            numberOfLines={1}
            onLayout={(e) => {
              const w = Math.ceil(e.nativeEvent.layout.width);
              if (widths.current.get(s) === w) return;
              widths.current.set(s, w);
              const all = texts.map((x) => widths.current.get(x));
              if (all.every((x) => x !== undefined)) onWidths(all as number[]);
            }}>
            {s}
          </Text>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  clip: { position: 'absolute', top: 0, left: 0, width: 0, height: 0, overflow: 'hidden', opacity: 0 },
  // Wide enough that no copy wraps; each copy hugs its text.
  wide: { width: 4000, alignItems: 'flex-start' },
  one: { flexShrink: 0, alignSelf: 'flex-start' },
});
