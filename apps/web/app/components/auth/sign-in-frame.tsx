import type { ReactNode } from "react";
import { PublicFrame } from "../public-frame";

/** Around the steps, which have a heading each. */
export function SignInFrame({ children }: { children: ReactNode }) {
  return (
    <PublicFrame
      narrow
      link={<span className="text-sm font-medium">By invitation</span>}
    >
      {children}
    </PublicFrame>
  );
}
