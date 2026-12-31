import type { components } from "@finance/api-client";
import { whole } from "../cash-flow-view/model";
import { isValidIsoDate } from "../manual-accounts/manual-accounts.validation";

type Schema = components["schemas"];
export type Card = Schema["RewardCard"];
export type Product = Schema["CardProduct"];
export type Report = Schema["CardRewardsReport"];
export type Category = Schema["RewardCategory"];
export type Entry = Omit<Schema["NewCardRate"], "request_id">;
export type Quarter = Pick<
  Schema["NewQuarterAlert"],
  "account_id" | "rate" | "starts_on" | "ends_on"
>;
export type Source = {
  load: () => Promise<Report | null>;
  products?: () => Promise<Product[] | null>;
  pick?: (account: string, id: string) => Promise<Card | string>;
  add?: (account: string, input: Entry) => Promise<Card | string>;
  remove?: (account: string, id: string) => Promise<Report | null>;
};
export const labels: Record<Category, string> = {
  dining: "Dining",
  groceries: "Groceries",
  gas: "Gas",
  travel: "Travel",
  streaming: "Streaming",
  drugstores: "Drugstores",
  home_improvement: "Home improvement",
  flights: "Flights",
  hotels: "Hotels",
  car_rentals: "Car rentals",
  transit: "Transit",
  office_supplies: "Office supplies",
  internet_and_phone: "Internet and phone",
  utilities: "Utilities",
  entertainment: "Entertainment",
};
export function unit(product: Pick<Product, "unit">) {
  return product.unit === "percent" ? "%" : "x";
}
export function day(value: string, year?: number) {
  return new Date(value).toLocaleDateString("en-US", {
    timeZone: "UTC",
    month: "short",
    day: "numeric",
    year: year && !value.startsWith(year + "-") ? "numeric" : undefined,
  });
}
export function fee(amount: string | null) {
  return amount === null
    ? ""
    : Number(amount) === 0
      ? "No fee"
      : whole(amount) + " fee";
}
export function summary({ card, earned, since }: Card, year: number) {
  const cost = fee(card?.annual_fee ?? null);
  // Nobody has to buy something on January 1, so a start in that month is the whole year.
  const period =
    since && since > year + "-01-31" ? " since " + day(since) : " in " + year;
  return [
    earned === null ? "No estimate yet" : "About " + whole(earned) + " earned",
    // The amount and its word stay on one line.
    (earned === null ? "" : period) +
      (cost ? ", " + cost.toLowerCase().replace(" ", "\u00a0") : ""),
  ];
}
function through(first: string | null, last: string | null, year: number) {
  return (
    (first ? "From " + day(first, year) : "") +
    (last ? (first ? " to " : "Until ") + day(last, year) : "")
  );
}
const iso = (date: Date) => date.toISOString().slice(0, 10);
export function rows(
  { card, added, rates }: Card,
  year: number,
  demo: boolean,
) {
  if (!card) return [];
  const all = [...added, ...rates];
  return all
    .sort(
      (a, b) =>
        Number("label" in a && a.label === null) -
          Number("label" in b && b.label === null) ||
        Number(b.rate) - Number(a.rate),
    )
    .map((item) => {
      const last =
        "ends_on" in item
          ? item.ends_on
          : item.ended_on &&
            iso(new Date(Date.parse(item.ended_on) - 86400000));
      return {
        name:
          "label" in item
            ? (item.label ??
              (all.length === 1 ? "Everything" : "Everything else"))
            : item.categories.map((c) => labels[c]).join(", "),
        rate: item.rate + unit(card),
        amount: item.earned === null ? null : whole(item.earned),
        dates: through(item.starts_on, last, year),
        remove:
          "id" in item && (!demo || item.id.startsWith("local-"))
            ? item.id
            : undefined,
      };
    });
}

export function defaults(
  card: Card,
  year: number,
  asOf: string,
): Partial<Entry> {
  const today = asOf.startsWith(year + "-")
    ? asOf.slice(0, 10)
    : year + "-12-31";
  const rotating = card.rates.find(
    (r) => r.kind === "rotating" && (!r.ended_on || r.ended_on > today),
  );
  if (!rotating) return {};
  const { rate } = rotating;
  const month = Number(today.slice(5, 7));
  let start = Math.floor((month - 1) / 3) * 3;
  const added = card.added.filter((a) => Number(a.rate) >= Number(rate));
  // ADR 0043. An entry starting in the quarter or lasting through its end counts.
  while (year + Math.floor(start / 12) <= 9999) {
    const starts_on = iso(new Date(Date.UTC(year, start, 1)));
    const ends_on = iso(new Date(Date.UTC(year, start + 3, 0)));
    const covering = added.find(
      (a) =>
        (!a.starts_on || a.starts_on <= ends_on) &&
        ((a.starts_on && a.starts_on >= starts_on) ||
          !a.ends_on ||
          a.ends_on >= ends_on),
    );
    if (!covering) return { rate, starts_on, ends_on };
    if (!covering.ends_on) break;
    const endMonth =
      (Number(covering.ends_on.slice(0, 4)) - year) * 12 +
      Number(covering.ends_on.slice(5, 7)) -
      1;
    start = Math.max(start + 3, Math.floor(endMonth / 3) * 3);
  }
  return { rate };
}

function validRate(rate: string) {
  return (
    /^\d{1,3}(\.\d{1,2})?$/.test(rate) &&
    Number(rate) > 0 &&
    Number(rate) <= 100
  );
}
export function validate({ categories, rate, starts_on, ends_on }: Entry) {
  const errors: Partial<Record<keyof Entry, string>> = {};
  if (!categories.length) errors.categories = "Pick a category.";
  if (!validRate(rate)) errors.rate = "Enter a rate from 0.01 to 100.";
  if (starts_on && !isValidIsoDate(starts_on))
    errors.starts_on = "Choose a valid day.";
  if (ends_on && !isValidIsoDate(ends_on))
    errors.ends_on = "Choose a valid day.";
  else if (starts_on && ends_on && ends_on < starts_on)
    errors.ends_on = "Choose a day after the first one.";
  return errors;
}
const fold = (text: string) =>
  text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
export function search(products: Product[], query: string) {
  const words = fold(query.trim()).split(/\s+/);
  const found = words[0]
    ? products.filter((p) => {
        const text = fold(p.name + " " + p.issuer);
        return words.every((word) => text.includes(word));
      })
    : [];
  return { matches: found.slice(0, 8), count: found.length };
}
export function quarterLink(
  { account_id: card, rate, starts_on: from, ends_on: until }: Quarter,
  privateVisit: boolean,
) {
  return privateVisit
    ? "/overview#accounts"
    : `/overview?${new URLSearchParams({ card, rate, from, until })}#accounts`;
}
export function readQuarter(params: URLSearchParams): Quarter | undefined {
  const account_id = params.get("card") ?? "",
    rate = params.get("rate") ?? "",
    starts_on = params.get("from") ?? "",
    ends_on = params.get("until") ?? "";
  if (
    /^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i.test(account_id) &&
    validRate(rate) &&
    isValidIsoDate(starts_on) &&
    isValidIsoDate(ends_on) &&
    starts_on <= ends_on
  )
    return { account_id: account_id.toLowerCase(), rate, starts_on, ends_on };
}
