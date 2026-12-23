import { api, WS_BASE_URL } from "./api";

// Close code the backend uses once a socket was accepted but the driver's
// credentials were revoked (link regenerated, deactivated, deleted).
export const WS_CLOSE_REVOKED = 4401;
// No longer allowed for this resource — stop reconnecting.
export const WS_CLOSE_FORBIDDEN = 4004;

/** Fetch a fresh single-use ticket and build the driver socket URL. Throws
 * ApiError on failure (401 = token revoked; the global unauthorized handler
 * in lib/api.ts has already logged the driver out by the time this throws). */
export async function ticketedDriverSocketUrl(token: string): Promise<string> {
  const { ticket } = await api.wsTicket(token);
  return `${WS_BASE_URL}/ws/driver/?ticket=${encodeURIComponent(ticket)}`;
}
