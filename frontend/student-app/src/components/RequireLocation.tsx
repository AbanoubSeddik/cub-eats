import { Navigate, Outlet } from "react-router-dom";
import { useDeliveryLocation } from "../context/LocationContext";

export function RequireLocation() {
  const { selected } = useDeliveryLocation();
  if (!selected) return <Navigate to="/" replace />;
  return <Outlet />;
}
