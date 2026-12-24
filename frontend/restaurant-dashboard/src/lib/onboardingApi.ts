// Self-service onboarding API (apps/onboarding). Separate from lib/api.ts so
// the shared client stays untouched by this feature; same base URL rule.
// Unlike api.ts's request(), errors keep the whole JSON body so the join
// form can show per-field messages.

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

export class OnboardingApiError extends Error {
  status: number;
  body: Record<string, unknown>;
  constructor(status: number, body: Record<string, unknown>) {
    super(typeof body.detail === "string" ? body.detail : `HTTP ${status}`);
    this.status = status;
    this.body = body;
  }
  /** Unknown/expired/used/revoked invite — the server never says which. */
  get inviteInvalid() {
    return this.body.code === "invite_invalid";
  }
  /** First message for a form field, if the server rejected it. */
  field(name: string): string | null {
    const value = this.body[name];
    if (Array.isArray(value) && value.length) return String(value[0]);
    if (typeof value === "string") return value;
    return null;
  }
}

async function call<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  const isFormData = init.body instanceof FormData;
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      ...(isFormData ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  if (!response.ok) {
    let body: Record<string, unknown> = {};
    try {
      body = await response.json();
    } catch {
      // no JSON body
    }
    throw new OnboardingApiError(response.status, body);
  }
  return (await response.json()) as T;
}

export interface RestaurantSummary {
  id: number;
  name: string;
  slug: string;
  description: string;
  is_active: boolean;
  image_url: string | null;
  alert_phone: string;
}

export interface RedeemResult {
  token: string;
  login_url: string;
  share_url: string;
  restaurant: RestaurantSummary;
}

export interface OnboardingState {
  created_via_invite: boolean;
  wizard_completed_at: string | null;
  listed_at: string | null;
  restaurant: RestaurantSummary;
  progress: {
    has_menu: boolean;
    has_photo: boolean;
    has_alert_phone: boolean;
    has_drivers: boolean;
    has_slots: boolean;
    stripe: "not_started" | "incomplete" | "enabled";
    is_open: boolean;
    listed: boolean;
  };
  features: { menu_import: boolean };
}

export interface ProfileFields {
  name: string;
  description: string;
  image?: File | null;
}

function profileForm(fields: ProfileFields & Record<string, string | boolean | File | null | undefined>): FormData {
  const form = new FormData();
  for (const [key, value] of Object.entries(fields)) {
    if (value === undefined || value === null) continue;
    form.append(key, typeof value === "boolean" ? String(value) : value);
  }
  return form;
}

export const onboardingApi = {
  // Public (no token): the invite in the body is the credential. POST so
  // it never sits in a URL.
  checkInvite: (invite: string) =>
    call<{ prefill_name: string; expires_at: string }>("/api/onboarding/invites/check/", {
      method: "POST",
      body: JSON.stringify({ invite }),
    }),
  redeemInvite: (invite: string, fields: ProfileFields & { is_active: boolean; alert_phone: string }) =>
    call<RedeemResult>("/api/onboarding/invites/redeem/", { method: "POST", body: profileForm({ invite, ...fields }) }),

  getState: (token: string) => call<OnboardingState>("/api/onboarding/me/", {}, token),
  updateProfile: (token: string, fields: ProfileFields) =>
    call<RestaurantSummary>("/api/onboarding/me/profile/", { method: "PATCH", body: profileForm({ ...fields }) }, token),
  complete: (token: string) => call<{ completed: boolean }>("/api/onboarding/me/complete/", { method: "POST" }, token),
};
