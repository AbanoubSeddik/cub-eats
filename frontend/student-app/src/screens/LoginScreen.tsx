import { useEffect } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { OtpLogin } from "../components/OtpLogin";

interface LocationState {
  from?: { pathname: string; search: string };
}

// The app's front door: phone + OTP is the first thing anyone sees,
// before restaurants, cart, or anything else (see CLAUDE.md's Login ->
// Restaurant -> Drop off -> Checkout flow). Standalone screen, not inside
// <Layout> — there's no cart/history/drop-off context to show in a header
// before the student is even signed in.
export function LoginScreen() {
  const { auth } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    if (!auth) return;
    // Return to whatever route RequireAuth bounced the student from (e.g.
    // a shared order-tracking link opened while logged out), falling back
    // to the new post-login home.
    const from = (location.state as LocationState | null)?.from;
    navigate(from ? `${from.pathname}${from.search}` : "/restaurants", { replace: true });
  }, [auth, navigate, location.state]);

  if (auth) return null;

  return (
    <div className="min-h-screen flex items-center justify-center bg-light-grey px-page">
      <div className="w-full max-w-[24rem]">
        <h1 className="text-title text-navy text-center mb-1">CUB Eats</h1>
        <p className="text-center text-body text-navy/60 mb-6">Log in with your phone number to get started.</p>
        <OtpLogin />
      </div>
    </div>
  );
}
