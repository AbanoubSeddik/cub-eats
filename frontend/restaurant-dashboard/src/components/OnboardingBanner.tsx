import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useAuth } from "../context/AuthContext";
import { onboardingApi, type OnboardingState } from "../lib/onboardingApi";

// Shown on every dashboard tab for restaurants created through a
// self-service invite (apps/onboarding): "finish setting up" until the join
// wizard reached Done, and "students can't see you yet" until the
// restaurant has gone live (open + ≥1 available menu item). Renders nothing
// for founder-created restaurants. Self-contained so DashboardLayout only
// gains one line. Re-checked on every tab change (cheap GET).
//
// Colour: a Navy-tinted strip with a plain link — informational, not an
// order state (yellow/green/red stay reserved) and not the tab's CTA.
export function OnboardingBanner() {
  const { t } = useTranslation();
  const { auth } = useAuth();
  const { pathname } = useLocation();
  const [state, setState] = useState<OnboardingState | null>(null);

  useEffect(() => {
    if (!auth) return;
    onboardingApi.getState(auth.token).then(setState).catch(() => setState(null));
  }, [auth, pathname]);

  if (!state?.created_via_invite) return null;
  const unfinished = !state.wizard_completed_at;
  const hidden = !state.progress.listed;
  if (!unfinished && !hidden) return null;

  return (
    <div className="rounded-card bg-navy/5 border border-navy/15 px-4 py-3 mb-4 text-sm text-navy flex flex-wrap items-center gap-x-4 gap-y-1">
      <span className="font-medium">{unfinished ? t("onboarding.banner.finish") : t("onboarding.banner.hidden")}</span>
      {unfinished && hidden && <span className="text-navy/70">{t("onboarding.banner.hidden")}</span>}
      {unfinished && (
        <Link to="/join" className="font-semibold underline">
          {t("onboarding.banner.continue")}
        </Link>
      )}
    </div>
  );
}
