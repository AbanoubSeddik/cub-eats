import { Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { RequireLocation } from "./components/RequireLocation";
import { LocationPickerScreen } from "./screens/LocationPickerScreen";
import { RestaurantsScreen } from "./screens/RestaurantsScreen";
import { RestaurantMenuScreen } from "./screens/RestaurantMenuScreen";
import { CartScreen } from "./screens/CartScreen";
import { CheckoutScreen } from "./screens/CheckoutScreen";
import { OrderConfirmedScreen } from "./screens/OrderConfirmedScreen";
import { OrderStatusScreen } from "./screens/OrderStatusScreen";
import { OrderHistoryScreen } from "./screens/OrderHistoryScreen";
import { DesignSystemDemo } from "./dev/DesignSystemDemo";

function App() {
  return (
    <Routes>
      {/* Slice A: isolated review of the design-foundations primitives.
          Standalone on purpose — no Layout, no app state dependency — so
          it can be reviewed without touching the real flow below. */}
      <Route path="/design-system" element={<DesignSystemDemo />} />

      <Route element={<Layout />}>
        <Route path="/" element={<LocationPickerScreen />} />

        <Route element={<RequireLocation />}>
          <Route path="/restaurants" element={<RestaurantsScreen />} />
          <Route path="/restaurants/:id" element={<RestaurantMenuScreen />} />
          <Route path="/cart" element={<CartScreen />} />
          <Route path="/checkout" element={<CheckoutScreen />} />
          <Route path="/history" element={<OrderHistoryScreen />} />
          <Route path="/orders/:id/confirmed" element={<OrderConfirmedScreen />} />
          <Route path="/orders/:id" element={<OrderStatusScreen />} />
        </Route>
      </Route>
    </Routes>
  );
}

export default App;
