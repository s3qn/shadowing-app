import Constants, { ExecutionEnvironment } from 'expo-constants';
import { useEffect, useState } from 'react';
import { AppState, Platform } from 'react-native';

const BASE = process.env.EXPO_PUBLIC_SHADOW_API_URL ?? '';
const TIMEOUT_MS = 4000;
export const TESTFLIGHT_JOIN_URL = 'https://testflight.apple.com/join/uwB2C3mH';
export const APP_STORE_URL = 'https://apps.apple.com/app/id6822075334';

type Entry = { build: number; url: string } | null;
/** `ios` is the TestFlight channel, `ios_store` the App Store one: the same
 * binary reaches both, so each channel gates on its own newest build. */
export type LatestBuilds = { ios?: Entry; ios_store?: Entry; android?: Entry };
/** Where this install came from, so the gate opens the right place. */
export type Channel = 'testflight' | 'store' | 'android';
export type Gate = { url: string; channel: Channel };

type AppTransactionStore = { getAppTransactionIOS: () => Promise<{ environment?: string } | null> };

/** iOS only: 'store' for an App Store install, 'testflight' for a TestFlight
 * one (StoreKit reports it as Sandbox), null when StoreKit cannot tell
 * (Expo Go, iOS 15, no answer). Null never gates: an App Store user must not
 * be sent to TestFlight. Read once per launch. */
let channelRead: Promise<Channel | null> | null = null;
export function iosChannel(): Promise<Channel | null> {
  channelRead ??= (async () => {
    try {
      // Lazy, as in src/lib/iap.ts: a static import throws on web and in Expo Go.
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      const store = require('expo-iap') as AppTransactionStore;
      const tx = await store.getAppTransactionIOS();
      return channelFromEnvironment(tx?.environment);
    } catch {
      return null;
    }
  })();
  return channelRead;
}

/** AppTransaction.environment to a channel: Production is the App Store, Sandbox is TestFlight. */
export function channelFromEnvironment(env: string | null | undefined): Channel | null {
  const e = (env ?? '').toLowerCase();
  if (e === 'production') return 'store';
  if (e === 'sandbox') return 'testflight';
  return null;
}

/** The server's entry for a channel. */
export function entryFor(latest: LatestBuilds | null, channel: Channel): Entry | undefined {
  if (!latest) return undefined;
  if (channel === 'store') return latest.ios_store;
  return channel === 'android' ? latest.android : latest.ios;
}

/** True when `latest` is a higher build than `own`. A missing or non-numeric value never blocks. */
export function compareBuild(own: string | number | null | undefined, latest: string | number | null | undefined): boolean {
  if (own == null || latest == null) return false;
  const a = parseInt(String(own), 10);
  const b = parseInt(String(latest), 10);
  if (Number.isNaN(a) || Number.isNaN(b)) return false;
  return b > a;
}

/** Newest build per platform, or null on any failure or after 4 s. */
export async function fetchLatest(): Promise<LatestBuilds | null> {
  if (!BASE) return null;
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(`${BASE}/app/latest`, { signal: ctl.signal });
    if (!res.ok) return null;
    return (await res.json()) as LatestBuilds;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function gateApplies(): boolean {
  if (__DEV__ || Platform.OS === 'web') return false;
  return Constants.executionEnvironment !== ExecutionEnvironment.StoreClient;
}

/** `{ url, channel }` once this build is older than the newest one its channel lists, else null. Sticky until restart. */
export function useUpdateGate(): Gate | null {
  const [gate, setGate] = useState<Gate | null>(null);
  const blocked = gate !== null;
  useEffect(() => {
    if (blocked || !gateApplies()) return;
    let alive = true;
    const check = async () => {
      const channel: Channel | null = Platform.OS === 'ios' ? await iosChannel() : 'android';
      if (!channel) return;
      const latest = await fetchLatest();
      const entry = entryFor(latest, channel);
      if (!alive || !entry || typeof entry.url !== 'string' || !entry.url) return;
      if (compareBuild(Constants.nativeBuildVersion, entry.build)) setGate({ url: entry.url, channel });
    };
    void check();
    const sub = AppState.addEventListener('change', (s) => {
      if (s === 'active') void check();
    });
    return () => {
      alive = false;
      sub.remove();
    };
  }, [blocked]);
  return gate;
}
