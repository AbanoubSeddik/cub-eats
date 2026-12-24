import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { RequireAuth } from "./components/RequireAuth";
import { LoginScreen } from "./screens/LoginScreen";
import { LocationPickerScreen } from "./screens/LocationPickerScreen";
import { RestaurantsScreen } from "./screens/RestaurantsScreen";
import { RestaurantMenuScreen } from "./screens/RestaurantMenuScreen";
import { CartScreen } from "./screens/CartScreen";
import { CheckoutScreen } from "./screens/CheckoutScreen";
import { OrderConfirmedScreen } from "./screens/OrderConfirmedScreen";
import { OrderStatusScreen } from "./screens/OrderStatusScreen";
import { OrderHistoryScreen } from "./screens/OrderHistoryScreen";
import { ProfileScreen } from "./screens/ProfileScreen";
import { SettingsScreen } from "./screens/SettingsScreen";
import { RestaurantLinkScreen } from "./screens/RestaurantLinkScreen";
import { StatsScreen } from "./screens/StatsScreen";
import { GroupScreen } from "./screens/GroupScreen";
import { DesignSystemDemo } from "./dev/DesignSystemDemo";
import { DevCrashProbe } from "./lib/devCrash";

function App() {
  return (
    <>
    <DevCrashProbe scope="app" />
    <Routes>
      {/* Slice A: isolated review of the design-foundations primitives.
          Standalone on purpose — no Layout, no app state dependency — so
          it can be reviewed without touching the real flow below. */}
      <Route path="/design-system" element={<DesignSystemDemo />} />

      {/* Auth is the first gate on the whole app now — nothing below,
          including restaurant browsing, is reachable while logged out. */}
      <Route path="/login" element={<LoginScreen />} />

      <Route element={<RequireAuth />}>
        <Route element={<Layout />}>
          <Route path="/" element={<Navigate to="/restaurants" replace />} />

          {/* Restaurant discovery is the new post-login home — no drop-off
              prerequisite to browse (the old RequireLocation gate is gone).
              Drop-off is chosen later, once there's actually a cart to
              deliver. */}
          <Route path="/restaurants" element={<RestaurantsScreen />} />
          <Route path="/restaurants/:id" element={<RestaurantMenuScreen />} />
          <Route path="/cart" element={<CartScreen />} />

          {/* Relocated from "/" — now a dedicated step between cart and
              checkout instead of the app's entry point. */}
          <Route path="/drop-off" element={<LocationPickerScreen />} />

          <Route path="/checkout" element={<CheckoutScreen />} />
          <Route path="/history" element={<OrderHistoryScreen />} />
          <Route path="/profile" element={<ProfileScreen />} />
          <Route path="/settings" element={<SettingsScreen />} />
          <Route path="/stats" element={<StatsScreen />} />

          {/* A restaurant's public "Order on CUB Eats" share link (posted in
              its WhatsApp group). Inside RequireAuth on purpose: logged-out
              visitors go through OTP and come back to this same URL. */}
          <Route path="/r/:slug" element={<RestaurantLinkScreen />} />
          <Route path="/orders/:id/confirmed" element={<OrderConfirmedScreen />} />
          <Route path="/orders/:id" element={<OrderStatusScreen />} />

          {/* Group orders (shared cart). /g/:code is the share link — under
              RequireAuth, so a logged-out friend goes through OTP login
              and is returned here afterwards (LoginScreen's `from`). */}
          <Route path="/g/:code" element={<GroupScreen />} />
          <Route path="/g/:code/checkout" element={<CheckoutScreen />} />
        </Route>
      </Route>
    </Routes>
    </>
  );
}

export default App;
