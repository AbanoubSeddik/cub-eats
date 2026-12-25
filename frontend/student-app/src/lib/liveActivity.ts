// iOS Live Activity (Lock Screen + Dynamic Island) and Home Screen widget
// bridge — see CLAUDE.md "iOS Live Activity & widget". The native side is
// ios/App/App/LiveActivityPlugin.swift; the logic lives in
// liveActivityCore.ts (tested with a mocked plugin). No-op on web/Android.

import { useEffect } from "react";
import { Capacitor, registerPlugin } from "@capacitor/core";
import { api } from "./api";
import type { Order } from "./types";
import { useAuth } from "../context/AuthContext";
import { createLiveActivitySync, type LiveActivityPlugin } from "./liveActivityCore";

const CUBLiveActivity = registerPlugin<LiveActivityPlugin>("CUBLiveActivity");

export function liveActivitiesAvailable(): boolean {
  return Capacitor.getPlatform() === "ios" && Capacitor.isPluginAvailable("CUBLiveActivity");
}

// One controller per session token, kept across screen mounts (the
// activity outlives the tracking screen).
let current: { token: string; controller: ReturnType<typeof createLiveActivitySync> } | null = null;

function controllerFor(token: string) {
  if (current?.token !== token) {
    void current?.controller.dispose();
    current = {
      token,
      controller: createLiveActivitySync({
        plugin: CUBLiveActivity,
        fetchSnapshot: (orderId) => api.getLiveActivity(token, orderId),
        registerToken: (orderId, pushToken) => api.registerLiveActivityToken(token, orderId, pushToken),
        log: (message, error) => console.warn(message, error),
      }),
    };
  }
  return current.controller;
}

/** Starts/updates/ends the order's Live Activity and refreshes the widget
 * whenever the order's status or times change (the tracking screen's
 * WebSocket updates `order`). One line in OrderStatusScreen. */
export function useLiveActivity(order: Order | null): void {
  const { auth } = useAuth();
  const token = auth?.token;
  const orderId = order?.id;
  const changeKey = order ? `${order.status}|${order.ready_at}|${order.estimated_delivery_at}` : "";

  useEffect(() => {
    if (!token || orderId === undefined || !liveActivitiesAvailable()) return;
    void controllerFor(token).sync(orderId);
  }, [token, orderId, changeKey]);
}
