import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { describeBefore, describeUnchanged } from "./change-selection";
import { canChangeHere, TransactionResults } from "./transaction-results";
import { initialExplorerState } from "./transaction-explorer.state";
import {
  syntheticTransactionAccounts as accounts,
  syntheticTransactionCategories as categories,
  syntheticTransactions,
} from "./transactions.fixtures";
import type { SelectedRow, TransactionRecord } from "./transactions.types";

const row = (
  category: string | null,
  outcome: SelectedRow["outcome"] = "changes",
): SelectedRow => ({ id: crypto.randomUUID(), category, outcome });

describe("what a change of several transactions says first", () => {
  it("names the categories they come from, with a number for each", () => {
    const before = (...rows: SelectedRow[]) => describeBefore(rows, categories);
    expect(before(row("groceries"), row("groceries"))).toBe("Groceries");
    expect(before(row("travel"), row("groceries"), row("groceries"))).toBe(
      "Groceries 2, Travel 1",
    );
    expect(before(row(null))).toBe("Uncategorized");
    expect(
      before(row("travel"), row("groceries"), row("dining"), row(null)),
    ).toBe("4 categories");
  });

  it("says why the others stay", () => {
    expect(describeUnchanged([row("dining"), row("dining", "same")])).toEqual(
      [],
    );
    expect(
      describeUnchanged([
        row("transfer", "transfer"),
        row("card_payment", "card_payment"),
        row(null, "not_found"),
      ]),
    ).toEqual([
      "2 may move money between accounts or pay a card. Open each one to change it.",
      "1 was replaced by a newer version.",
    ]);
  });
});

describe("rows that can be changed in the list", () => {
  const plain: TransactionRecord = {
    ...syntheticTransactions[0],
    id: "plain",
    merchant: "Corner cafe",
    exclusion: null,
    transfers: [],
  };
  const moved: TransactionRecord = {
    ...plain,
    id: "moved",
    merchant: "To savings",
    exclusion: { kind: "internal_transfer", counterpartAccountId: null },
  };
  const show = (selected?: string[], full = false) =>
    renderToStaticMarkup(
      <TransactionResults
        state={{
          ...initialExplorerState,
          phase: "ready",
          items: [plain, moved],
        }}
        accounts={accounts}
        categories={categories}
        onOpen={() => {}}
        onLoadMore={() => {}}
        onRetry={() => {}}
        onRemoveFilter={() => {}}
        onClearFilters={() => {}}
        onChangeCategory={() => {}}
        selection={
          selected && { ids: new Set(selected), full, onToggle: () => {} }
        }
      />,
    );

  it("offers a category, but not for a move between accounts", () => {
    const html = show();
    expect(html).toMatch(/aria-label="Change category, [^"]*, Corner cafe"/);
    expect(html).not.toMatch(/aria-label="Change category, [^"]*, To savings"/);
    expect(html).not.toContain("checkbox");
  });

  it.each<[string, Partial<TransactionRecord>]>([
    [
      "a pair of which the owner left out one side",
      {
        exclusion: { kind: "left_out_by_owner", counterpartAccountId: null },
        transfers: [
          {
            outflowId: "plain",
            inflowId: "other",
            other: { ...plain, id: "other" },
            state: "matched",
            accepted: null,
          },
        ],
      },
    ],
    [
      "a transfer that is pending",
      {
        exclusion: { kind: "pending", counterpartAccountId: null },
        providerCategory: "transfer",
        categoryOverride: null,
      },
    ],
  ])("leaves %s to its details", (_, changes) => {
    expect(canChangeHere(plain)).toBe(true);
    expect(canChangeHere({ ...plain, ...changes })).toBe(false);
  });

  it("has a named tick for every row, and none left when it is full", () => {
    const html = show(["plain"]);
    expect(html).toContain("Select Corner cafe");
    expect(html).toContain("Select To savings");
    expect(html).not.toContain("Change category, ");
    expect(html.match(/checked=""/g)).toHaveLength(1);
    expect(html).not.toContain('disabled=""');
    // Those that are ticked can still be taken out.
    expect(show(["plain"], true).match(/disabled=""/g)).toHaveLength(1);
  });
});
