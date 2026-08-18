import { useState } from "react";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Button, Card, Input } from "./ui";

export function OtpLogin() {
  const { login } = useAuth();
  const [step, setStep] = useState<"phone" | "code">("phone");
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

  // If the entered code didn't apply (unknown/self-referral), the account
  // still gets created — this holds the login result back for one tap so
  // the student actually sees why, instead of it silently not working.
  const [pendingLogin, setPendingLogin] = useState<{ token: string; phoneNumber: string } | null>(null);
  const [referralNotice, setReferralNotice] = useState<string | null>(null);

  const phoneValid = /^\+\d{8,15}$/.test(phone.trim());

  const sendCode = async () => {
    setError(null);
    if (!phoneValid) {
      setError("Enter your phone number in international format, e.g. +4915123456789");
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
      if (result.referral_error) {
        setPendingLogin({ token: result.token, phoneNumber: result.phone_number });
        setReferralNotice(result.referral_error);
      } else {
        login(result.token, result.phone_number);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't verify that code. Try again.");
    } finally {
      setLoading(false);
    }
  };

  if (pendingLogin) {
    return (
      <Card>
        <h2 className="text-label text-navy/50 mb-2">One thing</h2>
        <p className="text-sm text-navy/70 mb-3">{referralNotice} Your account was still created normally.</p>
        <Button variant="primary" fullWidth onClick={() => login(pendingLogin.token, pendingLogin.phoneNumber)}>
          Continue
        </Button>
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
