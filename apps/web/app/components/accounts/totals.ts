import type { components } from "@finance/api-client";
import { addAmounts } from "../charts/charts-format";
import { isDebt } from "./balance-label";

type Schema = components["schemas"];
type Kind = Schema["AccountType"];

export interface TotalsAccount {
  id: string;
  name: string;
  kind: Kind;
  archived_at: string | null;
  balance: Pick<Schema["Balance"], "amount" | "currency" | "as_of"> | null;
}

export type TotalsReport = Pick<Schema["Overview"], "assets" | "debts"> & {
  coverage: Schema["Coverage"];
};

/** In the order of the tiles. */
const GROUPS = [
  { id: "cash", name: "Cash", kinds: ["checking", "savings", "cash"] },
  { id: "investments", name: "Investments", kinds: ["investment"] },
  { id: "other", name: "Other assets", kinds: ["other_asset"] },
  {
    id: "debts",
    name: "Cards and loans",
    kinds: ["credit_card", "loan", "mortgage", "other_debt"],
  },
] as const satisfies { id: string; name: string; kinds: Kind[] }[];

export type GroupId = (typeof GROUPS)[number]["id"];

export interface AccountGroup<Account> {
  id: GroupId;
  name: string;
  /** Archived accounts come last. */
  accounts: Account[];
  /** What the overview counts of it. Null when none of it is known. */
  sum: string | null;
}

/** Nothing that counts has no sum, which is not zero. */
function sumOf(accounts: readonly TotalsAccount[]) {
  return accounts.length > 0
    ? addAmounts(accounts.map(({ balance }) => balance!.amount!))
    : null;
}

function agrees(sum: string | null, reported: string | null) {
  if (reported === null) return sum === null;
  const difference = addAmounts([
    sum ?? "0",
    reported.startsWith("-") ? reported.slice(1) : "-" + reported,
  ]);
  return !/[1-9]/.test(difference);
}

/**
 * The accounts in groups, with the sums that make up the overview's two sides. The two
 * are separate reads, so where they do not agree there are no sums.
 */
export function accountTotals<Account extends TotalsAccount>(
  accounts: readonly Account[],
  report: TotalsReport | null,
): {
  groups: AccountGroup<Account>[];
  sides: { assets: Account[]; debts: Account[] } | null;
} {
  const leftOut = new Set(
    report && [...report.coverage.unavailable, ...report.coverage.unsupported],
  );
  const counted = accounts.filter(
    ({ id, archived_at }) => archived_at === null && !leftOut.has(id),
  );
  const debts = counted.filter(({ kind }) => isDebt(kind));
  const assets = counted.filter(({ kind }) => !isDebt(kind));
  const sides =
    report &&
    counted.length === report.coverage.included &&
    counted.every(({ balance }) => (balance?.amount ?? null) !== null) &&
    agrees(sumOf(assets), report.assets) &&
    agrees(sumOf(debts), report.debts)
      ? { assets, debts }
      : null;
  return {
    sides,
    groups: GROUPS.map(({ id, name, kinds }) => {
      const mine = accounts.filter(({ kind }) =>
        (kinds as readonly Kind[]).includes(kind),
      );
      return {
        id,
        name,
        accounts: [
          ...mine.filter(({ archived_at }) => archived_at === null),
          ...mine.filter(({ archived_at }) => archived_at !== null),
        ],
        sum:
          sides && sumOf(counted.filter((account) => mine.includes(account))),
      };
    }).filter((group) => group.accounts.length > 0),
  };
}
