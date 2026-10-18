import { Image } from 'expo-image';
import { useEffect } from 'react';
import { StyleSheet, Text, View, useWindowDimensions } from 'react-native';
import Animated, { Easing, useAnimatedStyle, useSharedValue, withTiming } from 'react-native-reanimated';

import { fonts } from '@/constants/fonts';
import { tide } from '@/constants/theme';
import { useDir } from '@/lib/i18n';

import bubbles from '../../../assets/images/guide/guide-bubbles.json';

const ART = {
  welcome: require('../../../assets/images/guide/guide-welcome.png'),
  listen: require('../../../assets/images/guide/guide-listen.png'),
  record: require('../../../assets/images/guide/guide-record.png'),
  proud: require('../../../assets/images/guide/guide-proud.png'),
  levelup: require('../../../assets/images/guide/guide-levelup.png'),
} as const;

export type GuideKind = keyof typeof ART;

const SIDE = 14;

/**
 * Kageneko with an empty speech bubble, the words laid into the bubble's text
 * rectangle (fractions of the picture, from guide-bubbles.json). The art is
 * never mirrored: in Hebrew only the text aligns to the right.
 */
export function GuideBubble({
  kind,
  text,
  fontSize = 15,
  width,
}: {
  kind: GuideKind;
  text: string;
  fontSize?: number;
  /** Bubble width; defaults to the screen minus 14pt a side. */
  width?: number;
}) {
  const dir = useDir();
  const { width: screenW } = useWindowDimensions();
  const spec = bubbles[kind];
  const w = Math.max(0, width ?? screenW - 2 * SIDE);
  const h = (w * spec.size[1]) / spec.size[0];
  const [l, t, r, b] = spec.text;
  const lineHeight = Math.round(fontSize * 1.35);
  // Whole lines only: the line height cannot shrink, so a line past the rect would be drawn and cut.
  const lines = Math.max(1, Math.floor(((b - t) * h) / lineHeight));

  const enter = useSharedValue(0);
  useEffect(() => {
    enter.value = withTiming(1, { duration: 260, easing: Easing.out(Easing.cubic) });
  }, [enter]);
  const style = useAnimatedStyle(() => ({
    opacity: enter.value,
    transform: [{ translateY: (1 - enter.value) * 12 }],
  }));

  return (
    <Animated.View style={[{ width: w, height: h }, style]}>
      <Image source={ART[kind]} style={StyleSheet.absoluteFill} contentFit="fill" />
      <View style={[styles.rect, { left: l * w, top: t * h, width: (r - l) * w, height: (b - t) * h }]}>
        <Text
          style={[styles.text, { fontSize, lineHeight }, dir.text]}
          numberOfLines={lines}
          adjustsFontSizeToFit
          minimumFontScale={Math.min(1, 12 / fontSize)}>
          {text}
        </Text>
      </View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  rect: { position: 'absolute', justifyContent: 'center' },
  text: { maxHeight: '100%', fontFamily: fonts.uiMedium, color: tide.text },
});
