import type { ReactNode } from "react";

/** Friendly empty state: a small line drawing (pure SVG), a short headline
 * that tells the student what to do, and an optional action. */
export function EmptyState({
  art = "bag",
  title,
  body,
  action,
}: {
  art?: "bag" | "ticket" | "search";
  title: string;
  body?: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center text-center px-6 py-12 animate-rise">
      <div className="relative mb-5 h-28 w-28 rounded-full bg-sunken flex items-center justify-center text-ink">
        <EmptyArt art={art} />
        <span className="absolute -top-1 end-1 h-7 w-7 rounded-full bg-sticker rotate-12 shadow-card" aria-hidden="true" />
      </div>
      <p className="text-headline text-ink">{title}</p>
      {body && <p className="mt-1 text-sm text-ink/60 max-w-[18rem]">{body}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

function EmptyArt({ art }: { art: "bag" | "ticket" | "search" }) {
  const common = { width: 56, height: 56, viewBox: "0 0 56 56", fill: "none", stroke: "currentColor", strokeWidth: 2.5, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };
  if (art === "ticket") {
    return (
      <svg {...common}>
        <path d="M14 8h28v40l-4.7-3.5L32.7 48 28 44.5 23.3 48l-4.6-3.5L14 48z" />
        <path d="M21 18h14M21 25h14M21 32h8" />
      </svg>
    );
  }
  if (art === "search") {
    return (
      <svg {...common}>
        <circle cx="25" cy="25" r="13" />
        <path d="m35 35 10 10" />
        <path d="M20 22c1.5-2 3-3 5-3" />
      </svg>
    );
  }
  return (
    <svg {...common}>
      <path d="M12 19h32l-2.8 25a4 4 0 0 1-4 3.5H18.8a4 4 0 0 1-4-3.5z" />
      <path d="M21 23v-8a7 7 0 0 1 14 0v8" />
      <path d="M23 34c2.8 2.4 7.2 2.4 10 0" />
    </svg>
  );
}
