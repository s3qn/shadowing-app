/**
 * User journeys: which screen is in front, the first-run steps, a few key
 * actions and the errors a person saw, sent in small batches to our own
 * backend (POST /shadow/journey) for the owner's journey dashboard.
 *
 * Nothing here carries what the learner typed or said. A screen is a route
 * pattern (`/island/[id]`, never the id), an error is a status, a code and a
 * path. Events wait in memory and go out every FLUSH_MS, when the queue is
 * full, or when the app goes to the background; a batch that fails is kept
 * (capped) and sent again with the next one.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import Constants from 'expo-constants';
import { randomUUID } from 'expo-crypto';
import { useEffect } from 'react';
import { AppState, Platform } from 'react-native';

import { BASE, fetch } from '@/lib/api-http';
import { headers } from '@/lib/api-core';
import { deviceIdSync } from '@/lib/device';
import { getSettingsSync, subscribeSettings } from '@/lib/settings';

type Kind = 'screen' | 'step' | 'action' | 'error' | 'session_start' | 'session_end';
type JourneyEvent = { seq: number; kind: Kind; name: string; detail: string; t: number };
type Pending = { session: string; events: JourneyEvent[] };

const STORE_KEY = 'journey-pending';
const FLUSH_MS = 20_000;
const FLUSH_AT = 40;
const MAX_KEPT = 400;
// Back after this long in the background counts as a new session.
const SESSION_GAP_MS = 30 * 60_000;

let session = '';
let seq = 0;
let queue: JourneyEvent[] = [];
// Batches of earlier sessions (or a send that failed) waiting to go out.
let pending: Pending[] = [];
let route = '';
let overlay = '';
let backgroundAt = 0;
let sending: Promise<void> | null = null;
// The upload on the wire, so a reset can cut it off; each one also times out.
let controller: AbortController | null = null;
const SEND_TIMEOUT_MS = 10_000;
let started = false;

function push(kind: Kind, name: string, detail = ''): void {
  if (!session) return;
  queue.push({ seq: seq++, kind, name: name.slice(0, 80), detail: detail.slice(0, 160), t: Date.now() });
  if (queue.length >= FLUSH_AT) void flush();
}

function newSession(): void {
  if (queue.length) pending.push({ session, events: queue });
  queue = [];
  session = randomUUID().replace(/-/g, '').slice(0, 24);
  seq = 0;
  push('session_start', 'start');
  const shown = overlay || route;
  if (shown) push('screen', shown);
}

/** The route pattern for expo-router segments: groups dropped, `/` for the tabs' home. */
export function routeName(segments: string[]): string {
  const parts = segments.filter((s) => !(s.startsWith('(') && s.endsWith(')')));
  return '/' + parts.join('/');
}

// A route with steps of its own (onboarding) names the step in front, so
// coming back to the route from another screen reports the step, not the route.
const subScreens = new Map<string, string>();

/** The step a route is on: `setSubScreen('/onboarding', '/onboarding#mic')`. Empty clears it. */
export function setSubScreen(parent: string, name: string): void {
  if (name) subScreens.set(parent, name);
  else subScreens.delete(parent);
  if (name && route.startsWith(parent + '#')) trackScreen(parent);
}

/** A screen came to the front. Repeats of the one already in front are ignored. */
export function trackScreen(name: string): void {
  name = subScreens.get(name) ?? name;
  if (!name || name === route) return;
  route = name;
  if (!overlay) push('screen', name);
}

/** A sheet over the current screen (energy, support) opened or closed. Closing puts the screen under it back in front. */
export function trackOverlay(name: string, open: boolean): void {
  if (open && overlay !== name) {
    overlay = name;
    push('screen', name);
  } else if (!open && overlay === name) {
    overlay = '';
    if (route) push('screen', route);
  }
}

/** A key action: practice started, island built, purchase, share. */
export function trackAction(name: string, detail = ''): void {
  push('action', name, detail);
}

/** An error the person saw. `detail` is a status, a code and a path, never message text from the server. */
export function trackError(name: string, detail = ''): void {
  push('error', name, detail);
}

/** The request path of a failed call with only its first segment after
 * /shadow kept: `/shadow/profile/*` for `/shadow/profile/alice`. Later
 * segments can be a username or an id, so none of them is ever sent. */
export function apiPath(url: string): string {
  const path = url.replace(/^[a-z]+:\/\/[^/]+/i, '').split(/[?#]/)[0] ?? '';
  const parts = path.split('/').filter(Boolean);
  const keep = parts[0] === 'shadow' ? 2 : 1;
  return ('/' + [...parts.slice(0, keep), ...parts.slice(keep).map(() => '*')].join('/')).slice(0, 80);
}

function flush(): Promise<void> {
  if (sending) return sending;
  sending = send().finally(() => {
    sending = null;
  });
  return sending;
}

async function send(): Promise<void> {
  if (!BASE || !deviceIdSync()) return;
  if (queue.length) {
    pending.push({ session, events: queue });
    queue = [];
  }
  try {
    while (pending.length) {
      const next = pending[0];
      const body = JSON.stringify({
        install: deviceIdSync(),
        session: next.session,
        app_version: Constants.expoConfig?.version ?? '',
        platform: Platform.OS,
        events: next.events.slice(0, 100),
      });
      controller = new AbortController();
      const timer = setTimeout(() => controller?.abort(), SEND_TIMEOUT_MS);
      let res: Response;
      try {
        res = await fetch(`${BASE}/journey`, {
          method: 'POST',
          headers: { ...headers(), 'Content-Type': 'application/json' },
          body,
          signal: controller.signal,
        });
      } finally {
        clearTimeout(timer);
        controller = null;
      }
      // Kept for later: a server error, a rate limit, or a token that is still
      // refreshing (401/403). A malformed batch (other 4xx) never passes: dropped.
      if (!res.ok && (res.status >= 500 || [401, 403, 429].includes(res.status))) break;
      // By identity: a background trim or a reset may have moved or removed it meanwhile.
      next.events = next.events.slice(100);
      const at = pending.indexOf(next);
      if (at >= 0 && !next.events.length) pending.splice(at, 1);
    }
  } catch {
    // Offline: kept for the next flush.
  }
}

function trimPending(): void {
  let total = 0;
  for (let i = pending.length - 1; i >= 0; i--) {
    total += pending[i].events.length;
    if (total > MAX_KEPT) {
      pending = pending.slice(i + 1);
      break;
    }
  }
}

async function persist(): Promise<void> {
  if (queue.length) {
    pending.push({ session, events: queue });
    queue = [];
  }
  trimPending();
  await AsyncStorage.setItem(STORE_KEY, JSON.stringify(pending)).catch(() => undefined);
}

async function restore(): Promise<void> {
  try {
    const saved = JSON.parse((await AsyncStorage.getItem(STORE_KEY)) ?? '[]') as Pending[];
    // The saved copy stays until a send succeeds: startJourney rewrites it after the flush.
    if (Array.isArray(saved)) pending = [...saved, ...pending];
  } catch {
    // A broken saved queue is not worth a crash.
  }
}

/** Sends now and saves what could not be sent, for moments that may be the last (the error screen). */
export function flushJourney(): void {
  void persist()
    .then(flush)
    .then(persist);
}

/** Account deletion: drops every event not sent yet, in memory and on disk,
 * so nothing from before the deletion reaches the server afterwards. Call it
 * before the delete request. Tracking goes on in a fresh session. */
export async function resetJourney(): Promise<void> {
  queue = [];
  pending = [];
  await AsyncStorage.removeItem(STORE_KEY).catch(() => undefined);
  // A send already on the wire is cut off and waited out (at most SEND_TIMEOUT_MS),
  // so it cannot land after the deletion nor hold the deletion up.
  controller?.abort();
  await sending?.catch(() => undefined);
  if (started) newSession();
}

/** Starts journey tracking once, from the root layout after the device id is loaded. */
export function startJourney(): () => void {
  if (started) return () => undefined;
  started = true;
  newSession();
  void restore().then(flush).then(persist);
  let step = getSettingsSync().guideStep;
  const unsubscribe = subscribeSettings(() => {
    const next = getSettingsSync().guideStep;
    if (next !== step) {
      step = next;
      push('step', next);
    }
  });
  const timer = setInterval(() => void flush(), FLUSH_MS);
  const sub = AppState.addEventListener('change', (state) => {
    if (state === 'active') {
      if (backgroundAt && Date.now() - backgroundAt > SESSION_GAP_MS) newSession();
      else if (backgroundAt) {
        // A short trip away keeps the session; the screen in front counts again from now.
        const shown = overlay || route;
        if (shown) push('screen', shown);
      }
      backgroundAt = 0;
    } else if (state === 'background' && !backgroundAt) {
      backgroundAt = Date.now();
      push('session_end', 'background');
      // Saved before the upload, so a suspend mid-send loses nothing; the server ignores a resend.
      void persist()
        .then(flush)
        .then(persist);
    }
  });
  return () => {
    started = false;
    unsubscribe();
    clearInterval(timer);
    sub.remove();
  };
}

/** Root layout hook: starts tracking when `ready`, and reports each route change. */
export function useJourney(ready: boolean, segments: string[]): void {
  // No cleanup: the uploader lives as long as the app, so a root error screen
  // that unmounts this layout still sends what it recorded.
  useEffect(() => {
    if (ready) startJourney();
  }, [ready]);
  const name = routeName(segments);
  useEffect(() => {
    if (ready) trackScreen(name);
  }, [ready, name]);
}
