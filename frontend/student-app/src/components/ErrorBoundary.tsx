import { Component, type ErrorInfo, type ReactNode } from "react";
import { reportClientError, type ClientErrorSource } from "../lib/clientErrors";
import { disarmDevCrashes } from "../lib/devCrash";

interface ErrorBoundaryProps {
  children: ReactNode;
  // Render prop so each boundary owns its own on-brand fallback. `reset`
  // clears the error and re-mounts the children from scratch.
  fallback: (args: { error: unknown; reset: () => void }) => ReactNode;
  source?: ClientErrorSource;
}

interface ErrorBoundaryState {
  error: unknown;
  hasError: boolean;
  // Bumped on reset and used as the children's key, so "Try again" is a
  // real re-mount (fresh state/effects), not a re-render of the broken tree.
  attempt: number;
}

// Own minimal implementation (React still has no hook API for this) rather
// than adding react-error-boundary for ~30 lines.
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null, hasError: false, attempt: 0 };

  static getDerivedStateFromError(error: unknown): Partial<ErrorBoundaryState> {
    return { error, hasError: true };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    reportClientError(error, this.props.source ?? "boundary", { componentStack: info.componentStack });
    // Dev-only test hook: runs after the fallback committed (i.e. after
    // React's own retry render), so the next re-mount visibly recovers.
    if (import.meta.env.DEV) disarmDevCrashes();
  }

  reset = () => {
    this.setState((s) => ({ error: null, hasError: false, attempt: s.attempt + 1 }));
  };

  render() {
    if (this.state.hasError) return this.props.fallback({ error: this.state.error, reset: this.reset });
    return <ErrorBoundaryChildren key={this.state.attempt}>{this.props.children}</ErrorBoundaryChildren>;
  }
}

function ErrorBoundaryChildren({ children }: { children: ReactNode }) {
  return <>{children}</>;
}
