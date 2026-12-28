import { expect, it } from "vitest";
import {
  summary,
  fee,
  unit,
  defaults,
  search,
  validate,
  rows,
  type Card,
  type Product,
} from "./model";
const product: Product = {
  id: "sky",
  name: "Skyline Travel",
  issuer: "Café Bank",
  annual_fee: "95",
  unit: "points",
  listed: true,
};
const base = {
  label: null,
  kind: "fixed" as const,
  rate: "1",
  categories: [],
  starts_on: null,
  ended_on: null,
  limit: null,
  earned: "72",
};
const card: Card = {
  account_id: "one",
  card: product,
  earned: "209.90",
  since: "2026-01-01",
  added: [],
  rates: [base],
};
it("uses the answer year, whole dollars, partial coverage and missing fees", () => {
  expect(summary(card, 2026)).toEqual([
    "About $210 earned",
    " in 2026, $95\u00a0fee",
  ]);
  expect(
    summary(
      { ...card, since: "2026-03-03", card: { ...product, annual_fee: "0" } },
      2026,
    ),
  ).toEqual(["About $210 earned", " since Mar 3, no\u00a0fee"]);
  for (const [since, period] of [
    ["2026-01-31", " in 2026"],
    ["2026-02-01", " since Feb 1"],
  ])
    expect(summary({ ...card, since }, 2026)[1]).toBe(
      period + ", $95\u00a0fee",
    );
  expect(summary({ ...card, earned: null }, 2026)).toEqual([
    "No estimate yet",
    ", $95\u00a0fee",
  ]);
  expect(
    summary(
      { ...card, earned: null, card: { ...product, annual_fee: null } },
      2026,
    ),
  ).toEqual(["No estimate yet", ""]);
});
it("searches all words locally and limits results", () => {
  const list = Array(44).fill(product);
  expect(search(list, "  ").matches).toEqual([]);
  expect(search(list, "cafe TRAv")).toEqual({
    matches: list.slice(0, 8),
    count: 44,
  });
  expect(search(list, "sky gas").count).toBe(0);
});
it("checks categories, decimals and inclusive dates", () => {
  const valid = {
    categories: ["gas" as const],
    rate: "0.01",
    starts_on: "2026-03-01",
    ends_on: "2026-03-01",
  };
  expect(validate(valid)).toEqual({});
  expect(validate({ ...valid, rate: "100" })).toEqual({});
  for (const rate of ["", "0", "-1", "1.123", "100.01", "1e1"])
    expect(validate({ ...valid, rate }).rate).toBe(
      "Enter a rate from 0.01 to 100.",
    );
  expect(validate({ ...valid, categories: [], ends_on: "2026-02-28" })).toEqual(
    {
      categories: "Pick a category.",
      ends_on: "Choose a day after the first one.",
    },
  );
});
const rotating: Card = {
  ...card,
  rates: [
    base,
    {
      ...base,
      label: "Wholesale clubs",
      rate: "2",
      earned: null,
      ended_on: "2026-04-01",
    },
    {
      ...base,
      label: "Quarterly",
      kind: "rotating",
      rate: "5",
      starts_on: "2026-03-03",
    },
  ],
  added: [
    {
      id: "a",
      rate: "5",
      categories: ["dining", "gas"],
      starts_on: "2026-10-01",
      ends_on: "2026-12-31",
      limit: null,
      earned: null,
    },
  ],
};
it("orders additions first on ties and the fallback last, with inclusive dates", () => {
  expect(rows(card, 2026, false)[0].name).toBe("Everything");
  expect(rows(rotating, 2026, false)).toEqual([
    {
      name: "Dining, Gas",
      rate: "5x",
      dates: "From Oct 1 to Dec 31",
      amount: null,
      remove: "a",
    },
    { name: "Quarterly", rate: "5x", dates: "From Mar 3", amount: "$72" },
    {
      name: "Wholesale clubs",
      rate: "2x",
      dates: "Until Mar 31",
      amount: null,
    },
    { name: "Everything else", rate: "1x", dates: "", amount: "$72" },
  ]);
  expect(rows(rotating, 2025, true)[0]).toMatchObject({
    dates: "From Oct 1, 2026 to Dec 31, 2026",
    remove: undefined,
  });
});
it("uses percent or a multiplier, and never invents a fee or an amount", () => {
  expect(unit({ unit: "miles" })).toBe("x");
  expect(unit({ unit: "percent" })).toBe("%");
  expect(["95", "0", null].map(fee)).toEqual(["$95 fee", "No fee", ""]);
  expect(
    summary(
      {
        ...card,
        card: { ...product, annual_fee: null },
        earned: "0",
        since: null,
      },
      2025,
    ),
  ).toEqual(["About $0 earned", " in 2025"]);
  const local = { ...rotating.added[0], id: "local-one", rate: "0.5" };
  expect(rows({ ...card, added: [local] }, 2026, true)[0].remove).toBe(
    "local-one",
  );
});
it("skips covered quarters but ignores lower rates, expired rotations and brief carryover", () => {
  const at = (changes: Partial<Card["added"][number]>) =>
    defaults(
      { ...rotating, added: [{ ...rotating.added[0], ...changes }] },
      2026,
      "2026-11-03",
    );
  expect(at({ rate: "4" }).starts_on).toBe("2026-10-01");
  expect(at({ rate: "6", ends_on: "2027-06-30" }).starts_on).toBe("2027-07-01");
  expect(at({ starts_on: "2026-09-01", ends_on: "2026-10-02" }).starts_on).toBe(
    "2026-10-01",
  );
  expect(at({ starts_on: "2026-12-01", ends_on: "2026-12-05" }).starts_on).toBe(
    "2027-01-01",
  );
  expect(at({ starts_on: null, ends_on: null })).toEqual({ rate: "5" });
  expect(
    defaults(
      {
        ...rotating,
        rates: rotating.rates.map((r) => ({ ...r, ended_on: "2026-07-01" })),
      },
      2026,
      "2026-11-03",
    ),
  ).toEqual({});
});
it("starts with the first free quarter, even across years", () => {
  expect(defaults(card, 2026, "2026-09-01")).toEqual({});
  expect(defaults(rotating, 2026, "2027-01-01")).toEqual({
    rate: "5",
    starts_on: "2027-01-01",
    ends_on: "2027-03-31",
  });
  expect(defaults(rotating, 2026, "2026-09-01").starts_on).toBe("2026-07-01");
});
