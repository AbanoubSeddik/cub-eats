import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import { LOGOUT_REASON_KEY, useAuth } from "../context/AuthContext";
import { captureMagicTokenFromHash, extractToken, stashMagicToken, takeMagicToken } from "../lib/magicLink";
import { Button, Card, Input } from "../components/ui";

const REVOKED_MESSAGE = "This link is no longer valid — ask for a new link.";

// Backward-compatible entry for links already sent as `/login/<token>`:
// move the token into memory and immediately replace the history entry with
// plain `/login`, so the token never stays in the address bar or history.
export function LegacyTokenLogin() {
  const { token } = useParams<{ token: string }>();
  const navigate = useNavigate();
  useEffect(() => {
    if (token) stashMagicToken(token);
    navigate("/login", { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

export function LoginScreen() {
  const { login } = useAuth();
  const navigate = useNavigate();

  const [token, setToken] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice] = useState<string | null>(() =>
    sessionStorage.getItem(LOGOUT_REASON_KEY) === "revoked" ? REVOKED_MESSAGE : null,
  );

  const attemptLogin = async (candidateToken: string) => {
    setError(null);
    setLoading(true);
    try {
      const me = await api.whoAmI(candidateToken);
      login(candidateToken, me.name);
      navigate("/orders", { replace: true });
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        setError(REVOKED_MESSAGE);
      } else {
        setError(err instanceof ApiError ? "That driver link isn't valid. Check it and try again." : "Couldn't reach the server. Try again.");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    // The one-shot reason has been captured into state; clear it so a later
    // manual visit to /login doesn't show it again.
    sessionStorage.removeItem(LOGOUT_REASON_KEY);
  }, []);

  // Magic-link entry: `/login#t=<token>` (or the legacy `/login/<token>`,
  // already rewritten by LegacyTokenLogin) logs in automatically — this is
  // what makes the dashboard's shared driver link a real working link. The
  // fragment is scrubbed from the URL before the login request goes out.
  // takeMagicToken() is one-shot, so StrictMode's double effect only logs in
  // once. Also listens for hashchange: pasting a new link into a tab already
  // sitting on /login is a same-document navigation, not a reload.
  useEffect(() => {
    const consume = () => {
      captureMagicTokenFromHash();
      const magic = takeMagicToken();
      if (magic) attemptLogin(magic);
    };
    consume();
    window.addEventListener("hashchange", consume);
    return () => window.removeEventListener("hashchange", consume);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const shownError = error ?? notice;

  return (
    <div className="min-h-screen flex items-center justify-center bg-light-grey px-4">
      <div className="w-full max-w-[24rem]">
        <h1 className="text-title text-navy text-center mb-1">CUB Eats</h1>
        <p className="text-center text-body text-navy/60 mb-6">Driver</p>

        <Card>
          <label className="block text-label text-navy/50 mb-2">Driver link or token</label>
          <Input
            type="text"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="Paste the link the restaurant sent you"
          />
          {shownError && <p className="text-sm text-diversity-red mt-2">{shownError}</p>}
          <div className="mt-3">
            <Button fullWidth onClick={() => attemptLogin(extractToken(token))} disabled={loading || !token.trim()}>
              {loading ? "Checking…" : "Open"}
            </Button>
          </div>
        </Card>
      </div>
    </div>
  );
}
