import { Linking, StyleSheet, Text, View } from 'react-native';

import { PrismButton } from '@/components/prism/prism-button';
import { tide } from '@/constants/theme';
import { useT } from '@/lib/i18n';
import { APP_STORE_URL, TESTFLIGHT_JOIN_URL, useUpdateGate } from '@/lib/update-gate';

/** Full-screen centred layout shared with the root ErrorBoundary. */
export const centerStyles = StyleSheet.create({
  root: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32, backgroundColor: tide.water },
  title: { color: tide.text, fontSize: 22, fontWeight: '600', textAlign: 'center' },
  detail: { color: tide.textDim, fontSize: 12, textAlign: 'center', marginTop: 8, marginBottom: 24 },
  button: { alignSelf: 'center' },
});

/** Opaque blocking screen shown when a newer build exists. Rendered last in RootLayout. */
export function UpdateGate() {
  const { t } = useT();
  const gate = useUpdateGate();
  if (!gate) return null;
  // TestFlight keeps its own copy (update.*.ios); the App Store and Android get theirs.
  const copy = gate.channel === 'store' ? 'store' : gate.channel === 'testflight' ? 'ios' : 'android';
  const fallback = gate.channel === 'store' ? APP_STORE_URL : gate.channel === 'testflight' ? TESTFLIGHT_JOIN_URL : null;
  const open = () => {
    Linking.openURL(gate.url).catch(() => {
      if (fallback) void Linking.openURL(fallback).catch(() => {});
    });
  };
  return (
    <View style={[StyleSheet.absoluteFill, { zIndex: 9999, elevation: 9999 }]}>
      <View style={centerStyles.root}>
        <Text style={centerStyles.title}>{t('update.title')}</Text>
        <Text style={centerStyles.detail}>{t(`update.body.${copy}`)}</Text>
        <PrismButton
          shape="pill"
          verb="listen"
          on
          label={t(`update.button.${copy}`)}
          onPress={open}
          accessibilityRole="button"
          containerStyle={centerStyles.button}
        />
      </View>
    </View>
  );
}
