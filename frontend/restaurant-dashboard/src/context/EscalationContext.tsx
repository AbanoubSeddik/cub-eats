import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, WS_BASE_URL } from "../lib/api";
import type { Order } from "../lib/types";
import { useAuth } from "./AuthContext";
import {
  isAudioRunning,
  onAudioStateChange,
  playNewOrderChime,
  playOverdueAlarmBurst,
  unlockAudio,
} from "../lib/alertSound";

// Missed-order escalation, dashboard half (the SMS half is the backend's
// services.escalate_unaccepted_orders — see CLAUDE.md's "Missed-order
// escalation" section).
//
// Why a context mounted in DashboardLayout instead of logic inside
// QueueScreen: staff are often on Manage/History/Analytics when an order
// lands, and QueueScreen (with its WS) is unmounted then. A missed-order
// alarm that only works while the right tab happens to be open would
// defeat the point. So this provider keeps its own lightweight view of
// the restaurant's `placed` orders — its own WS connection (one extra
// group member per tab, trivially cheap) plus a periodic REST refetch as a
// safety net for missed WS events — on every tab. QueueScreen keeps its
// own, richer order state untouched and just reads `overdueIds` from here
// to highlight cards.

const SOUND_PREF_KEY = "cubeats-dashboard.soundAlerts";
// Fallback if alert-settings can't be fetched — mirrors the backend default.
const DEFAULT_ALARM_SECONDS = 60;
// The REST safety-net cadence; WS covers the common case instantly.
const QUEUE_REFETCH_MS = 15000;
// One alarm burst (~1s) every 2.5s — continuous enough to be impossible to
// ignore, with gaps so staff can still hear each other.
const ALARM_REPEAT_MS = 2500;

// "off": the user never enabled (or turned off) sound.
// "blocked": enabled earlier (preference persisted) but this page load
//   hasn't had a user gesture yet, so the browser is still blocking audio.
// "on": audio is running.
export type SoundState = "off" | "blocked" | "on";

type PlacedOrder = Pick<Order, "id" | "order_number" | "placed_at">;

interface EscalationValue {
  soundState: SoundState;
  enableSound: () => Promise<void>;
  disableSound: () => void;
  /** Ids of `placed` orders waiting at least escalation_alarm_seconds. */
  overdueIds: ReadonlySet<number>;
  overdueOrders: PlacedOrder[];
  /** Server-clock-corrected "now", for waiting-time labels. */
  serverNow: () => number;
}

const EscalationContext = createContext<EscalationValue | null>(null);

export function EscalationProvider({ children }: { children: ReactNode }) {
  const { auth } = useAuth();
  const { t } = useTranslation();
  const [soundPref, setSoundPref] = useState(() => localStorage.getItem(SOUND_PREF_KEY) === "on");
  const [audioRunning, setAudioRunning] = useState(isAudioRunning);
  const [alarmSeconds, setAlarmSeconds] = useState(DEFAULT_ALARM_SECONDS);
  const clockOffsetMs = useRef(0);
  const [placed, setPlaced] = useState<Record<number, PlacedOrder>>({});
  const [tick, setTick] = useState(0);

  const serverNow = useCallback(() => Date.now() + clockOffsetMs.current, []);

  // --- Sound unlock -------------------------------------------------------
  useEffect(() => onAudioStateChange(() => setAudioRunning(isAudioRunning())), []);

  // If sound was enabled on a previous visit, the first tap/keypress
  // anywhere on the page silently re-unlocks it — no need to hunt for the
  // button again after every reload.
  useEffect(() => {
    if (!soundPref || audioRunning) return;
    const handler = () => {
      unlockAudio().then(setAudioRunning);
    };
    document.addEventListener("pointerdown", handler);
    document.addEventListener("keydown", handler);
    return () => {
      document.removeEventListener("pointerdown", handler);
      document.removeEventListener("keydown", handler);
    };
  }, [soundPref, audioRunning]);

  const enableSound = useCallback(async () => {
    localStorage.setItem(SOUND_PREF_KEY, "on");
    setSoundPref(true);
    const running = await unlockAudio();
    setAudioRunning(running);
    if (running) playNewOrderChime(); // audible confirmation it works
  }, []);

  const disableSound = useCallback(() => {
    localStorage.setItem(SOUND_PREF_KEY, "off");
    setSoundPref(false);
  }, []);

  const soundState: SoundState = !soundPref ? "off" : audioRunning ? "on" : "blocked";
  const soundOn = soundState === "on";
  const soundOnRef = useRef(soundOn);
  soundOnRef.current = soundOn;

  // --- Thresholds + clock offset -----------------------------------------
  useEffect(() => {
    if (!auth) return;
    api
      .getAlertSettings(auth.token)
      .then((s) => {
        setAlarmSeconds(s.escalation_alarm_seconds);
        clockOffsetMs.current = new Date(s.server_time).getTime() - Date.now();
      })
      .catch(() => {});
  }, [auth]);

  // --- Placed-order tracking (REST + WS) ---------------------------------
  const refetch = useCallback(() => {
    if (!auth) return;
    api
      .listQueue(auth.token)
      .then((orders) => {
        const next: Record<number, PlacedOrder> = {};
        for (const o of orders) {
          if (o.status === "placed") next[o.id] = { id: o.id, order_number: o.order_number, placed_at: o.placed_at };
        }
        setPlaced(next);
      })
      .catch(() => {});
  }, [auth]);

  useEffect(() => {
    refetch();
    const interval = setInterval(refetch, QUEUE_REFETCH_MS);
    return () => clearInterval(interval);
  }, [refetch]);

  useEffect(() => {
    if (!auth) return;
    let ws: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;
    let closed = false;

    const connect = () => {
      ws = new WebSocket(`${WS_BASE_URL}/ws/restaurant/${auth.token}/`);
      ws.onopen = () => {
        if (attempt > 0) refetch(); // catch up on anything missed while down
        attempt = 0;
      };
      ws.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        if (msg.event === "order.new") {
          const o: Order = msg.order;
          setPlaced((prev) => ({ ...prev, [o.id]: { id: o.id, order_number: o.order_number, placed_at: o.placed_at } }));
          if (soundOnRef.current) playNewOrderChime();
        } else if (msg.event === "order.status_changed" && msg.status !== "placed") {
          setPlaced((prev) => {
            if (!(msg.id in prev)) return prev;
            const next = { ...prev };
            delete next[msg.id];
            return next;
          });
        }
      };
      ws.onclose = () => {
        if (closed) return;
        // Capped exponential backoff, same idea as the student tracking
        // screen's reconnect.
        retry = setTimeout(connect, Math.min(30000, 1000 * 2 ** attempt++));
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      ws?.close();
    };
  }, [auth, refetch]);

  // Re-evaluate "overdue" every second — it's a function of time passing,
  // not just of incoming events.
  useEffect(() => {
    const interval = setInterval(() => setTick((n) => n + 1), 1000);
    return () => clearInterval(interval);
  }, []);

  // Recomputed every tick, but the *identity* of the returned array only
  // changes when the set of overdue orders actually changes — otherwise
  // every consumer (QueueScreen and its Leaflet map included) would
  // re-render once a second for nothing.
  const overdueRef = useRef<{ key: string; orders: PlacedOrder[] }>({ key: "", orders: [] });
  const overdueOrders = useMemo(() => {
    const now = serverNow();
    const orders = Object.values(placed)
      .filter((o) => now - new Date(o.placed_at).getTime() >= alarmSeconds * 1000)
      .sort((a, b) => a.placed_at.localeCompare(b.placed_at));
    const key = orders.map((o) => o.id).join(",");
    if (key !== overdueRef.current.key) overdueRef.current = { key, orders };
    return overdueRef.current.orders;
    // `tick` is the intentional clock dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [placed, alarmSeconds, tick, serverNow]);
  const overdueIds = useMemo(() => new Set(overdueOrders.map((o) => o.id)), [overdueOrders]);
  const overdueCount = overdueOrders.length;

  // --- Alarm loop ---------------------------------------------------------
  useEffect(() => {
    if (overdueCount === 0 || !soundOn) return;
    playOverdueAlarmBurst();
    const interval = setInterval(playOverdueAlarmBurst, ALARM_REPEAT_MS);
    return () => clearInterval(interval);
  }, [overdueCount > 0, soundOn]); // eslint-disable-line react-hooks/exhaustive-deps

  // --- Tab-title flash ----------------------------------------------------
  // Works even with sound blocked and the tab in the background — the
  // browser tab strip is often the only part of the dashboard visible.
  useEffect(() => {
    if (overdueCount === 0) return;
    const original = document.title;
    const alertTitle = t("escalation.tabTitle", { count: overdueCount });
    let flip = false;
    const interval = setInterval(() => {
      flip = !flip;
      document.title = flip ? alertTitle : original;
    }, 1000);
    document.title = alertTitle;
    return () => {
      clearInterval(interval);
      document.title = original;
    };
  }, [overdueCount, t]);

  const value = useMemo<EscalationValue>(
    () => ({ soundState, enableSound, disableSound, overdueIds, overdueOrders, serverNow }),
    [soundState, enableSound, disableSound, overdueIds, overdueOrders, serverNow],
  );

  return <EscalationContext.Provider value={value}>{children}</EscalationContext.Provider>;
}

export function useEscalation(): EscalationValue {
  const value = useContext(EscalationContext);
  if (!value) throw new Error("useEscalation must be used inside EscalationProvider");
  return value;
}
