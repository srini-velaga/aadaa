"use client";

import { ChartLine, ChevronRight } from "lucide-react";
import Link from "next/link";
import {
  createContext,
  Suspense,
  use,
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { LoadingScene, SceneFrame } from "../fields/field-scene";
import { money } from "../overview/format";
import { Section, useRequest } from "../report";
import {
  IDLE_PILL_CLASS,
  NOTICE_BOX_CLASS,
  PILL_CLASS,
} from "../transactions/transactions.styles";
import { EmptyState, PageTitle } from "../shell/page-parts";
import { closingDay } from "./closing-day";
import { Investments } from "./index";
import type {
  Holdings,
  HoldingsNotice,
  InvestmentsFound,
  InvestmentsSource,
  PendingNotice,
  Portfolio,
  View,
} from "./source";

export type { InvestmentsSource } from "./source";

export function InvestmentsTitle({ beside }: { beside?: ReactNode }) {
  return (
    <PageTitle inMenu={false} beside={beside}>
      Investments
    </PageTitle>
  );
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
  return notice && <NoticeBox notice={notice} />;
}

function NoticeBox({ notice }: { notice: HoldingsNotice }) {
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

/** Of all accounts together, without the same words twice for one bank. */
function AllNotices({ accounts }: Pick<InvestmentsFound, "accounts">) {
  const [notices, setNotices] = useState<HoldingsNotice[]>([]);
  useEffect(() => {
    let current = true;
    Promise.all(accounts.map(({ notice }) => notice)).then((found) => {
      const texts = new Map(
        found.flatMap((notice) => (notice ? [[notice.text, notice]] : [])),
      );
      if (current) setNotices([...texts.values()]);
    });
    return () => {
      current = false;
    };
  }, [accounts]);
  return notices.map((notice) => (
    <NoticeBox key={notice.text} notice={notice} />
  ));
}

function FailedScene({ children }: { children: ReactNode }) {
  return (
    <SceneFrame size="low" sky>
      <div className="max-w-xl">{children}</div>
    </SceneFrame>
  );
}

const Cards = createContext<ReactNode>(null);

/** The accounts can still be opened one by one. */
function FailedAll({ children }: { children: ReactNode }) {
  return (
    <>
      <FailedScene>{children}</FailedScene>
      {use(Cards)}
    </>
  );
}

/** Route fallbacks show the same scene. Only the page announces it. */
export function LoadingInvestments({ announce }: { announce?: boolean }) {
  return <LoadingScene size="low" sky name="investments" announce={announce} />;
}

export function InvestmentAccount({
  inline = false,
  account: { name, institution, holdings, notice },
  load,
}: {
  account: {
    name: string;
    institution?: string | null;
    holdings: Holdings;
    notice?: PendingNotice;
  };
  load: () => Holdings;
  inline?: boolean;
}) {
  return (
    <section aria-label={name} className="grid grid-cols-1 gap-4">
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
              size="low"
              sky
              title={`${name} value`}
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
            inline={inline}
            data={{
              currency: report.currency,
              accountValue: report.account_value?.amount ?? null,
              accountAsOf: report.account_value?.as_of ?? null,
              holdingsAsOf:
                report.holdings && closingDay(report.holdings.as_of),
              positions: report.holdings?.positions ?? [],
              cash: report.holdings?.cash?.amount ?? null,
              institution,
            }}
          />
        )}
      </Section>
    </section>
  );
}

function AllInvestments({
  accounts,
  portfolio,
  load,
  onOpen,
}: {
  accounts: InvestmentsFound["accounts"];
  portfolio: Portfolio;
  load: () => Portfolio;
  onOpen: (id: string) => void;
}) {
  // They come from the list of accounts, so they stay when the rest fails.
  const cardsOf = (shown: typeof accounts) => (
    <ul
      aria-label="Investment accounts"
      className="grid grid-cols-[repeat(auto-fit,minmax(min(15rem,100%),1fr))] gap-3"
    >
      {shown.map(({ id, name, balance, currency }) => (
        <li key={id} className="grid">
          <button
            type="button"
            onClick={() => onOpen(id)}
            className="flex min-h-14 cursor-pointer flex-wrap items-center justify-between gap-x-3 rounded-[1.25rem] bg-white px-5 py-3 text-left font-semibold hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            <span className="min-w-0">{name}</span>
            <span className="ml-auto flex items-center gap-1 font-bold tabular-nums">
              {money(balance, currency)}
              <ChevronRight size={18} aria-hidden className="text-muted" />
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
  const cards = cardsOf(accounts);
  return (
    <section aria-label="All investments" className="grid grid-cols-1 gap-4">
      <AllNotices accounts={accounts} />
      <Cards value={cards}>
        <Section
          {...useRequest(portfolio, load)}
          name="All investments"
          fallback={
            <>
              <LoadingScene
                size="low"
                sky
                title="Portfolio value"
                name="all investments"
              />
              {cards}
            </>
          }
          failureWrapper={FailedAll}
        >
          {(report) => {
            const listed = report.accounts.flatMap(
              ({ holdings_as_of, status }) =>
                holdings_as_of && status !== "unsupported"
                  ? closingDay(holdings_as_of)
                  : [],
            );
            return (
              <Investments
                state="ready"
                name="Portfolio"
                // A balance can have changed since the accounts were listed.
                between={cardsOf(
                  accounts.flatMap((account) => {
                    const found = report.accounts.find(
                      ({ account_id }) => account_id === account.id,
                    );
                    const balance = found?.account_value?.amount ?? null;
                    return found ? { ...account, balance } : [];
                  }),
                )}
                data={{
                  currency: report.currency,
                  accountValue: report.value,
                  accountAsOf: null,
                  holdingsAsOf: listed.toSorted().at(-1) ?? null,
                  positions: report.positions,
                  cash: report.cash?.amount ?? null,
                  portfolio: {
                    // By the names that tell them apart.
                    accounts: report.accounts.map((account) => ({
                      ...account,
                      name:
                        accounts.find(({ id }) => id === account.account_id)
                          ?.name ?? account.name,
                    })),
                    cash: report.cash?.parts ?? [],
                    cashUnavailable: report.cash_unavailable,
                  },
                }}
              />
            );
          }}
        </Section>
      </Cards>
    </section>
  );
}

/** Where the views have an entry of their own in the tab's history. */
const PAGE = "/investments";
interface Entry {
  /** The place in the list, because no ID goes into the history of a signed-in page. */
  investment?: number;
  /** Tells whether that place still has the same account. Too short to say which. */
  check?: number;
}
const checkOf = (id: string | null) =>
  [...(id ?? "")].reduce(
    (sum, letter) => (sum * 31 + letter.charCodeAt(0)) % 997,
    0,
  );

function Views({
  accounts,
  start,
  notice,
  source,
  signedIn,
}: InvestmentsFound & {
  start: View;
  source: InvestmentsSource;
  signedIn: boolean;
}) {
  const [view, setView] = useState(start);
  const known = useRef(new Map([[start.id, start]]));
  // What failed is asked for again when it is opened again.
  const forgetFailed = useCallback((opened: View) => {
    const forget = (answer: unknown) => {
      if (answer === null && known.current.get(opened.id) === opened)
        known.current.delete(opened.id);
    };
    if (opened.id === null) opened.portfolio.then(forget);
    else opened.holdings.then(forget);
  }, []);
  useEffect(() => forgetFailed(start), [forgetFailed, start]);
  const shown = useRef(start.id);
  const show = useCallback(
    (id: string | null) => {
      if (id === shown.current) return;
      let next = known.current.get(id);
      if (!next) {
        next =
          id === null
            ? { id, portfolio: source.loadPortfolio().catch(() => null) }
            : { id, holdings: source.loadHoldings(id).catch(() => null) };
        known.current.set(id, next);
        forgetFailed(next);
      }
      shown.current = id;
      setView(next);
    },
    [source, forgetFailed],
  );
  // What Next.js keeps in an entry. It loads the page again for one without it.
  const routed = useRef<object | null>(null);
  const entryOf = useCallback(
    (id: string | null): Entry => ({
      investment: accounts.findIndex((account) => account.id === id) + 1,
      check: checkOf(id),
    }),
    [accounts],
  );
  useEffect(() => {
    function restore(state: Entry | null) {
      if (window.location.pathname !== PAGE) return;
      const place = state?.investment;
      // "Skip to main content" makes an entry too. It is of the view that was open.
      // One that was loaded with it has a state from Next.js, and opened on the start.
      if (!state && window.location.hash) {
        if (routed.current)
          window.history.replaceState(
            { ...routed.current, ...entryOf(shown.current) },
            "",
          );
        return;
      }
      // With one account left there is no view of all of them together.
      if (place === undefined || accounts.length === 1) return show(start.id);
      const id = accounts[place - 1]?.id ?? null;
      show(checkOf(id) === state?.check ? id : null);
    }
    const back = (event: PopStateEvent) => {
      routed.current = event.state ?? routed.current;
      restore(event.state);
    };
    // Next.js writes it after the first effects.
    const first = setTimeout(() => (routed.current ??= window.history.state));
    if (window.history.state?.investment !== undefined)
      queueMicrotask(() => restore(window.history.state));
    window.addEventListener("popstate", back);
    return () => {
      clearTimeout(first);
      window.removeEventListener("popstate", back);
    };
  }, [accounts, entryOf, show, start]);

  const picker = useRef<HTMLSelectElement>(null);
  function open(id: string | null) {
    if (id === view.id) return;
    // The skip link can have made this entry before the page was there to mark it.
    const entry = window.history.state;
    if (entry?.investment === undefined)
      window.history.replaceState(
        { ...routed.current, ...entry, ...entryOf(view.id) },
        "",
      );
    window.history.pushState(
      entryOf(id),
      "",
      signedIn || id === null ? PAGE : `${PAGE}?account_id=${id}`,
    );
    routed.current = window.history.state;
    show(id);
    // The card that was pressed is gone.
    picker.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }

  const account = accounts.find(({ id }) => id === view.id);
  return (
    <>
      <InvestmentsTitle
        beside={
          accounts.length > 1 ? (
            <select
              ref={picker}
              aria-label="Investment account"
              value={view.id ?? ""}
              onChange={(event) => open(event.target.value || null)}
              className={`max-w-full cursor-pointer font-semibold ${PILL_CLASS} ${IDLE_PILL_CLASS}`}
            >
              <option value="">All investments</option>
              {accounts.map(({ id, name }) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          ) : (
            <p className="text-muted">{accounts[0].name}</p>
          )
        }
      />
      <div className="grid grid-cols-1 gap-4 wrap-anywhere">
        <Notice request={notice} />
        {view.id === null ? (
          <AllInvestments
            accounts={accounts}
            portfolio={view.portfolio}
            load={source.loadPortfolio}
            onOpen={open}
          />
        ) : (
          account && (
            <InvestmentAccount
              key={account.id}
              account={{ ...account, holdings: view.holdings }}
              load={() => source.loadHoldings(account.id)}
            />
          )
        )}
      </div>
    </>
  );
}

function TitledFailure({ children }: { children: ReactNode }) {
  return (
    <>
      <InvestmentsTitle />
      <FailedScene>{children}</FailedScene>
    </>
  );
}

export function InvestmentAccounts({
  source,
  found,
  signedIn = false,
}: {
  source: InvestmentsSource;
  found: ReturnType<InvestmentsSource["loadInvestments"]>;
  signedIn?: boolean;
}) {
  return (
    <Section
      {...useRequest(found, source.loadInvestments)}
      name="Investments"
      fallback={
        <>
          <InvestmentsTitle />
          <LoadingInvestments />
        </>
      }
      failureWrapper={TitledFailure}
    >
      {({ accounts, start, notice }) =>
        start ? (
          <Views
            accounts={accounts}
            start={start}
            notice={notice}
            source={source}
            signedIn={signedIn}
          />
        ) : (
          <>
            <InvestmentsTitle />
            <div className="grid grid-cols-1 gap-4 wrap-anywhere">
              <Notice request={notice} />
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
            </div>
          </>
        )
      }
    </Section>
  );
}
