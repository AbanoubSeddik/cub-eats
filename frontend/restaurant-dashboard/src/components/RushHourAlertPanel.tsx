import { useState } from "react";
import { api, ApiError } from "../lib/api";
import { Button, Card } from "./ui";

const DEFAULT_MESSAGE_HINT = "we're not busy — order now for faster delivery!";

export function RushHourAlertPanel({ token, onClose }: { token: string; onClose?: () => void }) {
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
      setResult(sent === 1 ? "Sent to 1 student." : `Sent to ${sent} students.`);
      setMessage("");
    } catch (err) {
      // DRF's throttle response body ("Request was throttled. Expected
      // available in N seconds.") already reads as a clear rate-limit
      // message on its own — no custom copy needed for that case.
      setError(err instanceof ApiError ? err.detail : "Couldn't send the alert. Try again.");
    } finally {
      setSending(false);
    }
  };

  return (
    <Card className="mb-4">
      <div className="flex items-center justify-between mb-2">
        <h2 className="text-title text-navy">Rush hour alert</h2>
        {onClose && (
          <button onClick={onClose} className="text-sm text-navy/50 hover:text-navy">
            Close
          </button>
        )}
      </div>
      <p className="text-sm text-navy/60 mb-3">
        Push a nudge to every student with notifications on — no discount, just a heads-up that you're quiet right
        now. Leave the message blank to send the default: "{DEFAULT_MESSAGE_HINT}"
      </p>
      <textarea
        value={message}
        onChange={(e) => setMessage(e.target.value)}
        placeholder={`Optional custom message — default: "${DEFAULT_MESSAGE_HINT}"`}
        maxLength={200}
        rows={2}
        className="w-full rounded-input border border-navy/20 px-3 py-2 text-sm text-navy mb-3 focus:outline-none focus:border-mobility-blue"
      />
      {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}
      {result && <p className="text-sm text-healthy-green mb-3">{result}</p>}
      <Button onClick={send} disabled={sending}>
        {sending ? "Sending…" : "Send alert"}
      </Button>
    </Card>
  );
}
