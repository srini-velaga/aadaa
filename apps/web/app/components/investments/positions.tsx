import { Banknote, CircleHelp, Minus } from "lucide-react";
import { useId, type ReactNode } from "react";
import {
  formatExactAmount,
  roundAmount,
  UNAVAILABLE,
} from "../charts/charts-format";
import { FIELD_COLORS } from "../fields/fields";
import { money } from "../overview/format";
import { TILE_CLASS } from "../transactions/transactions.styles";
import type { Holding } from "./parts";

const PRICE_DIGITS = 6;

// Whole class names, because Tailwind only finds those.
const columns = "lg:grid-cols-[minmax(0,1fr)_6rem_6.5rem_7.5rem_5.5rem]";
/** Below lg these columns are one text under the name or the value. */
const column = "max-lg:sr-only lg:text-right";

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
      className={`grid size-10 shrink-0 place-items-center rounded-xl ${
        amount === null
          ? "border-2 border-dashed border-muted text-muted"
          : color && position
            ? FIELD_COLORS[color].square
            : `border border-muted ${color ? FIELD_COLORS[color].square : ""}`
      }`}
    >
      {Icon && <Icon size={20} />}
    </span>
  );
}

function problem({ position, amount }: Holding) {
  if (!position) return amount === null ? "Cash was not reported." : null;
  if (position.status === "unsupported")
    return `Unsupported currency (${position.price?.currency})`;
  if (position.status === "unpriced")
    return "Unpriced. There is no price we can use.";
  return null;
}

function priceOf({ position }: Holding) {
  const price = position?.price;
  return (
    price &&
    formatExactAmount(
      roundAmount(price.amount, price.currency, PRICE_DIGITS),
      price.currency,
      "en-US",
    )
  );
}

function Cell({
  className = "",
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return (
    <td role="cell" className={className}>
      {children}
    </td>
  );
}

function Row({ holding, currency }: { holding: Holding; currency: string }) {
  const { name, amount, share, position } = holding;
  const price = priceOf(holding);
  const reason = problem(holding);
  return (
    <tr
      role="row"
      className={`flex flex-wrap items-center gap-x-4 gap-y-1 py-3 lg:grid lg:min-h-18 ${columns}`}
    >
      <Cell className="flex min-w-0 grow basis-40 flex-wrap items-center gap-x-3.5 gap-y-1">
        <Square holding={holding} />
        <div className="min-w-0 grow basis-24">
          <h4 className="font-bold">{name}</h4>
          {position?.symbol && (
            <p className="text-sm text-muted max-lg:sr-only">
              {position.symbol}
            </p>
          )}
          {position && (
            <p aria-hidden="true" className="text-sm text-muted lg:hidden">
              {price
                ? `${position.quantity} at ${price}`
                : `Quantity ${position.quantity}`}
            </p>
          )}
          {reason && <p className="text-sm text-muted">{reason}</p>}
        </div>
      </Cell>
      <Cell className={column}>{position?.quantity}</Cell>
      <Cell className={column}>{position && (price ?? <Missing />)}</Cell>
      <Cell className="ml-auto text-right font-bold">
        {amount === null ? <Missing /> : money(amount, currency)}
        {share && (
          <span
            aria-hidden="true"
            className="block text-sm font-normal text-muted lg:hidden"
          >
            {share}
          </span>
        )}
      </Cell>
      <Cell className={column}>{share ?? <Missing />}</Cell>
    </tr>
  );
}

function Missing() {
  return <span className="text-muted">{UNAVAILABLE}</span>;
}

/** Every position and the cash, with the exact figures behind the fields. */
export function PositionsTile({
  inline,
  holdings,
  currency,
}: {
  inline?: boolean;
  holdings: readonly Holding[];
  currency: string;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={inline ? "min-w-0" : TILE_CLASS}>
      <h3 id={id} className="text-xl font-bold tracking-tight">
        Positions and cash
      </h3>
      {/* The roles stay when the rows are laid out as grids. */}
      <table role="table" aria-labelledby={id} className="mt-3 block w-full">
        <thead role="rowgroup" className="max-lg:sr-only lg:block">
          <tr
            role="row"
            className={`grid gap-x-4 border-b border-ink/10 pb-2 text-sm text-muted ${columns}`}
          >
            {["Name", "Quantity", "Price", "Value", "Share"].map((heading) => (
              <th
                key={heading}
                role="columnheader"
                scope="col"
                className="text-right font-normal first:text-left"
              >
                {heading}
              </th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup" className="block divide-y divide-ink/10">
          {holdings.map((holding) => (
            <Row key={holding.id} holding={holding} currency={currency} />
          ))}
        </tbody>
      </table>
    </section>
  );
}
