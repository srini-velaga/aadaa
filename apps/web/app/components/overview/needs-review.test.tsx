import { renderToStaticMarkup as render } from "react-dom/server";
import { expect, it } from "vitest";
import type { TransferAnswers } from "./transfers";
import { NeedsReview, type Questions } from "./needs-review";

const accounts = [
  { id: "a", name: "Checking" },
  { id: "b", name: "Savings" },
];
const out = {
  id: "1",
  account_id: "a",
  posted_on: "2025-12-01",
  merchant: "Synthetic out",
  amount: "-300.00",
  currency: "USD",
};
const pair = {
  outflow: out,
  inflow: { ...out, id: "2", account_id: "b", amount: "300.00" },
  accepted: null,
};
const card = {
  id: "9",
  merchant: "Synth card ending 0421",
  unlinked_card: { payments: 4, counted: false, linked: false, latest: true },
} as Questions["cards"][number];
const review: Questions = { transfers: [pair], cards: [card] };
const answers = {
  answered: {},
  changed: undefined,
  answer: async () => {},
  answerElsewhere: async () => ({ ok: false, error: "" }) as const,
  onShow: () => {},
} satisfies TransferAnswers;
const text = (html: string) => html.replaceAll("<!-- -->", "");

it("asks one question for a pair and one for a card, with both choices", () => {
  const html = text(
    render(
      <NeedsReview
        review={review}
        accounts={accounts}
        answers={answers}
        onAnswerCard={async () => ({ ok: true, transactions: [] })}
      />,
    ),
  );
  expect(html).toContain("Needs review · 2");
  expect(html).toMatch(/Checking → Savings.*\$300\.00/);
  expect(html).toMatch(/aria-pressed="false"[^>]*>Same money, moved</);
  expect(html).toMatch(/aria-pressed="false"[^>]*>Not a transfer</);
  expect(html).toContain("Synth card ending 0421 · 4 payments");
  expect(html).toContain("Count 4 payments as spending");
  expect(html).toContain("Link this card");
});

it("offers nothing to save in the demo", () => {
  const html = render(<NeedsReview review={review} accounts={accounts} />);
  expect(html).toContain("Checking → Savings");
  expect(html).not.toMatch(/Same money, moved|as spending|Link this card/);
});

it("takes no room when nothing waits", () => {
  const none = { transfers: [], cards: [] };
  expect(render(<NeedsReview review={none} accounts={accounts} />)).toBe("");
  expect(
    render(<NeedsReview review={none} accounts={accounts} showEmpty />),
  ).toContain("Nothing needs review.");
});

it("keeps an answered pair, so that it can be taken back", () => {
  const input = { outflowId: "1", inflowId: "2", accepted: true };
  const html = text(
    render(
      <NeedsReview
        // The list that was read again has it as answered.
        review={{
          transfers: [],
          answered: [{ ...pair, accepted: true, state: "matched" }],
          cards: [],
        }}
        accounts={accounts}
        answers={{
          ...answers,
          answered: {
            "1/2": {
              pair,
              save: { status: "saved", ...input },
            },
          },
        }}
      />,
    ),
  );
  expect(html).toContain("Needs review · 0");
  expect(html).toMatch(
    /You said this is the same money, moved.*aria-pressed="true".*Take back.*Answer saved\./,
  );
});

it("shows an answer that was not saved, and one whose response was lost", () => {
  const failed = (accepted: boolean | null, unconfirmed?: boolean) =>
    render(
      <NeedsReview
        review={{
          transfers: [{ ...pair, accepted: false }],
          cards: [],
        }}
        accounts={accounts}
        answers={{
          ...answers,
          answered: {
            "1/2": {
              pair,
              save: {
                status: "failed",
                outflowId: "1",
                inflowId: "2",
                accepted,
                unconfirmed,
                error: "Not confirmed.",
              },
            },
          },
        }}
      />,
    );
  expect(failed(true)).toMatch(/role="alert".*Not confirmed\./);
  // Still waiting with the same answer, so what was saved is what stands.
  expect(failed(false, true)).toContain("Answer saved.");
});

it("tells a lost response that was saved from one that was not", () => {
  const lost = {
    status: "failed",
    outflowId: "1",
    inflowId: "2",
    accepted: true,
    unconfirmed: true,
    error: "Not confirmed.",
  } as const;
  const show = (answered: Questions["answered"]) =>
    render(
      <NeedsReview
        review={{ transfers: [], cards: [], answered }}
        accounts={accounts}
        answers={{ ...answers, answered: { "1/2": { pair, save: lost } } }}
      />,
    );
  expect(show([{ ...pair, accepted: true, state: "matched" }])).toMatch(
    /You said this is the same money, moved.*Answer saved\./,
  );
  expect(show([])).toMatch(/role="alert".*Not confirmed\./);
});

it("drops a taken-back pair that the list no longer has", () => {
  // Another answer can make it a confident match, which the list leaves out.
  const save = { status: "saved", outflowId: "1", inflowId: "2" } as const;
  const lost = { ...save, status: "failed", unconfirmed: true, error: "No." };
  const none = { transfers: [], answered: [], cards: [] };
  for (const entry of [
    {
      pair,
      save: { ...save, accepted: null },
      now: { state: "review", accepted: null, list: {} },
    },
    { pair, save: { ...lost, status: "failed", accepted: null } },
  ] as const) {
    const html = render(
      <NeedsReview
        review={none}
        accounts={accounts}
        answers={{ ...answers, answered: { "1/2": entry } }}
      />,
    );
    expect(html).toBe("");
  }
});

it("says when an answer no longer fits, and only offers to take it back", () => {
  const input = { outflowId: "1", inflowId: "2", accepted: true };
  const html = text(
    render(
      <NeedsReview
        review={{
          transfers: [],
          answered: [{ ...pair, accepted: true, state: "separate" }],
          cards: [],
        }}
        accounts={accounts}
        answers={{
          ...answers,
          answered: { "1/2": { pair, save: { status: "saved", ...input } } },
        }}
      />,
    ),
  );
  expect(html).toContain("One side changed after you answered");
  expect(html).toContain("Take back");
  expect(html).not.toMatch(/>Same money, moved<|>Not a transfer</);
});

it("clears a resolved pair in the Transactions queue", () => {
  const html = render(
    <NeedsReview
      queue
      showEmpty
      accounts={accounts}
      review={{
        transfers: [],
        cards: [],
        answered: [{ ...pair, accepted: true, state: "matched" }],
      }}
      answers={{
        ...answers,
        answered: {
          "1/2": {
            pair,
            save: {
              status: "saved",
              outflowId: "1",
              inflowId: "2",
              accepted: true,
            },
          },
        },
      }}
    />,
  );
  expect(html).toContain("All caught up");
  expect(html).not.toContain("Take back");
});

it.each([
  [undefined, true],
  [true, false],
])(
  "keeps a refused answer in the queue, unconfirmed: %s",
  (unconfirmed, kept) => {
    const error = "One of these two changed.";
    const save = {
      status: "failed",
      outflowId: "1",
      inflowId: "2",
      accepted: true,
      error,
      unconfirmed,
    } as const;
    const html = render(
      <NeedsReview
        queue
        showEmpty
        accounts={accounts}
        review={{ transfers: [], cards: [], answered: [] }}
        answers={{ ...answers, answered: { "1/2": { pair, save } } }}
      />,
    );
    expect(html.includes(error)).toBe(kept);
    expect(html.includes("All caught up")).toBe(!kept);
  },
);
