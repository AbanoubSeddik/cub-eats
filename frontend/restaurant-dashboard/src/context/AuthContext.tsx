import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

interface AuthState {
  token: string;
  restaurantName: string;
}

interface AuthContextValue {
  auth: AuthState | null;
  login: (token: string, restaurantName: string) => void;
  logout: () => void;
}

const STORAGE_KEY = "cubeats-dashboard.auth";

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

  const login = (token: string, restaurantName: string) => setAuth({ token, restaurantName });
  const logout = () => setAuth(null);

  return <AuthContext.Provider value={{ auth, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
