import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import "@fontsource-variable/inter";
import "./index.css";
import "./i18n";
import "./i18n/onboarding"; // join-wizard strings (after ./i18n: it adds to the initialised instance)
import App from "./App.tsx";
import { AuthProvider } from "./context/AuthContext.tsx";
import { FeaturesProvider } from "./lib/FeaturesProvider.tsx";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <FeaturesProvider>
          <App />
        </FeaturesProvider>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
);
