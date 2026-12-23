import { Navigate, Route, Routes } from "react-router-dom";
import { RequireAuth } from "./components/RequireAuth";
import { LegacyTokenLogin, LoginScreen } from "./screens/LoginScreen";
import { OrdersScreen } from "./screens/OrdersScreen";
import { useAuth } from "./context/AuthContext";

function Home() {
  const { auth } = useAuth();
  return <Navigate to={auth ? "/orders" : "/login"} replace />;
}

function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/login" element={<LoginScreen />} />
      {/* Legacy `/login/<token>` links (already sent out) — rewritten to
          `/login` immediately; new links use `/login#t=<token>`. */}
      <Route path="/login/:token" element={<LegacyTokenLogin />} />

      <Route element={<RequireAuth />}>
        <Route path="/orders" element={<OrdersScreen />} />
      </Route>
    </Routes>
  );
}

export default App;
