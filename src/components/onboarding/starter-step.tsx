import { useState } from 'react';
import { Pressable, StyleSheet, Text, View, useWindowDimensions } from 'react-native';

import { GuideBubble } from '@/components/onboarding/guide-bubble';
import { StepAction, StepCopy, StepFrame } from '@/components/onboarding/step-frame';
import { PrismButton } from '@/components/prism';
import { fonts } from '@/constants/fonts';
import { tide } from '@/constants/theme';
import { useT } from '@/lib/i18n';
import type { StarterLevel } from '@/lib/settings';

/** The last onboarding step: Kageneko's two-page hello (a tap on the bubble turns it), then the
 * BL-58 level pick. Either pill starts the guide with its level; Skip is a ghost link under them. */
export function StarterStep({
  onStart,
  onSkip,
}: {
  onStart: (level: StarterLevel) => void;
  onSkip: () => void;
}) {
  const { t } = useT();
  const { width: screenW } = useWindowDimensions();
  const [page, setPage] = useState(0);
  return (
    <StepFrame
      footer={
        <>
          <View style={styles.choice}>
            <StepAction verb="listen" label={t('intro.level.new')} onPress={() => onStart('new')} />
            <Text style={styles.line}>{t('intro.level.newLine')}</Text>
          </View>
          <View style={styles.choice}>
            <StepAction verb="listen" label={t('intro.level.some')} onPress={() => onStart('some')} />
            <Text style={styles.line}>{t('intro.level.someLine')}</Text>
          </View>
          <PrismButton
            shape="pill"
            verb="tools"
            flat
            press="light"
            label={t('intro.skip')}
            labelStyle={styles.skip}
            onPress={onSkip}
          />
        </>
      }>
      <View>
        <StepCopy kicker={t('intro.kicker')} title={t('intro.title')} body={t('intro.body')} titleSize={34} />
        <Pressable style={styles.bubble} onPress={() => setPage(1)} disabled={page === 1} testID="intro-bubble">
          <GuideBubble
            key={page}
            kind="welcome"
            text={t(page === 0 ? 'intro.welcomeBubble' : 'intro.welcomeBubble.b2')}
            fontSize={18}
            width={screenW - 48}
          />
        </Pressable>
      </View>
    </StepFrame>
  );
}

// The frame pads 24pt a side, so a bubble of screen width minus 48 sits 24pt from each edge.
const styles = StyleSheet.create({
  bubble: { marginTop: 24, alignItems: 'center' },
  choice: { alignItems: 'center', gap: 4 },
  line: { fontFamily: fonts.ui, fontSize: 14, color: tide.textDim, textAlign: 'center' },
  skip: { fontSize: 14, color: tide.textDim },
});
