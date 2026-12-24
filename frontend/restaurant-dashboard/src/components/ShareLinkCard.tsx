import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { WhoAmI } from "../lib/types";
import { Button, Card } from "./ui";

// "Share your ordering link" — the restaurant's public /r/<slug> link into
// the student app, for posting in the WhatsApp groups orders currently
// arrive through (see CLAUDE.md's "Restaurant share link"). Self-contained
// (fetches /api/dashboard/me/ itself) so ManageScreen only gains one line.
// The URL comes from the backend (settings.STUDENT_APP_BASE_URL), never
// built here, so a deployed dashboard can't hand out localhost links.
//
// Colour: "Share on WhatsApp" is this card's primary action → Mobility
// Blue, NOT WhatsApp's brand green — green is reserved for order states
// (CLAUDE.md colour rules) and a green button would read as "confirmed".
export function ShareLinkCard({ token }: { token: string }) {
  const { t } = useTranslation();
  const [me, setMe] = useState<WhoAmI | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    api
      .whoAmI(token)
      .then(setMe)
      .catch((err) => setError(err instanceof ApiError ? err.detail : t("shareLink.loadError")));
  }, [token, t]);

  // Same clipboard-with-visible-fallback pattern as DriverRow's token copy:
  // the link is already on screen, so a denied permission just means
  // copying it by hand.
  const copy = async () => {
    if (!me) return;
    try {
      await navigator.clipboard.writeText(me.share_url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // clipboard permission denied — link is visible below
    }
  };

  // Prefilled in the dashboard's *current* language — staff post to their
  // own group in the language they work in. wa.me/?text= (no phone number)
  // opens WhatsApp's chat picker, so staff choose the group themselves.
  const whatsAppHref = me
    ? `https://wa.me/?text=${encodeURIComponent(t("shareLink.message", { name: me.name, url: me.share_url }))}`
    : undefined;

  return (
    <Card>
      <h2 className="text-label text-navy/50 mb-1">{t("shareLink.title")}</h2>
      <p className="text-sm text-navy/60 mb-3">{t("shareLink.hint")}</p>

      {error && <p className="text-sm text-diversity-red">{error}</p>}

      {me && (
        <>
          {/* A URL is always left-to-right, even inside the Arabic (RTL)
              layout — dir="ltr" keeps "https://…/r/slug" from being
              bidi-scrambled, while the surrounding card still mirrors. */}
          <p className="text-xs text-navy/40 mb-1">{t("shareLink.linkLabel")}</p>
          <div className="rounded-input bg-navy/5 px-3 py-2 mb-3">
            <code dir="ltr" className="block text-sm text-navy break-all text-start">
              {me.share_url}
            </code>
          </div>
          <div className="flex flex-wrap gap-2">
            <a
              href={whatsAppHref}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center justify-center gap-2 rounded-full font-semibold transition-colors duration-150 px-6 py-3.5 text-base bg-mobility-blue text-white hover:opacity-90"
            >
              {t("shareLink.shareWhatsApp")}
            </a>
            <Button variant="secondary" onClick={copy}>
              {copied ? t("shareLink.copied") : t("shareLink.copy")}
            </Button>
          </div>
        </>
      )}
    </Card>
  );
}
