import { Navigate, Route, Routes } from "react-router-dom";
import { RequireAuth } from "./components/RequireAuth";
import { LoginScreen } from "./screens/LoginScreen";
import { QueueScreen } from "./screens/QueueScreen";
import { useAuth } from "./context/AuthContext";

function Home() {
  const { auth } = useAuth();
  return <Navigate to={auth ? "/queue" : "/login"} replace />;
}

function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/login" element={<LoginScreen />} />
      <Route path="/login/:token" element={<LoginScreen />} />

      <Route element={<RequireAuth />}>
        <Route path="/queue" element={<QueueScreen />} />
      </Route>
    </Routes>
  );
}

export default App;
