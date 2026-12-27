import type { components } from "@finance/api-client";
import type {
  Card,
  Product,
  Report,
  Source,
} from "../../components/card-rewards/model";
import { inTurn } from "../../(shell)/transactions/private";

const sky: Product = {
  name: "Skyline Travel",
  issuer: "Skyline Bank",
  id: "sky",
  listed: true,
  unit: "points",
  annual_fee: "95",
};
const cash: Product = {
  ...sky,
  name: "Quarterly Cash",
  issuer: "Harbor Bank",
  id: "cash",
  unit: "percent",
  annual_fee: "0",
};
const long = {
  ...sky,
  name: "A very long synthetic card name for a trip around the world",
  issuer: "The Très Long Name of a Bank",
  annual_fee: null,
  id: "long",
};
const products = [
  cash,
  sky,
  long,
  ...Array.from({ length: 10 }, (_, index) => ({
    ...cash,
    name: "Simple Cash " + (index + 1),
    id: String(index),
  })),
];
function listed(
  label: string | null,
  rate: string,
  earned: string | null,
  kind: "fixed" | "rotating" = "fixed",
): Card["rates"][number] {
  return {
    label,
    rate,
    earned,
    kind,
    categories: [],
    limit: null,
    starts_on: null,
    ended_on: null,
  };
}
const travel: Card = {
  account_id: "travel",
  card: sky,
  earned: "210",
  since: "2026-01-01",
  added: [],
  rates: [
    listed("Dining", "3", "96"),
    listed("Travel", "2", "42"),
    listed("Wholesale clubs", "2", null),
    listed(null, "1", "72"),
  ],
};
const rotating: Card = {
  account_id: "00000000-0000-0000-0000-000000000002",
  card: cash,
  earned: "84",
  since: null,
  added: [
    {
      id: "g",
      rate: "5",
      categories: ["groceries"],
      starts_on: null,
      ends_on: "2026-12-31",
      limit: null,
      earned: "45",
    },
  ],
  rates: [
    listed("Rotating quarterly categories", "5", null, "rotating"),
    listed(null, "1", "39"),
  ],
};
export const alert = {
  kind: "new_quarter",
  id: "quarter",
  read: false,
  card: cash.name,
  account_id: rotating.account_id,
  rate: "5",
  unit: "percent",
  starts_on: "2027-01-01",
  ends_on: "2027-03-31",
} as const;
export function example(name: string) {
  const cards: Card[] = [
    travel,
    rotating,
    {
      account_id: "4821",
      card: null,
      since: null,
      earned: null,
      rates: [],
      added: [],
    },
  ];
  if (name === "long")
    cards.push(
      { ...travel, account_id: "long", card: long, since: "2026-03-03" },
      {
        ...travel,
        account_id: "new",
        earned: null,
        rates: [listed(null, "1", null)],
      },
    );
  const accounts: components["schemas"]["DemoAccount"][] = cards.map(
    ({ card, account_id: id }, i) => ({
      id,
      name: card?.name ?? "Card 4821",
      kind: "credit_card",
      currency: "USD",
      institution_name: null,
      archived_at: null,
      source: "synthetic",
      balance: {
        amount: ["1284.60", "642.18"][i] ?? "215.40",
        as_of: "2026-12-27",
        currency: "USD",
        note: null,
        observed_at: "2026-12-27T12:00:00Z",
      },
    }),
  );
  let report: Report = {
    year: 2026,
    currency: "USD",
    as_of: "2026-12-27T12:00:00Z",
    cards,
  };
  const save = inTurn()(async ({
    id,
    update,
  }: {
    id: string;
    update: (card: Card) => Card;
  }) => {
    if (name === "slow")
      await new Promise((resolve) => setTimeout(resolve, 3000));
    if (name === "fail-save") throw new Error();
    const card = update(report.cards.find((c) => c.account_id === id)!);
    report = {
      ...report,
      cards: report.cards.map((c) => (c.account_id === id ? card : c)),
    };
    return card;
  });
  const source: Source = {
    load: async () => (name === "fail-load" ? null : report),
    products: async () => (name === "fail-products" ? null : products),
    pick: (id, key) =>
      save({
        id,
        update: (c) => ({
          ...c,
          card: products.find((p) => p.id === key)!,
          rates: key === "cash" ? rotating.rates : travel.rates,
        }),
      }),
    add: (id, entry) =>
      save({
        id,
        update: (c) => ({
          ...c,
          added: [
            ...c.added,
            {
              ...entry,
              starts_on: entry.starts_on ?? null,
              ends_on: entry.ends_on ?? null,
              earned: null,
              id: crypto.randomUUID(),
              limit: null,
            },
          ],
        }),
      }),
    remove: async (id, key) => {
      await save({
        id,
        update: (c) => ({ ...c, added: c.added.filter((a) => a.id !== key) }),
      });
      return report;
    },
  };
  return { source, accounts };
}
