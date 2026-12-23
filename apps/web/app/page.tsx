import { Layers, Monitor } from "lucide-react";
import { Connection } from "./connection";
import { loadChecking } from "./checking";
import { AccountBalanceCard } from "./components/account-balance-card";

export const dynamic = "force-dynamic";

function Landscape() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 660 390"
      className="landscape"
      preserveAspectRatio="xMidYMax slice"
    >
      <circle cx="423" cy="155" r="87" fill="#ffbd76" />
      <path fill="#b0c8ac" d="M0 390Q160 250 270 261T530 194T720 195V410H0" />
      <path fill="#719d82" d="M0 390Q119 210 350 282T670 208V410H0" />
      <path fill="#346957" d="M90 410Q312 344 430 283T680 278V410" />
      <path fill="#173f37" d="M260 410Q426 389 540 334T680 310V410" />
      <g stroke="#173f37" strokeWidth="3" strokeLinecap="round" fill="none">
        <path d="M242 120q10 0 16 8q5-11 17-13M300 90q7 1 11 6q5-9 14-10" />
      </g>
    </svg>
  );
}
export default async function Overview() {
  const checking = await loadChecking();
  return (
    <>
      <header className="border-b border-black/10">
        <div className="wrap flex items-center justify-between py-5">
          <div className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
            <Layers aria-hidden />
            Folio
          </div>
          <span className="flex items-center gap-2 rounded-full bg-[#e6eee4] px-3 py-1.5 text-sm">
            <Monitor size={15} aria-hidden />
            Local preview
          </span>
        </div>
      </header>
      <main className="wrap">
        <h1 className="my-9 text-4xl font-medium tracking-tight sm:my-12 sm:text-5xl">
          Overview
        </h1>
        <section className="scene relative isolate overflow-hidden rounded-3xl bg-[#e7eee3]">
          <Landscape />
          <div className="relative w-full max-w-lg p-4 sm:p-8">
            <AccountBalanceCard {...checking} surface="paper" />
          </div>
        </section>
        <footer className="flex flex-wrap items-center justify-between gap-4 py-6">
          <p className="text-sm text-[#496359]">Synthetic data only</p>
          <Connection />
        </footer>
      </main>
    </>
  );
}
