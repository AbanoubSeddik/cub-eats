import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import en from "./locales/en.json";
import de from "./locales/de.json";
import tr from "./locales/tr.json";
import ar from "./locales/ar.json";

const STORAGE_KEY = "cubeats-dashboard.lang";

export const SUPPORTED_LANGUAGES = ["en", "de", "tr", "ar"] as const;
export type SupportedLanguage = (typeof SUPPORTED_LANGUAGES)[number];

// Endonyms, not translations of "English"/"German"/etc — a language picker
// conventionally names each language in itself, regardless of the UI's
// current language, so a Turkish speaker can find "Türkçe" without already
// reading English.
export const LANGUAGE_NAMES: Record<SupportedLanguage, string> = {
  en: "English",
  de: "Deutsch",
  tr: "Türkçe",
  ar: "العربية",
};

function isSupported(value: string | null): value is SupportedLanguage {
  return !!value && (SUPPORTED_LANGUAGES as readonly string[]).includes(value);
}

// Deliberately no browser-language auto-detection (no i18next-browser-
// languagedetector navigator lookup) — defaults to English for a first-time
// visit and remembers an explicit choice from then on, so staff always land
// on a predictable language rather than whatever their OS/browser reports.
function initialLanguage(): SupportedLanguage {
  const stored = localStorage.getItem(STORAGE_KEY);
  return isSupported(stored) ? stored : "en";
}

// Applies both `dir` (real RTL/LTR layout mirroring, not just text
// direction) and `lang` on the document root — i18next's own `i18n.dir()`
// already knows Arabic is RTL and everything else here is LTR.
function applyDocumentDirection(language: string) {
  document.documentElement.dir = i18n.dir(language);
  document.documentElement.lang = language;
}

i18n.use(initReactI18next).init({
  resources: {
    en: { translation: en },
    de: { translation: de },
    tr: { translation: tr },
    ar: { translation: ar },
  },
  lng: initialLanguage(),
  fallbackLng: "en",
  interpolation: { escapeValue: false }, // React already escapes
});

applyDocumentDirection(i18n.language);

i18n.on("languageChanged", (language) => {
  localStorage.setItem(STORAGE_KEY, language);
  applyDocumentDirection(language);
});

export default i18n;
