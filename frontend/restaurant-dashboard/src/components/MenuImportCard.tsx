import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { MenuItem } from "../lib/types";
import { menuImportApi, MenuImportError, precheckFiles, type MenuImportConfig, type MenuImportJob } from "../lib/menuImport";
import { Button, Card } from "./ui";
import { MenuImportReview } from "./MenuImportReview";

interface Props {
  token: string;
  existingItems: MenuItem[];
  onImported: (created: MenuItem[]) => void;
}

const POLL_MS = 3000;

// "Import menu from photo/PDF" (Manage tab). Upload -> Claude reads it in
// a background job (polled) -> editable review table -> explicit confirm.
// Nothing is saved until the restaurant confirms. Hidden entirely when the
// server says the feature isn't configured (no Anthropic API key).
export function MenuImportCard({ token, existingItems, onImported }: Props) {
  const { t } = useTranslation();
  const [config, setConfig] = useState<MenuImportConfig | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [job, setJob] = useState<MenuImportJob | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [doneCount, setDoneCount] = useState<number | null>(null);
  const [open, setOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const refreshConfig = useCallback(() => {
    menuImportApi
      .config(token)
      .then(setConfig)
      .catch(() => setConfig(null));
  }, [token]);

  useEffect(() => {
    refreshConfig();
  }, [refreshConfig]);

  // The join wizard links here as /manage#menu-import: once the card is
  // rendered (config loaded and enabled), scroll it into view and open it.
  const enabled = config?.enabled ?? false;
  const anchorRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!enabled || window.location.hash !== "#menu-import") return;
    setOpen(true);
    anchorRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [enabled]);

  // Resume a running / not-yet-reviewed import after a reload — once, on
  // the first config load only (later config refreshes can still carry a
  // just-confirmed job id for a moment; resuming that would hide the
  // "Added N items" confirmation).
  const resumeChecked = useRef(false);
  useEffect(() => {
    if (!config || resumeChecked.current) return;
    resumeChecked.current = true;
    if (!config.active_job_id) return;
    menuImportApi
      .get(token, config.active_job_id)
      .then((j) => {
        if (j.status !== "processing" && j.status !== "ready") return;
        setJob(j);
        setOpen(true);
      })
      .catch(() => {});
  }, [config, token]);

  // Poll while processing.
  useEffect(() => {
    if (!job || job.status !== "processing") return;
    const timer = window.setTimeout(() => {
      menuImportApi
        .get(token, job.id)
        .then((next) => {
          setJob(next);
          if (next.status !== "processing") refreshConfig();
        })
        .catch(() => setJob({ ...job })); // retry on next tick
    }, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [job, token, refreshConfig]);

  if (!config || !config.enabled) return null;

  const errorText = (code: string) => t(`menuImport.errors.${code}`, { defaultValue: t("menuImport.errors.unknown"), ...config });

  const pickFiles = (list: FileList | null) => {
    const picked = list ? Array.from(list) : [];
    setFiles(picked);
    setDoneCount(null);
    const code = precheckFiles(picked, config);
    setError(picked.length > 0 && code ? errorText(code) : null);
  };

  const start = async () => {
    const code = precheckFiles(files, config);
    if (code) {
      setError(errorText(code));
      return;
    }
    setUploading(true);
    setError(null);
    try {
      setJob(await menuImportApi.start(token, files));
      setFiles([]);
      if (inputRef.current) inputRef.current.value = "";
    } catch (err) {
      setError(errorText(err instanceof MenuImportError ? err.code : "unknown"));
    } finally {
      setUploading(false);
      refreshConfig();
    }
  };

  const reset = async (discard: boolean) => {
    if (discard && job && (job.status === "ready" || job.status === "processing")) {
      await menuImportApi.discard(token, job.id).catch(() => {});
    }
    setJob(null);
    setError(null);
    refreshConfig();
  };

  const limitReached = config.imports_left_today <= 0;

  return (
    <div id="menu-import" ref={anchorRef} className="scroll-mt-4">
    <Card>
      <div className="flex items-center justify-between gap-3 mb-1">
        <h2 className="text-label text-navy/50">{t("menuImport.title")}</h2>
        {!open && (
          <button onClick={() => setOpen(true)} className="text-sm font-medium text-mobility-blue">
            {t("menuImport.open")}
          </button>
        )}
      </div>
      <p className="text-sm text-navy/60">{t("menuImport.intro")}</p>

      {doneCount !== null && !job && (
        <p role="status" className="mt-3 text-sm font-medium text-navy">
          {t("menuImport.done", { n: doneCount })}
        </p>
      )}

      {open && !job && (
        <div className="mt-3 space-y-3">
          <p className="text-sm text-navy/60">
            {t("menuImport.limits", { images: config.max_images, imageMb: config.max_image_mb, pdfMb: config.max_pdf_mb, pages: config.max_pdf_pages })}
          </p>
          <label className="block">
            <span className="sr-only">{t("menuImport.chooseFiles")}</span>
            <input
              ref={inputRef}
              type="file"
              multiple
              accept="image/jpeg,image/png,image/webp,application/pdf"
              onChange={(e) => pickFiles(e.target.files)}
              disabled={uploading || limitReached}
              className="block w-full text-sm text-navy file:me-3 file:rounded-full file:border file:border-navy/25 file:bg-transparent file:px-4 file:py-2 file:text-sm file:font-semibold file:text-navy hover:file:bg-navy/5"
            />
          </label>
          {files.length > 0 && (
            <ul className="text-sm text-navy/70 list-disc ps-5">
              {files.map((f) => (
                <li key={f.name + f.size}>
                  <bdi>{f.name}</bdi> · {(f.size / (1024 * 1024)).toFixed(1)} MB
                </li>
              ))}
            </ul>
          )}
          {error && <p role="alert" className="text-sm text-diversity-red">{error}</p>}
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={start} disabled={uploading || files.length === 0 || limitReached || !!precheckFiles(files, config)}>
              {uploading ? t("menuImport.uploading") : t("menuImport.read")}
            </Button>
            <Button variant="secondary" onClick={() => { setOpen(false); setFiles([]); setError(null); }}>
              {t("common.cancel")}
            </Button>
            <span className="text-sm text-navy/50">
              {limitReached ? t("menuImport.errors.daily_limit") : t("menuImport.left", { n: config.imports_left_today, max: config.daily_limit })}
            </span>
          </div>
          <p className="text-xs text-navy/40">{t("menuImport.privacy")}</p>
        </div>
      )}

      {job?.status === "processing" && (
        <div role="status" className="mt-3 flex items-center gap-3 text-sm text-navy">
          <span className="h-3 w-3 rounded-full bg-mobility-blue animate-pulse" aria-hidden />
          <span>{t("menuImport.processing")}</span>
          <button onClick={() => reset(true)} className="ms-auto text-sm font-medium text-navy/60 underline">
            {t("common.cancel")}
          </button>
        </div>
      )}

      {job?.status === "failed" && (
        <div className="mt-3 space-y-3">
          <p role="alert" className="text-sm text-diversity-red">{errorText(job.error_code || "unknown")}</p>
          <Button variant="secondary" onClick={() => reset(false)}>{t("menuImport.tryAgain")}</Button>
        </div>
      )}

      {job?.status === "ready" && job.items && (
        <MenuImportReview
          key={job.id}
          token={token}
          job={job}
          existingItems={existingItems}
          onCancel={() => reset(true)}
          onConfirmed={(created) => {
            onImported(created);
            setDoneCount(created.length);
            setJob(null);
            setOpen(false);
            refreshConfig();
          }}
          errorText={errorText}
        />
      )}
    </Card>
    </div>
  );
}
