import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "../lib/api";
import type { Driver, DriverWithLink, MenuItem } from "../lib/types";
import { useAuth } from "../context/AuthContext";
import { Button, Card, Input, Switch } from "../components/ui";
import { LanguageSwitcher } from "../components/LanguageSwitcher";
import { MenuItemForm } from "../components/MenuItemForm";
import { MenuItemRow } from "../components/MenuItemRow";
import { DeliverySlotsSection } from "../components/DeliverySlotsSection";
import { DriverForm } from "../components/DriverForm";
import { DriverRow } from "../components/DriverRow";
import { OneTimeLinkCard } from "../components/OneTimeLinkCard";
import { OnlinePaymentsCard } from "../components/OnlinePaymentsCard";
import { ShareLinkCard } from "../components/ShareLinkCard";
import { DashboardLinkCard } from "../components/DashboardLinkCard";
import { captureInviteFromHash, forgetInvite, storedStep, storeStep } from "../lib/inviteLink";
import { onboardingApi, OnboardingApiError, type OnboardingState, type RedeemResult } from "../lib/onboardingApi";

// Self-service restaurant onboarding (see CLAUDE.md "Restaurant self-service
// onboarding"). Opened from the founder's invite link `/join#i=<token>`:
//
//   1 Your restaurant (required; redeeming the invite creates the restaurant
//     and logs this tab in with its new dashboard token)
//   2 Menu · 3 Delivery times · 4 Drivers · 5 Online payments (skippable;
//     each reuses the Manage tab's own component, so behaviour is identical)
//   6 Done — share link + the dashboard login link, shown once.
//
// Opening /join while logged in (no invite) resumes the wizard; step 1 then
// edits the existing restaurant instead of creating one.

const TOTAL = 6;
const STEP_KEYS = ["profile", "menu", "slots", "drivers", "payments", "done"] as const;

type Phase = "checking" | "invalid" | "wizard";

export function JoinScreen() {
  const { t } = useTranslation();
  const { auth } = useAuth();
  const navigate = useNavigate();
  const [invite] = useState(() => captureInviteFromHash());
  const [phase, setPhase] = useState<Phase>(invite || auth ? "checking" : "invalid");
  const [prefillName, setPrefillName] = useState("");
  // Step 1 creates the restaurant only while we hold an unredeemed invite.
  const [redeemed, setRedeemed] = useState(!invite);
  const [step, setStepState] = useState(1);
  // The new dashboard login link: component state only, gone on reload.
  const [loginUrl, setLoginUrl] = useState<string | null>(null);
  const [state, setState] = useState<OnboardingState | null>(null);
  const started = useRef(false);

  const setStep = (next: number) => {
    setStepState(next);
    storeStep(next);
    window.scrollTo({ top: 0 });
  };

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    if (invite) {
      onboardingApi
        .checkInvite(invite)
        .then((res) => {
          setPrefillName(res.prefill_name);
          setPhase("wizard");
        })
        .catch(() => setPhase("invalid"));
    } else if (auth) {
      setStepState(storedStep() ?? 2);
      setPhase("wizard");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per mount
  }, []);

  const token = auth?.token;
  useEffect(() => {
    if (!token || !redeemed) return;
    onboardingApi.getState(token).then(setState).catch(() => {});
  }, [token, redeemed, step]);

  // Logged out mid-wizard (e.g. the link was regenerated elsewhere).
  useEffect(() => {
    if (phase === "wizard" && redeemed && !auth) navigate("/login", { replace: true });
  }, [auth, phase, redeemed, navigate]);

  if (phase === "checking") {
    return (
      <Shell>
        <p className="text-body text-navy/60 text-center py-10">{t("onboarding.checking")}</p>
      </Shell>
    );
  }

  if (phase === "invalid") {
    return (
      <Shell>
        <Card>
          <h2 className="text-lg font-semibold text-navy mb-2">{t("onboarding.invalidTitle")}</h2>
          <p className="text-body text-navy/70 mb-4">{t("onboarding.invalidBody")}</p>
          <p className="text-sm text-navy/60 mb-3">{t("onboarding.invalidHaveLink")}</p>
          <Link to="/login" className="text-sm font-medium text-navy underline">
            {t("onboarding.goToLogin")}
          </Link>
        </Card>
      </Shell>
    );
  }

  const onCreated = (result: RedeemResult) => {
    forgetInvite();
    setLoginUrl(result.login_url);
    setRedeemed(true);
    setStep(2);
  };

  const next = () => setStep(Math.min(step + 1, TOTAL));
  const back = () => setStep(Math.max(step - 1, 1));

  return (
    <Shell step={step}>
      {step === 1 && (
        <ProfileStep
          invite={redeemed ? null : invite}
          prefillName={prefillName}
          onInviteInvalid={() => setPhase("invalid")}
          onCreated={onCreated}
          onSaved={next}
        />
      )}
      {step > 1 && token && (
        <>
          {step === 2 && <MenuStep token={token} menuImport={state?.features.menu_import ?? false} />}
          {step === 3 && (
            <>
              <Intro text={t("onboarding.slots.intro")} />
              <DeliverySlotsSection token={token} />
            </>
          )}
          {step === 4 && <DriversStep token={token} restaurantName={auth?.restaurantName ?? ""} />}
          {step === 5 && (
            <>
              <Intro text={t("onboarding.payments.intro")} />
              <OnlinePaymentsCard />
            </>
          )}
          {step === 6 && <DoneStep token={token} loginUrl={loginUrl} state={state} />}

          {step < TOTAL && (
            <div className="flex flex-wrap items-center gap-2 pt-2">
              <Button variant="secondary" onClick={back}>
                {t("onboarding.nav.back")}
              </Button>
              <div className="flex-1" />
              <button onClick={next} className="text-sm font-medium text-navy/60 px-3 py-3">
                {step === 5 ? t("onboarding.payments.later") : t("onboarding.nav.skip")}
              </button>
              <Button variant="primary" onClick={next}>
                {t("onboarding.nav.next")}
              </Button>
            </div>
          )}
        </>
      )}
    </Shell>
  );
}

function Shell({ step, children }: { step?: number; children: React.ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="min-h-screen bg-light-grey">
      <header className="sticky top-0 z-10 bg-white border-b border-navy/10">
        <div className="mx-auto max-w-[40rem] px-4 py-3">
          <div className="flex items-center justify-between gap-3">
            <h1 className="text-lg font-semibold text-navy">{t("onboarding.title")}</h1>
            <LanguageSwitcher />
          </div>
          {step !== undefined && (
            <div className="mt-2">
              <p className="text-xs text-navy/60 mb-1">
                {t("onboarding.stepOf", { n: step, total: TOTAL })} · {t(`onboarding.steps.${STEP_KEYS[step - 1]}`)}
              </p>
              {/* Progress: a single filling line, same motif as the student
                  checkout's StepProgress. Navy (static progress), not
                  Mobility Blue (reserved for the screen's CTA / motion). */}
              <div className="h-1 rounded-full bg-navy/10 overflow-hidden">
                <div className="h-full bg-navy transition-all duration-200" style={{ width: `${(step / TOTAL) * 100}%` }} />
              </div>
            </div>
          )}
        </div>
      </header>
      <main className="mx-auto max-w-[40rem] px-4 py-4 space-y-4">{children}</main>
    </div>
  );
}

function Intro({ text }: { text: string }) {
  return <p className="text-body text-navy/70">{text}</p>;
}

// --- Step 1 -----------------------------------------------------------------

function ProfileStep({
  invite,
  prefillName,
  onInviteInvalid,
  onCreated,
  onSaved,
}: {
  invite: string | null;
  prefillName: string;
  onInviteInvalid: () => void;
  onCreated: (result: RedeemResult) => void;
  onSaved: () => void;
}) {
  const { t } = useTranslation();
  const { auth, login } = useAuth();
  const creating = invite !== null;
  const [name, setName] = useState(prefillName);
  const [description, setDescription] = useState("");
  const [isOpen, setIsOpen] = useState(true);
  const [alertPhone, setAlertPhone] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [existingPhoto, setExistingPhoto] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [errors, setErrors] = useState<Record<string, string | null>>({});
  const fileInput = useRef<HTMLInputElement>(null);
  const preview = usePreview(photo);

  // Revisiting step 1 after the restaurant exists: load what's saved.
  useEffect(() => {
    if (creating || !auth) return;
    onboardingApi
      .getState(auth.token)
      .then((s) => {
        setName(s.restaurant.name);
        setDescription(s.restaurant.description);
        setIsOpen(s.restaurant.is_active);
        setAlertPhone(s.restaurant.alert_phone);
        setExistingPhoto(s.restaurant.image_url);
      })
      .catch(() => {});
  }, [creating, auth]);

  const submit = async () => {
    setSaving(true);
    setErrors({});
    try {
      if (creating) {
        const result = await onboardingApi.redeemInvite(invite, {
          name: name.trim(),
          description: description.trim(),
          is_active: isOpen,
          alert_phone: alertPhone.trim(),
          image: photo,
        });
        login(result.token, result.restaurant.name);
        onCreated(result);
      } else if (auth) {
        const fieldErrors: Record<string, string | null> = {};
        try {
          const saved = await onboardingApi.updateProfile(auth.token, { name: name.trim(), description: description.trim(), image: photo });
          login(auth.token, saved.name);
        } catch (err) {
          if (!(err instanceof OnboardingApiError)) throw err;
          fieldErrors.name = err.field("name");
          fieldErrors.description = err.field("description");
          fieldErrors.image = err.field("image");
          if (!fieldErrors.name && !fieldErrors.description && !fieldErrors.image) fieldErrors.form = t("onboarding.profile.error");
        }
        try {
          await api.setActive(auth.token, isOpen);
          await api.updateAlertPhone(auth.token, alertPhone.trim());
        } catch (err) {
          fieldErrors.alert_phone = alertPhoneError(err) ?? t("onboarding.profile.error");
        }
        if (Object.values(fieldErrors).some(Boolean)) setErrors(fieldErrors);
        else onSaved();
      }
    } catch (err) {
      if (err instanceof OnboardingApiError) {
        if (err.inviteInvalid) return onInviteInvalid();
        if (err.status === 429) return setErrors({ form: t("onboarding.profile.tooManyAttempts") });
        const fields = {
          name: err.field("name"),
          description: err.field("description"),
          image: err.field("image"),
          alert_phone: err.field("alert_phone"),
        };
        setErrors(Object.values(fields).some(Boolean) ? fields : { form: t("onboarding.profile.error") });
      } else {
        setErrors({ form: t("onboarding.profile.error") });
      }
    } finally {
      setSaving(false);
    }
  };

  const shownPhoto = preview ?? existingPhoto;

  return (
    <>
      <Intro text={t("onboarding.profile.intro")} />
      <Card className="space-y-4">
        <Field label={t("onboarding.profile.name")} error={errors.name}>
          <Input value={name} maxLength={150} onChange={(e) => setName(e.target.value)} placeholder={t("onboarding.profile.namePlaceholder")} autoComplete="organization" />
        </Field>

        <Field
          label={t("onboarding.profile.description")}
          error={errors.description}
          hint={t("onboarding.profile.descriptionHint", { n: description.length })}
        >
          <textarea
            value={description}
            maxLength={200}
            rows={2}
            onChange={(e) => setDescription(e.target.value)}
            placeholder={t("onboarding.profile.descriptionPlaceholder")}
            className="w-full rounded-input border border-navy/15 px-3.5 py-3 text-base text-graphene placeholder:text-graphene/40 focus:outline-none focus:ring-2 focus:ring-navy/30"
          />
        </Field>

        <div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-sm font-medium text-navy">{t("onboarding.profile.open")}</span>
            <Switch checked={isOpen} onChange={setIsOpen} label={t("onboarding.profile.open")} />
          </div>
          <p className="text-xs text-navy/50 mt-1">{t("onboarding.profile.openHint")}</p>
        </div>

        <Field label={t("onboarding.profile.photo")} error={errors.image} hint={t("onboarding.profile.photoHint")}>
          <div className="flex items-center gap-3">
            {shownPhoto && <img src={shownPhoto} alt="" className="h-16 w-16 rounded-card object-cover" />}
            <input
              ref={fileInput}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              className="sr-only"
              onChange={(e) => setPhoto(e.target.files?.[0] ?? null)}
            />
            <Button variant="secondary" onClick={() => fileInput.current?.click()}>
              {shownPhoto ? t("onboarding.profile.changePhoto") : t("onboarding.profile.choosePhoto")}
            </Button>
            {photo && (
              <button
                className="text-sm text-navy/60"
                onClick={() => {
                  setPhoto(null);
                  if (fileInput.current) fileInput.current.value = "";
                }}
              >
                {t("onboarding.profile.removePhoto")}
              </button>
            )}
          </div>
        </Field>

        <Field label={t("onboarding.profile.alertPhone")} error={errors.alert_phone} hint={t("onboarding.profile.alertPhoneHint")}>
          <Input value={alertPhone} onChange={(e) => setAlertPhone(e.target.value)} type="tel" inputMode="tel" dir="ltr" placeholder="+49 151 23456789" autoComplete="tel" />
        </Field>

        {errors.form && (
          <p role="alert" className="text-sm text-diversity-red">
            {errors.form}
          </p>
        )}

        <Button variant="primary" fullWidth onClick={submit} disabled={saving || !name.trim()}>
          {creating
            ? saving
              ? t("onboarding.profile.creating")
              : t("onboarding.profile.create")
            : saving
              ? t("onboarding.profile.saving")
              : t("onboarding.profile.save")}
        </Button>
      </Card>
    </>
  );
}

/** lib/api.ts's ApiError carries a field-error body as a JSON string. */
function alertPhoneError(err: unknown): string | null {
  if (!(err instanceof ApiError)) return null;
  try {
    const body = JSON.parse(err.detail);
    const value = body?.alert_phone;
    return Array.isArray(value) ? String(value[0]) : typeof value === "string" ? value : err.detail;
  } catch {
    return err.detail;
  }
}

function usePreview(file: File | null) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!file) return setUrl(null);
    const next = URL.createObjectURL(file);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [file]);
  return url;
}

function Field({ label, hint, error, children }: { label: string; hint?: string; error?: string | null; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="block text-label text-navy/50 mb-1.5">{label}</span>
      {children}
      {hint && !error && <span className="block text-xs text-navy/50 mt-1">{hint}</span>}
      {error && (
        <span role="alert" className="block text-sm text-diversity-red mt-1">
          {error}
        </span>
      )}
    </label>
  );
}

// --- Step 2 -----------------------------------------------------------------

function MenuStep({ token, menuImport }: { token: string; menuImport: boolean }) {
  const { t } = useTranslation();
  const [items, setItems] = useState<MenuItem[]>([]);
  const [formOpen, setFormOpen] = useState(true);
  const [formKey, setFormKey] = useState(0);
  const [editingId, setEditingId] = useState<number | null>(null);

  useEffect(() => {
    api.listMenuItems(token).then((list) => {
      setItems(list);
      if (list.length > 0) setFormOpen(false);
    }).catch(() => {});
  }, [token]);

  const sorted = (list: MenuItem[]) => [...list].sort((a, b) => a.name.localeCompare(b.name));

  return (
    <>
      <Intro text={t("onboarding.menu.intro")} />
      {menuImport && (
        <Card>
          {/* Feature-detected (GET /api/onboarding/me/ features.menu_import):
              only offered when the menu-import feature is installed. */}
          <Link to="/manage#menu-import" className="text-sm font-medium text-navy underline">
            {t("onboarding.menu.importFromPhoto")}
          </Link>
          <p className="text-xs text-navy/50 mt-1">{t("onboarding.menu.importHint")}</p>
        </Card>
      )}
      <Card>
        {items.length === 0 && !formOpen && <p className="text-sm text-navy/40 py-4 text-center">{t("onboarding.menu.empty")}</p>}
        <div className="grid gap-3">
          {items.map((item) =>
            editingId === item.id ? (
              <MenuItemForm
                key={item.id}
                token={token}
                item={item}
                onSaved={(saved) => {
                  setItems((prev) => sorted(prev.map((i) => (i.id === saved.id ? saved : i))));
                  setEditingId(null);
                }}
                onCancel={() => setEditingId(null)}
              />
            ) : (
              <MenuItemRow
                key={item.id}
                token={token}
                item={item}
                onEdit={() => setEditingId(item.id)}
                onUpdated={(saved) => setItems((prev) => prev.map((i) => (i.id === saved.id ? saved : i)))}
                onRemoved={(id) => setItems((prev) => prev.filter((i) => i.id !== id))}
              />
            ),
          )}
          {formOpen ? (
            <MenuItemForm
              key={`new-${formKey}`}
              token={token}
              onSaved={(saved) => {
                setItems((prev) => sorted([...prev, saved]));
                setFormKey((k) => k + 1); // fresh, empty form for the next dish
              }}
              onCancel={() => setFormOpen(false)}
            />
          ) : (
            <Button variant="secondary" onClick={() => setFormOpen(true)}>
              {t("onboarding.menu.addAnother")}
            </Button>
          )}
        </div>
      </Card>
    </>
  );
}

// --- Step 4 -----------------------------------------------------------------

function DriversStep({ token, restaurantName }: { token: string; restaurantName: string }) {
  const { t } = useTranslation();
  const [drivers, setDrivers] = useState<Driver[]>([]);
  const [adding, setAdding] = useState(true);
  const [editingId, setEditingId] = useState<number | null>(null);
  // The one freshly issued driver link, shown once (same as Manage).
  const [issued, setIssued] = useState<{ name: string; url: string } | null>(null);
  const roster = ({ id, name, is_active }: Driver): Driver => ({ id, name, is_active });

  useEffect(() => {
    api.listDrivers(token).then((list) => {
      setDrivers(list);
      if (list.length > 0) setAdding(false);
    }).catch(() => {});
  }, [token]);

  const linkIssued = (driver: DriverWithLink) => {
    setDrivers((prev) => prev.map((d) => (d.id === driver.id ? roster(driver) : d)));
    setIssued({ name: driver.name, url: driver.login_url });
  };

  return (
    <>
      <Intro text={t("onboarding.drivers.intro")} />
      <Card>
        {issued && (
          <OneTimeLinkCard
            label={t("driverLink.label", { name: issued.name })}
            url={issued.url}
            whatsAppMessage={t("driverLink.message", { name: issued.name, restaurant: restaurantName, url: issued.url })}
            onDone={() => setIssued(null)}
          />
        )}
        <div className="grid gap-3">
          {drivers.map((driver) =>
            editingId === driver.id ? (
              <DriverForm
                key={driver.id}
                token={token}
                driver={driver}
                onSaved={(saved) => {
                  setDrivers((prev) => prev.map((d) => (d.id === saved.id ? roster(saved) : d)));
                  setEditingId(null);
                }}
                onCancel={() => setEditingId(null)}
              />
            ) : (
              <DriverRow
                key={driver.id}
                token={token}
                driver={driver}
                onEdit={() => setEditingId(driver.id)}
                onUpdated={(saved) => setDrivers((prev) => prev.map((d) => (d.id === saved.id ? roster(saved) : d)))}
                onRemoved={(id) => setDrivers((prev) => prev.filter((d) => d.id !== id))}
                onLinkIssued={linkIssued}
              />
            ),
          )}
          {adding ? (
            <DriverForm
              token={token}
              onSaved={(saved) => {
                setDrivers((prev) => [...prev, roster(saved)].sort((a, b) => a.name.localeCompare(b.name)));
                setAdding(false);
                if ("login_url" in saved) setIssued({ name: saved.name, url: saved.login_url });
              }}
              onCancel={() => setAdding(false)}
            />
          ) : (
            <Button variant="secondary" onClick={() => setAdding(true)}>
              {t("manage.addDriver")}
            </Button>
          )}
        </div>
      </Card>
    </>
  );
}

// --- Step 6 -----------------------------------------------------------------

function DoneStep({ token, loginUrl, state }: { token: string; loginUrl: string | null; state: OnboardingState | null }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [linkSaved, setLinkSaved] = useState(false);

  useEffect(() => {
    onboardingApi.complete(token).catch(() => {});
  }, [token]);

  const finish = () => {
    storeStep(null);
    navigate("/queue");
  };

  const listed = state?.progress.listed;

  return (
    <>
      <Card>
        <h2 className="text-title text-navy mb-2">{t("onboarding.done.title")}</h2>
        {state && (
          <p className={`text-sm ${listed ? "text-navy/70" : "font-medium text-navy"}`}>
            {listed ? t("onboarding.done.visibleYes") : t("onboarding.done.visibleNo")}
          </p>
        )}
      </Card>

      <ShareLinkCard token={token} />

      {loginUrl ? (
        <Card>
          <h2 className="text-label text-navy/50 mb-2">{t("onboarding.done.loginTitle")}</h2>
          {/* Strong "save this" message: the link is the restaurant's only
              credential and only its hash is stored server-side. Navy
              emphasis, not Diversity Red (reserved for refused/destructive). */}
          <p className="text-sm font-semibold text-navy mb-3 border-s-4 border-navy ps-3">{t("onboarding.done.loginWarning")}</p>
          {linkSaved ? (
            <p className="text-sm text-navy/70">{t("onboarding.done.loginSaved")}</p>
          ) : (
            <OneTimeLinkCard
              label={t("onboarding.done.loginTitle")}
              url={loginUrl}
              whatsAppMessage={t("onboarding.done.loginMessage", { url: loginUrl })}
              onDone={() => setLinkSaved(true)}
            />
          )}
        </Card>
      ) : (
        <>
          <p className="text-sm text-navy/70">{t("onboarding.done.linkGone")}</p>
          <DashboardLinkCard />
        </>
      )}

      <Button variant="primary" fullWidth onClick={finish}>
        {t("onboarding.done.openDashboard")}
      </Button>
    </>
  );
}
