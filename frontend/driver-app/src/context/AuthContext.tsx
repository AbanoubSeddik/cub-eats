import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { setUnauthorizedHandler } from "../lib/api";

interface AuthState {
  token: string;
  driverName: string;
}

export type LogoutReason = "revoked";

interface AuthContextValue {
  auth: AuthState | null;
  login: (token: string, driverName: string) => void;
  logout: (reason?: LogoutReason) => void;
}

const STORAGE_KEY = "cubeats-driver.auth";
// One-shot flag LoginScreen reads to explain *why* the driver landed there.
// sessionStorage (not the URL, not history state) so it survives the
// RequireAuth redirect but never leaks into links/history.
export const LOGOUT_REASON_KEY = "cubeats-driver.logoutReason";

const AuthContext = createContext<AuthContextValue | null>(null);

function loadInitialState(): AuthState | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return JSON.parse(raw) as AuthState;
  } catch {
    // ignore corrupt storage
  }
  return null;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [auth, setAuth] = useState<AuthState | null>(loadInitialState);
  const authRef = useRef(auth);
  authRef.current = auth;

  useEffect(() => {
    if (auth) {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(auth));
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
  }, [auth]);

  const login = (token: string, driverName: string) => {
    sessionStorage.removeItem(LOGOUT_REASON_KEY);
    setAuth({ token, driverName });
  };
  const logout = (reason?: LogoutReason) => {
    if (reason) sessionStorage.setItem(LOGOUT_REASON_KEY, reason);
    // Clear storage synchronously too, so a reload racing the effect above
    // can't resurrect a revoked token.
    localStorage.removeItem(STORAGE_KEY);
    setAuth(null);
  };

  // Any 401 for the *currently stored* token means it's been revoked.
  // Clearing auth makes RequireAuth redirect to /login.
  useEffect(() => {
    setUnauthorizedHandler((token) => {
      if (authRef.current && authRef.current.token === token) logout("revoked");
    });
    return () => setUnauthorizedHandler(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <AuthContext.Provider value={{ auth, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
