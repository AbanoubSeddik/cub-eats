import { Navigate, Route, Routes } from "react-router-dom";
import { RequireAuth } from "./components/RequireAuth";
import { LoginScreen } from "./screens/LoginScreen";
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
      <Route path="/login/:token" element={<LoginScreen />} />

      <Route element={<RequireAuth />}>
        <Route path="/orders" element={<OrdersScreen />} />
      </Route>
    </Routes>
  );
}

export default App;
