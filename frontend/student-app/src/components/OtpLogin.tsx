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
      const result = await api.verifyOtp(phone.trim(), code.trim());
      login(result.token, result.phone_number);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Couldn't verify that code. Try again.");
    } finally {
      setLoading(false);
    }
  };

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
