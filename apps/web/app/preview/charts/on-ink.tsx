import type { ReactNode } from "react";

/** The surface that cash flow is drawn for. */
export function OnInk({ children }: { children: ReactNode }) {
  return (
    <div className="min-w-0 rounded-3xl ink-tile p-4 sm:p-6">
      <div className="on-ink">{children}</div>
    </div>
  );
}
