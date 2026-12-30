"use client";

import type { components } from "@finance/api-client";
import { ChartLine } from "lucide-react";
import Link from "next/link";
import { Suspense, use, useEffect, useRef, type ReactNode } from "react";
import { LoadingScene, SceneFrame } from "../fields/field-scene";
import { Section, useRequest } from "../report";
import { NOTICE_BOX_CLASS } from "../transactions/transactions.styles";
import { EmptyState } from "../shell/page-parts";
import { closingDay } from "./closing-day";
import { Investments } from "./index";

type Holdings = Promise<components["schemas"]["AccountHoldings"] | null>;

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
            href="/overview#accounts"
            className="inline-flex min-h-11 items-center font-medium underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
          >
            See your banks
          </Link>
        ) : null}
      </div>
    </div>
  );
}

function FailedScene({ children }: { children: ReactNode }) {
  return (
    <SceneFrame size="high">
      <div className="max-w-xl">{children}</div>
    </SceneFrame>
  );
}

/** Route fallbacks show the same scene. Only the page announces it. */
export function LoadingInvestments({ announce }: { announce?: boolean }) {
  return <LoadingScene size="high" name="investments" announce={announce} />;
}

export function InvestmentAccount({
  inline = false,
  account: { name, holdings, notice },
  load,
  alone,
  wanted = false,
}: {
  /** Whether a link asked for this one. */
  wanted?: boolean;
  account: {
    name: string;
    holdings: Holdings;
    notice?: PendingNotice;
  };
  load: () => Holdings;
  /** Whether it is the only one on the page. */
  alone: boolean;
  inline?: boolean;
}) {
  const section = useRef<HTMLElement>(null);
  useEffect(() => {
    if (wanted) section.current?.focus();
  }, [wanted]);
  return (
    <section
      ref={section}
      aria-label={name}
      tabIndex={-1}
      className="grid scroll-mt-6 grid-cols-1 gap-4 rounded-[1.75rem] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
    >
      <Notice request={notice} />
      <Section
        {...useRequest(holdings, load)}
        name={`Holdings for ${name}`}
        fallback={
          inline ? (
            <p className="min-h-32" role="status">
              Loading holdings…
            </p>
          ) : (
            <LoadingScene
              size="high"
              title={name}
              name={`holdings for ${name}`}
            />
          )
        }
        failureWrapper={inline ? undefined : FailedScene}
      >
        {(report) => (
          <Investments
            state="ready"
            name={name}
            beside={alone}
            inline={inline}
            data={{
              currency: report.currency,
              accountValue: report.account_value?.amount ?? null,
              accountAsOf: report.account_value?.as_of ?? null,
              holdingsAsOf:
                report.holdings && closingDay(report.holdings.as_of),
              positions: report.holdings?.positions ?? [],
              cash: report.holdings?.cash?.amount ?? null,
            }}
          />
        )}
      </Section>
    </section>
  );
}

export function InvestmentAccounts({
  source,
  accounts,
  wanted,
  signedIn = false,
}: {
  /** The account that a link on Overview asked for. */
  wanted?: string;
  source: InvestmentsSource;
  accounts: ReturnType<InvestmentsSource["loadInvestments"]>;
  signedIn?: boolean;
}) {
  return (
    <Section
      {...useRequest(accounts, source.loadInvestments)}
      name="Investments"
      fallback={<LoadingInvestments />}
      failureWrapper={FailedScene}
    >
      {({ accounts: items, notice: missing }) => (
        <div className="relative grid grid-cols-1 gap-10 wrap-anywhere">
          <Notice request={missing} />
          {items.length === 0 ? (
            <EmptyState icon={ChartLine} title="No investment accounts">
              {signedIn ? (
                <>
                  <span className="block">
                    Add one with its value to see it here.
                  </span>
                  <Link
                    href="/overview#add-account"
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
            items.map((account) => (
              <InvestmentAccount
                key={account.id}
                account={account}
                load={() => source.loadHoldings(account.id)}
                alone={items.length === 1}
                wanted={account.id === wanted}
              />
            ))
          )}
        </div>
      )}
    </Section>
  );
}
