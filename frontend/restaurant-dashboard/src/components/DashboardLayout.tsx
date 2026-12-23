import { NavLink, Outlet } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useAuth } from "../context/AuthContext";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { EscalationProvider } from "../context/EscalationContext";
import { EscalationBanners, SoundToggle } from "./EscalationBanners";
import { OnboardingBanner } from "./OnboardingBanner";

// Shared shell for every dashboard screen — restaurant name, the
// Queue/Manage/Analytics/History/Report tab switcher, and Log out. The per-screen WS "Live" status
// dot moved out of this header and into QueueScreen's own content (it's
// Queue-specific state; a shared layout has no business owning it), and
// the open/closed toggle that used to live here relocated into
// ManageScreen — see CLAUDE.md's Restaurant dashboard section for the
// reasoning. The language switcher lives here too — it's the one control
// every screen in the dashboard should be able to reach.
export function DashboardLayout() {
  const { auth, logout } = useAuth();
  const { t } = useTranslation();

  // EscalationProvider wraps every tab (not just Queue) so a missed order
  // alarms wherever staff happen to be — see EscalationContext.
  return (
    <EscalationProvider>
    <div className="min-h-screen bg-light-grey print:bg-white print:min-h-0">
      {/* print:hidden — the Report tab prints just its own report, not the
          app chrome (see ReportScreen). Harmless for every other tab. */}
      <header className="sticky top-0 z-10 bg-white border-b border-navy/10 print:hidden">
        <div className="mx-auto max-w-5xl flex items-center justify-between px-4 py-3">
          <h1 className="text-title text-navy">{auth?.restaurantName ?? "CUB Eats"}</h1>

          <div className="flex items-center gap-3">
            <nav className="flex items-center gap-1 bg-light-grey rounded-full p-1">
              <TabLink to="/queue" label={t("layout.tabs.queue")} />
              <TabLink to="/manage" label={t("layout.tabs.manage")} />
              <TabLink to="/analytics" label={t("layout.tabs.analytics")} />
              <TabLink to="/history" label={t("layout.tabs.history")} />
              <TabLink to="/report" label={t("layout.tabs.report")} />
            </nav>
            <SoundToggle />
            <LanguageSwitcher />
            <button onClick={logout} className="text-sm text-navy/60">
              {t("layout.logOut")}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-4 print:max-w-none print:p-0">
        <div className="print:hidden"><EscalationBanners /></div>
        <div className="print:hidden"><OnboardingBanner /></div>
        <Outlet />
      </main>
    </div>
    </EscalationProvider>
  );
}

function TabLink({ to, label }: { to: string; label: string }) {
  return (
    <NavLink
      to={to}
      className={({ isActive }) =>
        `px-4 py-1.5 rounded-full text-sm font-medium transition-colors duration-150 ${
          isActive ? "bg-white text-navy shadow-card" : "text-navy/50 hover:text-navy"
        }`
      }
    >
      {label}
    </NavLink>
  );
}
