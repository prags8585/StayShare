// Auth state for the whole app. PROTECTED: contract PR only.
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

import { apiPost, getToken, setToken } from "../shared/api";
import type { LoginResponse, Role } from "../shared/types";
import { live } from "../shared/ws";

interface Session {
  actorId: string;
  role: Role;
  /** bare uuid after "guest:" / "host:" */
  id: string;
}

interface AuthValue {
  session: Session | null;
  login: (email: string, password: string, role: Role) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

function sessionFromToken(token: string | null): Session | null {
  if (!token) return null;
  try {
    const claims = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    if (claims.exp * 1000 < Date.now()) return null;
    return { actorId: claims.sub, role: claims.role, id: String(claims.sub).split(":")[1] };
  } catch {
    return null;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(() => sessionFromToken(getToken()));

  const login = useCallback(async (email: string, password: string, role: Role) => {
    const res = await apiPost<LoginResponse>("/auth/login", { email, password, role });
    setToken(res.access_token);
    live.reset();
    setSession(sessionFromToken(res.access_token));
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    live.reset();
    setSession(null);
  }, []);

  const value = useMemo(() => ({ session, login, logout }), [session, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
