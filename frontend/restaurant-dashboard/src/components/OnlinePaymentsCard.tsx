import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import type { OnlinePaymentsStatus } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { Button, Card } from "./ui";

// "Online payments" (Manage tab): Stripe Connect Express onboarding for this
// restaurant, so students can choose "Pay now" for the whole order (see
// CLAUDE.md's "Online payment (Stripe Connect)"). The food money settles in
// the restaurant's own Stripe account and is paid out to its bank
// automatically; CUB Eats never holds it. Everything runs on the
// restaurant's own token, with no account id in any request.
//
// Stripe sends staff back to /manage?stripe=return (finished, or left
// early) or ?stripe=refresh (the one-time link expired or was reused). On
// return we re-read the status from Stripe, because the account.updated
// webhook can arrive a moment later. On refresh we fetch a new link and go
// straight back. Either way the query param is then removed, so a reload
// doesn't repeat it.
export function OnlinePaymentsCard() {
  const { auth } = useAuth();
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const [status, setStatus] = useState<OnlinePaymentsStatus | null>(null);
  const [busy, setBusy] = useState<null | "setup" | "refresh" | "dashboard">(null);
  const [error, setError] = useState<string | null>(null);
  // Under StrictMode's dev double-mount, the return/refresh handling must
  // not run twice: a second onboarding-link request would just waste a
  // link.
  const handledParam = useRef(false);

  const token = auth?.token;
  const fail = useCallback((err: unknown) => setError(err instanceof ApiError ? err.detail : t("onlinePayments.actionError")), [t]);

  const startSetup = useCallback(async () => {
    if (!token) return;
    setError(null);
    setBusy("setup");
    try {
      const { url } = await api.createOnboardingLink(token);
      window.location.assign(url);
    } catch (err) {
      fail(err);
      setBusy(null);
    }
  }, [token, fail]);

  const refresh = useCallback(async () => {
    if (!token) return;
    setError(null);
    setBusy("refresh");
    try {
      setStatus(await api.refreshOnlinePayments(token));
    } catch (err) {
      fail(err);
    } finally {
      setBusy(null);
    }
  }, [token, fail]);

  useEffect(() => {
    if (!token) return;
    const param = new URLSearchParams(location.search).get("stripe");
    if (param && !handledParam.current) {
      handledParam.current = true;
      navigate(location.pathname, { replace: true });
      if (param === "refresh") {
        void startSetup();
        return;
      }
      if (param === "return") {
        void refresh();
        return;
      }
    }
    api
      .getOnlinePayments(token)
      .then(setStatus)
      .catch(() => setError(t("onlinePayments.loadError")));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- run once per mount/token; the param is handled only once
  }, [token]);

  const openDashboard = async () => {
    if (!token) return;
    setError(null);
    setBusy("dashboard");
    // Open the tab synchronously, inside the click, so popup blockers allow
    // it. Navigate it once the one-time login link arrives.
    const tab = window.open("about:blank", "_blank");
    try {
      const { url } = await api.createStripeLoginLink(token);
      if (tab) tab.location.href = url;
      else window.location.assign(url);
    } catch (err) {
      tab?.close();
      fail(err);
    } finally {
      setBusy(null);
    }
  };

  const enabled = status?.charges_enabled ?? false;

  return (
    <Card>
      <h2 className="text-label text-navy/50 mb-1">{t("onlinePayments.title")}</h2>
      <p className="text-sm text-navy/60 mb-3">{t("onlinePayments.intro")}</p>

      {error && (
        <p role="alert" className="text-sm text-diversity-red mb-3">
          {error}
        </p>
      )}

      {busy === "setup" && <p className="text-sm text-navy/60 mb-3">{t("onlinePayments.redirecting")}</p>}

      {status && !status.connected && (
        <Button variant="primary" onClick={startSetup} disabled={busy !== null}>
          {t("onlinePayments.setUp")}
        </Button>
      )}

      {status && status.connected && (
        <>
          <dl className="text-sm mb-3 space-y-1 max-w-[24rem]">
            <StatusRow label={t("onlinePayments.payments")} ok={status.charges_enabled} t={t} />
            <StatusRow label={t("onlinePayments.payouts")} ok={status.payouts_enabled} t={t} />
          </dl>
          {enabled ? (
            <p className="text-sm text-navy/60 mb-3">{t("onlinePayments.enabledNote")}</p>
          ) : (
            <p className="text-sm font-medium text-navy mb-3">{t("onlinePayments.incomplete")}</p>
          )}
          <div className="flex flex-wrap gap-2">
            {!enabled && (
              <Button variant="primary" onClick={startSetup} disabled={busy !== null}>
                {t("onlinePayments.continueSetup")}
              </Button>
            )}
            {!enabled && (
              <Button variant="secondary" onClick={refresh} disabled={busy !== null}>
                {t("onlinePayments.refresh")}
              </Button>
            )}
            {status.details_submitted && (
              <Button variant="secondary" onClick={openDashboard} disabled={busy !== null}>
                {t("onlinePayments.openDashboard")}
              </Button>
            )}
          </div>
        </>
      )}
    </Card>
  );
}

function StatusRow({ label, ok, t }: { label: string; ok: boolean; t: (key: string) => string }) {
  // Plain Navy text, no semantic colour: "Enabled" is not an order state,
  // so green would be wrong (CLAUDE.md colour rules).
  return (
    <div className="flex justify-between gap-4">
      <dt className="text-navy/60">{label}</dt>
      <dd className={ok ? "font-semibold text-navy" : "text-navy/50"} data-ok={ok}>
        {ok ? t("onlinePayments.enabled") : t("onlinePayments.pending")}
      </dd>
    </div>
  );
}
