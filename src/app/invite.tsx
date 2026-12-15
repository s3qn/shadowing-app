import { useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState } from 'react';
import { Pressable, Share, StyleSheet, Text, View } from 'react-native';

import { PrismButton } from '@/components/prism';
import { CARD_RATIO, CardScreen, GoldText, InviteProgress, SITE, ShareCard } from '@/components/share-card';
import { fonts } from '@/constants/fonts';
import { tide } from '@/constants/theme';
import { getReferral, type Referral } from '@/lib/api';
import { useDir, useT } from '@/lib/i18n';
import { getLanguage } from '@/lib/languages';
import { useProgressCache } from '@/lib/progression';
import { getSettingsSync } from '@/lib/settings';
import { useWindowDimensions } from '@/lib/window';

/** The link a friend opens: the landing page names the inviter and the language. */
function inviteUrl(username: string, lang: string): string {
  return `https://${SITE}/i/${encodeURIComponent(username)}?l=${encodeURIComponent(lang)}`;
}

/** v1.1 invite, mock K1: the card from the share family, the reward, and every invited friend's days. */
export default function InviteScreen() {
  const { t } = useT();
  const dir = useDir();
  const router = useRouter();
  const { width, height } = useWindowDimensions();
  const { progress } = useProgressCache();
  const [ref, setRef] = useState<Referral | null>(null);
  const [failed, setFailed] = useState(false);
  const lang = getSettingsSync().learningLanguage;
  const langName = getLanguage(lang)?.native ?? lang;

  const load = useCallback(() => {
    setFailed(false);
    getReferral()
      .then(setRef)
      .catch(() => setFailed(true));
  }, []);
  // Again on every focus: the username screen may have just set the handle.
  useFocusEffect(load);

  const days = ref?.unlimited_days ?? 30;
  const needed = ref?.days_needed ?? 3;
  const grant = ref?.friend_grant ?? 50;
  const name = ref?.username ?? null;
  const cardW = Math.min(width * 0.62, (height - 400) / CARD_RATIO);
  const close = () => (router.canGoBack() ? router.back() : router.replace('/'));

  const send = async () => {
    if (!name) return router.push('/username');
    const url = inviteUrl(name, lang);
    await Share.share({ message: `${t('invite.message', { lang: langName, grant })} ${url}` }).catch(() => undefined);
  };

  const cta = (
    <PrismButton
      shape="pill"
      verb="read"
      on
      width={width - 40}
      height={58}
      label={ref && !name ? t('invite.pickName') : `↑  ${t('invite.send')}`}
      disabled={!ref}
      onPress={() => void send()}
    />
  );

  return (
    <CardScreen title={t('invite.title')} closeLabel={t('summary.close')} onClose={close} cta={cta}>
      <View style={styles.center}>
        <ShareCard
          kind="invite"
          width={cardW}
          equipped={progress?.equipped ?? {}}
          title={t('invite.cardTitle')}
          caption={`${name ?? '…'} · ${langName}`}
          grant={`+${grant} ⚡`}
          grantRest={t('invite.cardGrant')}
        />
      </View>
      <View style={styles.copy}>
        <GoldText style={[styles.headline, dir.text]} text={t('invite.headline', { n: days })} />
        <Text style={[styles.body, dir.text]}>{t('invite.body', { days: needed, grant })}</Text>
        {ref && !name ? <Text style={[styles.body, dir.text]}>{t('invite.needName')}</Text> : null}
        {failed ? (
          <Pressable onPress={load} accessibilityRole="button">
            <Text style={[styles.body, dir.text]}>{t('invite.loadFailed')}</Text>
          </Pressable>
        ) : null}
        {ref?.invites.map((f, i) => (
          <View key={i} style={styles.friend}>
            <InviteProgress friend={f} needed={needed} until={ref.unlimited_until} />
          </View>
        ))}
      </View>
    </CardScreen>
  );
}

const styles = StyleSheet.create({
  center: { alignItems: 'center', paddingTop: 12 },
  copy: { paddingHorizontal: 24, paddingTop: 24 },
  headline: { color: tide.text, fontFamily: fonts.uiMedium, fontSize: 22, fontWeight: '600' },
  body: { color: tide.textDim, fontFamily: fonts.ui, fontSize: 15, lineHeight: 21, marginTop: 8 },
  friend: { marginTop: 16 },
});
