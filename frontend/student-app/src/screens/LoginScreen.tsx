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
    <div className="min-h-screen flex flex-col bg-paper px-page pt-[max(1.5rem,env(safe-area-inset-top))] pb-[max(1.5rem,env(safe-area-inset-bottom))]">
      <div className="mx-auto w-full max-w-[24rem] flex-1 flex flex-col justify-center">
        {/* The front door: a menu-board headline over a stack of "tickets"
            — pure CSS, no imagery to load before the student can log in. */}
        <div className="relative h-40 mb-6" aria-hidden="true">
          <div className="absolute start-6 top-6 h-28 w-48 rounded-card bg-sticker rotate-[-8deg] shadow-card" />
          <div className="absolute start-16 top-3 h-28 w-48 rounded-card bg-signal rotate-[5deg] shadow-signal" />
          <div className="absolute start-10 top-8 h-28 w-52 rounded-card bg-ticket text-on-ticket shadow-lift px-4 py-3 rotate-[-1deg] animate-rise">
            <p className="text-xs text-on-ticket/60">Order</p>
            <p className="text-[1.75rem] font-black tracking-[-0.04em] leading-tight">#CUB001</p>
            <p className="mt-1 inline-flex rounded-tile bg-sticker text-on-sticker px-2 py-0.5 text-[0.6875rem] font-black uppercase tracking-[0.06em]">
              On its way
            </p>
          </div>
        </div>
        <h1 className="text-hero text-ink">
          Food from town,
          <span className="block text-ink/45">to your block.</span>
        </h1>
        <p className="mt-2 mb-6 text-body text-ink/65">Log in with your phone number to get started. No password, no app account.</p>
        <OtpLogin />
      </div>
    </div>
  );
}
