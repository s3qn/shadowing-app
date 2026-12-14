import { useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { PrismButton } from '@/components/prism';
import { CARD_RATIO, CardScreen, GoldText, ShareCard } from '@/components/share-card';
import { fonts } from '@/constants/fonts';
import { tide } from '@/constants/theme';
import { claimInvite } from '@/lib/api';
import { refreshEnergy } from '@/lib/energy';
import { useDir, useT } from '@/lib/i18n';
import { getLanguage } from '@/lib/languages';
import { useWindowDimensions } from '@/lib/window';

const GRANT = 50;

/** v1.1: the friend's side of an invite link (echotail://i/<name>): claim the 50 ⚡ once. */
export default function ClaimInviteScreen() {
  const { t } = useT();
  const dir = useDir();
  const router = useRouter();
  const { width, height } = useWindowDimensions();
  const { name: raw, l } = useLocalSearchParams<{ name?: string; l?: string }>();
  const name = (raw ?? '').toLowerCase();
  const langName = l ? (getLanguage(l)?.native ?? null) : null;
  const [state, setState] = useState<'idle' | 'busy' | 'done'>('idle');
  const [grant, setGrant] = useState(GRANT);
  const [error, setError] = useState<string | null>(null);
  const cardW = Math.min(width * 0.6, (height - 420) / CARD_RATIO);

  const home = () => router.replace('/');
  const claim = async () => {
    setState('busy');
    setError(null);
    try {
      const r = await claimInvite(name);
      setGrant(r.friend_grant);
      setState('done');
      void refreshEnergy();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setState('idle');
    }
  };

  const cta =
    state === 'done' ? (
      <PrismButton shape="pill" verb="read" on width={width - 40} height={58} label={t('claim.start')} onPress={home} />
    ) : (
      <PrismButton shape="pill" verb="read" on width={width - 40} height={58} label={t('claim.button', { grant })} disabled={state === 'busy'} onPress={() => void claim()} />
    );

  return (
    <CardScreen title={t('claim.title', { name })} closeLabel={t('summary.close')} onClose={home} cta={cta}>
      <View style={styles.center}>
        <ShareCard kind="invite" width={cardW} equipped={{}} title={t('invite.cardTitle')} caption={langName ? `${name} · ${langName}` : name} grant={`+${grant} ⚡`} grantRest={t('invite.cardGrant')} />
      </View>
      <View style={styles.copy}>
        <Text style={[styles.body, dir.text]}>{t('claim.sub')}</Text>
        <GoldText style={[styles.headline, dir.text]} text={state === 'done' ? t('claim.done', { grant }) : `**+${grant} ⚡** ${t('claim.grant')}`} />
        {error ? <Text style={[styles.body, dir.text]}>{error}</Text> : null}
      </View>
    </CardScreen>
  );
}

const styles = StyleSheet.create({
  center: { alignItems: 'center', paddingTop: 12 },
  copy: { paddingHorizontal: 24, paddingTop: 20 },
  headline: { color: tide.text, fontFamily: fonts.uiMedium, fontSize: 19, fontWeight: '600', marginTop: 16 },
  body: { color: tide.textDim, fontFamily: fonts.ui, fontSize: 15, lineHeight: 21, marginTop: 8 },
});
