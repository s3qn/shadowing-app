/**
 * The daily AI energy meter: one store for GET /energy, read by the Home
 * badge and every AI button. `on` false (metering off) means no UI at all.
 * A spend is optimistic so the bolt starts draining on the tap; the refresh
 * after the request puts the server's number back.
 */
import { useCallback, useEffect, useSyncExternalStore } from 'react';
import { AppState } from 'react-native';

import { getEnergy, type Energy } from '@/lib/api';
import { ApiError } from '@/lib/api-core';
import { ltr } from '@/lib/bidi';
import type { TFn } from '@/lib/i18n';
import { afterSheets } from '@/lib/sheet-stack';

const DAY_MS = 86_400_000;

/** The paid kinds. Every other AI call is free under the server's hidden daily caps. */
export type EnergyKind = 'create' | 'import' | 'regenerate';
export type EnergyLevel = 'full' | 'low' | 'empty';

// Mirrors of backend/energy.py (DAILY_UNITS, REFILL_UNITS, PRICES), the one
// source of truth. `npm run check:rules` fails when these drift from it.
const DEV_MAX = 100;
const DEV_REFILL = 25;
/** Used until the server's status arrives (and by builds that predate the economy). */
const FALLBACK_PRICES: Record<string, number> = { create: 50, import: 100, regenerate: 30 };

let server: Energy | null = null;
let dev: { daily: number; granted: number } | null = null;
let devTimer: ReturnType<typeof setTimeout> | null = null;
let snap: Energy | null = null;
let refillTimer: ReturnType<typeof setTimeout> | null = null;
let refillRefresh: Promise<void> | null = null;
const listeners = new Set<() => void>();

/** The next 00:00 UTC as an ISO string, the shape the server's `refill_at` has. */
export function nextUtcMidnight(now = new Date()): string {
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1)).toISOString();
}

function rebuild(): void {
  if (dev !== null) {
    const spent = Math.min(DEV_MAX, Math.max(0, DEV_MAX - dev.daily));
    snap = {
      on: true,
      daily_max: DEV_MAX,
      refill_amount: DEV_REFILL,
      daily_left: dev.daily,
      granted_left: dev.granted,
      refill_at: nextUtcMidnight(),
      spent_today: { units: spent, by_kind: spent > 0 ? { create: spent } : {} },
      prices: server?.prices ?? FALLBACK_PRICES,
      owner: false,
      last_grant: null,
      builds_max: 5,
      builds_left: 5,
    };
  } else {
    snap = server;
  }
  scheduleRefill();
  listeners.forEach((l) => l());
}

function expiredEnergy(): boolean {
  return dev === null && !!server?.on && Date.parse(server.refill_at) <= Date.now();
}

function scheduleRefill(): void {
  if (refillTimer !== null) clearTimeout(refillTimer);
  refillTimer = null;
  if (dev !== null || !server?.on) return;
  const delay = Date.parse(server.refill_at) - Date.now();
  if (!Number.isFinite(delay)) return;
  // Retry after a minute if the device is offline or its clock is ahead.
  refillTimer = setTimeout(() => void refreshAtRefill(), delay > 0 ? delay : 60_000);
}

function refreshAtRefill(): Promise<void> {
  if (refillRefresh === null) {
    refillRefresh = refreshEnergy().finally(() => {
      refillRefresh = null;
      scheduleRefill();
    });
  }
  return refillRefresh;
}

AppState.addEventListener('change', (state) => {
  if (state === 'active' && (snap || listeners.size)) void refreshAtRefill();
});

export async function refreshEnergy(): Promise<void> {
  if (dev !== null) return;
  try {
    server = await getEnergy();
    rebuild();
  } catch {
    // Offline or an older server: keep what we had.
  }
}

/** Dev simulate: pin the meter to n daily units (plus a grant), or null to go back to the server. */
export function setDevEnergy(n: number | null, granted = 0): void {
  if (!__DEV__) return;
  if (devTimer) {
    clearTimeout(devTimer);
    devTimer = null;
  }
  dev = n === null ? null : { daily: n, granted };
  rebuild();
}

/** Dev simulate: the next step of a motion, `ms` later (a spend, refill or purchase without a build). */
export function setDevEnergyLater(n: number, granted: number, ms: number): void {
  if (!__DEV__) return;
  devTimer = setTimeout(() => {
    devTimer = null;
    setDevEnergy(n, granted);
  }, ms);
}

export function priceOf(e: Energy | null, kind: EnergyKind): number {
  return e?.prices?.[kind] ?? FALLBACK_PRICES[kind];
}

/** Amber means some left but less than one island: the server's create price, not a constant. */
export function energyLow(e: Energy | null): number {
  return priceOf(e, 'create');
}

export function energyLevel(left: number, e: Energy | null): EnergyLevel {
  return left <= 0 ? 'empty' : left < energyLow(e) ? 'low' : 'full';
}

/** Whether a friend's invite has the meter on unlimited right now. */
export function unlimitedNow(e: Energy | null, now = Date.now()): boolean {
  const at = e?.unlimited_until ? Date.parse(e.unlimited_until) : NaN;
  return Number.isFinite(at) && at > now;
}

/** Whether an AI action of this kind can run. Metering off or the owner always can. */
export function canAfford(e: Energy | null, kind: EnergyKind): boolean {
  if (!e || !e.on || e.owner || unlimitedNow(e)) return true;
  return e.daily_left + e.granted_left >= priceOf(e, kind);
}

/** Hours and minutes until `refillAt`, and `waited`, the share of the day
 * already behind us (0..1). A missing or unreadable value means the next 00:00 UTC. */
export function refillCountdown(refillAt: string | undefined, now: number): { h: number; m: number; waited: number } {
  const parsed = refillAt ? Date.parse(refillAt) : NaN;
  const at = Number.isFinite(parsed) ? parsed : Date.parse(nextUtcMidnight(new Date(now)));
  const mins = Math.max(0, Math.ceil((at - now) / 60_000));
  return { h: Math.floor(mins / 60), m: mins % 60, waited: Math.min(1, Math.max(0, 1 - (at - now) / DAY_MS)) };
}

/** "6h 12m" (or "12m") until `refillAt`, units from the locale, isolated left to right so RTL keeps the order. */
export function untilRefill(refillAt: string | undefined, now: number, t: TFn): string {
  const { h, m } = refillCountdown(refillAt, now);
  const mm = `${m} ${t('energy.unit.m')}`;
  return ltr(h > 0 ? `${h} ${t('energy.unit.h')} ${mm}` : mm);
}

/** The current minute (ms / 60 000), re-read once a minute while `on`; a change of `on` re-reads it at once. */
export function useMinute(on: boolean): number {
  const subscribe = useCallback(
    (notify: () => void) => {
      if (!on) return () => {};
      const id = setInterval(notify, 60_000);
      return () => clearInterval(id);
    },
    [on],
  );
  return useSyncExternalStore(subscribe, () => Math.floor(Date.now() / 60_000));
}

// --- empty-energy moment ---
// A paid tap at 0 ⚡ is never a disabled button: it asks for energy here and
// `NoEnergyHost` (mounted once in _layout.tsx, like the confirm sheet) shows
// the empty-energy sheet. In memory, one request at a time.
export type NoEnergyRequest = { kind: EnergyKind; seq: number };
let noEnergy: NoEnergyRequest | null = null;
let noEnergySeq = 0;
const noEnergyListeners = new Set<() => void>();

/** Asks for the empty-energy sheet. It opens once every other sheet has left
 * (a tap in the add sheet closes that sheet first), never over a dismissing Modal. */
export function requestEnergy(kind: EnergyKind): void {
  afterSheets(() => {
    noEnergy = { kind, seq: ++noEnergySeq };
    noEnergyListeners.forEach((l) => l());
  });
}

/** The host calls this once its sheet has left the screen. */
export function clearNoEnergy(): void {
  noEnergy = null;
  noEnergyListeners.forEach((l) => l());
}

export function useNoEnergy(): NoEnergyRequest | null {
  return useSyncExternalStore(
    (l) => {
      noEnergyListeners.add(l);
      return () => noEnergyListeners.delete(l);
    },
    () => noEnergy,
    () => noEnergy,
  );
}

/** Refresh a stale or insufficient balance before blocking a paid action. */
export async function checkEnergy(kind: EnergyKind): Promise<boolean> {
  if (dev === null && (expiredEnergy() || !canAfford(snap, kind))) await refreshAtRefill();
  // If the timestamp is still stale, the build route decides from its current balance.
  return expiredEnergy() || canAfford(snap, kind);
}

export async function gateEnergy(kind: EnergyKind, run: () => void): Promise<void> {
  if (await checkEnergy(kind)) run();
  else requestEnergy(kind);
}

/** A build the server refused for energy (the safety net behind a stale
 * meter): re-read the meter and open the empty-energy sheet. True when it did. */
export function openIfNoEnergy(e: unknown, kind: EnergyKind): boolean {
  if (!(e instanceof ApiError) || e.code !== 'no_energy') return false;
  void refreshEnergy();
  requestEnergy(kind);
  return true;
}
// --- end empty-energy moment ---

/** The optimistic drop, split like the server's ledger: the daily units go
 * first and the rest comes out of the grant. */
function spend(kind: EnergyKind): void {
  const e = snap;
  if (!e || !e.on || e.owner) return;
  const price = priceOf(e, kind);
  const fromDaily = Math.min(Math.max(0, e.daily_left), price);
  const daily = e.daily_left - fromDaily;
  const granted = Math.max(0, e.granted_left - (price - fromDaily));
  if (dev !== null) dev = { daily, granted };
  else if (server) server = { ...server, daily_left: daily, granted_left: granted };
  rebuild();
}

/** After an explain or word tap, which the server may have charged: re-read
 * the meter while metering is on. */
export function refreshEnergyAfterAi(): void {
  if (snap?.on && !snap.owner) void refreshEnergy();
}

/** Run an AI action: the meter drops on the tap and is refreshed from the server afterwards. */
export async function withEnergy<T>(kind: EnergyKind, run: () => Promise<T>): Promise<T> {
  spend(kind);
  try {
    return await run();
  } finally {
    void refreshEnergy();
  }
}

// --- support-packs ---
/** A verified pack's answer carries the meter: swap the snapshot in place, no
 * second fetch. Under a simulate key the fake store is the truth, so a server
 * snapshot is ignored. */
export function applyServerEnergy(e: Energy): void {
  if (dev !== null) return;
  server = e;
  rebuild();
}

/** Dev simulate: move the grant balance by `delta` (a fake pack, a fake
 * refund), never below 0. Pins the meter to the fake store if it was not. */
export function devAdjustGranted(delta: number): void {
  if (!__DEV__) return;
  const base = dev ?? { daily: snap?.daily_left ?? DEV_MAX, granted: snap?.granted_left ?? 0 };
  dev = { daily: base.daily, granted: Math.max(0, base.granted + delta) };
  rebuild();
}
// --- end support-packs ---

export function useEnergy(): Energy | null {
  const e = useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => snap,
    () => snap,
  );
  useEffect(() => {
    if (!snap) void refreshEnergy();
  }, []);
  return e;
}
