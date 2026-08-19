import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Button, Card, Input } from "../components/ui";

export function LoginScreen() {
  const { token: tokenFromUrl } = useParams<{ token?: string }>();
  const { login } = useAuth();
  const navigate = useNavigate();

  const [token, setToken] = useState(tokenFromUrl ?? "");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const attemptLogin = async (candidateToken: string) => {
    setError(null);
    setLoading(true);
    try {
      const me = await api.whoAmI(candidateToken);
      login(candidateToken, me.name);
      navigate("/orders", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? "That driver link isn't valid. Check it and try again." : "Couldn't reach the server. Try again.");
    } finally {
      setLoading(false);
    }
  };

  // Magic-link entry: /login/<token> logs in automatically — this is what
  // makes the Manage tab's copyable driver token (Driver flow Stage 2) a
  // real working link.
  useEffect(() => {
    if (tokenFromUrl) attemptLogin(tokenFromUrl);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tokenFromUrl]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-light-grey px-4">
      <div className="w-full max-w-[24rem]">
        <h1 className="text-title text-navy text-center mb-1">CUB Eats</h1>
        <p className="text-center text-body text-navy/60 mb-6">Driver</p>

        <Card>
          <label className="block text-label text-navy/50 mb-2">Driver link/token</label>
          <Input
            type="text"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="Paste your driver token"
          />
          {error && <p className="text-sm text-diversity-red mt-2">{error}</p>}
          <div className="mt-3">
            <Button fullWidth onClick={() => attemptLogin(token.trim())} disabled={loading || !token.trim()}>
              {loading ? "Checking…" : "Open"}
            </Button>
          </div>
        </Card>
      </div>
    </div>
  );
}
