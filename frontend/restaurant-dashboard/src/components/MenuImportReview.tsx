import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import type { MenuItem } from "../lib/types";
import { menuImportApi, MenuImportError, normalizeName, normalizePriceInput, type Confidence, type MenuImportJob } from "../lib/menuImport";
import { Button } from "./ui";

interface Row {
  key: number;
  name: string;
  price: string;
  category: string;
  details: string; // description + options, read-only context for staff
  confidence: Confidence;
  flags: string[];
  selected: boolean;
}

interface Props {
  token: string;
  job: MenuImportJob;
  existingItems: MenuItem[];
  onCancel: () => void;
  onConfirmed: (created: MenuItem[]) => void;
  errorText: (code: string) => string;
}

let nextKey = 1;

function toRows(job: MenuImportJob): Row[] {
  return (job.items ?? []).map((item) => ({
    key: nextKey++,
    name: item.name,
    price: item.price ?? "",
    category: item.category ?? "",
    details: [item.description, item.options].filter(Boolean).join(" · "),
    confidence: item.confidence,
    flags: item.flags,
    selected: false,
  }));
}

// Editable review of Claude's draft. Everything stays local until
// "Add N items" — the server then validates every row through the normal
// menu-item serializer and creates all or nothing.
//
// Colour call (flagged, same reasoning as the escalation alarm): rows that
// need a human check get a Shiny Yellow edge/tint — they are literally
// "pending" the restaurant's review. Diversity Red is kept for errors only.
export function MenuImportReview({ token, job, existingItems, onCancel, onConfirmed, errorText }: Props) {
  const { t } = useTranslation();
  const [rows, setRows] = useState<Row[]>(() => toRows(job));
  const [makeAvailable, setMakeAvailable] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rowErrors, setRowErrors] = useState<Record<number, string[]>>({});

  const existingByName = useMemo(() => {
    const map = new Map<string, string>();
    existingItems.forEach((item) => map.set(normalizeName(item.name), item.name));
    return map;
  }, [existingItems]);

  const nameCounts = useMemo(() => {
    const counts = new Map<string, number>();
    rows.forEach((r) => counts.set(normalizeName(r.name), (counts.get(normalizeName(r.name)) ?? 0) + 1));
    return counts;
  }, [rows]);

  const duplicateOf = (row: Row) => existingByName.get(normalizeName(row.name)) ?? null;
  const repeated = (row: Row) => (nameCounts.get(normalizeName(row.name)) ?? 0) > 1;
  const priceValid = (row: Row) => normalizePriceInput(row.price) !== null;
  const needsCheck = (row: Row) => row.confidence !== "high" || row.flags.length > 0 || !priceValid(row) || !row.name.trim();

  const selected = rows.filter((r) => r.selected);
  const allSelected = rows.length > 0 && selected.length === rows.length;

  const update = (key: number, changes: Partial<Row>) => {
    setRows((prev) => prev.map((r) => (r.key === key ? { ...r, ...changes } : r)));
    setRowErrors((prev) => {
      if (!(key in prev)) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
  };

  const removeSelected = () => setRows((prev) => prev.filter((r) => !r.selected));

  // Merge: keep the first selected row's name/price/category, combine the
  // details, drop the others (e.g. a dish split across two lines).
  const mergeSelected = () => {
    if (selected.length < 2) return;
    const [first, ...rest] = selected;
    const merged: Row = {
      ...first,
      details: [first.details, ...rest.map((r) => [r.name, r.details].filter(Boolean).join(": "))].filter(Boolean).join(" · "),
      flags: Array.from(new Set(selected.flatMap((r) => r.flags))),
      confidence: selected.some((r) => r.confidence === "low") ? "low" : selected.some((r) => r.confidence === "medium") ? "medium" : "high",
      selected: false,
    };
    const restKeys = new Set(rest.map((r) => r.key));
    setRows((prev) => prev.filter((r) => !restKeys.has(r.key)).map((r) => (r.key === first.key ? merged : r)));
  };

  const selectDuplicates = () => setRows((prev) => prev.map((r) => ({ ...r, selected: duplicateOf(r) !== null })));
  const selectNeedsCheck = () => setRows((prev) => prev.map((r) => ({ ...r, selected: needsCheck(r) })));
  const toggleAll = () => setRows((prev) => prev.map((r) => ({ ...r, selected: !allSelected })));
  const addRow = () =>
    setRows((prev) => [...prev, { key: nextKey++, name: "", price: "", category: "", details: "", confidence: "high", flags: [], selected: false }]);

  const confirm = async () => {
    setError(null);
    setRowErrors({});
    // Normalize "8,50" -> "8.50" for the server; leave unparseable input
    // as typed so the server reports it on the right row.
    const payload = rows.map((r) => ({ name: r.name.trim(), price: normalizePriceInput(r.price) ?? r.price.trim() }));
    setSaving(true);
    try {
      const result = await menuImportApi.confirm(token, job.id, payload, makeAvailable);
      onConfirmed(result.created);
    } catch (err) {
      if (err instanceof MenuImportError && err.code === "invalid_rows") {
        const byKey: Record<number, string[]> = {};
        err.rows.forEach(({ index, errors }) => {
          const row = rows[index];
          if (row) byKey[row.key] = Object.keys(errors).map((field) => t(`menuImport.rowError.${field}`, { defaultValue: t("menuImport.rowError.other") }));
        });
        setRowErrors(byKey);
        setError(t("menuImport.fixRows", { n: err.rows.length }));
      } else {
        setError(errorText(err instanceof MenuImportError ? err.code : "unknown"));
      }
    } finally {
      setSaving(false);
    }
  };

  const checkCount = rows.filter(needsCheck).length;
  const dupCount = rows.filter((r) => duplicateOf(r) !== null).length;

  return (
    <div className="mt-3 space-y-3">
      <p className="text-sm text-navy">
        {t("menuImport.reviewIntro", { n: rows.length })}{" "}
        {checkCount > 0 && <span className="font-semibold">{t("menuImport.needsCheckCount", { n: checkCount })}</span>}{" "}
        {dupCount > 0 && <span className="font-semibold">{t("menuImport.duplicateCount", { n: dupCount })}</span>}
      </p>
      {job.truncated && <p className="text-sm text-navy/70">{t("menuImport.truncated")}</p>}

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <button onClick={toggleAll} className="rounded-full border border-navy/25 px-3 py-1 font-medium text-navy hover:bg-navy/5">
          {allSelected ? t("menuImport.selectNone") : t("menuImport.selectAll")}
        </button>
        <button onClick={selectNeedsCheck} className="rounded-full border border-navy/25 px-3 py-1 font-medium text-navy hover:bg-navy/5">
          {t("menuImport.selectNeedsCheck")}
        </button>
        <button onClick={selectDuplicates} className="rounded-full border border-navy/25 px-3 py-1 font-medium text-navy hover:bg-navy/5">
          {t("menuImport.selectDuplicates")}
        </button>
        <span className="text-navy/50">{t("menuImport.selectedCount", { n: selected.length })}</span>
        <button
          onClick={mergeSelected}
          disabled={selected.length < 2}
          className="rounded-full border border-navy/25 px-3 py-1 font-medium text-navy hover:bg-navy/5 disabled:opacity-40"
        >
          {t("menuImport.merge")}
        </button>
        <button
          onClick={removeSelected}
          disabled={selected.length === 0}
          className="rounded-full border border-diversity-red/40 px-3 py-1 font-medium text-diversity-red hover:bg-diversity-red/5 disabled:opacity-40"
        >
          {t("menuImport.removeSelected")}
        </button>
      </div>

      <div className="overflow-x-auto rounded-input border border-navy/10">
        <table className="w-full min-w-[44rem] text-sm">
          <thead className="bg-navy/5 text-navy/60">
            <tr>
              <th className="w-10 p-2 text-start">
                <input type="checkbox" checked={allSelected} onChange={toggleAll} aria-label={t("menuImport.selectAll")} />
              </th>
              <th className="p-2 text-start font-medium">{t("menuImport.col.name")}</th>
              <th className="w-28 p-2 text-start font-medium">{t("menuImport.col.price")}</th>
              <th className="w-36 p-2 text-start font-medium">{t("menuImport.col.category")}</th>
              <th className="p-2 text-start font-medium">{t("menuImport.col.check")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const dup = duplicateOf(row);
              const check = needsCheck(row);
              const errs = rowErrors[row.key];
              return (
                <tr
                  key={row.key}
                  data-needs-check={check || undefined}
                  className={`border-t border-navy/10 align-top ${check ? "bg-shiny-yellow/10" : ""} ${errs ? "bg-diversity-red/5" : ""}`}
                >
                  <td className={`p-2 border-s-4 ${check ? "border-s-shiny-yellow" : "border-s-transparent"}`}>
                    <input
                      type="checkbox"
                      checked={row.selected}
                      onChange={() => update(row.key, { selected: !row.selected })}
                      aria-label={t("menuImport.selectRow", { name: row.name })}
                    />
                  </td>
                  <td className="p-2">
                    <input
                      value={row.name}
                      onChange={(e) => update(row.key, { name: e.target.value })}
                      maxLength={150}
                      aria-label={t("menuImport.col.name")}
                      className="w-full rounded-input border border-navy/15 px-2 py-1.5 text-graphene focus:outline-none focus:ring-2 focus:ring-navy/30"
                    />
                    {row.details && <p className="mt-1 text-xs text-navy/50">{row.details}</p>}
                  </td>
                  <td className="p-2">
                    <div className="flex items-center gap-1" dir="ltr">
                      <span className="text-navy/50">€</span>
                      <input
                        value={row.price}
                        onChange={(e) => update(row.key, { price: e.target.value })}
                        inputMode="decimal"
                        placeholder="0.00"
                        aria-label={t("menuImport.col.price")}
                        aria-invalid={!priceValid(row)}
                        className={`w-full rounded-input border px-2 py-1.5 tabular-nums text-graphene focus:outline-none focus:ring-2 focus:ring-navy/30 ${priceValid(row) ? "border-navy/15" : "border-diversity-red/60"}`}
                      />
                    </div>
                  </td>
                  <td className="p-2 text-navy/70">{row.category || "—"}</td>
                  <td className="p-2">
                    <div className="flex flex-wrap gap-1">
                      {row.confidence !== "high" && (
                        <span className="rounded-full bg-shiny-yellow/25 px-2 py-0.5 text-xs font-semibold text-navy">
                          {t(`menuImport.confidence.${row.confidence}`)}
                        </span>
                      )}
                      {row.flags.map((flag) => (
                        <span key={flag} className="rounded-full bg-navy/10 px-2 py-0.5 text-xs text-navy">
                          {t(`menuImport.flag.${flag}`, { defaultValue: flag })}
                        </span>
                      ))}
                      {dup && (
                        <span className="rounded-full border border-navy/30 px-2 py-0.5 text-xs text-navy">
                          {t("menuImport.duplicateOf", { name: dup })}
                        </span>
                      )}
                      {!dup && repeated(row) && (
                        <span className="rounded-full border border-navy/30 px-2 py-0.5 text-xs text-navy">{t("menuImport.repeated")}</span>
                      )}
                      {errs?.map((msg) => (
                        <span key={msg} className="text-xs font-medium text-diversity-red">{msg}</span>
                      ))}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <button onClick={addRow} className="text-sm font-medium text-mobility-blue">{t("menuImport.addRow")}</button>

      <label className="flex items-center gap-2 text-sm text-navy">
        <input type="checkbox" checked={!makeAvailable} onChange={() => setMakeAvailable((v) => !v)} />
        {t("menuImport.addHidden")}
      </label>

      {error && <p role="alert" className="text-sm text-diversity-red">{error}</p>}

      <div className="flex flex-wrap gap-3">
        <Button onClick={confirm} disabled={saving || rows.length === 0}>
          {saving ? t("common.saving") : t("menuImport.confirm", { n: rows.length })}
        </Button>
        <Button variant="secondary" onClick={onCancel} disabled={saving}>
          {t("menuImport.discard")}
        </Button>
      </div>
      <p className="text-xs text-navy/40">{t("menuImport.noImages")}</p>
    </div>
  );
}
