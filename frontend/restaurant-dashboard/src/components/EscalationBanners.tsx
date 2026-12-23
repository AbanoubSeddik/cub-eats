import { Link, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useEscalation } from "../context/EscalationContext";
import { Button } from "./ui";

// Shown under the header on every dashboard tab (see EscalationContext for
// why this lives at layout level, not in QueueScreen).
//
// Colour choices (CLAUDE.md colour rules): the overdue banner is Shiny
// Yellow — overdue orders are still `placed`/pending, and yellow is that
// state's colour; urgency comes from the pulse + solid fill + bold copy,
// not from borrowing Diversity Red (reserved for refused/destructive). The
// sound-off warning is a Navy-tinted info strip: it's neither an order
// state nor a destructive action. The enable button is a secondary (Navy)
// button so it never competes with a screen's single Mobility Blue CTA.
export function EscalationBanners() {
  const { t } = useTranslation();
  const { soundState, enableSound, overdueOrders } = useEscalation();
  const { pathname } = useLocation();
  const onQueue = pathname.startsWith("/queue");

  return (
    <>
      {overdueOrders.length > 0 && (
        <div
          role="alert"
          className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-card bg-shiny-yellow px-4 py-3 text-navy animate-overdue-pulse"
        >
          <p className="font-bold">
            {t("escalation.overdueBanner", {
              count: overdueOrders.length,
              numbers: overdueOrders.map((o) => `#${o.order_number}`).join(", "),
            })}
          </p>
          {!onQueue && (
            <Link to="/queue" className="text-sm font-bold underline underline-offset-2">
              {t("escalation.goToQueue")}
            </Link>
          )}
        </div>
      )}

      {soundState !== "on" && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-card bg-navy/8 px-4 py-3 text-navy">
          <p className="text-sm font-medium">
            {soundState === "blocked" ? t("escalation.soundBlocked") : t("escalation.soundOff")}
          </p>
          <Button variant="secondary" onClick={() => void enableSound()}>
            {t("escalation.enableSound")}
          </Button>
        </div>
      )}
    </>
  );
}

/** Small header toggle so sound can be turned off again (and on) without
 *  waiting for the banner. Text, not an icon, so it's self-explanatory to
 *  staff who've never seen the dashboard. */
export function SoundToggle() {
  const { t } = useTranslation();
  const { soundState, enableSound, disableSound } = useEscalation();
  return (
    <button
      onClick={() => (soundState === "off" ? void enableSound() : disableSound())}
      className="text-sm text-navy/60"
      aria-pressed={soundState !== "off"}
    >
      {soundState === "off" ? t("escalation.soundToggleOff") : t("escalation.soundToggleOn")}
    </button>
  );
}
