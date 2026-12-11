import { useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { GlassCard } from '@/components/glass-card';
import { PrismButton } from '@/components/prism/prism-button';
import { EmptyState, ErrorState, LoadingBlock } from '@/components/state-blocks';
import { Spacing, tide } from '@/constants/theme';
import { asrAudioSource, type AsrEntry, type AsrLabel, labelAsr, listAsr } from '@/lib/api-review';
import { startPlayback, useSessionPlayer } from '@/lib/audio-mode';

// Dev tool, English only: kept here instead of in the ten app locales.
const LABELS: { key: AsrLabel; text: string }[] = [
  { key: 'right', text: 'Right' },
  { key: 'wrongly_rejected', text: 'Wrongly rejected' },
  { key: 'wrongly_accepted', text: 'Wrongly accepted' },
];

const fmt = (v: unknown, d = 2) => (typeof v === 'number' ? v.toFixed(d) : '?');

function scores(e: AsrEntry): string {
  const s = e.signals;
  return [
    `lp ${fmt(s.avg_logprob)}`,
    `nsp ${fmt(s.no_speech_prob)}`,
    `cr ${fmt(s.compression_ratio)}`,
    `wp ${fmt(e.word_prob_mean)}`,
    `vad ${fmt(s.duration_after_vad, 1)}s`,
    `${s.language ?? e.lang} ${fmt(s.language_probability)}`,
  ].join('  ');
}

export default function RecordingsLabScreen() {
  const [items, setItems] = useState<AsrEntry[] | null>(null);
  const [error, setError] = useState('');
  const [playingId, setPlayingId] = useState<string | null>(null);
  // One player for the screen, source swapped per take.
  const player = useAudioPlayer(null);
  useSessionPlayer(player);
  const status = useAudioPlayerStatus(player);
  const playRequest = useRef(0);
  const releaseAudio = useRef<(() => void) | null>(null);
  useEffect(() => () => {
    playRequest.current += 1;
    releaseAudio.current?.();
  }, []);

  const load = useCallback(() => {
    setError('');
    listAsr(50).then(setItems, (e) => setError(e instanceof Error ? e.message : 'Could not load recordings.'));
  }, []);
  useEffect(load, [load]);

  const play = async (id: string) => {
    const request = ++playRequest.current;
    if (playingId === id && status.playing) {
      player.pause();
      return;
    }
    try {
      const source = await asrAudioSource(id);
      if (request !== playRequest.current) {
        source.release();
        return;
      }
      player.replace(source.uri);
      releaseAudio.current?.();
      releaseAudio.current = source.release;
      startPlayback(player);
      setPlayingId(id);
    } catch (e) {
      if (request === playRequest.current) setError(e instanceof Error ? e.message : 'Could not play the recording.');
    }
  };

  const label = (id: string, value: AsrLabel) => {
    setItems((cur) => cur && cur.map((e) => (e.id === id ? { ...e, label: value } : e)));
    void labelAsr(id, value).catch(() => load());
  };

  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!items) return <LoadingBlock />;
  if (items.length === 0) return <EmptyState title="No recordings yet" hint="Make a say, an island or a topic from the mic." />;

  return (
    <SafeAreaView edges={['bottom']} style={styles.fill}>
      <ScrollView contentContainerStyle={styles.content}>
        {items.map((e) => (
          <GlassCard key={e.id} style={styles.card}>
            <Text style={styles.meta}>{`${new Date(e.ts).toLocaleString()}  ${e.path}`}</Text>
            <PrismButton
              shape="pill"
              verb="listen"
              label={playingId === e.id && status.playing ? 'Pause original' : 'Play original'}
              onPress={() => play(e.id)}
            />
            <Text style={styles.transcript}>
              {e.words.length > 0
                ? e.words.map((w, i) => (
                    <Text key={i} style={{ opacity: w.p !== null && w.p < 0.5 ? 0.4 : 1 }}>
                      {w.text}
                    </Text>
                  ))
                : e.transcript || '(empty)'}
            </Text>
            <View style={[styles.chip, e.decision === 'ok' ? styles.chipOk : styles.chipBad]}>
              <Text style={styles.chipText}>{e.decision === 'ok' ? 'understood' : `rejected: ${e.reason}`}</Text>
            </View>
            <Text style={styles.meta}>{scores(e)}</Text>
            <View style={styles.row}>
              {LABELS.map((l) => (
                <PrismButton
                  key={l.key}
                  shape="pill"
                  verb="listen"
                  label={e.label === l.key ? `✓ ${l.text}` : l.text}
                  onPress={() => label(e.id, l.key)}
                />
              ))}
            </View>
          </GlassCard>
        ))}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  content: { padding: Spacing.lg, gap: Spacing.sm },
  card: { padding: Spacing.lg, gap: Spacing.sm },
  meta: { color: tide.textDim, fontSize: 12 },
  transcript: { color: tide.text, fontSize: 18, lineHeight: 26 },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: Spacing.sm },
  chip: { alignSelf: 'flex-start', borderRadius: 12, paddingHorizontal: 10, paddingVertical: 4 },
  chipOk: { backgroundColor: 'rgba(80,200,120,0.25)' },
  chipBad: { backgroundColor: 'rgba(230,90,90,0.25)' },
  chipText: { color: tide.text, fontSize: 13 },
});
