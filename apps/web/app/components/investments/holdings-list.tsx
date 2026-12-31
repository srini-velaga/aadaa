import { Banknote, ChevronRight, CircleHelp, Minus } from "lucide-react";
import { type ReactNode, useId } from "react";
import {
  formatExactAmount,
  roundAmount,
  UNAVAILABLE,
} from "../charts/charts-format";
import { FIELD_COLORS } from "../fields/fields";
import { money } from "../overview/format";
import { formatTransactionDate as date } from "../transactions/transactions.format";
import { TILE_CLASS } from "../transactions/transactions.styles";
import { closingDay } from "./closing-day";
import type { InvestmentsData } from "./investments.types";
import type { Holding } from "./parts";

const PRICE_DIGITS = 6;

// Whole class names, because Tailwind only finds those. With very large text the value
// goes below the name, which needs the whole line.
const columns =
  "grid-cols-[minmax(0,1fr)_fit-content(48%)_1rem] @max-[12rem]:grid-cols-[minmax(0,1fr)_1rem] lg:grid-cols-[minmax(0,1fr)_8rem_6rem_9rem_1rem]";
/** Below lg these are one text under the name or the value. */
const column = "hidden text-right tabular-nums lg:block";

type Money = { amount: string; currency: string } | null;

const unitPrice = (price: Money) =>
  price &&
  formatExactAmount(
    roundAmount(price.amount, price.currency, PRICE_DIGITS),
    price.currency,
    "en-US",
  );
const units = (quantity: string) =>
  `${quantity} ${/^-?1(\.0*)?$/.test(quantity) ? "unit" : "units"}`;

/** The color of its field. Without one it has a sign instead. */
function Square({
  holding: { position, amount, color },
}: {
  holding: Holding;
}) {
  const Icon =
    amount === null ? CircleHelp : !position ? Banknote : color ? null : Minus;
  return (
    <span
      aria-hidden="true"
      data-part="square"
      className={`grid size-9 shrink-0 @max-[12rem]:hidden place-items-center rounded-xl ${
        amount === null
          ? "border-2 border-dashed border-muted text-muted"
          : color && position
            ? FIELD_COLORS[color].square
            : `border border-muted ${color ? `${FIELD_COLORS[color].square} ${FIELD_COLORS[color].text}` : ""}`
      }`}
    >
      {Icon && <Icon size={18} />}
    </span>
  );
}

function valueText({ position, amount }: Holding, currency: string) {
  if (amount !== null) return money(amount, currency);
  if (!position) return "Not reported";
  return position.status === "unpriced" ? "Unpriced" : UNAVAILABLE;
}

function Line({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-wrap justify-between gap-x-4">
      <dt className="min-w-0">{label}</dt>
      <dd className="ml-auto text-right font-semibold tabular-nums">
        {children}
      </dd>
    </div>
  );
}

/** What one account has of it, where several do. */
function AccountLines({
  holding: { position },
  data: { portfolio, currency },
}: {
  holding: Holding;
  data: InvestmentsData;
}) {
  if (!portfolio) return null;
  const name = (id: string) =>
    portfolio.accounts.find(({ account_id }) => account_id === id)?.name;
  const parts = position ? (position.parts ?? []) : portfolio.cash;
  if (position && parts.length === 1)
    return (
      <Line label="Account">
        {name(parts[0].account_id)}
        <span className="block text-sm font-normal text-muted">
          {date(closingDay(parts[0].as_of))}
        </span>
      </Line>
    );
  const missing = position ? [] : portfolio.cashUnavailable;
  return (
    <>
      {parts.map((part) => {
        const price = "price" in part ? unitPrice(part.price) : null;
        const value = "amount" in part ? { ...part, currency } : part.value;
        return (
          <Line
            key={part.account_id}
            label={
              <>
                {name(part.account_id)}
                <span className="block text-sm text-muted">
                  {"quantity" in part &&
                    `${units(part.quantity)}${price ? ` at ${price}` : ""} · `}
                  {date(closingDay(part.as_of))}
                </span>
              </>
            }
          >
            {value ? money(value.amount, value.currency) : "Unpriced"}
          </Line>
        );
      })}
      {missing.map((id) => (
        <Line key={id} label={name(id)}>
          Not reported
        </Line>
      ))}
    </>
  );
}

function Details({
  holding,
  data,
}: {
  holding: Holding;
  data: InvestmentsData;
}) {
  const { position, amount } = holding;
  const price = unitPrice(position?.price ?? null);
  const several = (position?.parts?.length ?? 0) > 1;
  const outside = data.portfolio?.cash.some(({ account_id }) =>
    data.portfolio?.accounts.some(
      (account) =>
        account.account_id === account_id && account.status !== "counted",
    ),
  );
  return (
    <div className="mb-3 rounded-2xl bg-page p-4 leading-6">
      <dl className="space-y-2">
        <AccountLines holding={holding} data={data} />
        {position && (
          <>
            {position.symbol && <Line label="Symbol">{position.symbol}</Line>}
            <Line label={several ? "Units together" : "Units"}>
              {position.quantity}
            </Line>
            <Line label="Price per unit">
              {price ??
                (several && position.status !== "unpriced"
                  ? "Differs by account"
                  : UNAVAILABLE)}
            </Line>
            <Line label="Holding value">
              {position.status === "unsupported" && position.value
                ? `${money(position.value.amount, position.value.currency)}, not counted`
                : money(amount, data.currency)}
            </Line>
          </>
        )}
      </dl>
      {(!position || position.status !== "valued") && (
        <p className="mt-2 text-sm text-muted">
          {!position
            ? amount === null
              ? "Cash was not reported, so it is unknown and not zero."
              : data.accountValue === null
                ? "Cash was reported, and the value it is part of was not."
                : outside
                  ? "Some of it is in an account without a reported value, so the total leaves that out."
                  : "Cash is part of the reported value."
            : position.status === "unpriced"
              ? "There is no price we can use, so it is not in the shares."
              : `It is priced in ${position.value?.currency}, so it is not in the shares.`}
        </p>
      )}
    </div>
  );
}

function Row({
  holding,
  data,
  group,
}: {
  holding: Holding;
  data: InvestmentsData;
  group: string;
}) {
  const { name, share, position } = holding;
  const { portfolio, currency } = data;
  const parts = position ? position.parts : portfolio?.cash;
  // On phones only this fits beside the units. The rest is in the details.
  const shared = (parts?.length ?? 0) > 1;
  const held =
    portfolio && parts && parts.length > 0
      ? shared
        ? `${parts.length} accounts`
        : portfolio.accounts.find(
            ({ account_id }) => account_id === parts[0].account_id,
          )?.name
      : position?.symbol;
  return (
    <li className="border-b border-ink/8 last:border-0">
      <details name={group} className="group">
        <summary
          className={`-mx-3 grid min-h-16 cursor-pointer list-none items-center gap-x-3 rounded-2xl px-3 py-2.5 hover:bg-page focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ink lg:gap-x-4 [&::-webkit-details-marker]:hidden ${columns}`}
        >
          <span className="flex min-w-0 items-center gap-3">
            <Square holding={holding} />
            <span className="min-w-0">
              <span className="block font-semibold wrap-anywhere">{name}</span>
              {(held || position) && (
                <span className="block text-sm text-muted">
                  {held && (
                    <span className={shared ? "" : "max-lg:hidden"}>
                      {held}
                    </span>
                  )}
                  {position && (
                    <span className="lg:hidden">
                      {shared && " · "}
                      {units(position.quantity)}
                    </span>
                  )}
                </span>
              )}
            </span>
          </span>
          <span className={column}>
            {position && (
              <>
                {position.quantity}
                <span className="sr-only"> units</span>
              </>
            )}
          </span>
          <span className={column}>
            {share ?? (
              <>
                <span aria-hidden="true">—</span>
                <span className="sr-only">No share</span>
              </>
            )}
          </span>
          <span className="text-right font-bold tabular-nums @max-[12rem]:col-span-full @max-[12rem]:row-start-2 @max-[12rem]:text-left">
            {valueText(holding, currency)}
            {share && (
              <span className="block text-sm font-normal text-muted lg:hidden">
                {share}
              </span>
            )}
          </span>
          <ChevronRight
            size={18}
            aria-hidden
            className="justify-self-end text-muted @max-[12rem]:col-start-2 @max-[12rem]:row-start-1 group-open:rotate-90"
          />
        </summary>
        <Details holding={holding} data={data} />
      </details>
    </li>
  );
}

/** Every position once and the cash, with the exact figures behind the fields. */
export function HoldingsList({
  inline,
  holdings,
  data,
  note,
  empty,
}: {
  inline?: boolean;
  holdings: readonly Holding[];
  data: InvestmentsData;
  /** What the shares are of, and from which day. */
  note: ReactNode;
  /** Why there is nothing to list. */
  empty: string | null;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={inline ? "min-w-0" : TILE_CLASS}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h3 id={id} className="text-xl font-bold tracking-tight">
          Holdings
        </h3>
        <p className="text-sm text-muted">{note}</p>
      </div>
      {empty ? (
        <p className="mt-3 text-muted">{empty}</p>
      ) : (
        <>
          <div
            aria-hidden="true"
            className={`mt-3 hidden gap-x-4 text-sm text-muted text-right *:first:text-left lg:grid ${columns}`}
          >
            <span>Investment</span>
            <span>Units</span>
            <span>Allocation</span>
            <span>Value</span>
          </div>
          <ul className="@container max-lg:mt-2">
            {holdings.map((holding) => (
              <Row key={holding.id} holding={holding} data={data} group={id} />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
