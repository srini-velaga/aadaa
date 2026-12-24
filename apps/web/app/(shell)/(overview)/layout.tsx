import type { ReactNode } from "react";
import { PageTitle } from "../../components/shell";
import { Connection } from "../../connection";
import { signInConfig } from "../../session/config";
import { Landscape } from "./frame";

export default function OverviewLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-x-4">
        <PageTitle>Overview</PageTitle>
        <Connection />
      </div>
      <div className="balance-report wrap-anywhere">
        <div className="absolute inset-0 row-start-1 row-end-2 -z-10 overflow-hidden rounded-3xl bg-soft">
          <Landscape />
        </div>
        {children}
      </div>
      {!signInConfig() && (
        <footer className="py-6">
          <p className="text-sm text-muted">Synthetic data only</p>
        </footer>
      )}
    </>
  );
}
