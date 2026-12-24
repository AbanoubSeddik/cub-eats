// Types for apps/feedback (ratings + "Problem with my order").

export type RatingValue = "up" | "down";

export type ProblemCategory =
  | "missing_items"
  | "wrong_item"
  | "cold_damaged"
  | "never_arrived"
  | "charged_incorrectly"
  | "other";

export type ProblemStatus = "open" | "resolved" | "rejected";

export const CATEGORY_LABELS: Record<ProblemCategory, string> = {
  missing_items: "Missing items",
  wrong_item: "Wrong item",
  cold_damaged: "Cold or damaged",
  never_arrived: "Never arrived",
  charged_incorrectly: "Charged incorrectly",
  other: "Something else",
};

export const STATUS_LABELS: Record<ProblemStatus, string> = {
  open: "We're looking into it",
  resolved: "Resolved",
  rejected: "Closed",
};

export interface MyRating {
  value: RatingValue;
  tags: string[];
  comment: string;
  created_at: string;
  editable_until: string;
}

export interface ProblemReportView {
  id: number;
  category: ProblemCategory;
  category_label: string;
  description: string;
  has_photo: boolean;
  items: { order_item_id: number; name: string; quantity: number }[];
  status: ProblemStatus;
  resolution: string;
  resolution_label: string;
  resolution_message: string;
  credits_granted: number;
  created_at: string;
  resolved_at: string | null;
}

export interface OrderFeedback {
  order_id: number;
  order_status: string;
  is_payer: boolean;
  rating: MyRating | null;
  can_rate: boolean;
  tags: Record<RatingValue, { key: string; label: string }[]>;
  report: {
    can_report: boolean;
    blocked_reason: string;
    blocked_code: string;
    allowed_categories: ProblemCategory[];
    other_member_report_open: boolean;
  };
  reports: ProblemReportView[];
  lines: { id: number; name: string; quantity: number }[];
  photo_max_bytes: number;
}

export type MyFeedbackIndex = Record<
  string,
  {
    rating: { value: RatingValue; tags: string[] } | null;
    report: { id: number; category: ProblemCategory; status: ProblemStatus; resolution: string } | null;
  }
>;

export const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];
