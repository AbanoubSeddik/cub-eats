import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Button, Card, Input } from "../components/ui";

export function LoginScreen() {
  const { token: tokenFromUrl } = useParams<{ token?: string }>();
  const { login } = useAuth();
  const navigate = useNavigate();
  const { t } = useTranslation();

  const [token, setToken] = useState(tokenFromUrl ?? "");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const attemptLogin = async (candidateToken: string) => {
    setError(null);
    setLoading(true);
    try {
      const me = await api.whoAmI(candidateToken);
      login(candidateToken, me.name);
      navigate("/queue", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? t("login.invalidToken") : t("login.serverError"));
    } finally {
      setLoading(false);
    }
  };

  // Magic-link entry: /login/<token> logs in automatically.
  useEffect(() => {
    if (tokenFromUrl) attemptLogin(tokenFromUrl);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tokenFromUrl]);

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
            <Button variant="primary" fullWidth onClick={() => attemptLogin(token.trim())} disabled={loading || !token.trim()}>
              {loading ? t("login.checking") : t("login.openDashboard")}
            </Button>
          </div>
        </Card>
      </div>
    </div>
  );
}
