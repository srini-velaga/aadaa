import { Reports } from "../components/overview/reports";
import { loadOverview, loadCashFlow } from "../overview";
import { loadAccounts } from "../transactions";
import { PageTitle } from "../components/shell";
import { Connection } from "../connection";

export const metadata = {
  title: "Overview · aadaa",
  description: "Your personal finance overview.",
};

export const dynamic = "force-dynamic";

function Landscape() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 660 390"
      className="landscape"
      preserveAspectRatio="xMidYMax slice"
    >
      <circle cx="423" cy="155" r="87" className="fill-series-secondary" />
      <path
        className="fill-mint"
        d="M0 390Q160 250 270 261T530 194T720 195V410H0"
      />
      <path
        className="fill-action/50"
        d="M0 390Q119 210 350 282T670 208V410H0"
      />
      <path className="fill-action" d="M90 410Q312 344 430 283T680 278V410" />
      <path className="fill-ink" d="M260 410Q426 389 540 334T680 310V410" />
      <g
        className="stroke-ink"
        strokeWidth="3"
        strokeLinecap="round"
        fill="none"
      >
        <path d="M242 120q10 0 16 8q5-11 17-13M300 90q7 1 11 6q5-9 14-10" />
      </g>
    </svg>
  );
}
export default function Overview() {
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-x-4">
        <PageTitle>Overview</PageTitle>
        <Connection />
      </div>
      <Reports
        balances={loadOverview()}
        flow={loadCashFlow()}
        accounts={loadAccounts()}
      >
        <Landscape />
      </Reports>
      <footer className="py-6">
        <p className="text-sm text-muted">Synthetic data only</p>
      </footer>
    </>
  );
}
