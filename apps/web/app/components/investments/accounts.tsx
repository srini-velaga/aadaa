"use client";

import type { components } from "@finance/api-client";
import { ChartLine } from "lucide-react";
import Link from "next/link";
import { Suspense, use } from "react";
import { Report } from "../report";
import { NOTICE_BOX_CLASS } from "../transactions/transactions.styles";
import { EmptyState } from "../shell/page-parts";
import { Investments } from "./index";

type Holdings = Promise<components["schemas"]["AccountHoldings"] | null>;

/** The day in New York, which is the one that account values close on. */
function closingDay(time: string) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(time));
}

export interface HoldingsNotice {
  text: string;
  /** Whether the owner can do something about it on Accounts. */
  atBanks: boolean;
}

/** Shown once it is known. The holdings do not wait for it. */
type PendingNotice = Promise<HoldingsNotice | null>;

/** Null means that something could not be loaded. */
export interface InvestmentsSource {
  loadInvestments: () => Promise<{
    accounts: {
      id: string;
      name: string;
      holdings: Holdings;
      notice?: PendingNotice;
    }[];
    /** What is missing from the page as a whole. */
    notice?: PendingNotice;
  } | null>;
  loadHoldings: (id: string) => Holdings;
}

function Notice({ request }: { request?: PendingNotice }) {
  return request ? (
    <Suspense>
      <KnownNotice request={request} />
    </Suspense>
  ) : null;
}

function KnownNotice({ request }: { request: PendingNotice }) {
  const notice = use(request);
  if (!notice) return null;
  return (
    <div className={NOTICE_BOX_CLASS}>
      <div>
        <p>{notice.text}</p>
        {notice.atBanks ? (
          <Link
            href="/accounts"
            className="inline-flex min-h-11 items-center font-medium underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
          >
            See your banks
          </Link>
        ) : null}
      </div>
    </div>
  );
}

export function InvestmentAccounts({
  source,
  accounts,
  signedIn = false,
}: {
  source: InvestmentsSource;
  accounts: ReturnType<InvestmentsSource["loadInvestments"]>;
  signedIn?: boolean;
}) {
  return (
    <Report initial={accounts} load={source.loadInvestments} name="Investments">
      {({ accounts: items, notice: missing }) => (
        <div className="space-y-10">
          <Notice request={missing} />
          {items.length === 0 ? (
            <EmptyState icon={ChartLine} title="No investment accounts">
              {signedIn ? (
                <>
                  <span className="block">
                    Add one with its value to see it here.
                  </span>
                  <Link
                    href="/accounts"
                    className="inline-flex min-h-11 items-center font-medium text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
                  >
                    Add an investment account
                  </Link>
                </>
              ) : (
                "Positions and cash will appear here when you have an investment account."
              )}
            </EmptyState>
          ) : (
            <div className="space-y-10 wrap-anywhere">
              {items.map(({ id, name, holdings, notice }) => (
                <section key={id} aria-label={name} className="space-y-4">
                  <h2 className="font-semibold text-3xl tracking-tight">
                    {name}
                  </h2>
                  <Notice request={notice} />
                  <Report
                    initial={holdings}
                    load={() => source.loadHoldings(id)}
                    name={`Holdings for ${name}`}
                  >
                    {(report) => (
                      <Investments
                        state="ready"
                        data={{
                          currency: report.currency,
                          accountValue: report.account_value?.amount ?? null,
                          accountAsOf: report.account_value?.as_of ?? null,
                          holdingsAsOf:
                            report.holdings &&
                            closingDay(report.holdings.as_of),
                          positions: report.holdings?.positions ?? [],
                          cash: report.holdings?.cash?.amount ?? null,
                        }}
                      />
                    )}
                  </Report>
                </section>
              ))}
            </div>
          )}
        </div>
      )}
    </Report>
  );
}
