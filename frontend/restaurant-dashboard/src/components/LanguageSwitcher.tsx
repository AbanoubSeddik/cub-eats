import { useTranslation } from "react-i18next";
import { LANGUAGE_NAMES, SUPPORTED_LANGUAGES, type SupportedLanguage } from "../i18n";

// A native <select> rather than a custom dropdown — it mirrors correctly
// under RTL for free, needs no extra keyboard/a11y work, and this is a
// four-option utility control, not something worth a bespoke component.
export function LanguageSwitcher() {
  const { i18n, t } = useTranslation();

  return (
    <label className="flex items-center gap-1.5 text-sm text-navy/60">
      <span className="sr-only">{t("language.label")}</span>
      <select
        value={i18n.language}
        onChange={(e) => i18n.changeLanguage(e.target.value)}
        className="rounded-input border border-navy/15 bg-white px-2 py-1 text-sm text-navy"
      >
        {SUPPORTED_LANGUAGES.map((code: SupportedLanguage) => (
          <option key={code} value={code}>
            {LANGUAGE_NAMES[code]}
          </option>
        ))}
      </select>
    </label>
  );
}
