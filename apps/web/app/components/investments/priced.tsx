import {
  addAmounts,
  coverageOfAccount,
  roundAmount,
  toPlotNumber,
  UNAVAILABLE,
} from "../charts/charts-format";
import { money } from "../overview/format";
import type { Holding } from "./parts";

const MAX_NAMES = 3;
const list = new Intl.ListFormat("en-US");

/** Starts a sentence about them, with the verb that fits. */
function about(names: readonly string[], one: string, many: string) {
  const shown = names.slice(0, MAX_NAMES);
  const more = names.length - shown.length;
  return `${list.format(more > 0 ? [...shown, `${more} more`] : shown)} ${names.length === 1 ? one : many}`;
}

function missing(holdings: readonly Holding[], below: readonly string[]) {
  const names = (status: string) =>
    holdings
      .filter(({ position }) => position?.status === status)
      .map(({ name }) => name);
  const unpriced = names("unpriced");
  const unsupported = names("unsupported");
  const known = holdings.some(({ amount }) => amount !== null);
  return [
    unpriced.length > 0 &&
      about(
        unpriced,
        "has no price we can use, so it is not in the shares.",
        "have no price we can use, so they are not in the shares.",
      ),
    unsupported.length > 0 &&
      about(
        unsupported,
        "is priced in another currency, so it is not in the shares.",
        "are priced in another currency, so they are not in the shares.",
      ),
    holdings.some(({ position, amount }) => !position && amount === null) &&
      "Cash was not reported, so it is not in the shares.",
    known &&
      holdings.every(({ share }) => share === null) &&
      "Shares are left out because the known values do not add up to more than zero.",
    below.length > 0 &&
      about(
        below,
        "is below zero. It has no field, and the other shares are larger for it.",
        "are below zero. They have no field, and the other shares are larger for them.",
      ),
  ].filter((text) => typeof text === "string");
}

/** How much of the reported account value the shares explain, and what is missing. */
export function PricedTile({
  inline,
  holdings,
  below,
  accountValue: exactValue,
  currency,
}: {
  inline?: boolean;
  holdings: readonly Holding[];
  below: readonly string[];
  accountValue: string | null;
  currency: string;
}) {
  const known = holdings.flatMap(({ amount }) => amount ?? []);
  // The amounts are in cents, so this has to be too, or equal ones would differ.
  const accountValue = exactValue && roundAmount(exactValue, currency);
  const covered = coverageOfAccount(known, accountValue, "en-US");
  const priced = covered && addAmounts(known);
  const part = covered
    ? toPlotNumber(priced)! / toPlotNumber(accountValue)!
    : 0;
  const notes = missing(holdings, below);
  return (
    <section
      aria-label="How much has a price"
      className={
        inline
          ? "rounded-2xl bg-page p-4"
          : "min-w-0 rounded-[1.75rem] ink-tile p-5 sm:p-7"
      }
    >
      <div className={inline ? "" : "on-ink flex h-full flex-col"}>
        <h3 className="text-xl font-bold tracking-tight">
          How much has a price
        </h3>
        <p
          className={
            inline
              ? "mt-2 text-xl font-bold"
              : "mt-4 text-4xl leading-none font-extrabold tracking-tight sm:text-5xl"
          }
        >
          {covered ?? UNAVAILABLE}
        </p>
        {!inline && covered && (
          <div aria-hidden="true" className="mt-5 flex h-4 gap-0.5">
            <div
              className="rounded-md bg-mint forced-colors:bg-[CanvasText]"
              style={{ width: `${Math.min(part, 1) * 100}%` }}
            />
            {part < 1 && (
              <div className="min-w-1 grow rounded-md border border-dashed border-muted" />
            )}
          </div>
        )}
        <p className="mt-4">
          {!priced
            ? "How much of the account these holdings cover is unknown."
            : part > 1
              ? `${money(priced, currency)} has a price, more than the ${money(accountValue, currency)} that was reported.`
              : `${money(priced, currency)} of the ${money(accountValue, currency)} that was reported.`}
        </p>
        {notes.length > 0 && (
          <div className="mt-auto space-y-2 pt-4 text-sm leading-6 text-muted">
            {notes.map((text) => (
              <p key={text}>{text}</p>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
