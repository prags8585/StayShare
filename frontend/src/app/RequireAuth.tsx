import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import type { Role } from "../shared/types";
import { useAuth } from "./AuthContext";

export function RequireAuth({ role, children }: { role?: Role; children: ReactNode }) {
  const { session } = useAuth();
  const location = useLocation();
  if (!session) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  if (role && session.role !== role) {
    return <Navigate to={session.role === "host" ? "/host/listings" : "/search"} replace />;
  }
  return <>{children}</>;
}
