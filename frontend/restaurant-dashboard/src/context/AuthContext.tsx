import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, setUnauthorizedHandler } from "../lib/api";

interface AuthState {
  token: string;
  restaurantName: string;
}

/** Why the user was last sent to /login, for the login screen to explain it. */
export type LogoutReason = "revoked" | null;

interface AuthContextValue {
  auth: AuthState | null;
  login: (token: string, restaurantName: string) => void;
  logout: () => void;
  logoutReason: LogoutReason;
  clearLogoutReason: () => void;
  /**
   * Call on a 401 / WS close 4401 for `rejectedToken`. Resolves true if
   * the session really is gone (the user has been logged out), false if
   * the rejected token was merely stale (rotated since) or the check was
   * inconclusive — callers then reconnect with the current token.
   */
  handleUnauthorized: (rejectedToken: string) => Promise<boolean>;
  /** Regenerate this restaurant's dashboard link without logging this tab out (see below). */
  rotateToken: <T extends { token: string }>(regenerate: (currentToken: string) => Promise<T>) => Promise<T>;
}

const STORAGE_KEY = "cubeats-dashboard.auth";

const AuthContext = createContext<AuthContextValue | null>(null);

function readStored(): AuthState | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return JSON.parse(raw) as AuthState;
  } catch {
    // ignore corrupt storage
  }
  return null;
}

function writeStored(auth: AuthState | null) {
  if (auth) localStorage.setItem(STORAGE_KEY, JSON.stringify(auth));
  else localStorage.removeItem(STORAGE_KEY);
}

// How a revoked token is told apart from one this tab just rotated away
// from (the self-regenerate flow, ManageScreen's DashboardLinkCard):
//
// 1. rotateToken() registers the in-flight regenerate request in
//    `rotationRef` *synchronously, before the request is sent*. The server
//    closes every socket opened with the old token (4401) as part of
//    handling that request, so this tab's own 4401s / 401s can arrive
//    before the HTTP response does.
// 2. handleUnauthorized(rejectedToken) first awaits any in-flight
//    rotation, then compares: if the current token is no longer the
//    rejected one, the rejection was for a stale token → not a logout.
//    The socket effects depend on `auth`, so the token swap itself already
//    tore down the old sockets and opened new ones with fresh tickets.
// 3. Only if the rejected token is still the current one do we re-check it
//    with GET /api/dashboard/me/. A 401/403 there is definitive (logout);
//    a network error is not (keep the session, the caller retries). Before
//    logging out we also look at localStorage: another tab of this same
//    browser may have rotated the link and stored the new token — adopt it
//    instead of logging out.
export function AuthProvider({ children }: { children: ReactNode }) {
  const [auth, setAuthState] = useState<AuthState | null>(readStored);
  const [logoutReason, setLogoutReason] = useState<LogoutReason>(null);
  // Mirrors `auth` synchronously, so async handlers never see a stale closure.
  const authRef = useRef(auth);
  const rotationRef = useRef<Promise<unknown> | null>(null);
  const checksRef = useRef(new Map<string, Promise<boolean>>());

  const setAuth = useCallback((next: AuthState | null) => {
    authRef.current = next;
    writeStored(next);
    setAuthState(next);
  }, []);

  const login = useCallback(
    (token: string, restaurantName: string) => {
      setLogoutReason(null);
      setAuth({ token, restaurantName });
    },
    [setAuth],
  );
  const logout = useCallback(() => setAuth(null), [setAuth]);
  const clearLogoutReason = useCallback(() => setLogoutReason(null), []);

  // Another tab of this browser rotated the link → pick up its new token
  // here too (this tab's old-token sockets are about to get 4401). Removals
  // are deliberately NOT mirrored: a tab that logged out with a dead token
  // must not log out a sibling that already holds the new one.
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key !== STORAGE_KEY || !e.newValue) return;
      const next = readStored();
      if (next && next.token !== authRef.current?.token) {
        authRef.current = next;
        setAuthState(next);
      }
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  const handleUnauthorized = useCallback(
    (rejectedToken: string): Promise<boolean> => {
      const existing = checksRef.current.get(rejectedToken);
      if (existing) return existing;

      const check = (async () => {
        if (rotationRef.current) {
          try {
            await rotationRef.current;
          } catch {
            // a failed rotation leaves the old token in place — fall through
          }
        }
        const current = authRef.current;
        if (!current) return true;
        if (current.token !== rejectedToken) return false;

        try {
          await api.whoAmISilent(current.token);
          return false; // token still works — the rejection was transient
        } catch (err) {
          if (!(err instanceof ApiError) || (err.status !== 401 && err.status !== 403)) return false;
        }
        // Still the same token after the round-trip? (rotation or a sibling tab may have swapped it meanwhile)
        if (authRef.current?.token !== rejectedToken) return authRef.current === null;
        const stored = readStored();
        if (stored && stored.token !== rejectedToken) {
          authRef.current = stored;
          setAuthState(stored);
          return false;
        }
        setLogoutReason("revoked");
        setAuth(null);
        return true;
      })();

      checksRef.current.set(rejectedToken, check);
      check.finally(() => checksRef.current.delete(rejectedToken));
      return check;
    },
    [setAuth],
  );

  const rotateToken = useCallback(
    <T extends { token: string }>(regenerate: (currentToken: string) => Promise<T>): Promise<T> => {
      const current = authRef.current;
      if (!current) return Promise.reject(new Error("not logged in"));
      const rotation = regenerate(current.token).then((result) => {
        // Swap the token in before the rotation promise resolves, so any
        // handleUnauthorized waiting on it sees the new token.
        setAuth({ ...current, token: result.token });
        return result;
      });
      rotationRef.current = rotation;
      const clear = () => {
        if (rotationRef.current === rotation) rotationRef.current = null;
      };
      rotation.then(clear, clear);
      return rotation;
    },
    [setAuth],
  );

  // Every API 401 (lib/api.ts's request()) lands here.
  useEffect(() => {
    setUnauthorizedHandler((token) => {
      void handleUnauthorized(token);
    });
    return () => setUnauthorizedHandler(null);
  }, [handleUnauthorized]);

  const value = useMemo<AuthContextValue>(
    () => ({ auth, login, logout, logoutReason, clearLogoutReason, handleUnauthorized, rotateToken }),
    [auth, login, logout, logoutReason, clearLogoutReason, handleUnauthorized, rotateToken],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
