import { StyleSheet, Text, View, useWindowDimensions } from 'react-native';

import { GuideBubble } from '@/components/onboarding/guide-bubble';
import { StepAction, StepCopy, StepFrame } from '@/components/onboarding/step-frame';
import { PrismButton } from '@/components/prism';
import { fonts } from '@/constants/fonts';
import { tide } from '@/constants/theme';
import { useT } from '@/lib/i18n';

/** The last onboarding step: what the next minute is, and the start button.
 * Skip is a ghost link under it. */
export function StarterStep({
  onStart,
  onSkip,
  failed,
}: {
  onStart: () => void;
  onSkip: () => void;
  failed: boolean;
}) {
  const { t } = useT();
  const { width: screenW } = useWindowDimensions();
  return (
    <StepFrame
      footer={
        <>
          <StepAction verb="listen" label={t('intro.start')} onPress={onStart} />
          {failed ? <Text style={styles.error}>{t('intro.starterFailed')}</Text> : null}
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
        <View style={styles.bubble}>
          <GuideBubble kind="welcome" text={t('intro.welcomeBubble')} fontSize={18} width={screenW - 48} />
        </View>
      </View>
    </StepFrame>
  );
}

// The frame pads 24pt a side, so a bubble of screen width minus 48 sits 24pt from each edge.
const styles = StyleSheet.create({
  bubble: { marginTop: 24, alignItems: 'center' },
  skip: { fontSize: 14, color: tide.textDim },
  error: { fontFamily: fonts.ui, fontSize: 14, color: tide.record, textAlign: 'center', maxWidth: 300 },
});
