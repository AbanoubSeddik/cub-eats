import { Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { RequireLocation } from "./components/RequireLocation";
import { LocationPickerScreen } from "./screens/LocationPickerScreen";
import { RestaurantsScreen } from "./screens/RestaurantsScreen";
import { RestaurantMenuScreen } from "./screens/RestaurantMenuScreen";
import { CartScreen } from "./screens/CartScreen";
import { CheckoutScreen } from "./screens/CheckoutScreen";
import { OrderStatusScreen } from "./screens/OrderStatusScreen";

function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<LocationPickerScreen />} />

        <Route element={<RequireLocation />}>
          <Route path="/restaurants" element={<RestaurantsScreen />} />
          <Route path="/restaurants/:id" element={<RestaurantMenuScreen />} />
          <Route path="/cart" element={<CartScreen />} />
          <Route path="/checkout" element={<CheckoutScreen />} />
          <Route path="/orders/:id" element={<OrderStatusScreen />} />
        </Route>
      </Route>
    </Routes>
  );
}

export default App;
