"use client";

import type { components } from "@finance/api-client";
import { Plus } from "lucide-react";
import { useRef, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { AddChoice } from "../accounts/add-choice";
import {
  AccountsLink,
  useAccountsSheet,
  type SeenBanks,
} from "../accounts/sheet-state";
import type { BankView } from "../../(shell)/accounts/bank-status";
import { PRIMARY_BUTTON_CLASS } from "../transactions/transactions.styles";
import { addAmounts } from "../charts/charts-format";
import type { TransactionRecord } from "../transactions/transactions.types";
import { PossibleCopies } from "./coverage";
import { activityScope } from "./month-so-far";
import { NetWorth, NetWorthFrame } from "./net-worth";
import { SceneAmount, Tile } from "./tile";

type Schema = components["schemas"];
type Account = Schema["DemoAccount"];
type Rows = readonly TransactionRecord[] | null | undefined;

const quietLink =
  "inline-flex min-h-11 cursor-pointer items-center rounded-lg font-semibold underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";
// Very large text gives way before a word breaks.
const title =
  "w-fit rounded-lg text-[min(1.875rem,9vw)] leading-tight font-extrabold tracking-tight wrap-anywhere focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink";

/** Whether the bank is still to say what the account holds. */
export function isArriving(account: Account, banks: SeenBanks["list"]) {
  if (
    account.source === "manual" ||
    account.archived_at !== null ||
    account.balance?.amount != null
  )
    return false;
  // Until they are known, nothing says that something is wrong.
  if (!banks) return banks === undefined;
  const bank = banks.find((one) =>
    one.accounts.some(({ account_id }) => account_id === account.id),
  );
  // One that has answered without a balance may never send any.
  return bank?.state === "active" && bank.last_success_at === null;
}

/** The accounts whose first balance is on its way, by id. */
export const arrivingOf = (
  accounts: readonly Account[] | null,
  banks: SeenBanks["list"],
) =>
  new Set(
    accounts?.filter((one) => isArriving(one, banks)).map(({ id }) => id),
  );

/** Hills without data, which rise a little higher than under a figure. */
function Landscape() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 960 90"
      preserveAspectRatio="none"
      className="absolute inset-0 size-full"
    >
      <path className="fill-mist" d="M0 33Q170 -14 400 45T960 20V90H0Z" />
      <path className="fill-hill" d="M0 55C260 120 520 -35 960 53V90H0Z" />
      <path className="fill-night" d="M0 74C300 33 530 115 960 62V90H0Z" />
    </svg>
  );
}

function Welcome({
  refusal,
  onLater,
}: {
  refusal: string | null;
  onLater: () => void;
}) {
  const sheet = useAccountsSheet();
  return (
    <section aria-label="Welcome" className="grid grid-cols-1 gap-4">
      <NetWorthFrame landscape={<Landscape />}>
        <h2 className={title}>Welcome to aadaa</h2>
        <p className="mt-2 leading-7">
          Add your first account to see your money in one place.
        </p>
      </NetWorthFrame>
      <AddChoice welcome notBank={refusal} onPick={(way) => sheet?.add(way)} />
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 px-1 text-sm">
        <p className="text-muted">Read-only · aadaa can’t move your money.</p>
        <button type="button" onClick={onLater} className={quietLink}>
          Maybe later
        </button>
      </div>
    </section>
  );
}

function AddFirst() {
  const sheet = useAccountsSheet();
  return (
    <button
      type="button"
      onClick={() => sheet?.add()}
      className={PRIMARY_BUTTON_CLASS + " self-center"}
    >
      <Plus size={16} aria-hidden />
      Add account
    </button>
  );
}

// “Maybe later” counts until the person signs out or loads the page again. It is only in
// this tab's memory, so nothing more is stored about anyone.
let skippedBy: string | null | undefined;
function skipFor(owner: string | null | undefined) {
  skippedBy = owner;
}

/** Someone without any account or bank. */
function NewHere({
  owner,
  refusal,
}: {
  owner?: string | null;
  refusal: string | null;
}) {
  const [skipped, setSkipped] = useState(!!owner && skippedBy === owner);
  const heading = useRef<HTMLHeadingElement>(null);
  if (!skipped)
    return (
      <Welcome
        refusal={refusal}
        onLater={() => {
          skipFor(owner);
          flushSync(() => setSkipped(true));
          heading.current?.focus();
        }}
      />
    );
  return (
    <>
      <NetWorthFrame landscape={<Landscape />}>
        <h2 ref={heading} tabIndex={-1} className={title}>
          Nothing here yet
        </h2>
        <p className="mt-2 leading-7">
          Your balances and activity will appear here when you add an account.
        </p>
      </NetWorthFrame>
      <Tile name="Accounts" size="" action={<AddFirst />}>
        {null}
      </Tile>
    </>
  );
}

function bankNews(bank: BankView, hasAccounts: boolean) {
  switch (bank.state) {
    case "reauth_required":
      return "Your bank asks you to sign in again before your first balances arrive.";
    case "paused":
      return "Several updates failed, so aadaa stopped trying.";
    default:
      if (!bank.updating && bank.last_update_failed)
        return "The first update did not work. aadaa tries again by itself.";
      return !bank.updating && bank.last_success_at && !hasAccounts
        ? "It has not shown aadaa any account yet."
        : "Your first balances are on the way. You can leave this page.";
  }
}

/** A bank that is connected, and what is still to come from it. */
function FirstBank({
  bank,
  hasAccounts,
}: {
  /** Null while a sign-in may still have worked. */
  bank: BankView | null;
  hasAccounts: boolean;
}) {
  return (
    <NetWorthFrame landscape={<Landscape />}>
      <h2 className={title}>
        {bank
          ? `${bank.institution_name ?? "Your bank"} connected`
          : "Finishing your bank connection"}
      </h2>
      <p className="mt-2 leading-7">
        {bank
          ? bankNews(bank, hasAccounts)
          : "This can take a minute. You can leave this page."}
      </p>
      {!hasAccounts && (
        <AccountsLink className={quietLink + " mt-1"}>
          Manage banks & accounts
        </AccountsLink>
      )}
    </NetWorthFrame>
  );
}

/** How many purchases there are, if these are all of them and nothing else. */
function countOf(rows: Rows, spending: string) {
  if (!rows?.length || rows.some(({ currency }) => currency !== "USD"))
    return null;
  const rest = addAmounts([spending, ...rows.map(({ amount }) => amount)]);
  if (/[1-9]/.test(rest)) return null;
  return `${rows.length} ${rows.length === 1 ? "transaction" : "transactions"}`;
}

/** Purchases from a file say nothing about what is in the account. */
function Imported({
  spending,
  scope,
  rows,
}: {
  spending: string;
  /** Which accounts it is from, unless that is all of them. */
  scope: string | null;
  rows: Rows;
}) {
  return (
    <NetWorthFrame className="@container">
      <h2 className="font-semibold sm:text-lg">Imported spending</h2>
      <SceneAmount amount={spending} />
      <p className="mt-1.5 text-sm leading-6">
        {[scope, countOf(rows, spending), "No balance supplied"]
          .filter(Boolean)
          .join(" · ")}
      </p>
    </NetWorthFrame>
  );
}

/**
 * What the top of Overview shows before there is any balance. Once one is known, or when
 * nothing here applies, it is what every visit shows.
 */
export function FirstVisit({
  owner,
  report,
  accounts,
  banks,
  arriving,
  flow,
  latest,
  children,
}: {
  owner?: string | null;
  report: Pick<Schema["Overview"], "net_worth" | "warnings">;
  /** With the archived ones. Undefined while they load, null when that failed. */
  accounts: readonly Account[] | null | undefined;
  /** Left out until the sheet has begun to read them. */
  banks?: SeenBanks;
  arriving: ReadonlySet<string>;
  /** The spending of the last year. */
  flow: Pick<Schema["CashFlow"], "total" | "coverage"> | null | undefined;
  /** The latest transactions. */
  latest: Rows;
  children: ReactNode;
}) {
  if (!accounts || report.net_worth !== null) return children;
  const copies = <PossibleCopies warnings={report.warnings} />;
  const open = banks?.list?.filter(
    ({ state }) => state !== "disconnected" && state !== "disconnecting",
  );
  if (accounts.length === 0) {
    // Nobody is new before their banks are known to be none.
    if (banks?.list === undefined) return <NetWorth />;
    if (banks.list === null) return children;
    if (open?.length) return <FirstBank bank={open[0]} hasAccounts={false} />;
    if (banks.expected) return <FirstBank bank={null} hasAccounts={false} />;
    return <NewHere owner={owner} refusal={banks.refusal} />;
  }
  if (arriving.size > 0) {
    const bank = open?.find((one) =>
      one.accounts.some(({ account_id }) => arriving.has(account_id)),
    );
    if (banks?.list === undefined) return <NetWorth />;
    return bank ? (
      <>
        <FirstBank bank={bank} hasAccounts />
        {copies}
      </>
    ) : (
      children
    );
  }
  const active = accounts.filter(({ archived_at }) => archived_at === null);
  const spending = flow?.total.spending;
  // The spending is that of every account, so none of it may come from a bank.
  return active.length > 0 &&
    accounts.every(({ source }) => source === "manual") &&
    active.every(({ balance }) => balance?.amount == null) &&
    spending &&
    Number(spending) > 0 ? (
    <>
      <Imported
        spending={spending}
        scope={activityScope(flow, active)}
        rows={latest}
      />
      {copies}
    </>
  ) : (
    children
  );
}

/** For a screen reader, what has arrived since it was last said. */
export function arrivalNews(
  { included, total }: Schema["Coverage"],
  arriving: number,
) {
  if (arriving === 0)
    return included === total ? "Your balances are up to date." : "";
  return included === 0
    ? "Your first balances are on the way."
    : `${included} of ${total} balances received.`;
}
