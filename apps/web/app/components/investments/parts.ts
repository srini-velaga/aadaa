import {
  addAmounts,
  rankByAmount,
  roundAmount,
  sharesOfTotal,
} from "../charts/charts-format";
import type { ChartAmount } from "../charts/charts.types";
import { drawFields, type FieldColor, type FieldPart } from "../fields/fields";
import type { InvestmentsData } from "./investments.types";

/** In the order of their size. Everything after them shares one gray field. */
const COLORS = ["green", "yellow", "blue", "brown"] as const;

export interface Holding {
  id: string;
  name: string;
  /** Its name in a sentence, with the accounts where the name alone fits several rows. */
  label: string;
  amount: ChartAmount;
  share: string | null;
  /** The color of its field, or null when it has none. */
  color: FieldColor | null;
  /** Null for cash. */
  position: InvestmentsData["positions"][number] | null;
}

const list = new Intl.ListFormat("en-US");
export const isPositive = (amount: ChartAmount): amount is string =>
  amount !== null && !amount.startsWith("-") && /[1-9]/.test(amount);
const note = (share: string) => `${share} of the priced holdings`;

/**
 * Several accounts together, in cents. Each one shows its own amounts in cents, so a sum
 * is made of those. Rounding the exact sum instead could be a cent off from its parts.
 */
export function inCents(data: InvestmentsData): InvestmentsData {
  const { currency, portfolio } = data;
  if (!portfolio) return data;
  const add = (amounts: readonly (string | null | undefined)[], of: string) =>
    addAmounts(
      amounts.flatMap((amount) =>
        amount ? (roundAmount(amount, of) ?? []) : [],
      ),
    );
  return {
    ...data,
    accountValue:
      data.accountValue &&
      add(
        portfolio.accounts.map(({ status, account_value }) =>
          status === "counted" ? account_value?.amount : null,
        ),
        currency,
      ),
    cash:
      data.cash &&
      add(
        portfolio.cash.map(({ amount }) => amount),
        currency,
      ),
    positions: data.positions.map((position) => {
      const { value, parts } = position;
      if (!value || !parts) return position;
      const amounts = parts.map((part) => part.value?.amount);
      return {
        ...position,
        value: { ...value, amount: add(amounts, value.currency) },
      };
    }),
  };
}

/** What the account holds, in the order of its fields: largest first, then cash. */
export function readHoldings({
  currency,
  positions,
  cash: exactCash,
  portfolio,
}: Pick<InvestmentsData, "currency" | "positions" | "cash" | "portfolio">) {
  const cash = exactCash && roundAmount(exactCash, currency);
  const open = positions.filter(({ quantity }) => /[1-9]/.test(quantity));
  const labelOf = ({ name, parts = [] }: (typeof open)[number]) => {
    const accounts = (portfolio?.accounts ?? []).filter(({ account_id }) =>
      parts.some((part) => part.account_id === account_id),
    );
    return accounts.length > 0 &&
      open.filter((other) => other.name === name).length > 1
      ? `${name} in ${list.format(accounts.map((account) => account.name))}`
      : name;
  };
  const held = rankByAmount(
    open.map((position) => ({
      // One security has several rows where a sum could misstate it.
      id: `security-${position.security_id}-${position.status}-${position.value?.currency}-${position.quantity.startsWith("-")}`,
      name: position.name,
      label: labelOf(position),
      // A value is quantity times price, so it can miss the reported one by less
      // than a cent.
      amount:
        position.status === "valued" && position.value
          ? roundAmount(position.value.amount, currency)
          : null,
      position,
    })),
  );
  const known = held.filter(({ amount }) => amount !== null);
  const rows = [
    ...known,
    { id: "cash", name: "Cash", label: "Cash", amount: cash, position: null },
    ...held.filter(({ amount }) => amount === null),
  ];
  const shares = sharesOfTotal(
    rows.map(({ amount }) => amount),
    "en-US",
  );

  const drawn = known.filter(({ amount }) => isPositive(amount));
  const rest = drawn.slice(COLORS.length);
  const parts: FieldPart[] = [
    ...drawn.slice(0, COLORS.length).map(({ id, name, amount }, index) => ({
      id,
      name,
      amount,
      color: COLORS[index],
      note,
    })),
    ...(rest.length > 0
      ? [
          {
            id: "rest",
            name: rest.length === 1 ? rest[0].name : `${rest.length} more`,
            amount: addAmounts(rest.map(({ amount }) => amount!)),
            color: "gray" as const,
            note,
          },
        ]
      : []),
    { id: "cash", name: "Cash", amount: cash, color: "ivory", note },
    // They have no field, and make the other shares larger.
    ...known
      .filter(({ amount }) => !isPositive(amount))
      .map(({ id, label, amount }) => ({
        id,
        name: label,
        amount,
        color: "gray" as const,
        note,
      })),
  ];
  const colors = new Map<string, FieldColor>([
    ...drawn.map(({ id }, index) => [id, COLORS[index] ?? "gray"] as const),
    ["cash", "ivory"],
  ]);
  return {
    holdings: rows.map((row, index): Holding => ({
      ...row,
      share: shares?.[index] ?? null,
      color: colors.get(row.id) ?? null,
    })),
    ...drawFields(parts),
  };
}
