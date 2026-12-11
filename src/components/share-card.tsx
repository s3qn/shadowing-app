import { useRouter } from 'expo-router';
import { forwardRef, useEffect, useState, type ReactNode } from 'react';
import { Platform, Pressable, ScrollView, StyleSheet, Text, View, type StyleProp, type TextStyle } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { StaticCat, type EquippedIds } from '@/components/cat/leaderboard-row';
import { fonts } from '@/constants/fonts';
import { tide } from '@/constants/theme';
import { getReferral, type InviteFriend, type Referral } from '@/lib/api';
import { useDir, useT } from '@/lib/i18n';
import type { ViewInstance } from 'react-native';

// v1.1, picked mocks R4 (share) and K1 (invite): one 9:16 card family. The sky
// on top, the cat sitting on the waterline with its reflection in the water,
// one line of stats and the footer. Drawn at 300 x 534 and scaled by `width`,
// so the preview and the captured picture are the same layout.

const BASE_W = 300;
export const CARD_RATIO = 534 / 300;
const GOLD = '#FFC857';
const INK = '#F0F2FA';
const DIM = 'rgba(240,242,250,0.72)';
export const SITE = 'echotail.sean.build';

const SKY = 'linear-gradient(180deg, #121433 0%, #1A1F48 100%)';
const WATER = 'linear-gradient(180deg, #17434F 0%, #0B2430 100%)';
const LINE = 'linear-gradient(90deg, rgba(200,235,255,0) 0%, rgba(200,235,255,0.75) 50%, rgba(200,235,255,0) 100%)';
// react-native-web passes `backgroundImage` to CSS; native takes the experimental prop (the StageSky pattern).
const grad = (g: string) => Platform.select<object>({ web: { backgroundImage: g }, default: { experimental_backgroundImage: g } });

export type ShareCardProps =
  | { kind: 'share'; width: number; equipped: EquippedIds; text: string; en: string; score: number | null; stats: string }
  | { kind: 'invite'; width: number; equipped: EquippedIds; title: string; caption: string; grant: string; grantRest: string };

/** The card itself. The ref is what react-native-view-shot captures. */
export const ShareCard = forwardRef<ViewInstance, ShareCardProps>(function ShareCard(props, ref) {
  const dir = useDir();
  const s = props.width / BASE_W;
  const h = props.width * CARD_RATIO;
  const share = props.kind === 'share';
  // The waterline sits lower on the share card, where the sentence needs room.
  const line = Math.round(h * (share ? 0.655 : 0.57));
  const cat = Math.round((share ? 150 : 130) * s);
  // The base art's feet sit at 1200 of its 1254 canvas: put them on the line.
  const catTop = line - cat * (1200 / 1254);
  const pad = 20 * s;
  const long = share && props.text.length > 18;
  return (
    <View ref={ref} collapsable={false} style={[styles.card, { width: props.width, height: h, borderRadius: 22 * s }]}>
      <View style={[StyleSheet.absoluteFill, grad(SKY)]} />
      <View style={[styles.water, grad(WATER), { top: line }]} />
      <View style={[styles.reflect, { top: line, left: (props.width - cat) / 2, width: cat, height: cat }]}>
        <StaticCat size={cat} equipped={props.equipped} />
      </View>
      <View style={[styles.waterShade, { top: line }]} />
      <View style={[styles.line, grad(LINE), { top: line - 1, height: 2 * s }]} />
      <View style={{ position: 'absolute', top: catTop, left: (props.width - cat) / 2 }}>
        <StaticCat size={cat} equipped={props.equipped} />
      </View>

      {share ? (
        <View style={{ position: 'absolute', top: 36 * s, left: pad, right: pad }}>
          <Text style={[styles.big, dir.content, { fontSize: (long ? 22 : 28) * s, lineHeight: (long ? 30 : 38) * s }]} numberOfLines={4} adjustsFontSizeToFit minimumFontScale={0.6}>
            {props.text}
          </Text>
          {props.en ? (
            <Text style={[styles.dim, dir.text, { fontSize: 13 * s, lineHeight: 18 * s, marginTop: 10 * s }]} numberOfLines={3}>
              {props.en}
            </Text>
          ) : null}
        </View>
      ) : (
        <View style={{ position: 'absolute', top: 40 * s, left: pad, right: pad }}>
          <Text style={[styles.big, dir.text, { fontSize: 28 * s, lineHeight: 36 * s, maxWidth: 150 * s }]}>{props.title}</Text>
          <Text style={[styles.dim, dir.text, { fontSize: 11 * s, marginTop: 10 * s }]}>{props.caption}</Text>
        </View>
      )}

      <View style={[styles.stats, dir.row, { left: pad, right: pad, bottom: 64 * s }]}>
        {share ? (
          <Text style={[styles.dim, { fontSize: 13 * s }]}>
            {props.score !== null ? <Text style={styles.gold}>{props.score} </Text> : null}
            {props.stats}
          </Text>
        ) : (
          <Text style={[styles.dim, { fontSize: 11 * s }]}>
            <Text style={styles.gold}>{props.grant} </Text>
            {props.grantRest}
          </Text>
        )}
      </View>
      <View style={[styles.foot, { left: pad, right: pad, bottom: 22 * s }]}>
        <Text style={[styles.mark, { fontSize: 16 * s }]}>Echo Tail</Text>
        <Text style={[styles.dim, { fontSize: 10 * s }]}>{SITE}</Text>
      </View>
    </View>
  );
});

const styles = StyleSheet.create({
  card: { overflow: 'hidden', backgroundColor: '#121433' },
  water: { position: 'absolute', left: 0, right: 0, bottom: 0 },
  // The reflection: the same cat upside down under the line, faded into the water.
  reflect: { position: 'absolute', opacity: 0.22, transform: [{ scaleY: -1 }] },
  waterShade: { position: 'absolute', left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(11,36,48,0.35)' },
  line: { position: 'absolute', left: 0, right: 0 },
  big: { color: INK, fontWeight: '700', fontFamily: fonts.ui },
  dim: { color: DIM, fontFamily: fonts.ui, fontWeight: '500' },
  gold: { color: GOLD, fontWeight: '700' },
  stats: { position: 'absolute', flexDirection: 'row' },
  foot: { position: 'absolute', flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-end' },
  mark: { color: INK, fontFamily: fonts.wordmark, fontStyle: 'italic', fontWeight: '600' },
  screen: { flex: 1, backgroundColor: tide.sky[0] },
  fill: { flex: 1 },
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, height: 52 },
  title: { flex: 1, color: tide.text, fontFamily: fonts.uiMedium, fontSize: 22, fontWeight: '700' },
  close: { width: 36, height: 36, borderRadius: 18, alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(255,255,255,0.08)', borderWidth: 1, borderColor: 'rgba(255,255,255,0.14)' },
  closeGlyph: { color: tide.text, fontSize: 15 },
  cta: { position: 'absolute', left: 20, right: 20, alignItems: 'center' },
  progress: { borderRadius: 20, padding: 16, backgroundColor: 'rgba(255,255,255,0.06)', borderWidth: 1, borderColor: 'rgba(255,200,87,0.35)' },
  progressCompact: { padding: 14 },
  progressTitle: { color: tide.text, fontFamily: fonts.uiMedium, fontSize: 17, fontWeight: '600', marginBottom: 2 },
  progressSub: { color: tide.textDim, fontFamily: fonts.ui, fontSize: 13 },
  bars: { flexDirection: 'row', gap: 8, marginTop: 12 },
  barCol: { flex: 1, alignItems: 'center' },
  bar: { alignSelf: 'stretch', height: 6, borderRadius: 3, backgroundColor: 'rgba(255,255,255,0.14)' },
  barOn: { backgroundColor: GOLD },
  fromRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  fromGrant: { fontFamily: fonts.uiMedium, fontSize: 22, fontWeight: '800' },
  barLabel: { color: tide.textDim, fontFamily: fonts.ui, fontSize: 11, marginTop: 6 },
});

/** The frame both card screens share: the title at the reading start, a round
 * close button at the end, the body, and one wide CTA at the bottom. */
export function CardScreen({
  title,
  closeLabel,
  onClose,
  cta,
  children,
}: {
  title: string;
  closeLabel: string;
  onClose: () => void;
  cta: ReactNode;
  children: ReactNode;
}) {
  const dir = useDir();
  const insets = useSafeAreaInsets();
  return (
    <View style={[styles.screen, grad(SCREEN), { paddingTop: insets.top + 8 }]}>
      <View style={[styles.head, dir.row]}>
        <Text style={[styles.title, dir.text]} accessibilityRole="header">
          {title}
        </Text>
        <Pressable style={styles.close} onPress={onClose} accessibilityRole="button" accessibilityLabel={closeLabel} hitSlop={8}>
          <Text style={styles.closeGlyph}>✕</Text>
        </Pressable>
      </View>
      <ScrollView style={styles.fill} contentContainerStyle={{ paddingBottom: 120 + insets.bottom }}>
        {children}
      </ScrollView>
      <View style={[styles.cta, { bottom: insets.bottom + 28 }]}>{cta}</View>
    </View>
  );
}

const SCREEN = `linear-gradient(180deg, ${tide.sky[0]} 0%, ${tide.sky[1]} 55%, ${tide.sky[2]} 100%)`;


/** A line whose `**marked**` part is gold, so a translation keeps its own word order. */
export function GoldText({ text, style }: { text: string; style?: StyleProp<TextStyle> }) {
  const parts = text.split('**');
  return (
    <Text style={style}>
      {parts.map((p, i) => (i % 2 ? <Text key={i} style={styles.gold}>{p}</Text> : p))}
    </Text>
  );
}

/** One invited friend: their name, three day bars and, once paid, the end of the unlimited window. */
export function InviteProgress({ friend, needed, until, compact }: { friend: InviteFriend; needed: number; until: string | null; compact?: boolean }) {
  const { t, locale } = useT();
  const dir = useDir();
  const name = friend.name ?? t('invite.friend');
  const date = until ? new Date(until).toLocaleDateString(locale, { day: 'numeric', month: 'short' }) : '';
  return (
    <View style={[styles.progress, compact && styles.progressCompact]}>
      {friend.done && until ? (
        <GoldText style={[styles.progressTitle, dir.text]} text={t('invite.unlimited', { date })} />
      ) : null}
      <Text style={[styles.progressSub, dir.text]}>{t('invite.practised', { name, n: friend.days, days: needed })}</Text>
      <View style={[styles.bars, dir.row]}>
        {Array.from({ length: needed }, (_, i) => (
          <View key={i} style={styles.barCol}>
            <View style={[styles.bar, i < friend.days && styles.barOn]} />
            <Text style={styles.barLabel}>{t('invite.day', { n: i + 1 })}</Text>
          </View>
        ))}
      </View>
    </View>
  );
}

/** v1.1, mocks F5 and F6: a strip at the top of Home. A friend sees the
 * grant from an invite until their first island exists; an inviter sees the
 * unlimited window, or the friend closest to paying out. Tap opens Invite. */
export function InviteBanner({ focused, hasIslands }: { focused: boolean; hasIslands: boolean }) {
  const { t } = useT();
  const dir = useDir();
  const router = useRouter();
  const [ref, setRef] = useState<Referral | null>(null);
  const [live, setLive] = useState<string | null>(null);
  useEffect(() => {
    if (!focused) return;
    let alive = true;
    getReferral()
      .then((r) => {
        if (!alive) return;
        setRef(r);
        setLive(r.unlimited_until && Date.parse(r.unlimited_until) > Date.now() ? r.unlimited_until : null);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [focused]);
  if (!ref) return null;
  const pending = ref.invites.filter((f) => !f.done).sort((a, b) => b.days - a.days)[0];
  const paid = ref.invites.find((f) => f.done);
  const friend = live ? paid : pending;
  if (friend) {
    return (
      <Pressable onPress={() => router.push('/invite')} accessibilityRole="button">
        <InviteProgress friend={friend} needed={ref.days_needed} until={live} compact />
      </Pressable>
    );
  }
  if (ref.invited_by && !hasIslands) {
    return (
      <View style={[styles.progress, styles.progressCompact]}>
        <View style={[styles.fromRow, dir.row]}>
          <Text style={[styles.fromGrant, styles.gold]}>+{ref.friend_grant} ⚡</Text>
          <Text style={[styles.progressSub, styles.fill, dir.text]}>{t('invite.fromFriend', { name: ref.invited_by })}</Text>
        </View>
      </View>
    );
  }
  return null;
}
