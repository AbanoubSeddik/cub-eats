import { Navigate, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

// Auth is now the first gate on the whole app (see CLAUDE.md's Login ->
// Restaurant -> Drop off -> Checkout flow) — an unauthenticated visit to
// any route under this guard bounces to /login, carrying the attempted
// location so LoginScreen can return the student there afterward.
export function RequireAuth() {
  const { auth } = useAuth();
  const location = useLocation();
  if (!auth) return <Navigate to="/login" replace state={{ from: location }} />;
  return <Outlet />;
}
