import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";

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
      navigate("/queue", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? "That dashboard link isn't valid. Check it and try again." : "Couldn't reach the server. Try again.");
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
    <div className="min-h-screen flex items-center justify-center bg-neutral-50 px-4">
      <div className="w-full max-w-sm">
        <h1 className="text-2xl font-extrabold text-center text-brand mb-1">CUB Eats</h1>
        <p className="text-center text-neutral-500 text-sm mb-6">Restaurant dashboard</p>

        <div className="rounded-xl border border-neutral-200 bg-white p-5">
          <label className="block text-sm font-semibold text-neutral-500 mb-2">Dashboard link/token</label>
          <input
            type="text"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="Paste your dashboard token"
            className="w-full rounded-lg border border-neutral-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
          />
          {error && <p className="text-sm text-red-600 mt-2">{error}</p>}
          <button
            onClick={() => attemptLogin(token.trim())}
            disabled={loading || !token.trim()}
            className="w-full mt-3 py-3 rounded-full bg-brand text-white font-semibold disabled:opacity-60"
          >
            {loading ? "Checking…" : "Open dashboard"}
          </button>
        </div>
      </div>
    </div>
  );
}
