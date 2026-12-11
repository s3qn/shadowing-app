import { Platform, View } from 'react-native';

import { PrismButton } from '@/components/prism';
import { tide } from '@/constants/theme';
import { useDir } from '@/lib/i18n';

/** Header-left button for the record, build and import screens off iOS: the
 * same tools pill as the back button on the review screen, inset from the
 * screen edge. iOS uses a native bar button item instead (below). */
function HeaderClosePill({ label, onPress }: { label: string; onPress: () => void }) {
  const dir = useDir();
  return (
    <View style={dir.rtl ? { marginEnd: 12 } : { marginStart: 12 }}>
      <PrismButton shape="pill" verb="tools" label={label} onPress={onPress} />
    </View>
  );
}

/** Header options that put the close pill at the reading start: left in a left
 * to right interface, right in Hebrew and Arabic (the native header stays left
 * to right, so the pill moves to `headerRight` and the title follows
 * `headerSides`). Spread into `<Stack.Screen options>`.
 *
 * On iOS the pill is a native bar button item (`unstable_header*Items`): since
 * react-native-screens 4.31 (Expo SDK 58) a custom view in the iOS 26 glass bar
 * is sized before its text lays out, and it showed as an empty grey circle. */
export function useClosePillOptions(label: string, onPress: () => void) {
  const dir = useDir();
  const pill = () => <HeaderClosePill label={label} onPress={onPress} />;
  if (Platform.OS === 'ios') {
    const items = () => [{ type: 'button' as const, label, onPress, tintColor: tide.text, accessibilityLabel: label }];
    return dir.rtl
      ? { headerLeft: () => null, unstable_headerLeftItems: () => [], unstable_headerRightItems: items }
      : { unstable_headerLeftItems: items };
  }
  return dir.rtl
    ? { ...dir.headerSides, headerLeft: () => null, headerRight: pill }
    : { headerLeft: pill };
}
