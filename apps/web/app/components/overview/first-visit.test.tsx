import type { ComponentProps } from "react";
import { renderToStaticMarkup as render } from "react-dom/server";
import { expect, it } from "vitest";
import type { BankView } from "../../(shell)/accounts/bank-status";
import { arrivalNews, arrivingOf, FirstVisit, isArriving } from "./first-visit";

type Props = ComponentProps<typeof FirstVisit>;
type Account = NonNullable<Props["accounts"]>[number];

const account = (id: string, more: Partial<Account> = {}): Account => ({
  id,
  name: `Synthetic ${id}`,
  kind: "checking",
  archived_at: null,
  balance: null,
  currency: "USD",
  institution_name: "Synthetic Harbor Bank",
  source: "plaid",
  ...more,
});
const bank = (more: Partial<BankView> = {}, ...ids: string[]) =>
  ({
    institution_name: "Synthetic Harbor Bank",
    state: "active",
    updating: true,
    last_update_failed: false,
    last_success_at: null,
    accounts: ids.map((account_id) => ({ account_id })),
    ...more,
  }) as unknown as BankView;
const seen = (list?: BankView[] | null, more = {}) => ({
  list,
  refusal: null,
  expected: false,
  ...more,
});
const nothing = { included: 0, total: 0, unavailable: [], unsupported: [] };
const USUAL = "The usual Overview";

function show({
  net = null,
  warnings = [],
  ...props
}: Partial<Props> & {
  net?: string | null;
  warnings?: Props["report"]["warnings"];
}) {
  const accounts = props.accounts;
  return render(
    <FirstVisit
      owner="synthetic"
      report={{ net_worth: net, warnings }}
      accounts={accounts}
      arriving={arrivingOf(accounts ?? null, props.banks?.list)}
      flow={null}
      latest={null}
      {...props}
    >
      {USUAL}
    </FirstVisit>,
  );
}

it("welcomes only someone who truly has nothing", () => {
  const html = show({ accounts: [], banks: seen([]) });
  expect(html).toContain("Welcome to aadaa");
  for (const way of ["Connect a bank", "Upload a file", "Enter by hand"])
    expect(html).toContain(way);
  expect(html).not.toMatch(/\$|Unavailable/);
  // A bank that was disconnected brings nothing any more.
  const gone = seen([bank({ state: "disconnected" })]);
  expect(show({ accounts: [], banks: gone })).toContain("Welcome");
});

it("keeps the other ways when no bank can be connected", () => {
  const banks = seen([], { refusal: "Bank connections are not available." });
  const html = show({ accounts: [], banks });
  expect(html).toContain("Bank connections are not available.");
  expect(html).toContain("Upload a file");
  expect(html).toContain("Enter by hand");
});

it.each<[string, Partial<Props>, string]>([
  ["accounts that load", { accounts: undefined, banks: seen([]) }, USUAL],
  ["accounts that failed", { accounts: null, banks: seen([]) }, USUAL],
  ["banks that nobody asked for yet", { accounts: [] }, "Loading net worth"],
  ["banks that load", { accounts: [], banks: seen() }, "Loading net worth"],
  ["banks that failed", { accounts: [], banks: seen(null) }, USUAL],
  [
    "a bank without accounts",
    { accounts: [], banks: seen([bank()]) },
    "Synthetic Harbor Bank connected",
  ],
  [
    "a sign-in without an answer",
    { accounts: [], banks: seen([], { expected: true }) },
    "Finishing your bank connection",
  ],
  [
    "an archived account",
    { accounts: [account("a", { archived_at: "2026-12-01T00:00:00Z" })] },
    USUAL,
  ],
])("never takes %s for a first visit", (_, props, text) => {
  const html = show(props);
  expect(html).toContain(text);
  expect(html).not.toContain("Welcome");
});

it("tells what the first bank is doing", () => {
  const accounts = [account("a")];
  const told = (more: Partial<BankView>) =>
    show({ accounts, banks: seen([bank(more, "a")]) });
  expect(told({})).toContain("on the way");
  expect(told({ updating: false, last_update_failed: true })).toContain(
    "tries again by itself",
  );
  // The usual page says what to do about these.
  expect(told({ state: "reauth_required" })).toBe(USUAL);
  expect(told({ state: "paused" })).toBe(USUAL);
  // Once anything is known, it shows.
  expect(show({ accounts, banks: seen([bank({}, "a")]), net: "5.00" })).toBe(
    USUAL,
  );
});

it("knows which accounts still wait for their bank", () => {
  const one = account("a");
  const updated = { last_success_at: "2026-12-01T00:00:00Z" };
  expect(isArriving(one, undefined)).toBe(true);
  expect(isArriving(one, null)).toBe(false);
  expect(isArriving(one, [])).toBe(false);
  expect(isArriving(one, [bank({}, "a")])).toBe(true);
  expect(isArriving(one, [bank({}, "b")])).toBe(false);
  // A bank that has answered without a balance is not about to send one.
  for (const more of [{}, { updating: false }, { last_update_failed: true }])
    expect(isArriving(one, [bank({ ...updated, ...more }, "a")])).toBe(false);
  expect(isArriving(account("a", { source: "manual" }), undefined)).toBe(false);
});

const spent = (included: number, ...unsupported: string[]) =>
  ({
    total: { spending: "53.60" },
    coverage: { included, unavailable: [], unsupported },
  }) as unknown as Props["flow"];
const flow = spent(1);
const purchase = (amount: string, currency = "USD") =>
  ({ amount, currency }) as NonNullable<Props["latest"]>[number];

it("never calls imported purchases a balance", () => {
  const accounts = [account("a", { source: "manual" })];
  const latest = [purchase("-48.20"), purchase("-5.40")];
  const html = show({ accounts, flow, latest });
  expect(html).toContain("Imported spending");
  expect(html).toContain("2 transactions · No balance supplied");
  expect(html).not.toMatch(/net worth/i);
  expect(show({ accounts })).toBe(USUAL);
});

it("says whose spending it is while another currency is left out", () => {
  const accounts = [
    account("a", { source: "manual", name: "Everyday checking" }),
    account("b", { source: "manual", name: "Travel money", currency: "EUR" }),
  ];
  const latest = [purchase("-53.60"), purchase("-9.50", "EUR")];
  expect(show({ accounts, flow: spent(1, "b"), latest })).toContain(
    "Everyday checking only · No balance supplied",
  );
});

it("counts only transactions that add up to the spending", () => {
  const accounts = [account("a", { source: "manual" })];
  for (const latest of [
    null,
    [],
    [purchase("-48.20")],
    [purchase("-48.20"), purchase("-5.40"), purchase("900.00")],
    [purchase("-48.20"), purchase("-5.40", "EUR")],
  ])
    expect(show({ accounts, flow, latest })).not.toContain("transaction");
});

it("calls nothing imported that may come from a bank, or beside a balance", () => {
  const manual = account("a", { source: "manual" });
  const archived = account("b", { archived_at: "2026-12-01T00:00:00Z" });
  expect(show({ accounts: [manual, archived], flow })).toBe(USUAL);
  const euros = account("c", {
    source: "manual",
    balance: { amount: "2000.00", currency: "EUR" } as Account["balance"],
  });
  expect(show({ accounts: [manual, euros], flow })).toBe(USUAL);
});

it("still asks about accounts that may be copies", () => {
  const warnings: Props["report"]["warnings"] = [
    {
      code: "possible_copies",
      message: "One account may be a copy.",
      account_ids: [],
      transaction_ids: [],
    },
  ];
  const manual = account("a", { source: "manual" });
  for (const props of [
    { accounts: [manual], flow },
    { accounts: [account("a")], banks: seen([bank({}, "a")]) },
  ])
    expect(show({ ...props, warnings })).toContain("Answer the question");
});

it("says what has arrived", () => {
  const of = (included: number, total: number) => ({
    ...nothing,
    included,
    total,
  });
  expect(arrivalNews(of(0, 2), 2)).toContain("on the way");
  expect(arrivalNews(of(1, 2), 1)).toBe("1 of 2 balances received.");
  expect(arrivalNews(of(2, 2), 0)).toBe("Your balances are up to date.");
  expect(arrivalNews(of(1, 2), 0)).toBe("");
});
