import type { ReactNode } from "react";
import { PageTitle } from "../../components/shell";
import { Landscape } from "./frame";

export default function OverviewLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <PageTitle>Overview</PageTitle>
      <div className="balance-report wrap-anywhere">
        <div className="absolute inset-0 row-start-1 row-end-2 -z-10 overflow-hidden rounded-3xl bg-soft">
          <Landscape />
        </div>
        {children}
      </div>
    </>
  );
}
