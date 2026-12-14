import * as Sharing from 'expo-sharing';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useRef, useState } from 'react';
import { Platform, StyleSheet, Text, View } from 'react-native';
import { captureRef } from 'react-native-view-shot';

import { PrismButton } from '@/components/prism';
import { CARD_RATIO, CardScreen, ShareCard } from '@/components/share-card';
import { tide } from '@/constants/theme';
import { useDir, useT } from '@/lib/i18n';
import { useProgressCache } from '@/lib/progression';
import type { ViewInstance } from 'react-native';
import { useWindowDimensions } from '@/lib/window';

/** v1.1 share, mock R4: the session's best line on the waterline card, shared as a picture. */
export default function ShareScreen() {
  const { t } = useT();
  const dir = useDir();
  const router = useRouter();
  const { width, height } = useWindowDimensions();
  const params = useLocalSearchParams<{ text?: string; en?: string; score?: string; streak?: string }>();
  const { progress } = useProgressCache();
  const card = useRef<ViewInstance>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const score = Number.isFinite(Number(params.score)) && params.score ? Math.round(Number(params.score)) : null;
  const streak = Number(params.streak) || 0;
  const stats = [t('share.score'), streak > 0 ? t('share.streak', { n: streak }) : null].filter(Boolean).join(' · ');
  // The preview fills the width the mock gives it, and never pushes the CTA off a short screen.
  const cardW = Math.min(width * 0.66, (height - 260) / CARD_RATIO);

  const close = () => (router.canGoBack() ? router.back() : router.replace('/'));
  const share = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      // 1080 wide whatever the preview size: the card is laid out in its own units.
      const uri = await captureRef(card, { format: 'png', quality: 1, result: 'tmpfile', width: 1080, height: Math.round(1080 * CARD_RATIO) });
      if (Platform.OS === 'web' || !(await Sharing.isAvailableAsync())) throw new Error('sharing unavailable');
      await Sharing.shareAsync(uri, { mimeType: 'image/png', UTI: 'public.png', dialogTitle: t('share.title') });
    } catch {
      setError(t('share.failed'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <CardScreen
      title={t('share.title')}
      closeLabel={t('summary.close')}
      onClose={close}
      cta={<PrismButton shape="pill" verb="read" on width={width - 40} height={58} label={`↑  ${t('share.button')}`} onPress={() => void share()} disabled={busy} />}>
      <View style={styles.center}>
        <ShareCard ref={card} kind="share" width={cardW} equipped={progress?.equipped ?? {}} text={params.text ?? ''} en={params.en ?? ''} score={score} stats={stats} />
        {error ? <Text style={[styles.error, dir.text]}>{error}</Text> : null}
      </View>
    </CardScreen>
  );
}

const styles = StyleSheet.create({
  center: { alignItems: 'center', paddingTop: 12 },
  error: { color: tide.textDim, marginTop: 14, fontSize: 14 },
});
