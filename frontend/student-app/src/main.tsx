import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import "@fontsource-variable/inter/opsz.css";
import "./index.css";
import App from "./App.tsx";
import { AuthProvider } from "./context/AuthContext.tsx";
import { CartProvider } from "./context/CartContext.tsx";
import { LocationProvider } from "./context/LocationContext.tsx";
import { ThemeProvider } from "./context/ThemeContext.tsx";
import { ErrorBoundary } from "./components/ErrorBoundary.tsx";
import { AppCrashFallback } from "./components/AppCrashFallback.tsx";
import { installGlobalErrorHandlers } from "./lib/clientErrors.ts";
import { AppUpdatePrompt } from "./lib/AppUpdatePrompt.tsx";
import { FeaturesProvider } from "./lib/FeaturesProvider.tsx";

installGlobalErrorHandlers();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* Outermost on purpose: catches crashes in the providers and router
        too. The app uses <BrowserRouter> (not a data router), so there's no
        route errorElement — this boundary is the whole safety net. */}
    <ErrorBoundary fallback={(props) => <AppCrashFallback {...props} />}>
    <ThemeProvider>
      <BrowserRouter>
        <AuthProvider>
          <LocationProvider>
            <CartProvider>
              <FeaturesProvider>
                <App />
              </FeaturesProvider>
            </CartProvider>
          </LocationProvider>
        </AuthProvider>
      </BrowserRouter>
      {/* Inside the boundary on purpose: a live-update bundle that crashes
          on render never confirms itself, so native rolls it back. */}
      <AppUpdatePrompt />
    </ThemeProvider>
    </ErrorBoundary>
  </StrictMode>,
);
