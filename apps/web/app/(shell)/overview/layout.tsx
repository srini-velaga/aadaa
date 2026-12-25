import type { ReactNode } from "react";
import { PageTitle } from "../../components/shell";

export default function OverviewLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <PageTitle>Overview</PageTitle>
      <div className="relative grid grid-cols-1 gap-4 wrap-anywhere">
        {children}
      </div>
    </>
  );
}
