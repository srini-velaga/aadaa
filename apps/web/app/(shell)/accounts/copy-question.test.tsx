import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import type { Bank, Copy } from "./bank-state";
import { CopyQuestion } from "./copy-question";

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
