import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import type { Bank, Copy } from "./bank-state";
import { changeText, confirmText, CopyQuestion } from "./copy-question";

const copy: Copy = {
  id: "new",
  name: "Main",
  mask: "0003",
  kind: "checking",
  currency: "USD",
  may_be: ["a", "b"],
};
const bank = {
  institution_name: "Synthetic Harbor Bank",
  possible_copies: [copy],
} as Bank;

type Row = [amount: string | null, kind?: string, day?: string, mask?: string];

function render(...rows: Row[]) {
  const accounts = rows.map(
    ([amount, accountType = "checking", asOfDate = "2026-12-20", mask], i) => ({
      id: "ab"[i],
      name: "Everyday Checking",
      accountType,
      mask,
      currency: "USD",
      currentBalance: amount && { amount, currency: "USD", asOfDate },
    }),
  ) as unknown as ManualAccountRecord[];
  return renderToStaticMarkup(
    <CopyQuestion
      bank={bank}
      copy={copy}
      open={[copy]}
      accounts={accounts}
      locked={false}
      problem={null}
      onAnswer={async () => {}}
    />,
  );
}

it("tells accounts with one name apart by their balance", () => {
  const html = render(["10.50"], ["99.00"]);
  expect(html).toContain("Same as Everyday Checking (last balance $10.50)");
  expect(html).toContain("Same as Everyday Checking (last balance $99.00)");
  expect(html).not.toContain("look alike");
});

it("tells them apart by type and day when the balance is the same", () => {
  const html = render(["0.00"], ["0.00", "savings", "2026-12-19"]);
  expect(html).toContain("(Checking, last balance $0.00 as of Dec 20, 2026)");
  expect(html).toContain("(Savings, last balance $0.00 as of Dec 19, 2026)");
  expect(html).not.toContain("look alike");
});

it.each(["0.00", null])("offers no choice between equal accounts", (amount) => {
  const html = render([amount], [amount]);
  expect(html).not.toContain("Same as");
  expect(html).toContain("look alike");
  expect(html).toContain("A different account");
});

it("offers equal accounts that end in different digits", () => {
  const day = "2026-12-20";
  const [one, two] = ["0001", "0002"].map((mask): Row => [
    "0.00",
    "checking",
    day,
    mask,
  ]);
  const html = render(one, two);
  expect(html).toContain("Same as Everyday Checking (ends in 0001)");
  expect(html).toContain("Same as Everyday Checking (ends in 0002)");
  expect(html).toContain("Number ends in 0001");
  expect(html).not.toContain("look alike");
  expect(render(one, one)).toContain("look alike");
});

it("tells an account that was typed in from one of the bank", () => {
  const row = (id: string, readOnly: boolean) => ({
    id,
    readOnly,
    name: "Everyday Checking",
    accountType: "checking",
    currency: "USD",
    currentBalance: null,
  });
  const html = renderToStaticMarkup(
    <CopyQuestion
      bank={bank}
      copy={copy}
      open={[copy]}
      accounts={[row("a", true), row("b", false)] as ManualAccountRecord[]}
      locked={false}
      problem={null}
      onAnswer={async () => {}}
    />,
  );
  expect(html).toContain("Same as Everyday Checking (typed in)");
  expect(html).toContain("Same as Everyday Checking (from your bank)");
  expect(html).toContain("Already here, typed in");
  expect(html).not.toContain("look alike");
});

it("does not blame the bank for an account that was typed in", () => {
  const html = render(["10.50"], ["99.00"]);
  expect(html).toContain("it looks like some you typed in");
  expect(html).not.toContain("a new ID");
});

const typed = { name: "My checking", typedIn: true };
const banked = { name: "Old checking", typedIn: false };

it("says what each first answer does", () => {
  expect(confirmText("Main", typed, [typed])).toContain(
    "My checking is archived and keeps its history",
  );
  expect(confirmText("Main", banked, [typed, banked])).toContain(
    "goes on with the bank’s new updates",
  );
  const other = confirmText("Main", null, [typed]);
  expect(other).toContain("My checking stays and counts as before.");
  expect(other).not.toContain("no longer lists");
  const both = confirmText("Main", null, [typed, banked]);
  expect(both).toContain("My checking and Old checking stay and count");
  expect(both).toContain("your bank no longer lists Old checking");
});

it("says what a changed answer does, and when", () => {
  const now = "This holds at once.";
  expect(changeText("Main", typed, undefined, false)).toContain(now);
  const apart = changeText("Main", null, typed, false);
  expect(apart).toContain("My checking counts again as it did before");
  expect(apart).toContain(now);
  const over = changeText("Main", banked, typed, false);
  expect(over).toContain("My checking counts again as it did before");
  expect(over).toContain("takes a few minutes");
  expect(changeText("Main", null, banked, false)).toContain(
    "takes a few minutes",
  );
  expect(changeText("Main", typed, banked, true)).toContain(now);
});
