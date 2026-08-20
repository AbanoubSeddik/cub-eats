import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import { Button, Card } from "./ui";

// Deliberately NOT translated — this is a preview of the literal English
// default message the backend actually sends when the field is left blank
// (see apps/orders/views.py's send_rush_hour_alert), independent of the
// dashboard's own display language. Only the surrounding description/
// placeholder framing text is localized (see below).
const DEFAULT_MESSAGE_HINT = "we're not busy — order now for faster delivery!";

export function RushHourAlertPanel({ token, onClose }: { token: string; onClose?: () => void }) {
  const { t } = useTranslation();
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const send = async () => {
    setSending(true);
    setError(null);
    setResult(null);
    try {
      const { sent } = await api.sendRushHourAlert(token, message.trim());
      setResult(t("rushHourAlert.sentTo", { count: sent }));
      setMessage("");
    } catch (err) {
      // DRF's throttle response body ("Request was throttled. Expected
      // available in N seconds.") already reads as a clear rate-limit
      // message on its own — no custom copy needed for that case.
      setError(err instanceof ApiError ? err.detail : t("rushHourAlert.sendError"));
    } finally {
      setSending(false);
    }
  };

  return (
    <Card className="mb-4">
      <div className="flex items-center justify-between mb-2">
        <h2 className="text-title text-navy">{t("rushHourAlert.title")}</h2>
        {onClose && (
          <button onClick={onClose} className="text-sm text-navy/50 hover:text-navy">
            {t("rushHourAlert.close")}
          </button>
        )}
      </div>
      <p className="text-sm text-navy/60 mb-3">{t("rushHourAlert.description", { default: DEFAULT_MESSAGE_HINT })}</p>
      <textarea
        value={message}
        onChange={(e) => setMessage(e.target.value)}
        placeholder={t("rushHourAlert.placeholder", { default: DEFAULT_MESSAGE_HINT })}
        maxLength={200}
        rows={2}
        className="w-full rounded-input border border-navy/20 px-3 py-2 text-sm text-navy mb-3 focus:outline-none focus:border-mobility-blue"
      />
      {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}
      {result && <p className="text-sm text-healthy-green mb-3">{result}</p>}
      <Button onClick={send} disabled={sending}>
        {sending ? t("rushHourAlert.sending") : t("rushHourAlert.sendAlert")}
      </Button>
    </Card>
  );
}
