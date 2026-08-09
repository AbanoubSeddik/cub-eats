import { useState } from "react";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";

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
      <section className="rounded-xl border border-neutral-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-neutral-500 mb-2">Verify your phone number</h2>
        <input
          type="tel"
          inputMode="tel"
          placeholder="+4915123456789"
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          className="w-full rounded-lg border border-neutral-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
        />
        {error && <p className="text-sm text-red-600 mt-2">{error}</p>}
        <button
          onClick={sendCode}
          disabled={loading}
          className="w-full mt-3 py-3 rounded-full bg-brand text-white font-semibold disabled:opacity-60"
        >
          {loading ? "Sending…" : "Send code"}
        </button>
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-neutral-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-neutral-500 mb-2">Enter the code we sent to {phone}</h2>
      <input
        type="text"
        inputMode="numeric"
        placeholder="123456"
        value={code}
        onChange={(e) => setCode(e.target.value)}
        className="w-full rounded-lg border border-neutral-300 px-3 py-2.5 text-sm tracking-widest focus:outline-none focus:ring-2 focus:ring-brand"
      />
      {error && <p className="text-sm text-red-600 mt-2">{error}</p>}
      <button
        onClick={verifyCode}
        disabled={loading}
        className="w-full mt-3 py-3 rounded-full bg-brand text-white font-semibold disabled:opacity-60"
      >
        {loading ? "Verifying…" : "Verify & continue"}
      </button>
      <button onClick={() => setStep("phone")} className="w-full mt-2 py-2 text-sm text-neutral-500">
        Use a different number
      </button>
    </section>
  );
}
