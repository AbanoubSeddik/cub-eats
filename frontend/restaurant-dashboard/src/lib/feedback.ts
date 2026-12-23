// apps/feedback types for the dashboard. Restaurants only ever see the
// order rating (payer's 👍/👎 + quick tags) and a reported problem's
// category/status — never the student's comment, description or photo.

export interface OrderFeedbackSummary {
  rating: { value: "up" | "down"; tags: string[] } | null;
  problem: { category: string; status: "open" | "resolved" | "rejected" } | null;
}

export type OrderFeedbackIndex = Record<string, OrderFeedbackSummary>;

export interface FeedbackAnalytics {
  window_days: number;
  delivered_orders: number;
  rated_orders: number;
  thumbs_up: number;
  thumbs_down: number;
  thumbs_up_rate: number | null;
  rating_coverage: number | null;
  problem_reports: number;
  top_complaints: { category: string; count: number }[];
  top_down_tags: { tag: string; count: number }[];
}
