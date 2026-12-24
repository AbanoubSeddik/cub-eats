import { Navigate, Route, Routes } from "react-router-dom";
import { RequireAuth } from "./components/RequireAuth";
import { DashboardLayout } from "./components/DashboardLayout";
import { LegacyTokenLogin, LoginScreen } from "./screens/LoginScreen";
import { QueueScreen } from "./screens/QueueScreen";
import { ManageScreen } from "./screens/ManageScreen";
import { AnalyticsScreen } from "./screens/AnalyticsScreen";
import { HistoryScreen } from "./screens/HistoryScreen";
import { ReportScreen } from "./screens/ReportScreen";
import { JoinScreen } from "./screens/JoinScreen";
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
      {/* Legacy magic links; the token is moved out of the URL immediately. */}
      <Route path="/login/:token" element={<LegacyTokenLogin />} />
      {/* Self-service onboarding wizard (invite link /join#i=<token>, or resume while logged in). */}
      <Route path="/join" element={<JoinScreen />} />

      <Route element={<RequireAuth />}>
        <Route element={<DashboardLayout />}>
          <Route path="/queue" element={<QueueScreen />} />
          <Route path="/manage" element={<ManageScreen />} />
          <Route path="/analytics" element={<AnalyticsScreen />} />
          <Route path="/history" element={<HistoryScreen />} />
          <Route path="/report" element={<ReportScreen />} />
        </Route>
      </Route>
    </Routes>
  );
}

export default App;
