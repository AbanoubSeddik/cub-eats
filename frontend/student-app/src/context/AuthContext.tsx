import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, setUnauthorizedHandler } from "../lib/api";

interface AuthState {
  token: string;
  phoneNumber: string;
}

interface AuthContextValue {
  auth: AuthState | null;
  login: (token: string, phoneNumber: string) => void;
  logout: () => void;
}

const STORAGE_KEY = "cubeats.auth";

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

  useEffect(() => {
    if (auth) {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(auth));
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
  }, [auth]);

  // Any authenticated API call answered 401 (session expired server-side,
  // logged out on another path, or revoked in admin) drops the stored
  // login, which sends RequireAuth-guarded screens back to /login. Only if
  // the rejected token is still the current one — see setUnauthorizedHandler.
  useEffect(() => {
    setUnauthorizedHandler((rejectedToken) =>
      setAuth((current) => (current && current.token === rejectedToken ? null : current)),
    );
    return () => setUnauthorizedHandler(null);
  }, []);

  const login = (token: string, phoneNumber: string) => setAuth({ token, phoneNumber });
  // Clear locally first (instant, works offline), then revoke the session
  // server-side so the token stops working everywhere — previously logout
  // only forgot it client-side and the token stayed valid forever.
  const logout = () => {
    const token = auth?.token;
    setAuth(null);
    if (token) api.logout(token).catch(() => undefined);
  };

  return <AuthContext.Provider value={{ auth, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
