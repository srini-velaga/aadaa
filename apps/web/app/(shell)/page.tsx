import { loadChecking } from "../checking";
import { AccountBalanceCard } from "../components/account-balance-card";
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
export default async function Overview() {
  const checking = await loadChecking();
  return (
    <>
      <PageTitle>Overview</PageTitle>
      <section className="scene relative isolate overflow-hidden rounded-3xl bg-soft">
        <Landscape />
        <div className="relative w-full max-w-lg p-4 sm:p-8">
          <AccountBalanceCard {...checking} surface="paper" />
        </div>
      </section>
      <footer className="flex flex-wrap items-center justify-between gap-4 py-6">
        <p className="text-sm text-muted">Synthetic data only</p>
        <Connection />
      </footer>
    </>
  );
}
