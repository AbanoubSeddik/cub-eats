import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../lib/api";
import {
  CATEGORY_LABELS,
  PHOTO_TYPES,
  STATUS_LABELS,
  type OrderFeedback,
  type ProblemCategory,
  type ProblemReportView,
  type RatingValue,
} from "../lib/feedback";
import { Badge, Button, Card, Sheet } from "./ui";

// Rating ("How was it?") + "Problem with my order" on the tracking screen.
// Self-contained: fetches its own state from /api/orders/<id>/feedback/ and
// refetches whenever the order status changes (e.g. delivered arrives over
// the WebSocket). Colours: the thumbs choice is a Navy-solid selection like
// checkout's cash/card chips (a choice, not a CTA) — green/red stay reserved
// for order states.

const THUMB: Record<RatingValue, string> = { up: "👍", down: "👎" };

function errorText(err: unknown, fallback: string) {
  if (err instanceof ApiError) {
    if (err.status === 429) return "Too many attempts — please try again later.";
    return err.detail || fallback;
  }
  return fallback;
}

export function OrderFeedbackPanel({ token, orderId, orderStatus }: { token: string; orderId: number; orderStatus: string }) {
  const [state, setState] = useState<OrderFeedback | null>(null);
  const [reporting, setReporting] = useState(false);

  const load = useCallback(() => {
    api.getOrderFeedback(token, orderId).then(setState).catch(() => {});
  }, [token, orderId]);

  useEffect(() => {
    if (orderStatus === "delivered" || orderStatus === "out_for_delivery") load();
  }, [load, orderStatus]);

  if (!state) return null;
  const showRating = orderStatus === "delivered" && (state.can_rate || state.rating);

  return (
    <div id="feedback" className="space-y-sm mt-sm">
      {showRating && <RatingCard token={token} orderId={orderId} state={state} onSaved={load} />}

      {state.reports.map((report) => (
        <ReportStatusCard key={report.id} report={report} />
      ))}

      {state.report.other_member_report_open && (
        <p className="text-sm text-navy/60 text-center">Someone in your group already reported a problem with this order.</p>
      )}

      {state.report.can_report && (
        <button
          onClick={() => setReporting(true)}
          className="w-full min-h-11 text-center text-sm text-navy font-medium py-2 underline underline-offset-2"
        >
          {orderStatus === "out_for_delivery" ? "Order never arrived?" : "Problem with my order"}
        </button>
      )}

      <ReportSheet
        key={state.report.allowed_categories.join(",")}
        open={reporting}
        onClose={() => setReporting(false)}
        token={token}
        orderId={orderId}
        state={state}
        onFiled={() => {
          setReporting(false);
          load();
        }}
      />
    </div>
  );
}

function RatingCard({ token, orderId, state, onSaved }: { token: string; orderId: number; state: OrderFeedback; onSaved: () => void }) {
  const existing = state.rating;
  const editable = existing ? new Date(existing.editable_until).getTime() > Date.now() : state.can_rate;
  const [editing, setEditing] = useState(!existing);
  const [value, setValue] = useState<RatingValue | null>(existing?.value ?? null);
  const [tags, setTags] = useState<string[]>(existing?.tags ?? []);
  const [comment, setComment] = useState(existing?.comment ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const choose = (next: RatingValue) => {
    if (next !== value) setTags([]);
    setValue(next);
  };

  const save = async () => {
    if (!value) return;
    setSaving(true);
    setError(null);
    try {
      await api.rateOrder(token, orderId, { value, tags, comment: comment.trim() });
      setEditing(false);
      onSaved();
    } catch (err) {
      setError(errorText(err, "Couldn't save your rating."));
    } finally {
      setSaving(false);
    }
  };

  if (existing && !editing) {
    const labels = state.tags[existing.value].filter((t) => existing.tags.includes(t.key)).map((t) => t.label);
    return (
      <Card>
        <div className="flex items-center justify-between gap-3">
          <p className="text-sm text-navy/80">
            You rated this order <span aria-label={existing.value === "up" ? "thumbs up" : "thumbs down"}>{THUMB[existing.value]}</span>
            {labels.length > 0 && <span className="text-navy/50"> · {labels.join(", ")}</span>}
          </p>
          {editable && (
            <button onClick={() => setEditing(true)} className="text-sm font-medium text-navy underline underline-offset-2">
              Change
            </button>
          )}
        </div>
      </Card>
    );
  }

  return (
    <Card>
      <h2 className="text-label text-navy/50 mb-3">How was it?</h2>
      <div className="flex gap-3 mb-3" role="radiogroup" aria-label="Rating">
        {(["up", "down"] as RatingValue[]).map((v) => (
          <button
            key={v}
            role="radio"
            aria-checked={value === v}
            aria-label={v === "up" ? "Thumbs up" : "Thumbs down"}
            onClick={() => choose(v)}
            className={`flex-1 rounded-full py-3 text-2xl border transition-colors duration-150 ${
              value === v ? "bg-navy-solid border-navy-solid" : "border-navy/20 hover:bg-navy/5"
            }`}
          >
            {THUMB[v]}
          </button>
        ))}
      </div>
      {value && (
        <>
          <div className="flex flex-wrap gap-2 mb-3">
            {state.tags[value].map((tag) => {
              const on = tags.includes(tag.key);
              return (
                <button
                  key={tag.key}
                  aria-pressed={on}
                  onClick={() => setTags(on ? tags.filter((t) => t !== tag.key) : [...tags, tag.key])}
                  className={`rounded-full px-3 py-1.5 text-sm border ${on ? "bg-navy-solid text-white border-navy-solid" : "border-navy/20 text-navy"}`}
                >
                  {tag.label}
                </button>
              );
            })}
          </div>
          <textarea
            value={comment}
            onChange={(e) => setComment(e.target.value.slice(0, 300))}
            maxLength={300}
            rows={2}
            placeholder="Anything else? (optional)"
            className="w-full rounded-input border border-navy/20 bg-transparent px-3 py-2 text-sm text-navy mb-1"
          />
          <p className="text-xs text-navy/40 text-end mb-2">{comment.length}/300</p>
          {error && <p className="text-sm text-diversity-red mb-2">{error}</p>}
          <div className="flex gap-2">
            {existing && (
              <Button variant="secondary" size="sm" onClick={() => setEditing(false)} disabled={saving}>
                Cancel
              </Button>
            )}
            <Button variant="secondary" size="sm" onClick={save} disabled={saving}>
              {saving ? "Saving…" : existing ? "Save changes" : "Send rating"}
            </Button>
          </div>
        </>
      )}
    </Card>
  );
}

function ReportStatusCard({ report }: { report: ProblemReportView }) {
  return (
    <Card>
      <div className="flex items-center justify-between gap-3 mb-1">
        <h2 className="text-label text-navy/50">Problem report · {CATEGORY_LABELS[report.category]}</h2>
        <Badge color="var(--color-navy)">{STATUS_LABELS[report.status]}</Badge>
      </div>
      {report.items.length > 0 && (
        <p className="text-sm text-navy/70">{report.items.map((i) => `${i.quantity}× ${i.name}`).join(", ")}</p>
      )}
      {report.status === "open" && (
        <p className="text-sm text-navy/60 mt-1">Thanks for telling us. We'll get back to you here — usually within a day.</p>
      )}
      {report.status !== "open" && report.resolution_message && (
        <p className="text-sm text-navy/80 mt-1 whitespace-pre-line">{report.resolution_message}</p>
      )}
    </Card>
  );
}

function ReportSheet({
  open, onClose, token, orderId, state, onFiled,
}: { open: boolean; onClose: () => void; token: string; orderId: number; state: OrderFeedback; onFiled: () => void }) {
  const categories = state.report.allowed_categories;
  const [category, setCategory] = useState<ProblemCategory | null>(categories.length === 1 ? categories[0] : null);
  const [quantities, setQuantities] = useState<Record<number, number>>({});
  const [description, setDescription] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  const pickItems = category === "missing_items" || category === "wrong_item";
  const selected = Object.entries(quantities).filter(([, q]) => q > 0);
  const canSend = category && (category !== "missing_items" || selected.length > 0) && !sending;

  const onPhoto = (file: File | null) => {
    setError(null);
    if (file && !PHOTO_TYPES.includes(file.type)) {
      setError("Please choose a JPEG, PNG or WebP photo.");
      return;
    }
    if (file && file.size > state.photo_max_bytes) {
      setError(`That photo is too large (max ${Math.round(state.photo_max_bytes / 1024 / 1024)} MB).`);
      return;
    }
    setPhoto(file);
  };

  const submit = async () => {
    if (!category) return;
    setSending(true);
    setError(null);
    const form = new FormData();
    form.append("category", category);
    form.append("description", description.trim());
    if (pickItems) {
      form.append("items", JSON.stringify(selected.map(([id, quantity]) => ({ order_item_id: Number(id), quantity }))));
    }
    if (photo) form.append("photo", photo);
    try {
      await api.reportProblem(token, orderId, form);
      onFiled();
    } catch (err) {
      setError(errorText(err, "Couldn't send your report — please try again."));
    } finally {
      setSending(false);
    }
  };

  return (
    <Sheet open={open} onClose={onClose} title="Problem with my order">
      <div className="max-h-[70vh] overflow-y-auto">
        <p className="text-sm text-navy/60 mb-3">Tell us what went wrong — we'll sort it out with the restaurant.</p>
        <div className="grid grid-cols-2 gap-2 mb-4" role="radiogroup" aria-label="What went wrong?">
          {categories.map((c) => (
            <button
              key={c}
              role="radio"
              aria-checked={category === c}
              onClick={() => setCategory(c)}
              className={`rounded-input px-3 py-2.5 text-sm text-start border ${
                category === c ? "bg-navy-solid text-white border-navy-solid" : "border-navy/20 text-navy"
              }`}
            >
              {CATEGORY_LABELS[c]}
            </button>
          ))}
        </div>

        {pickItems && (
          <div className="mb-4">
            <p className="text-label text-navy/50 mb-2">{category === "missing_items" ? "Which items were missing?" : "Which item was wrong? (optional)"}</p>
            <ul className="space-y-2">
              {state.lines.map((line) => {
                const q = quantities[line.id] ?? 0;
                const set = (n: number) => setQuantities({ ...quantities, [line.id]: Math.max(0, Math.min(line.quantity, n)) });
                return (
                  <li key={line.id} className="flex items-center justify-between gap-3">
                    <span className="text-sm text-navy/80">{line.quantity}&times; {line.name}</span>
                    <span className="flex items-center gap-2">
                      <button aria-label={`Fewer ${line.name}`} onClick={() => set(q - 1)} className="pressable h-11 w-11 rounded-full bg-sunken text-ink">−</button>
                      <span className="w-5 text-center text-sm tabular-nums">{q}</span>
                      <button aria-label={`More ${line.name}`} onClick={() => set(q + 1)} className="pressable h-11 w-11 rounded-full bg-sunken text-ink">+</button>
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        <label className="block text-label text-navy/50 mb-1" htmlFor="problem-description">What happened? (optional)</label>
        <textarea
          id="problem-description"
          value={description}
          onChange={(e) => setDescription(e.target.value.slice(0, 1000))}
          maxLength={1000}
          rows={3}
          className="w-full rounded-input border border-navy/20 bg-transparent px-3 py-2 text-sm text-navy"
        />
        <p className="text-xs text-navy/40 text-end mb-3">{description.length}/1000</p>

        <label className="block text-label text-navy/50 mb-1" htmlFor="problem-photo">Photo (optional)</label>
        <input
          id="problem-photo"
          type="file"
          accept="image/jpeg,image/png,image/webp"
          onChange={(e) => onPhoto(e.target.files?.[0] ?? null)}
          className="block w-full text-sm text-navy/70 mb-1"
        />
        <p className="text-xs text-navy/40 mb-4">JPEG, PNG or WebP, up to 5 MB. Location data is removed.</p>

        {error && <p className="text-sm text-diversity-red mb-3">{error}</p>}
        <div className="flex gap-2">
          <Button variant="secondary" fullWidth onClick={onClose} disabled={sending}>Cancel</Button>
          <Button variant="primary" fullWidth onClick={submit} disabled={!canSend}>
            {sending ? "Sending…" : "Send report"}
          </Button>
        </div>
      </div>
    </Sheet>
  );
}
