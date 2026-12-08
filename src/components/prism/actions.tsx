import type { ReactNode } from 'react';
import type { StyleProp, ViewStyle } from 'react-native';

import { COST_LOCKED_OPACITY } from '@/components/energy-bolt';
import { PrismButton } from '@/components/prism/prism-button';
import { prism } from '@/constants/theme';

type ActionProps = {
  label: string;
  onPress: () => void;
  disabled?: boolean;
  /** Style for the outer Pressable (margins, alignment, flex). */
  containerStyle?: StyleProp<ViewStyle>;
  accessibilityLabel?: string;
  testID?: string;
};

/**
 * The one main action of a screen (Build, Shadow it, Start): a big pill in
 * the speak colour, switched on, with the Tide Drop press. `trailing` is the
 * slot after the label (the cost tag). `locked` is a paid action the user
 * cannot afford: unlit and dimmed, still tappable (the tap opens the out-of-energy sheet).
 */
export function PrimaryAction({
  label,
  onPress,
  disabled,
  trailing,
  locked,
  containerStyle,
  accessibilityLabel,
  testID,
}: ActionProps & { trailing?: ReactNode; locked?: boolean }) {
  return (
    <PrismButton
      shape="pill"
      verb="speak"
      on={!locked}
      height={prism.sizes.bigRound}
      label={label}
      trailing={trailing}
      onPress={onPress}
      disabled={disabled}
      containerStyle={[containerStyle, locked && !disabled ? { opacity: COST_LOCKED_OPACITY } : null]}
      accessibilityLabel={accessibilityLabel}
      accessibilityRole="button"
      testID={testID}
    />
  );
}

/** A secondary action (Record again, Tools, Retry): a flat tools-colour pill with the light press. */
export function SecondaryAction({ label, onPress, disabled, containerStyle, accessibilityLabel, testID }: ActionProps) {
  return (
    <PrismButton
      shape="pill"
      verb="tools"
      flat
      press="light"
      label={label}
      onPress={onPress}
      disabled={disabled}
      containerStyle={containerStyle}
      accessibilityLabel={accessibilityLabel}
      accessibilityRole="button"
      testID={testID}
    />
  );
}
