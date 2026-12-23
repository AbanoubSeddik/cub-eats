// Menu import from photo/PDF (Manage tab) — API calls, types and the
// client-side pre-checks. The server re-checks everything (file types,
// sizes, PDF pages, prices); these only give instant feedback. Kept in
// its own module rather than lib/api.ts because its error bodies carry a
// machine `code` (localized here, never shown raw) and per-row errors.
import type { MenuItem } from "./types";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

export interface MenuImportConfig {
  enabled: boolean;
  max_images: number;
  max_image_mb: number;
  max_pdf_mb: number;
  max_pdf_pages: number;
  daily_limit: number;
  imports_left_today: number;
  active_job_id: number | null;
}

export type Confidence = "high" | "medium" | "low";

export interface DraftItem {
  name: string;
  price: string | null;
  description: string | null;
  category: string | null;
  options: string | null;
  confidence: Confidence;
  flags: string[];
  duplicate_of: { id: number; name: string } | null;
}

export type JobStatus = "processing" | "ready" | "failed" | "confirmed" | "discarded";

export interface MenuImportJob {
  id: number;
  status: JobStatus;
  error_code: string;
  source_kind: "images" | "pdf";
  file_count: number;
  page_count: number;
  created_at: string;
  finished_at: string | null;
  created_items_count: number;
  items: DraftItem[] | null;
  truncated: boolean;
}

export interface RowError {
  index: number;
  errors: Record<string, string[]>;
}

export class MenuImportError extends Error {
  status: number;
  code: string;
  rows: RowError[];

  constructor(status: number, code: string, rows: RowError[] = []) {
    super(code);
    this.status = status;
    this.code = code;
    this.rows = rows;
  }
}

async function call<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const isFormData = init?.body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        ...(isFormData ? {} : { "Content-Type": "application/json" }),
        Authorization: `Bearer ${token}`,
      },
    });
  } catch {
    throw new MenuImportError(0, "network");
  }
  if (!response.ok) {
    let code = response.status === 429 ? "throttled" : "unknown";
    let rows: RowError[] = [];
    try {
      const body = await response.json();
      if (typeof body.code === "string") code = body.code;
      if (Array.isArray(body.rows)) rows = body.rows;
    } catch {
      // no JSON body
    }
    throw new MenuImportError(response.status, code, rows);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const menuImportApi = {
  config: (token: string) => call<MenuImportConfig>(token, "/api/dashboard/menu-import/config/"),
  start: (token: string, files: File[]) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    return call<MenuImportJob>(token, "/api/dashboard/menu-import/", { method: "POST", body: form });
  },
  get: (token: string, id: number) => call<MenuImportJob>(token, `/api/dashboard/menu-import/${id}/`),
  discard: (token: string, id: number) => call<void>(token, `/api/dashboard/menu-import/${id}/`, { method: "DELETE" }),
  confirm: (token: string, id: number, items: { name: string; price: string }[], makeAvailable: boolean) =>
    call<{ created: MenuItem[] }>(token, `/api/dashboard/menu-import/${id}/confirm/`, {
      method: "POST",
      body: JSON.stringify({ items, make_available: makeAvailable }),
    }),
};

const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"];
const MB = 1024 * 1024;

/** Returns an upload error code (same codes the server uses) or null. */
export function precheckFiles(files: File[], config: MenuImportConfig): string | null {
  if (files.length === 0) return "no_files";
  const pdfs = files.filter((f) => f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf"));
  if (pdfs.length > 0) {
    if (files.length !== 1) return "pdf_must_be_alone";
    if (files[0].size > config.max_pdf_mb * MB) return "file_too_large";
    return null;
  }
  if (files.length > config.max_images) return "too_many_files";
  for (const file of files) {
    if (!IMAGE_TYPES.includes(file.type)) return "unsupported_type";
    if (file.size > config.max_image_mb * MB) return "file_too_large";
  }
  return null;
}

/** Mirrors normalize_name() in backend/apps/restaurants/menu_import/service.py
 * — casefold, strip accents (ß -> ss), punctuation -> space, collapse. */
export function normalizeName(name: string): string {
  return name
    .toLowerCase()
    .replace(/ß/g, "ss")
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .replace(/[^\p{L}\p{N}\s]/gu, " ")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/** Client-side mirror of the server's price parsing, for live row checks
 * only (the server's DashboardMenuItemWriteSerializer is authoritative). */
export function normalizePriceInput(raw: string): string | null {
  const cleaned = raw.replace(/[€\s]|EUR/gi, "").replace(",", ".");
  if (!/^\d{1,4}(\.\d{1,2})?$/.test(cleaned)) return null;
  const value = Number(cleaned);
  if (!(value > 0)) return null;
  return value.toFixed(2);
}
