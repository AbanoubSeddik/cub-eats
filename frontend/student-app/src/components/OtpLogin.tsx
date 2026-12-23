import { useState } from "react";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Button, Card, Input } from "./ui";

export function OtpLogin() {
  const { login } = useAuth();
  const [step, setStep] = useState<"phone" | "code" | "referralNotice" | "name">("phone");
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Collapsed by default, matching the cart's "+ Add a note" pattern —
  // only meaningful for a brand-new phone number (see VerifyOtpView), and
  // most students logging in have nothing to enter here, so it shouldn't
  // add a field to the default path.
  const [showReferralField, setShowReferralField] = useState(false);
  const [referral, setReferral] = useState("");

  // Holds the verified login result back until any extra step(s) below
  // (the referral notice, the name step) are done — either or both can
  // apply to the same brand-new student, so this carries through whichever
  // sequence is actually needed rather than each step managing its own
  // copy of the token/phone number.
  const [pendingLogin, setPendingLogin] = useState<{ token: string; phoneNumber: string } | null>(null);
  const [referralNotice, setReferralNotice] = useState<string | null>(null);
  // Whether the verified student still needs the name step — captured
  // once at verify time (from the response's own `name`) since the
  // referral-notice step, if also shown, sits in between and needs to know
  // whether to route to "name" or straight to login on its own Continue.
  const [needsName, setNeedsName] = useState(false);
  const [name, setName] = useState("");

  // Loose client-side shape check only — the server normalizes any common
  // formatting ("+49 151 …", "0151 …", "0049…") to E.164 and is the real
  // authority on validity/allowed countries (see apps/students/phones.py);
  // its 400 message is shown as-is.
  const phoneValid = /^(\+|0)\d{6,16}$/.test(phone.replace(/[\s()\-/.]/g, ""));

  const sendCode = async () => {
    setError(null);
    if (!phoneValid) {
      setError("Enter your mobile number, e.g. +49 151 23456789");
      return;
    }
    setLoading(true);
    try {
      await api.requestOtp(phone.trim());
      setStep("code");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't send a code. Try again.");
    } finally {
      setLoading(false);
    }
  };

  const verifyCode = async () => {
    setError(null);
    if (code.trim().length < 4) {
      setError("Enter the code you received by SMS.");
      return;
    }
    setLoading(true);
    try {
      const result = await api.verifyOtp(phone.trim(), code.trim(), referral.trim() || undefined);
      const pending = { token: result.token, phoneNumber: result.phone_number };
      setPendingLogin(pending);
      setNeedsName(!result.name);
      if (result.referral_error) {
        setReferralNotice(result.referral_error);
        setStep("referralNotice");
      } else if (!result.name) {
        setStep("name");
      } else {
        login(pending.token, pending.phoneNumber);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't verify that code. Try again.");
    } finally {
      setLoading(false);
    }
  };

  // Both the referral notice and the name step can apply to the same
  // brand-new student — this is the referral notice's own "Continue",
  // which routes to whichever comes next rather than always logging in
  // directly.
  const proceedAfterReferralNotice = () => {
    if (!pendingLogin) return;
    if (needsName) {
      setStep("name");
    } else {
      login(pendingLogin.token, pendingLogin.phoneNumber);
    }
  };

  const submitName = async () => {
    if (!pendingLogin) return;
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Enter your name.");
      return;
    }
    setError(null);
    setLoading(true);
    try {
      await api.updateStudentProfile(pendingLogin.token, { name: trimmed });
      login(pendingLogin.token, pendingLogin.phoneNumber);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't save your name. Try again.");
      setLoading(false);
    }
  };

  if (step === "referralNotice") {
    return (
      <Card>
        <h2 className="text-label text-navy/50 mb-2">One thing</h2>
        <p className="text-sm text-navy/70 mb-3">{referralNotice} Your account was still created normally.</p>
        <Button variant="primary" fullWidth onClick={proceedAfterReferralNotice}>
          Continue
        </Button>
      </Card>
    );
  }

  if (step === "name") {
    return (
      <Card>
        <h2 className="text-label text-navy/50 mb-2">What should we call you?</h2>
        <p className="text-sm text-navy/60 mb-3">
          Shown to the restaurant and driver alongside your phone number, so they know who to expect.
        </p>
        <Input type="text" placeholder="Your name" value={name} onChange={(e) => setName(e.target.value)} />
        {error && <p className="text-sm text-diversity-red mt-2">{error}</p>}
        <div className="mt-3">
          <Button variant="primary" fullWidth onClick={submitName} disabled={loading}>
            {loading ? "Saving…" : "Continue"}
          </Button>
        </div>
      </Card>
    );
  }

  if (step === "phone") {
    return (
      <Card>
        <h2 className="text-label text-navy/50 mb-2">Verify your phone number</h2>
        <Input
          type="tel"
          inputMode="tel"
          placeholder="+4915123456789"
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
        />
        {error && <p className="text-sm text-diversity-red mt-2">{error}</p>}

        {showReferralField ? (
          <div className="mt-3">
            <Input
              type="text"
              placeholder="Referral code, e.g. ABC123"
              value={referral}
              onChange={(e) => setReferral(e.target.value.toUpperCase())}
              className="tracking-widest"
            />
          </div>
        ) : (
          <button onClick={() => setShowReferralField(true)} className="mt-3 text-xs text-navy/50 font-medium">
            + Have a referral code?
          </button>
        )}

        <div className="mt-3">
          <Button variant="primary" fullWidth onClick={sendCode} disabled={loading}>
            {loading ? "Sending…" : "Send code"}
          </Button>
        </div>
      </Card>
    );
  }

  return (
    <Card>
      <h2 className="text-label text-navy/50 mb-2">Enter the code we sent to {phone}</h2>
      <Input
        type="text"
        inputMode="numeric"
        placeholder="123456"
        value={code}
        onChange={(e) => setCode(e.target.value)}
        className="tracking-widest"
      />
      {error && <p className="text-sm text-diversity-red mt-2">{error}</p>}
      <div className="mt-3">
        <Button variant="primary" fullWidth onClick={verifyCode} disabled={loading}>
          {loading ? "Verifying…" : "Verify & continue"}
        </Button>
      </div>
      <div className="mt-2">
        <Button variant="secondary" fullWidth onClick={() => setStep("phone")}>
          Use a different number
        </Button>
      </div>
    </Card>
  );
}
