import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "./ui";

interface Props {
  label: string;
  url: string;
  /** Prefilled WhatsApp message; omit to hide the WhatsApp button. */
  whatsAppMessage?: string;
  onDone: () => void;
}

// Shows a freshly issued login link (dashboard or driver) exactly once.
// Tokens are stored hashed server-side, so this is the only time the link
// exists in the UI: it lives only in component state — never localStorage,
// never the URL — and is gone once dismissed or the page is left.
//
// Colour: WhatsApp share is Mobility Blue (the card's CTA), not WhatsApp
// green — same call as ShareLinkCard (green is reserved for order states).
export function OneTimeLinkCard({ label, url, whatsAppMessage, onDone }: Props) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);

  // Clipboard-with-visible-fallback: the link is on screen, so a denied
  // permission just means copying it by hand.
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // clipboard permission denied — link is visible below
    }
  };

  return (
    <div className="rounded-card border border-navy/15 bg-navy/5 p-3 mb-3">
      <p className="text-xs text-navy/50 mb-1">{label}</p>
      {/* URLs stay LTR even in the Arabic layout. */}
      <div className="rounded-input bg-white px-3 py-2 mb-2">
        <code dir="ltr" className="block text-sm text-navy break-all text-start select-all">
          {url}
        </code>
      </div>
      <p className="text-xs font-medium text-navy/70 mb-3">{t("oneTimeLink.shownOnce")}</p>
      <div className="flex flex-wrap gap-2">
        {whatsAppMessage && (
          <a
            href={`https://wa.me/?text=${encodeURIComponent(whatsAppMessage)}`}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center justify-center gap-2 rounded-full font-semibold transition-colors duration-150 px-6 py-3 text-base bg-mobility-blue text-white hover:opacity-90"
          >
            {t("oneTimeLink.shareWhatsApp")}
          </a>
        )}
        <Button variant="secondary" onClick={copy}>
          {copied ? t("common.copied") : t("oneTimeLink.copy")}
        </Button>
        <Button variant="secondary" onClick={onDone}>
          {t("oneTimeLink.done")}
        </Button>
      </div>
    </div>
  );
}
