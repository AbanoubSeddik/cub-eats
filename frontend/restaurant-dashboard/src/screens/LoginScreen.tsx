import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Button, Card, Input } from "../components/ui";
import { captureMagicTokenFromHash, extractToken, stashMagicToken, takeMagicToken } from "../lib/magicLink";

/** Backward-compatible `/login/<token>` links (already sent to restaurants):
 * moves the token into memory and immediately replaces the history entry
 * with plain `/login`, so the token doesn't stay in the address bar or the
 * back stack. LoginScreen then logs in with it. */
export function LegacyTokenLogin() {
  const { token } = useParams<{ token: string }>();
  const navigate = useNavigate();
  useEffect(() => {
    if (token) stashMagicToken(token);
    navigate("/login", { replace: true });
  }, [token, navigate]);
  return null;
}

export function LoginScreen() {
  const { login, logoutReason, clearLogoutReason } = useAuth();
  const navigate = useNavigate();
  const { t } = useTranslation();

  // Never prefilled with a token — the link's token stays in memory only.
  const [token, setToken] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Shown when we got here because the link was regenerated/revoked
  // (API 401 / WS 4401 → AuthContext logout).
  const [revokedNotice] = useState(logoutReason === "revoked");

  useEffect(() => {
    if (logoutReason) clearLogoutReason();
  }, [logoutReason, clearLogoutReason]);

  const attemptLogin = async (candidateToken: string) => {
    setError(null);
    setLoading(true);
    try {
      // Silent: a bad candidate must never trigger AuthContext's 401 logout.
      const me = await api.whoAmISilent(candidateToken);
      login(candidateToken, me.name);
      navigate("/queue", { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.status === 401 || err.status === 403 ? t("login.linkNoLongerValid") : t("login.invalidToken"));
      } else {
        setError(t("login.serverError"));
      }
    } finally {
      setLoading(false);
    }
  };

  // Magic-link entry: `/login#t=<token>` (or a legacy `/login/<token>`,
  // already rewritten by LegacyTokenLogin). The fragment is read and the
  // URL rewritten to plain `/login` (history.replaceState) before the
  // login request goes out. takeMagicToken() is one-shot, so StrictMode's
  // double effect doesn't log in twice.
  useEffect(() => {
    const consume = () => {
      captureMagicTokenFromHash();
      const magic = takeMagicToken();
      if (!magic) return;
      // Keep the router's in-memory location in step with the scrubbed URL.
      navigate("/login", { replace: true });
      attemptLogin(magic);
    };
    consume();
    // A new link pasted into a tab already sitting on /login only changes the hash.
    window.addEventListener("hashchange", consume);
    return () => window.removeEventListener("hashchange", consume);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="min-h-screen flex items-center justify-center bg-light-grey px-4">
      {/* max-w-[24rem], not max-w-sm: Tailwind v4's named max-w-* scale
          resolves through the same --spacing-* theme namespace our custom
          xs/sm/md/lg/xl tokens use, so max-w-sm silently picked up our
          --spacing-sm (1rem) instead of Tailwind's own 24rem. Arbitrary
          value sidesteps the shadowed theme key entirely. */}
      <div className="w-full max-w-[24rem]">
        <h1 className="text-title text-navy text-center mb-1">{t("login.title")}</h1>
        <p className="text-center text-body text-navy/60 mb-6">{t("login.subtitle")}</p>

        {revokedNotice && !error && (
          <p className="text-sm text-diversity-red text-center mb-3">{t("login.linkNoLongerValid")}</p>
        )}

        <Card>
          <label className="block text-label text-navy/50 mb-2">{t("login.tokenLabel")}</label>
          <Input
            type="text"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder={t("login.tokenPlaceholder")}
          />
          {error && <p className="text-sm text-diversity-red mt-2">{error}</p>}
          <div className="mt-3">
            <Button variant="primary" fullWidth onClick={() => attemptLogin(extractToken(token))} disabled={loading || !token.trim()}>
              {loading ? t("login.checking") : t("login.openDashboard")}
            </Button>
          </div>
        </Card>
      </div>
    </div>
  );
}
