"use client";

import { ChevronDown } from "lucide-react";
import { type ReactNode, useMemo } from "react";
import { formatExactAmount, UNAVAILABLE } from "../charts/charts-format";
import { FieldScene, LoadingScene, SceneFrame } from "../fields/field-scene";
import { money } from "../overview/format";
import { formatTransactionDate as date } from "../transactions/transactions.format";
import { closingDay, dayRange } from "./closing-day";
import { HoldingsList } from "./holdings-list";
import type { InvestmentsData, InvestmentsProps } from "./investments.types";
import { readNotes, unknownCash } from "./notes";
import { type Holding, inCents, isPositive, readHoldings } from "./parts";

export type { InvestmentsData, InvestmentsProps } from "./investments.types";

/** Why there is nothing to list. */
function emptyText(data: InvestmentsData, holdings: readonly Holding[]) {
  if (!data.holdingsAsOf) {
    // Those in another currency can still have one of their own.
    if (
      data.portfolio?.accounts.every(({ status }) => status === "unsupported")
    )
      return "Nothing here is in US dollars. Open an account to see what it holds.";
    if (data.accountValue === null)
      return "Holdings are unknown. No complete list has been reported.";
    // Accounts that are left out are named above, with what is known of them.
    if (data.portfolio)
      return "The total is made of balances that were reported without a list of holdings.";
    const from = data.institution
      ? `${data.institution} reported`
      : "This account has";
    return `${from} a balance without a list of holdings.`;
  }
  if (holdings.length > 1) return null;
  if (data.cash === null)
    return "No positions were reported. Cash was not reported.";
  // What one account owes can cancel out what another has.
  const amounts = data.portfolio?.cash.map(({ amount }) => amount) ?? [];
  if ([data.cash, ...amounts].some((amount) => /[1-9]/.test(amount)))
    return null;
  const cash = `cash is ${formatExactAmount(data.cash, data.currency, "en-US") ?? UNAVAILABLE}.`;
  const unknown = unknownCash(data);
  if (unknown) return `No positions were reported. ${unknown}`;
  // Another account can have a balance without a list, which is named above.
  return data.portfolio
    ? `No positions were reported, and ${cash}`
    : `This account holds nothing. There are no positions and ${cash}`;
}

/** Who reported the value, and of which day it is. */
function Source({ data }: { data: InvestmentsData }) {
  const { portfolio, institution, accountAsOf, accountValue } = data;
  if (portfolio) {
    const counted = portfolio.accounts.filter(
      ({ status }) => status === "counted",
    );
    const all = portfolio.accounts.length;
    const days = counted.flatMap(({ account_value }) =>
      account_value ? account_value.as_of : [],
    );
    return (
      <>
        {counted.length < all ? `${counted.length} of ${all}` : all} accounts ·
        Reported balances
        {days.length > 0 && ` · ${dayRange(days)}`}
      </>
    );
  }
  if (!accountAsOf || accountValue === null)
    return "The account value was not reported";
  return (
    <>
      {institution ? `Reported by ${institution}` : "Reported account value"} ·{" "}
      <time dateTime={accountAsOf}>{date(accountAsOf)}</time>
    </>
  );
}

/** What the picture covers, where it is not all of the value above it. */
function scopeOf(
  data: InvestmentsData,
  holdings: readonly Holding[],
  drawn: readonly Holding[],
  { valued, whole }: ReturnType<typeof readNotes>,
  chart: boolean,
) {
  if (!data.holdingsAsOf || holdings.length === 0) return [];
  const unpriced = holdings.filter(
    ({ position }) => position && position.status !== "valued",
  ).length;
  if (whole) return drawn.length === 1 ? [`100% in ${drawn[0].name}`] : [];
  return [
    unpriced > 0 &&
      `${unpriced} ${unpriced === 1 ? "holding has" : "holdings have"} no price we can use.`,
    // With debt the sum is neither what is drawn nor what has a price.
    isPositive(valued) &&
      !holdings.some(({ amount }) => amount?.startsWith("-")) &&
      (chart
        ? `The chart covers ${money(valued, data.currency)} of priced holdings.`
        : `${money(valued, data.currency)} has a price.`),
  ].filter((text) => typeof text === "string");
}

function Holdings({
  name,
  data: exact,
  inline = false,
  between,
}: {
  name: string;
  data: InvestmentsData;
  inline?: boolean;
  between?: ReactNode;
}) {
  const { data, holdings, fields, notes, scope } = useMemo(() => {
    const data = inCents(exact);
    const { holdings, fields, below } = readHoldings(data);
    const notes = readNotes(data, holdings, below);
    const drawn = holdings.filter(({ amount }) => isPositive(amount));
    // One part alone would be a picture of nothing.
    const shown = drawn.length > 1 ? fields : [];
    return {
      data,
      holdings,
      fields: shown,
      notes,
      scope: scopeOf(data, holdings, drawn, notes, shown.length > 0 && !inline),
    };
  }, [exact, inline]);
  const { currency, accountValue, holdingsAsOf, portfolio } = data;
  const empty = emptyText(data, holdings);
  const known = holdingsAsOf !== null && empty === null;
  const visible = [...notes.leftOut, ...scope];
  return (
    <div className="grid grid-cols-1 gap-4 wrap-anywhere">
      {!inline && (
        <FieldScene
          size="low"
          sky
          title={`${name} value`}
          amount={accountValue}
          currency={currency}
          note={
            <>
              <Source data={data} />
              {visible.length > 0 && (
                <span className="mt-2 block text-sm">{visible.join(" ")}</span>
              )}
            </>
          }
          fields={fields}
          label={`Holdings in ${name}`}
          band={
            fields.length > 0 && (
              <div className="flex flex-wrap justify-between gap-x-4 bg-hill px-5 pt-1 pb-3.5 text-sm font-semibold text-on-hill sm:px-8">
                <span>
                  {notes.whole ? "Allocation" : "Shares of priced holdings"}
                </span>
                <span>
                  {notes.whole
                    ? fields.some(({ id }) => id === "cash") && "Including cash"
                    : money(notes.valued, currency)}
                </span>
              </div>
            )
          }
        />
      )}
      {inline && known && visible.length > 0 && (
        <p className="text-sm text-muted">{visible.join(" ")}</p>
      )}
      {known && notes.details.length > 0 && (
        <details
          className={`group text-sm leading-6 ${inline ? "rounded-2xl bg-page" : "rounded-[1.25rem] bg-caution text-warning"}`}
        >
          <summary className="flex min-h-13 cursor-pointer list-none items-center justify-between gap-3 rounded-[1.25rem] px-5 py-2.5 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink [&::-webkit-details-marker]:hidden">
            {notes.question}
            <ChevronDown
              size={18}
              aria-hidden
              className="shrink-0 group-open:rotate-180"
            />
          </summary>
          <div className="max-w-prose space-y-2 px-5 pb-4">
            {notes.details.map((text) => (
              <p key={text}>{text}</p>
            ))}
          </div>
        </details>
      )}
      {between}
      <HoldingsList
        inline={inline}
        holdings={holdings}
        data={data}
        note={
          holdingsAsOf && (
            <>
              As of{" "}
              {portfolio ? (
                dayRange(
                  portfolio.accounts.flatMap(({ holdings_as_of, status }) =>
                    holdings_as_of && status !== "unsupported"
                      ? closingDay(holdings_as_of)
                      : [],
                  ),
                )
              ) : (
                <time dateTime={holdingsAsOf}>{date(holdingsAsOf)}</time>
              )}
            </>
          )
        }
        empty={empty}
      />
    </div>
  );
}

export function Investments(props: InvestmentsProps) {
  switch (props.state) {
    case "loading":
      return <LoadingScene size="low" sky name="investments" />;
    case "failed":
      return (
        <SceneFrame size="low" sky>
          <p role="alert">Investments could not be loaded.</p>
        </SceneFrame>
      );
    case "empty":
      return <h2 className="text-2xl font-bold">No holdings yet</h2>;
    case "ready":
      return (
        <Holdings
          inline={props.inline}
          name={props.name}
          data={props.data}
          between={props.between}
        />
      );
  }
}
