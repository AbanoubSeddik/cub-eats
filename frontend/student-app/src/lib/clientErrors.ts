// Client-side error plumbing shared by the error boundaries and the global
// window handlers. Deliberately no external error-reporting service yet —
// reportClientError() is the single seam to wire one into later.

export type ClientErrorSource = "boundary" | "payment-boundary" | "window.onerror" | "unhandledrejection" | "vite:preloadError";

export function reportClientError(error: unknown, source: ClientErrorSource, extra?: Record<string, unknown>): void {
  // TODO: forward to a real error-reporting backend (e.g. a small
  // POST /api/client-errors/ or a hosted service) once one is chosen.
  // Keep the payload free of tokens/phone numbers when that happens.
  if (import.meta.env.DEV) {
    console.error(`[client-error:${source}]`, error, extra ?? "");
  }
}

// Stale-deploy / offline signature: a lazily imported chunk whose hashed
// filename no longer exists (or can't be fetched). Messages differ per
// browser engine, so match on the known variants.
export function isChunkLoadError(error: unknown): boolean {
  if (!(error instanceof Error)) return false;
  return (
    error.name === "ChunkLoadError" ||
    /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|Unable to preload CSS/i.test(error.message)
  );
}

let installed = false;

// Log-only: these handlers never swallow the error or change behaviour.
export function installGlobalErrorHandlers(): void {
  if (installed) return;
  installed = true;
  window.addEventListener("error", (event) => {
    reportClientError(event.error ?? event.message, "window.onerror");
  });
  window.addEventListener("unhandledrejection", (event) => {
    reportClientError(event.reason, "unhandledrejection");
  });
  // Vite fires this when a dynamic import's preload fails (typically an old
  // tab after a deploy). Not preventDefault()-ed: the import() then rejects
  // and, if it was rendering, the boundary shows its "reload" fallback.
  window.addEventListener("vite:preloadError", (event) => {
    reportClientError((event as Event & { payload?: unknown }).payload, "vite:preloadError");
  });
}
