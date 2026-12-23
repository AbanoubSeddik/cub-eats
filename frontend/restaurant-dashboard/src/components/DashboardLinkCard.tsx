import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Button, Card } from "./ui";
import { OneTimeLinkCard } from "./OneTimeLinkCard";

// "Dashboard link": the restaurant's own login link is effectively its
// password, so this card lets staff rotate it (e.g. a former employee still
// has it). POST /api/dashboard/regenerate-link/ makes the old token invalid
// everywhere at once, and every other tab/device gets logged out (WS 4401).
//
// This tab stays logged in. AuthContext.rotateToken swaps the new token
// in, and AuthContext.handleUnauthorized ignores the 401s/4401s this tab's
// own old-token sockets get. The comment above AuthProvider has the details.
// The new link is shown once and kept only in this component's state.
export function DashboardLinkCard() {
  const { t } = useTranslation();
  const { rotateToken } = useAuth();
  const [confirming, setConfirming] = useState(false);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newLink, setNewLink] = useState<string | null>(null);

  const regenerate = async () => {
    setWorking(true);
    setError(null);
    try {
      const result = await rotateToken((current) => api.regenerateDashboardLink(current));
      setNewLink(result.login_url);
      setConfirming(false);
    } catch (err) {
      setError(err instanceof ApiError && err.status !== 401 ? err.detail : t("dashboardLink.error"));
    } finally {
      setWorking(false);
    }
  };

  return (
    <Card>
      <h2 className="text-label text-navy/50 mb-1">{t("dashboardLink.title")}</h2>
      <p className="text-sm text-navy/60 mb-3">{t("dashboardLink.hint")}</p>

      {newLink && <OneTimeLinkCard label={t("dashboardLink.newLinkLabel")} url={newLink} onDone={() => setNewLink(null)} />}

      {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}

      {confirming ? (
        <div>
          <p className="text-sm font-medium text-navy mb-3">{t("dashboardLink.confirm")}</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => setConfirming(false)} disabled={working}>
              {t("common.cancel")}
            </Button>
            <Button variant="danger" onClick={regenerate} disabled={working}>
              {working ? t("dashboardLink.generating") : t("dashboardLink.confirmButton")}
            </Button>
          </div>
        </div>
      ) : (
        !newLink && (
          <Button variant="secondary" onClick={() => setConfirming(true)}>
            {t("dashboardLink.generate")}
          </Button>
        )
      )}
    </Card>
  );
}
