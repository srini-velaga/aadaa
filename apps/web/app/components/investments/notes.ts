import {
  addAmounts,
  coverageOfAccount,
  roundAmount,
  toPlotNumber,
} from "../charts/charts-format";
import { money } from "../overview/format";
import { closingDay, dayRange } from "./closing-day";
import type { InvestmentsData, PortfolioAccount } from "./investments.types";
import type { Holding } from "./parts";

const MAX_NAMES = 3;
const list = new Intl.ListFormat("en-US");

/** Starts a sentence about them, with the verb that fits. */
function about(names: readonly string[], one: string, many: string) {
  const shown = names.slice(0, MAX_NAMES);
  const more = names.length - shown.length;
  return `${list.format(more > 0 ? [...shown, `${more} more`] : shown)} ${names.length === 1 ? one : many}`;
}

/** The accounts that the total or the list leaves out. Never fold these away. */
function leftOut({ portfolio }: InvestmentsData) {
  if (!portfolio) return [];
  const names = (left: (account: PortfolioAccount) => boolean) =>
    portfolio.accounts.filter(left).map(({ name }) => name);
  const unknown = names(({ status }) => status === "no_value");
  const abroad = names(({ status }) => status === "unsupported");
  const unlisted = names(
    ({ status, holdings_as_of }) =>
      status !== "unsupported" && holdings_as_of === null,
  );
  return [
    unknown.length > 0 &&
      about(
        unknown,
        "has no reported value, so the total leaves it out.",
        "have no reported value, so the total leaves them out.",
      ),
    abroad.length > 0 &&
      about(
        abroad,
        "is in another currency, so it is left out here.",
        "are in another currency, so they are left out here.",
      ),
    unlisted.length > 0 &&
      about(unlisted, "has no list of holdings.", "have no lists of holdings."),
  ];
}

/** Whose cash is unknown, and so not zero. */
export function unknownCash({ portfolio }: InvestmentsData) {
  const names = (portfolio?.accounts ?? [])
    .filter(({ account_id }) => portfolio?.cashUnavailable.includes(account_id))
    .map(({ name }) => name);
  return (
    names.length > 0 &&
    about(names, "did not report its cash.", "did not report their cash.")
  );
}

/** What the shares leave out, each with its reason. */
function reasons(data: InvestmentsData, holdings: readonly Holding[]) {
  const names = (status: string) => [
    ...new Set(
      holdings
        .filter(({ position }) => position?.status === status)
        .map(({ label }) => label),
    ),
  ];
  const unpriced = names("unpriced");
  const unsupported = names("unsupported");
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
    unknownCash(data) ||
      (!data.portfolio &&
        data.cash === null &&
        "Cash was not reported, so it is not in the shares."),
    holdings.some(({ amount }) => amount !== null) &&
      holdings.every(({ share }) => share === null) &&
      "Shares are left out because the known values do not add up to more than zero.",
  ];
}

const belowZero = (names: readonly string[]) =>
  names.length > 0 &&
  about(
    names,
    "is below zero. It has no field, and the other shares are larger for it.",
    "are below zero. They have no field, and the other shares are larger for them.",
  );

/** It explains a difference, and is no gap by itself. */
function apart({ portfolio }: InvestmentsData) {
  const listed = (portfolio?.accounts ?? []).flatMap(
    ({ status, holdings_as_of }) =>
      status !== "unsupported" && holdings_as_of
        ? closingDay(holdings_as_of)
        : [],
  );
  return [
    new Set(listed).size > 1 &&
      `The holdings are from different days, ${dayRange(listed)}.`,
  ];
}

const texts = (found: readonly (string | false)[]) =>
  found.filter((text) => typeof text === "string");

/**
 * What there is of it, in cents. Each account reports its value in cents, so its parts are
 * rounded one by one too. Rounding their sum could miss a cent that no account misses.
 */
function reported(
  { amount, position }: Holding,
  { portfolio, currency }: InvestmentsData,
) {
  if (amount === null) return [];
  if (!portfolio) return amount;
  const values = position
    ? (position.parts ?? []).map(({ value }) => value?.amount)
    : portfolio.cash.map((part) => part.amount);
  return values.flatMap((value) =>
    value ? (roundAmount(value, currency) ?? []) : [],
  );
}

/** Of several accounts it is the sum of what each reported, in cents. */
function reportedValue({ accountValue, currency, portfolio }: InvestmentsData) {
  if (accountValue === null || !portfolio)
    return accountValue && roundAmount(accountValue, currency);
  return addAmounts(
    portfolio.accounts.flatMap(({ account_value, status }) =>
      status === "counted" && account_value?.amount
        ? (roundAmount(account_value.amount, currency) ?? [])
        : [],
    ),
  );
}

const negated = (amount: string) =>
  amount.startsWith("-") ? amount.slice(1) : `-${amount}`;

/** The accounts whose own amounts differ, although the sums of all of them agree. */
function hiddenByOthers({ portfolio, positions, currency }: InvestmentsData) {
  if (!portfolio) return false;
  const parts = [
    ...positions.flatMap(({ parts = [] }) =>
      parts.map(({ account_id, value }) => ({ account_id, value })),
    ),
    ...portfolio.cash.map(({ account_id, amount }) => ({
      account_id,
      value: { amount, currency },
    })),
  ].filter(({ value }) => value?.currency === currency);
  const names = portfolio.accounts
    .filter(({ account_id, account_value, status, holdings_as_of }) => {
      const value = account_value?.amount;
      if (status !== "counted" || !value || !holdings_as_of) return false;
      const own = parts.flatMap((part) =>
        part.account_id === account_id && part.value ? part.value.amount : [],
      );
      const [minus, ...plus] = [value, ...own].map(
        (amount) => roundAmount(amount, currency) ?? "0",
      );
      return /[1-9]/.test(addAmounts([negated(minus), ...plus]));
    })
    .map(({ name }) => name);
  return (
    names.length > 0 &&
    about(
      names,
      "holds more or less than its reported balance. Only the sums agree.",
      "hold more or less than their reported balances. Only the sums agree.",
    )
  );
}

/** How much of the reported value the shares explain, and what is missing. */
export function readNotes(
  data: InvestmentsData,
  holdings: readonly Holding[],
  below: readonly string[],
) {
  const { currency } = data;
  const known = holdings.flatMap((holding) => reported(holding, data));
  const valued = known.length > 0 ? addAmounts(known) : null;
  // The amounts are in cents, so this has to be too, or equal ones would differ.
  const value = reportedValue(data);
  const covered =
    data.portfolio?.accounts.some(({ status }) => status === "no_value") ===
    true
      ? null
      : coverageOfAccount(known, value, "en-US");
  const over =
    covered !== null && toPlotNumber(valued ?? "0")! > toPlotNumber(value)!;
  const debt = texts([belowZero(below)]);
  const missing = [...texts(reasons(data, holdings)), ...debt];
  const out = texts(leftOut(data));
  const hidden = texts([covered === "100.0%" && hiddenByOthers(data)]);
  const whole =
    covered === "100.0%" && missing.length + out.length + hidden.length === 0;
  const gap =
    covered && valued && !over && covered !== "100.0%"
      ? addAmounts([value!, negated(valued)])
      : null;
  return {
    /** Cash and priced holdings together. */
    valued,
    /** Whether the shares are of everything that was reported. */
    whole,
    leftOut: out,
    /** The question that the details answer. */
    question:
      over || gap !== null || hidden.length > 0
        ? "Why do the amounts differ?"
        : covered === "100.0%" && missing.length + out.length === debt.length
          ? "What is below zero?"
          : "What is missing?",
    details: whole
      ? []
      : [
          covered === null
            ? "How much of the reported value these holdings cover is unknown."
            : over
              ? `${money(valued, currency)} has a price, more than the ${money(value, currency)} that was reported.`
              : `${money(valued ?? "0", currency)} of the ${money(value, currency)} that was reported has a price, which is ${covered}.`,
          ...hidden,
          ...missing,
          ...texts(apart(data)),
          ...(gap
            ? [
                `The ${money(gap, currency)} between them is not an estimate of what is missing. The value is reported on its own, and can be from another time.`,
              ]
            : []),
        ],
  };
}
