import type { components } from "@finance/api-client";

type Schemas = components["schemas"];
export type Holdings = Promise<Schemas["AccountHoldings"] | null>;
export type Portfolio = Promise<Schemas["Portfolio"] | null>;

export interface HoldingsNotice {
  text: string;
  /** Whether the owner can do something about it on Accounts. */
  atBanks: boolean;
}

/** Shown once it is known. The holdings do not wait for it. */
export type PendingNotice = Promise<HoldingsNotice | null>;

/** One account, or all of them together without an ID. */
export type View =
  { id: string; holdings: Holdings } | { id: null; portfolio: Portfolio };

export interface InvestmentsFound {
  /** The active ones, archived accounts are left out. */
  accounts: {
    id: string;
    name: string;
    /** Null also where the owner typed the account in. */
    institution: string | null;
    currency: string;
    balance: string | null;
    notice?: PendingNotice;
  }[];
  /** What the page opens on. Null without accounts. */
  start: View | null;
  /** What is missing from the page as a whole. */
  notice?: PendingNotice;
}

/** Null means that something could not be loaded. */
export interface InvestmentsSource {
  loadInvestments: () => Promise<InvestmentsFound | null>;
  loadHoldings: (id: string) => Holdings;
  loadPortfolio: () => Portfolio;
}

/** Who reported its value. What the owner typed in was reported by nobody else. */
function reporter(institution: string | null, source: string) {
  return source === "manual" ? null : institution;
}

type Listed = Pick<
  Schemas["Account"],
  "id" | "name" | "institution_name" | "source" | "currency" | "balance"
> & { mask?: string | null };

/** Accounts can share a name, and then what differs tells them apart. */
function nameAmong(row: Listed, all: readonly Listed[]) {
  const same = all.filter(({ name }) => name === row.name);
  if (same.length === 1) return row.name;
  const from = ({ source, institution_name }: Listed) =>
    source === "manual" ? "typed in" : institution_name;
  const digits = ({ mask }: Listed) => mask && `ends in ${mask}`;
  for (const detail of [from, digits]) {
    const own = detail(row);
    if (own && same.filter((one) => detail(one) === own).length === 1)
      return `${row.name} (${own})`;
  }
  return `${row.name} (${same.indexOf(row) + 1} of ${same.length})`;
}

/** The accounts as the page lists them. */
export function listed(all: readonly Listed[]) {
  return all.map((row) => ({
    id: row.id,
    name: nameAmong(row, all),
    institution: reporter(row.institution_name, row.source),
    currency: row.currency,
    balance: row.balance?.amount ?? null,
  }));
}

/** What to open: the account that was asked for, the only one, or all of them. */
export function startOn(
  accounts: readonly { id: string }[],
  asked: string | undefined,
  { loadHoldings, loadPortfolio }: Omit<InvestmentsSource, "loadInvestments">,
): View | null {
  if (accounts.length === 0) return null;
  const id =
    accounts.length === 1
      ? accounts[0].id
      : (accounts.find((account) => account.id === asked)?.id ?? null);
  return id === null
    ? { id, portfolio: loadPortfolio() }
    : { id, holdings: loadHoldings(id) };
}
