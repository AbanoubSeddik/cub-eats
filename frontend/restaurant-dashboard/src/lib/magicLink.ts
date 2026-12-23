// Dashboard magic links look like `<origin>/login#t=<token>` (fragment, so the token
// never reaches server/proxy logs or Referer headers). Legacy links
// `/login/<token>` still work. Either way the token is pulled out of the URL
// and the address bar/history entry is rewritten to plain `/login` before
// anything else happens, then held here in memory (never in history state,
// never in storage) until LoginScreen consumes it.

let pendingToken: string | null = null;

/** Read `t` from the URL fragment, if present, and scrub it from the URL. */
export function captureMagicTokenFromHash(): void {
  const t = new URLSearchParams(window.location.hash.slice(1)).get("t");
  if (t) {
    pendingToken = t;
    window.history.replaceState(null, "", "/login");
  }
}

export function stashMagicToken(token: string): void {
  pendingToken = token;
}

/** One-shot: returns the pending token (if any) and forgets it. */
export function takeMagicToken(): string | null {
  const t = pendingToken;
  pendingToken = null;
  return t;
}

/** Accepts a raw token or a whole pasted link (either format). */
export function extractToken(input: string): string {
  const value = input.trim();
  try {
    const url = new URL(value);
    const fromHash = new URLSearchParams(url.hash.slice(1)).get("t");
    if (fromHash) return fromHash;
    const legacy = url.pathname.match(/^\/login\/([^/]+)\/?$/);
    if (legacy) return decodeURIComponent(legacy[1]);
  } catch {
    // not a URL — treat as a raw token
  }
  return value;
}
