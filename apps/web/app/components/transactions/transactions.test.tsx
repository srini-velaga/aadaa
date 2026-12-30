import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  EMPTY_TRANSACTION_FILTERS,
  TransactionDetail,
  TransactionFiltersForm,
  TransactionResults,
  describeExclusion,
  formatTransactionAmount,
  initialExplorerState,
  latestVersion,
  explorerReducer,
  findDateProblem,
  resolveFilters,
  syntheticTransactionAccounts,
  syntheticTransactionCategories,
  syntheticTransactions,
  type ExplorerState,
  type TransactionDetailProps,
  type TransactionPage,
  type TransactionRecord,
  type TransactionTransfer,
  type TransferSaveStatus,
} from ".";
import { displayRows, transactionSign } from "./transaction-sign";
import { RuleMatches } from "./rule-matches";
import {
  categoryEffect,
  totalName,
  transactionName,
} from "./transactions.format";
import type { RulePreview, UnlinkedCard } from "./transactions.types";
import { categories } from "../../(shell)/transactions/filters";

const noop = () => {};

const [template] = syntheticTransactions;

function record(overrides: Partial<TransactionRecord>): TransactionRecord {
  return {
    ...template,
    id: "txn-test",
    status: "posted",
    exclusion: null,
    categoryOverride: null,
    ...overrides,
  };
}

function page(overrides: Partial<TransactionPage> = {}): TransactionPage {
  return { items: [], nextCursor: null, coverageGaps: [], ...overrides };
}

function ready(
  items: readonly TransactionRecord[],
  overrides: Partial<ExplorerState> = {},
): ExplorerState {
  return { ...initialExplorerState, phase: "ready", items, ...overrides };
}

function renderResults(
  state: ExplorerState,
  accounts:
    typeof syntheticTransactionAccounts | null = syntheticTransactionAccounts,
): string {
  return renderToStaticMarkup(
    <TransactionResults
      state={state}
      accounts={accounts}
      categories={syntheticTransactionCategories}
      onOpen={noop}
      onLoadMore={noop}
      onRetry={noop}
    />,
  );
}

function renderDetail(
  transaction: TransactionRecord,
  props: Partial<TransactionDetailProps> = {},
): string {
  return renderToStaticMarkup(
    <TransactionDetail
      transaction={transaction}
      accounts={syntheticTransactionAccounts}
      categories={syntheticTransactionCategories}
      onSave={noop}
      onClose={noop}
      {...props}
    />,
  );
}

it("shows matched moves once and keeps the direction in either order", () => {
  const [out, incoming] = syntheticTransactions.slice(4, 6);
  for (const items of [
    [out, incoming],
    [incoming, out],
  ]) {
    const html = renderResults(ready(items));
    expect(html).toContain(
      "Showing all 2 transactions. 1 move between your accounts is one row.",
    );
    expect(html).toContain(
      "Pinecrest Household Checking to Birch Rainy Day Savings",
    );
    expect(html).toContain('data-transaction-id="' + items[0].id + '"');
    expect(html).not.toContain('data-transaction-id="' + items[1].id + '"');
    expect(html).toContain("Moved </span>$300.00");
  }
  expect(renderResults(ready([out]))).toMatch(
    /To Birch Rainy Day Savings.*Money out <\/span>-\$300/,
  );
  expect(renderResults(ready([incoming]))).toMatch(
    /From Pinecrest Household Checking.*Money in <\/span>\+\$300/,
  );
});

it.each([
  ["-300.0", "300.00"],
  ["-300", "300.000"],
  ["-0.50", "0.5"],
])("joins %s and %s, which differ only in trailing zeros", (sent, received) => {
  const [out, incoming] = syntheticTransactions.slice(4, 6);
  expect(
    displayRows([
      { ...out, amount: sent },
      { ...incoming, amount: received },
    ]),
  ).toHaveLength(1);
});

it("keeps apart amounts that differ in a digit that counts", () => {
  const [out, incoming] = syntheticTransactions.slice(4, 6);
  for (const received of ["30", "3000", "300.01", "300.10"])
    expect(
      displayRows([
        { ...out, amount: "-300" },
        { ...incoming, amount: received },
      ]),
    ).toHaveLength(2);
});

it("keeps each account's signed details and a way back to the other side", () => {
  const [out, incoming] = syntheticTransactions.slice(9, 11);
  for (const [transaction, other, amount, name] of [
    [out, incoming, "-$75.00", "Harbor Rewards Card"],
    [incoming, out, "+$75.00", "Pinecrest Household Checking"],
  ] as const) {
    const html = renderDetail(transaction, { other, onSwitch: noop });
    expect(html).toContain(
      "Pinecrest Household Checking to Harbor Rewards Card",
    );
    expect(html).toContain(amount);
    expect(html).toContain(`See the other side, ${name}`);
  }
});

it("keeps both rows unless both posted sides agree", () => {
  const [out, incoming] = syntheticTransactions.slice(9, 11);
  const [pair] = incoming.transfers!;
  const changes: Partial<TransactionRecord>[] = [
    { status: "pending" },
    { exclusion: null },
    { exclusion: { kind: "left_out_by_owner", counterpartAccountId: null } },
    { transfers: undefined },
    { transfers: [{ ...pair, state: "review" }] },
    { transfers: [{ ...pair, state: "separate" }] },
    { transfers: [{ ...pair, other: { ...pair.other, id: "different" } }] },
    { amount: "75.01" },
    { amount: "-75.00" },
    { amount: "?" },
    { currency: "EUR" },
  ];
  for (const change of changes) {
    const html = renderResults(ready([out, { ...incoming, ...change }]));
    expect(html.match(/data-transaction-id=/g)).toHaveLength(2);
    expect(html).not.toContain("Moved ");
  }
  const all = renderResults(ready(syntheticTransactions));
  expect(all).toContain(
    "Showing all 30 transactions. 2 moves between your accounts are one row each.",
  );
  expect(all).toContain("Moved </span>$75.00");
  expect(all).not.toContain("Not counted");
});

it.each([
  ["income", "-1", "income"],
  [null, "1", "income"],
  ["transfer", "-1", "spending"],
  ["shopping", "1", "spending"],
] as const)("names the total for %s and %s", (ruleCategory, amount, total) => {
  const item = record({
    providerCategory: null,
    ruleCategory,
    amount,
    exclusion: { kind: "left_out_by_owner", counterpartAccountId: null },
  });
  expect(renderResults(ready([item]))).toContain(
    `Not in ${total}, your choice`,
  );
  expect(renderDetail(item, { onLeaveOut: noop })).toContain(
    `Count in ${total}`,
  );
});

it("uses spending for a refund", () => {
  const refund = record({ amount: "20.00", providerCategory: "shopping" });
  expect(renderDetail(refund, { onLeaveOut: noop })).toContain(
    "Don’t count in spending",
  );
  expect(
    renderResults(
      ready([
        {
          ...refund,
          exclusion: { kind: "left_out_by_owner", counterpartAccountId: null },
        },
      ]),
    ),
  ).toContain("Not in spending, your choice");
});

describe("the name of a transaction", () => {
  const name = (merchant: string | null, label?: string, namesAccount = true) =>
    transactionName(
      {
        merchant,
        exclusion: label
          ? { kind: "internal_transfer", counterpartAccountId: null }
          : null,
      },
      label ? { label, namesAccount } : null,
    );

  it("makes a bank's own text readable and leaves names alone", () => {
    expect(name("Corner market 5")).toBe("Corner market 5");
    expect(name("IKEA")).toBe("IKEA");
    expect(name("NETFLIX")).toBe("Netflix");
    expect(name("BIRCH CAFE 0042")).toBe("Birch Cafe");
    expect(name("MAPLE MKT #12045 POS")).toBe("Maple MKT");
    expect(name("SQ *GARDEN CAFÉ")).toBe("SQ *Garden Café");
    expect(name("CVS PHARMACY")).toBe("CVS Pharmacy");
    expect(name("ÉCOLE DU SUD")).toBe("École Du Sud");
    expect(name("ÅHLÉNS CITY")).toBe("Åhléns City");
    expect(name("ÜBER Eats")).toBe("ÜBER Eats");
    expect(name("CHECK 1042")).toBe("Check 1042");
    expect(name("CROSS_ACCOUNT_TRANSFER")).toBe("Cross Account Transfer");
    expect(name("0042 1204")).toBe("0042 1204");
    expect(name("___")).toBe("___");
    expect(name(null)).toBe("Unknown merchant");
  });

  it("calls a transfer without a readable name after its other account", () => {
    expect(name("CROSS_ACCOUNT_TRANSFER", "To Savings")).toBe("To Savings");
    expect(name(null, "From Savings")).toBe("From Savings");
    // Which account is not known, so the bank's text says more.
    expect(name("CEDAR BROKERAGE TRANSFER", "Own transfer", false)).toBe(
      "Cedar Brokerage Transfer",
    );
    expect(name(null, "Own transfer", false)).toBe("Own transfer");
    expect(name("Transfer to Savings", "To Savings")).toBe(
      "Transfer to Savings",
    );
  });

  it("keeps the bank's text in the details, and only where it differs", () => {
    const raw = renderDetail(record({ merchant: "BIRCH CAFE 0042" }));
    expect(raw).toMatch(/<h2[^>]*>Birch Cafe</);
    expect(raw).toMatch(
      /Original bank description<\/dt><dd[^>]*>BIRCH CAFE 0042</,
    );
    expect(renderDetail(record({ merchant: "Birch Cafe" }))).not.toContain(
      "Original bank description",
    );
  });
});

describe("transaction amounts", () => {
  it("keeps every digit of a decimal string and shows direction", () => {
    expect(formatTransactionAmount("-75.00", "USD")).toBe("-$75.00");
    expect(formatTransactionAmount("2450.10", "USD")).toBe("+$2,450.10");
    expect(formatTransactionAmount("9007199254740993.25", "USD")).toBe(
      "+$9,007,199,254,740,993.25",
    );
    expect(formatTransactionAmount("-0.123456789012345678", "USD")).toBe(
      "-$0.123456789012345678",
    );
    expect(formatTransactionAmount("0.00", "EUR")).toBe("€0.00");
    expect(formatTransactionAmount("-0.00", "USD")).toBe("$0.00");
    expect(formatTransactionAmount("1500", "JPY")).toBe("+¥1,500");
    expect(formatTransactionAmount("-12.50", "EUR")).toBe("-€12.50");
    expect(formatTransactionAmount("-6.75", "ZZZ")).toBe("-6.75 ZZZ");
    expect(formatTransactionAmount("6.75", "ZZZ")).toBe("+6.75 ZZZ");
  });

  it("reports an unreadable amount instead of inventing zero", () => {
    expect(formatTransactionAmount("", "USD")).toBeNull();
    expect(formatTransactionAmount("1e3", "USD")).toBeNull();
    const html = renderResults(ready([record({ amount: "NaN" })]));
    expect(html).toContain("Amount unavailable");
    expect(html).not.toContain("0.00");
  });

  it("never converts amounts to numbers", () => {
    const sources = readdirSync(__dirname).filter(
      (name) => /\.tsx?$/.test(name) && !name.includes(".test."),
    );
    expect(sources.length).toBeGreaterThan(5);
    for (const name of sources) {
      const source = readFileSync(resolve(__dirname, name), "utf8");
      expect(source, name).not.toMatch(
        /\bNumber\(|parseFloat|parseInt|Intl\.NumberFormat|\+\s*\w+\.amount/,
      );
      expect(source, name).not.toMatch(/api-client|\bfetch\s*\(/);
    }
  });
});

describe("transaction list", () => {
  it("lists pending items in their own section", () => {
    const html = renderResults(
      ready([
        record({ id: "a", merchant: "Pending Cafe", status: "pending" }),
        record({ id: "b", merchant: "Posted Grocer" }),
      ]),
    );
    const pending = html.indexOf(">Pending<");
    const posted = html.indexOf(">Posted<");
    expect(pending).toBeGreaterThan(-1);
    expect(posted).toBeGreaterThan(pending);
    const pendingSection = html.slice(pending, posted);
    expect(pendingSection).toContain("Pending Cafe");
    expect(pendingSection).not.toContain("Posted Grocer");
    expect(html.slice(posted)).toContain("Posted Grocer");
  });

  it("gives the full reason for a transfer or card payment in the detail only", () => {
    const transfer = record({
      amount: "-300.00",
      exclusion: {
        kind: "internal_transfer",
        counterpartAccountId: "acct-synth-savings",
      },
    });
    const cardPayment = record({
      amount: "-75.00",
      exclusion: {
        kind: "card_payment",
        counterpartAccountId: "acct-synth-credit-card",
      },
    });
    const transferReason = describeExclusion(
      transfer,
      syntheticTransactionAccounts,
      syntheticTransactionCategories,
    );
    const paymentReason = describeExclusion(
      cardPayment,
      syntheticTransactionAccounts,
      syntheticTransactionCategories,
    );
    expect(transferReason).toContain("to Birch Rainy Day Savings");
    expect(transferReason).toContain("not income or spending");
    expect(paymentReason).toContain("Harbor Rewards Card");
    expect(paymentReason).toContain("already counted");
    expect(renderDetail(transfer)).toContain(transferReason);
    const list = renderResults(ready([transfer, cardPayment]));
    expect(list).toMatch(
      /To Birch Rainy Day Savings<.*To Harbor Rewards Card</,
    );
    expect(list).not.toContain(transferReason);
    expect(renderDetail(cardPayment)).toContain(paymentReason);
    expect(
      describeExclusion(
        record({
          amount: "300.00",
          exclusion: { kind: "internal_transfer", counterpartAccountId: null },
        }),
        syntheticTransactionAccounts,
        syntheticTransactionCategories,
      ),
    ).not.toContain("null");
  });

  it("distinguishes loading, failed, no history and no match", () => {
    const loading = renderResults(initialExplorerState);
    expect(loading).toContain("Loading transactions");
    expect(loading).toContain('aria-busy="true"');

    const failed = renderResults({
      ...initialExplorerState,
      phase: "failed",
      error: "The list is not available right now.",
    });
    expect(failed).toContain('role="alert"');
    expect(failed).toContain("The list is not available right now.");
    expect(failed).toContain("Try again");
    expect(failed).not.toContain("No transactions");

    expect(renderResults(ready([]))).toContain("No transactions yet");

    const noMatch = renderResults(
      ready([], {
        applied: {
          ...EMPTY_TRANSACTION_FILTERS,
          search: "zzz",
          accountId: "acct-synth-credit-card",
        },
      }),
    );
    expect(noMatch).toContain("No matching transactions");
    // The way back stands beside the filters.
    expect(noMatch).not.toContain("<button");
  });

  it("names accounts with missing data even when nothing matched", () => {
    const coverageGaps = [
      { accountId: "acct-synth-credit-card", count: 2 },
      { accountId: null, count: 1 },
    ];
    for (const items of [[], [record({})]]) {
      const html = renderResults(ready(items, { coverageGaps }));
      expect(html).toContain("Some transactions may be missing");
      expect(html).toContain(
        "Harbor Rewards Card: 2 bank transactions could not be saved",
      );
      expect(html).toContain(
        "An account that was not added here: 1 bank transaction could not be saved",
      );
      // The status must not claim that the list is complete.
      expect(html).not.toContain("Showing all");
      expect(html).not.toContain("once an account has activity");
    }
  });

  it("offers load more only when there is a cursor and keeps rows if it fails", () => {
    const rows = [record({ merchant: "Still Here" })];
    expect(renderResults(ready(rows))).not.toContain("Load more");
    expect(renderResults(ready(rows, { nextCursor: "opaque" }))).toContain(
      "Load more",
    );
    const failed = renderResults(
      ready(rows, {
        nextCursor: "opaque",
        more: "failed",
        moreError: "The next page did not load.",
      }),
    );
    expect(failed).toContain("Still Here");
    expect(failed).toContain("The next page did not load.");
    expect(failed).toContain("Try loading more again");
  });
});

describe("transaction table", () => {
  it("groups the same day once per status and preserves the sign of refunds", () => {
    const html = renderResults(
      ready([
        record({
          status: "pending",
          exclusion: { kind: "pending", counterpartAccountId: null },
        }),
        record({ id: "b", amount: "20.00", providerCategory: "shopping" }),
        record({ id: "c", providerCategory: "health" }),
        record({ id: "d", date: "2026-12-22" }),
      ]),
    );
    expect(html.match(/scope="rowgroup"/g)).toHaveLength(3);
    expect(html).toMatch(
      /Dec 23, 2026<\/time> · Pending.*lucide-clock.*Dec 23, 2026<\/time><.*Money in <\/span>\+\$20.00.*Dec 22, 2026<\/time></,
    );
    expect(html.match(/bg-shopping-tint/g)).toHaveLength(1);
    expect(html.match(/bg-health-tint/g)).toHaveLength(1);
  });
  it("keeps its roles, and says a phone's line only once", () => {
    const html = renderResults(ready([record({})]));
    expect(html.match(/role="columnheader"/g)).toHaveLength(5);
    expect(html.match(/role="row"/g)).toHaveLength(3);
    expect(html.match(/role="cell"/g)).toHaveLength(5);
    expect(html).toMatch(
      /<p aria-hidden="true"[^>]*>Dining · Harbor Rewards Card/,
    );
  });
});

describe("transaction edge cases", () => {
  it("leaves out the direction of a transfer when the amount is unreadable", () => {
    const describeWith = (
      kind: "internal_transfer" | "card_payment",
      amount: string,
    ) =>
      describeExclusion(
        record({
          amount,
          exclusion: { kind, counterpartAccountId: "acct-synth-savings" },
        }),
        syntheticTransactionAccounts,
        syntheticTransactionCategories,
      );
    for (const amount of ["NaN", "", "0.00"]) {
      for (const kind of ["internal_transfer", "card_payment"] as const) {
        expect(describeWith(kind, amount)).toContain(
          "with Birch Rainy Day Savings",
        );
      }
    }
  });

  it("keeps looking when an empty page still has a cursor", () => {
    const html = renderResults(ready([], { nextCursor: "opaque" }));
    expect(html).toMatch(
      /role="status" class="text-sm text-muted">[^<]*Load more to keep looking/,
    );
    expect(html).not.toContain("No transactions yet");
    expect(html).not.toContain("No matching transactions");
  });

  it("includes the exclusion reason in the row's description", () => {
    const html = renderResults(
      ready([
        record({
          exclusion: { kind: "card_payment", counterpartAccountId: null },
        }),
      ]),
    );
    const ids = html.match(/aria-describedby="([^"]+)"/)?.[1].split(" ") ?? [];
    expect(ids).toHaveLength(6);
    for (const id of ids) expect(html).toContain(`id="${id}"`);
    expect(html).toMatch(new RegExp(`id="${ids[5]}"((?!</td>).)*Card payment`));
  });
});

describe("transaction detail", () => {
  it("explains read-only categories and missing merchants", () => {
    const transaction = record({ merchant: null });
    const html = renderToStaticMarkup(
      <TransactionDetail
        transaction={transaction}
        accounts={[]}
        categories={[]}
        onClose={noop}
      />,
    );
    expect(renderResults(ready([transaction]))).toContain("Unknown merchant");
    expect(html).toContain("Unknown merchant");
    expect(html).toContain("Category edits are not available yet");
    expect(html).not.toMatch(/Statement text|Save category|<select/);
  });

  it.each([
    ["pending", "Pending", "does not count until it posts"],
    [
      "unsupported_currency",
      "Other currency",
      "does not count because its currency is not supported",
    ],
    ["uncategorized", "No category", "does not count until it has a category"],
    [
      "left_out_by_owner",
      "Not in spending, your choice",
      "You chose not to count this transaction in spending",
    ],
    ["not_counted_category", "Not in spending", "kept apart from income"],
  ] as const)("explains %s in the list and detail", (kind, short, reason) => {
    const transaction = record({
      exclusion: { kind, counterpartAccountId: null },
    });
    const list = renderResults(ready([transaction]));
    expect(list).toContain(short);
    expect(list).toContain("font-normal text-muted");
    expect(list).toMatch(/width="14" height="14".*aria-hidden="true"/);
    expect(renderDetail(transaction)).toContain(short);
    expect(renderDetail(transaction)).toContain(reason);
  });

  it("does not assume purchases are counted for an unmatched payment", () => {
    const reason = describeExclusion(
      record({
        exclusion: { kind: "card_payment", counterpartAccountId: null },
      }),
      [],
      syntheticTransactionCategories,
    );
    expect(reason).toContain("card payment");
    expect(reason).not.toContain("already counted");
  });

  it("keeps the original category visible beside the person's choice", () => {
    const html = renderDetail(
      record({ providerCategory: "groceries", categoryOverride: "dining" }),
    );
    expect(html).toContain("Original category");
    expect(html).toContain("Use original (Groceries)");
    expect(html).toMatch(/<option value="dining" selected="">/);
  });

  it("keeps a saved category that is no longer offered", () => {
    const html = renderDetail(record({ categoryOverride: "retired-id" }));
    expect(html).toMatch(/<option value="retired-id" selected="">/);
  });
});

describe("a category that the person added", () => {
  const pets = "00000000-0000-0000-0000-000000000901";
  const trips = "00000000-0000-0000-0000-000000000902";
  const refunds = "00000000-0000-0000-0000-000000000903";
  const categories = [
    ...syntheticTransactionCategories,
    { id: pets, label: "pets", spending: true, own: "spending" },
    { id: trips, label: "Shared trips", spending: false, own: "not_counted" },
    { id: refunds, label: "Refunds", spending: false, own: "income" },
  ] as const;

  it("can be made where a category is chosen", () => {
    const row = record({});
    expect(renderDetail(row)).not.toContain("New category…");
    const html = renderDetail(row, {
      categories,
      onAddCategory: async () => ({ ok: false, error: "" }),
    });
    expect(html).toMatch(/pets<\/option>.*New category…<\/option><\/select>/);
    expect(html).not.toContain("Counts as");
  });

  it("counts as the person said", () => {
    const row = record({ amount: "5", categoryOverride: pets });
    expect(totalName(row, categories)).toBe("spending");
    expect(totalName({ ...row, categoryOverride: refunds }, categories)).toBe(
      "income",
    );
    expect(categoryEffect(refunds, categories)).toContain("counts as income");
    expect(categoryEffect(pets, categories)).toContain("counts as spending");
    expect(categoryEffect(trips, categories)).toContain("neither");
  });

  it("says when its transactions do not count", () => {
    const row = record({
      categoryOverride: trips,
      exclusion: { kind: "not_counted_category", counterpartAccountId: null },
    });
    expect(transactionSign(row, null, categories)?.label).toBe(
      "Not in spending",
    );
    expect(renderDetail(row, { categories })).toContain(
      "You chose that Shared trips does not count.",
    );
  });
});

describe("using a category for others with the same keyword", () => {
  const rules = {
    onPreviewRule: async () => ({ ok: false, error: "" }) as const,
    onSaveRule: noop,
  };
  const dining = record({
    merchant: "Synthetic cafe",
    providerCategory: null,
    categoryOverride: "dining",
  });
  const choice = { category: "dining", keyword: "cafe" };

  it("offers it for a chosen category that a rule may set", () => {
    expect(renderDetail(dining, rules)).toContain("Past and new ones");
    expect(
      renderDetail({ ...dining, categoryOverride: "transfer" }, rules),
    ).toContain("Past and new ones");
    expect(renderDetail(dining)).not.toContain("Past and new ones");
    for (const [change, reason] of [
      [{ categoryOverride: null }, "Save category"],
      [{ providerCategory: "income" }, "Its original category is Income"],
      [{ merchant: null }, "Its description is empty"],
      [{ merchant: " " }, "Its description is empty"],
      [{ merchant: "A" }, "Its description is too short"],
    ] as const) {
      const html = renderDetail({ ...dining, ...change }, rules);
      expect(html).not.toContain("Past and new ones");
      expect(html).toContain(reason);
    }
  });

  it("says which rule gave the category", () => {
    const ruled = record({
      providerCategory: "travel",
      ruleCategory: "dining",
      ruleKeyword: "Cafe",
    });
    const html = renderDetail(ruled, rules);
    expect(html).toContain("Your rule");
    expect(html).toContain("Dining, when the description contains “Cafe”.");
    expect(html).toContain('href="/settings#categories"');
    expect(html).toContain("Original category");
    expect(html).toContain("Use your rule (Dining)");
    expect(renderDetail({ ...ruled, ruleKeyword: null }, rules)).toContain(
      "Dining, for exactly this description.",
    );
    expect(renderResults(ready([ruled]))).toContain("Dining");
    expect(renderResults(ready([ruled]))).not.toContain("Travel");
    // The choice for this one still wins.
    const own = { ...ruled, categoryOverride: "health" };
    expect(renderDetail(own, rules)).toContain("Your own category");
    expect(renderResults(ready([own]))).toContain("Health");
    expect(renderResults(ready([own]))).not.toContain("Dining");
  });

  it("marks our own label until the owner chooses", () => {
    const labelled = record({
      providerCategory: null,
      automaticCategory: "dining",
    });
    const mark = />Auto</;
    expect(renderResults(ready([labelled]))).toContain("Dining");
    expect(renderResults(ready([labelled]))).toMatch(mark);
    expect(renderDetail(labelled, rules)).toMatch(mark);
    expect(renderDetail(labelled, rules)).toContain("Use original (Dining)");
    for (const change of [
      { categoryOverride: "health" },
      { ruleCategory: "health" },
      { automaticCategory: null, providerCategory: "health" },
    ]) {
      const html = renderResults(ready([{ ...labelled, ...change }]));
      expect(html).toContain("Health");
      expect(html).not.toMatch(mark);
    }
    // It may be a move between two own accounts, and a label does not answer that.
    const waiting = record({
      ...labelled,
      exclusion: { kind: "uncategorized", counterpartAccountId: null },
    });
    expect(renderResults(ready([waiting]))).toContain("Possible transfer");
    expect(renderResults(ready([waiting]))).toContain("Dining");
    expect(renderDetail(waiting)).toContain("until you say whether");
    // An API from before labels sends none.
    const older = { ...labelled, automaticCategory: undefined };
    expect(renderResults(ready([older]))).toContain("Uncategorized");
  });

  it("comes back to a rule that was not saved", () => {
    const show = (agreedChanges: number | null) =>
      renderDetail(record({ merchant: "Synthetic cafe" }), {
        ...rules,
        ruleSave: {
          ...choice,
          agreedChanges,
          status: "failed",
          error: "It was not saved.",
        },
      });
    for (const html of [show(3), show(null)]) {
      expect(html).toContain("It was not saved.");
      expect(html).toMatch(/<option value="dining" selected="">/);
      expect(html).toContain('value="cafe"');
      // Nothing can be saved before the new number is known.
      expect(html).toMatch(/aria-disabled="true"[^>]*>Checking what matches/);
    }
  });

  it("says what each kind of category does to the totals", () => {
    const effect = (id: string) =>
      categoryEffect(id, syntheticTransactionCategories);
    expect(effect("income")).toContain("does not lower your spending");
    expect(effect("transfer")).toContain("neither income nor spending");
    expect(effect("dining")).toContain("counts as spending");
  });

  it("lists what changes, and warns about several people", () => {
    const transactions = ["Zelle to Ada", "Zelle to Ben", "Zelle to Cleo"].map(
      (merchant, index) => ({
        id: String(index),
        merchant,
        amount: "-20.00",
        currency: "USD",
        date: "2026-07-01",
        changes: index < 2,
      }),
    );
    const preview = {
      keyword: "Zelle",
      ruleCategory: null,
      matches: 3,
      changes: 2,
      transactions,
      parties: 3,
      examples: transactions.map(({ merchant }) => merchant),
    };
    const show = (change: Partial<RulePreview>, past: boolean) =>
      renderToStaticMarkup(
        <RuleMatches
          preview={{ ...preview, ...change }}
          label="Transfer"
          past={past}
          startedFrom="0"
          checking={false}
        />,
      );
    const past = show({}, true);
    expect(past).toContain("This matches 3 different people or merchants");
    expect(past).toContain("“Zelle to Ada”, “Zelle to Ben”, “Zelle to Cleo”");
    expect(past).toContain("3 transactions contain it. 2 change to Transfer.");
    expect(past.match(/stays as it is/g)).toHaveLength(1);
    expect(show({ changes: 3 }, true)).toContain(
      "All of them change to Transfer.",
    );
    const ahead = show({ parties: 1 }, false);
    expect(ahead).not.toContain("different people");
    expect(ahead).toContain("2 transactions from before stay as they are.");
    expect(ahead.match(/stays as it is/g)).toHaveLength(2);
    // A long list starts short, and says when it is not all of it.
    const many = Array.from({ length: 100 }, (_, index) => ({
      ...transactions[0],
      id: String(index),
    }));
    const long = show({ matches: 1234, transactions: many }, true);
    expect(long.match(/<li/g)).toHaveLength(5);
    expect(long).toContain("Show 100 of 1,234");
  });
});

describe("leaving a transaction out", () => {
  const leftOut = record({
    exclusion: { kind: "left_out_by_owner", counterpartAccountId: null },
  });
  const status = (html: string) =>
    [...html.matchAll(/role="status"[^>]*>([^<]*)</g)].map(([, text]) => text);

  it("offers the choice only where it can be saved", () => {
    expect(renderDetail(record({}))).not.toMatch(
      /Don’t count in spending|Count in spending/,
    );
    expect(renderDetail(leftOut)).not.toMatch(
      /Don’t count in spending|Count in spending/,
    );
    const counted = renderDetail(record({}), { onLeaveOut: noop });
    expect(counted).toContain(">Don’t count in spending</button>");
    expect(counted).toContain("Balances and net worth stay the same.");
    const out = renderDetail(leftOut, { onLeaveOut: noop });
    expect(out).toContain(">Count in spending</button>");
    expect(out).not.toContain(">Don’t count in spending</button>");
  });

  it("marks the choice in words, apart from what the rules leave out", () => {
    const html = renderResults(
      ready([
        leftOut,
        record({
          id: "b",
          exclusion: { kind: "pending", counterpartAccountId: null },
        }),
      ]),
    );
    expect(html.match(/>Not in spending, your choice<\/span>/g)).toHaveLength(
      1,
    );
    expect(html.match(/>Pending<\/span>/g)).toHaveLength(1);
    expect(renderDetail(leftOut)).toContain(
      ">Not in spending, your choice</span>",
    );
  });

  it("announces saving, saved and failed", () => {
    const show = (leftOutSave: TransactionDetailProps["leftOutSave"]) =>
      renderDetail(record({}), { onLeaveOut: noop, leftOutSave });
    const saving = show({ status: "saving", leftOut: true });
    expect(saving).toMatch(
      /aria-disabled="true"[^>]*>Don’t count in spending<\/button>/,
    );
    expect(status(saving)).toContain("Saving your choice…");
    expect(
      status(show({ status: "saved", message: "Counted in spending again." })),
    ).toContain("Counted in spending again.");
    const failed = show({
      status: "failed",
      leftOut: true,
      error: "Not saved.",
    });
    expect(failed).toMatch(
      /role="alert".*Not saved\..*Don’t count in spending<\/button>/,
    );
  });
});

describe("a payment to a card that isn't linked", () => {
  const card = { payments: 3, counted: false, linked: false, latest: true };
  const payment = (unlinkedCard: UnlinkedCard | null) =>
    record({
      amount: "-120.00",
      providerCategory: "card_payment",
      exclusion: { kind: "card_payment", counterpartAccountId: null },
      unlinkedCard,
    });
  it("asks in the details of every payment to the card", () => {
    const show = (unlinkedCard: UnlinkedCard) =>
      renderDetail(payment(unlinkedCard), { onAnswerCard: noop });
    expect(show({ ...card, payments: 1, latest: false })).toContain(
      "Count 1 payment as spending",
    );
    expect(
      show({ ...card, payments: 1, counted: true, linked: true }),
    ).toContain(
      "This card is linked now. 1 payment from before still counts as spending.",
    );
    expect(renderDetail(payment(card))).not.toContain("This card isn’t linked");
  });

  it("says when the answer was not saved", () => {
    const html = renderDetail(payment(card), {
      onAnswerCard: noop,
      cardSave: { status: "failed", error: "Your answer was not saved." },
    });
    expect(html).toMatch(/role="alert".*Your answer was not saved/);
    expect(html).toContain("Count 3 payments as spending");
  });

  it("is a category that only the answer gives", () => {
    const html = renderDetail(payment(card), { categories });
    expect(html).toContain("Loan payments</option>");
    expect(html).not.toContain("Unlinked cards</option>");
  });
});

describe("answering a transfer", () => {
  const pair = {
    outflowId: "t1",
    inflowId: "t2",
    other: {
      id: "t2",
      accountId: syntheticTransactionAccounts[0].id,
      merchant: null,
      amount: "40.00",
      currency: "USD",
      date: "2026-03-02",
    },
  };
  const detail = (
    answered: Pick<TransactionTransfer, "state" | "accepted">,
    props: Partial<TransactionDetailProps> = { onAnswerTransfer: noop },
  ) =>
    renderDetail(
      record({ id: "t1", transfers: [{ ...pair, ...answered }] }),
      props,
    );

  it("asks only where the answer can be saved", () => {
    const review = { state: "review", accepted: null } as const;
    expect(detail(review, {})).not.toContain("Not a transfer");
    const html = detail(review);
    expect(html).toContain("Until you answer");
    expect(html).toContain("Mar 2, 2026");
    expect(html).toContain("+$40.00");
    expect(html).not.toContain("Take back");
  });

  it.each([
    ["matched", null, "Matched automatically", ["Not a transfer"]],
    ["matched", true, "You said this is the same money", "all"],
    ["separate", false, "You said this is not a transfer", "all"],
    ["review", true, "Two answers claim the same transaction", "all"],
    ["separate", true, "One side changed after you answered", ["Take back"]],
  ] as const)(
    "offers what fits %s and %s",
    (state, accepted, words, offers) => {
      const html = detail({ state, accepted });
      expect(html).toContain(words);
      for (const name of ["Same money, moved", "Not a transfer", "Take back"])
        expect(html.includes(`>${name}</button>`)).toBe(
          offers === "all" || offers.some((offer) => offer === name),
        );
      expect(html.match(/aria-pressed="true"/g)?.length ?? 0).toBe(
        accepted === null || (state === "separate" && accepted) ? 0 : 1,
      );
    },
  );

  it("announces saving, saved, taken back and failed", () => {
    const matched = { state: "matched", accepted: true } as const;
    const input = { outflowId: "t1", inflowId: "t2", accepted: true };
    for (const [save, words] of [
      [{ status: "saving", ...input }, 'role="status".*Saving your answer…'],
      [{ status: "saved", ...input }, 'role="status".*Answer saved\\.'],
      [
        { status: "saved", ...input, accepted: null },
        'role="status".*Answer taken back\\.',
      ],
      [
        { status: "failed", ...input, accepted: null, error: "Not saved." },
        'role="alert".*Not saved\\.',
      ],
      // The answer that stands is the one that could not be confirmed.
      [
        {
          status: "failed",
          ...input,
          error: "Not confirmed.",
          unconfirmed: true,
        },
        'role="status".*Answer saved\\.',
      ],
      // A refusal is one, even if the same answer stood before.
      [
        { status: "failed", ...input, error: "Replaced." },
        'role="alert".*Replaced\\.',
      ],
    ] satisfies [TransferSaveStatus, string][])
      expect(
        detail(matched, {
          onAnswerTransfer: noop,
          transferSaves: { "t1/t2": save },
        }),
      ).toMatch(new RegExp(words));
  });
});

describe("transaction filters", () => {
  function renderFilters(
    filters = EMPTY_TRANSACTION_FILTERS,
    dateProblem: "unfinished" | "reversed" | null = null,
  ) {
    return renderToStaticMarkup(
      <TransactionFiltersForm
        filters={filters}
        accounts={syntheticTransactionAccounts}
        categories={syntheticTransactionCategories}
        dateProblem={dateProblem}
        dateFieldsKey={0}
        onChange={noop}
        onSubmit={noop}
        onRemove={noop}
        narrowed={filters !== EMPTY_TRANSACTION_FILTERS}
        onClear={noop}
      />,
    );
  }

  it("marks unavailable accounts in the filter and rows", () => {
    const html = renderToStaticMarkup(
      <TransactionFiltersForm
        filters={EMPTY_TRANSACTION_FILTERS}
        accounts={null}
        categories={[]}
        dateProblem={null}
        dateFieldsKey={0}
        onChange={noop}
        onSubmit={noop}
        onRemove={noop}
        narrowed={false}
        onClear={noop}
      />,
    );
    expect(html).toContain("Accounts unavailable");
    expect(html).not.toContain("All accounts");
    expect(renderResults(ready([record({})]), null)).toContain(
      "Account name unavailable",
    );
  });

  it("labels every filter and counts and names the ones folded away", () => {
    const html = renderFilters({
      ...EMPTY_TRANSACTION_FILTERS,
      accountId: "acct-synth-checking",
      dateFrom: "2026-12-01",
      dateTo: "2026-12-10",
      status: "posted",
    });
    for (const label of [
      "Search",
      "Account",
      "From",
      "To",
      "Status",
      "Category",
    ]) {
      expect(html).toMatch(new RegExp(`<label[^>]*>${label}</label>`));
    }
    expect(html).toContain("Filters 3");
    // Named while they are folded away.
    expect(html).toContain(
      "Pinecrest Household Checking · Dec 1, 2026 to Dec 10, 2026 · Posted",
    );
    expect(html).toContain("Clear filters");
    expect(renderFilters()).not.toContain("Clear filters");
    // Dates that are not in use are not named as if they were.
    const dates = (dateFrom: string, dateTo = "") =>
      renderFilters({ ...EMPTY_TRANSACTION_FILTERS, dateFrom, dateTo });
    expect(dates("0000")).toContain(">unfinished dates<");
    expect(dates("2026-12-20", "2026-12-01")).toContain(
      ">end date before start date<",
    );
  });

  it("explains a reversed date range and keeps the last usable one", () => {
    const reversed = {
      ...EMPTY_TRANSACTION_FILTERS,
      search: "  cedar ",
      dateFrom: "2026-12-20",
      dateTo: "2026-12-01",
    };
    const html = renderFilters(reversed, "reversed");
    expect(html).toContain("start date is after the end date");
    expect(html).toContain('aria-invalid="true"');
    expect(
      resolveFilters(reversed, {
        ...EMPTY_TRANSACTION_FILTERS,
        dateFrom: "2026-12-01",
      }),
    ).toEqual({
      ...EMPTY_TRANSACTION_FILTERS,
      search: "cedar",
      dateFrom: "2026-12-01",
    });
  });
});

describe("date problems", () => {
  const check = (dateFrom: string, dateTo: string) =>
    findDateProblem({ ...EMPTY_TRANSACTION_FILTERS, dateFrom, dateTo });

  it("treats a half-typed year as unfinished, not as a reversed range", () => {
    expect(check("2026-12-01", "0002-12-14")).toBe("unfinished");
    expect(check("0202-12-01", "")).toBe("unfinished");
    expect(check("2026-12-15", "2026-12-14")).toBe("reversed");
    expect(check("2026-12-14", "2026-12-14")).toBeNull();
    expect(check("", "")).toBeNull();
    expect(
      resolveFilters(
        { ...EMPTY_TRANSACTION_FILTERS, dateFrom: "0202-12-01" },
        EMPTY_TRANSACTION_FILTERS,
      ).dateFrom,
    ).toBe("");
  });
});

describe("explorer state", () => {
  const filters = { ...EMPTY_TRANSACTION_FILTERS, search: "cedar" };

  function start(state: ExplorerState, requestId: number) {
    return explorerReducer(state, { type: "queryStarted", requestId, filters });
  }

  it("ignores a slow response after newer filters were applied", () => {
    let state = start(initialExplorerState, 1);
    state = start(state, 2);
    state = explorerReducer(state, {
      type: "pageLoaded",
      requestId: 2,
      page: page({ items: [record({ id: "new" })] }),
    });
    const stale = explorerReducer(state, {
      type: "pageLoaded",
      requestId: 1,
      page: page({ items: [record({ id: "old" })] }),
    });
    expect(stale.items.map((item) => item.id)).toEqual(["new"]);
    expect(
      explorerReducer(state, { type: "loadFailed", requestId: 1, error: "x" }),
    ).toBe(state);
  });

  it("appends pages, drops repeats and keeps rows when the next page fails", () => {
    let state = explorerReducer(start(initialExplorerState, 1), {
      type: "pageLoaded",
      requestId: 1,
      page: page({
        items: [record({ id: "a" }), record({ id: "b" })],
        nextCursor: "c1",
      }),
    });
    state = explorerReducer(state, { type: "moreStarted", requestId: 2 });
    expect(state.more).toBe("loading");
    const failed = explorerReducer(state, {
      type: "loadFailed",
      requestId: 2,
      error: "offline",
    });
    expect(failed.phase).toBe("ready");
    expect(failed.items).toHaveLength(2);
    expect(failed.nextCursor).toBe("c1");

    state = explorerReducer(failed, { type: "moreStarted", requestId: 3 });
    state = explorerReducer(state, {
      type: "pageLoaded",
      requestId: 3,
      page: page({ items: [record({ id: "b" }), record({ id: "c" })] }),
    });
    expect(state.items.map((item) => item.id)).toEqual(["a", "b", "c"]);
    expect(state.nextCursor).toBeNull();
    expect(state.more).toBe("idle");
  });

  it("does not let a page requested before a save undo the saved category", () => {
    let state = explorerReducer(start(initialExplorerState, 1), {
      type: "pageLoaded",
      requestId: 1,
      page: page({ items: [record({ id: "a" })], nextCursor: "c1" }),
    });
    state = start(state, 2);
    state = explorerReducer(state, {
      type: "changeSaved",
      transactionId: "a",
      change: { categoryOverride: "dining" },
    });
    state = explorerReducer(state, {
      type: "pageLoaded",
      requestId: 2,
      page: page({ items: [record({ id: "a" })] }),
    });
    expect(state.items[0].categoryOverride).toBe("dining");

    // A request made after the save is newer, so its value wins.
    state = start(state, 3);
    state = explorerReducer(state, {
      type: "pageLoaded",
      requestId: 3,
      page: page({ items: [record({ id: "a", categoryOverride: "travel" })] }),
    });
    expect(state.items[0].categoryOverride).toBe("travel");
  });
});

describe("saved changes and slow pages", () => {
  it("keeps a category and a left out choice saved during one request", () => {
    const exclusion = {
      kind: "left_out_by_owner",
      counterpartAccountId: null,
    } as const;
    const load = (state: ExplorerState, requestId: number) =>
      explorerReducer(state, {
        type: "pageLoaded",
        requestId,
        page: page({ items: [record({ id: "a" }), record({ id: "b" })] }),
      });
    let state: ExplorerState = { ...initialExplorerState, requestId: 1 };
    for (const change of [{ exclusion }, { categoryOverride: "dining" }])
      state = explorerReducer(state, {
        type: "changeSaved",
        transactionId: "a",
        change,
      });
    state = load(state, 1);
    expect(state.items[0]).toMatchObject({
      exclusion,
      categoryOverride: "dining",
    });
    expect(state.items[1].exclusion).toBeNull();

    // Bringing it back shows at once, and a later page has the last word.
    state = explorerReducer(state, {
      type: "changeSaved",
      transactionId: "a",
      change: { exclusion: null },
    });
    expect(state.items[0].exclusion).toBeNull();
    state = explorerReducer(state, { type: "moreStarted", requestId: 2 });
    expect(load(state, 2).items[0].categoryOverride).toBeNull();
  });
});

describe("latest version of a transaction", () => {
  const exclusion = {
    kind: "left_out_by_owner",
    counterpartAccountId: null,
  } as const;
  const load = (
    state: ExplorerState,
    requestId: number,
    items: TransactionRecord[],
  ) =>
    explorerReducer(
      explorerReducer(state, {
        type: "queryStarted",
        requestId,
        filters: EMPTY_TRANSACTION_FILTERS,
      }),
      { type: "pageLoaded", requestId, page: page({ items }) },
    );

  it("remembers a row that left the list, with the newest change to it", () => {
    const opened = record({ id: "a" });
    let state = load(initialExplorerState, 1, [opened]);
    state = explorerReducer(state, {
      type: "changeSaved",
      transactionId: "a",
      change: { exclusion },
    });
    state = load(state, 2, []);
    expect(state.items).toEqual([]);
    expect(latestVersion(state, opened).exclusion).toEqual(exclusion);

    // A later page is newer than the saved change, also once the row is gone.
    state = load(state, 3, [record({ id: "a", categoryOverride: "travel" })]);
    state = load(state, 4, []);
    expect(latestVersion(state, opened)).toMatchObject({
      exclusion: null,
      categoryOverride: "travel",
    });
  });
});

describe("synthetic fixtures", () => {
  it("covers the cases the explorer has to explain", () => {
    const ids = syntheticTransactions.map((item) => item.id);
    expect(new Set(ids).size).toBe(ids.length);
    const accountIds = new Set(syntheticTransactionAccounts.map((a) => a.id));
    for (const item of syntheticTransactions) {
      expect(typeof item.amount).toBe("string");
      expect(
        formatTransactionAmount(item.amount, item.currency),
      ).not.toBeNull();
      expect(accountIds.has(item.accountId)).toBe(true);
    }
    expect(syntheticTransactions.some((t) => t.status === "pending")).toBe(
      true,
    );
    expect(
      new Set(syntheticTransactions.map((t) => t.exclusion?.kind)),
    ).toEqual(
      new Set([undefined, "pending", "internal_transfer", "card_payment"]),
    );
  });
});
