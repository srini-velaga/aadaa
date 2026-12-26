import { expect, it, vi } from "vitest";
import { confirmWithCode } from "../../../session/new-code";
import type { Session } from "../../../session/session";
import { importSource } from "./private";

const file = {
  accountId: "a",
  fileName: "synthetic.csv",
  content: new Uint8Array(),
  mapping: {
    layout: "one",
    date: "Date",
    amount: "Amount",
    out: "",
    in: "",
    merchant: "Description",
    format: "YYYY-MM-DD",
    positive: "money_in",
  },
} as Parameters<ReturnType<typeof importSource>["check"]>[0];

const detail = [{ loc: ["body"], msg: "Full", type: "limit_reached" }];
const call = vi.fn(async () => ({
  error: { detail },
  response: new Response(null, { status: 422 }),
}));
const session = { call } as unknown as Session;

it("says when a file would pass the limit of all uploads", async () => {
  const source = importSource(session);
  expect(await source.check(file)).toEqual({
    state: "refused",
    problem: "Full.",
    fields: {},
  });
  // Rows that were possible duplicates count once they are kept.
  const choices = { skip_lines: [], keep_lines: [2] };
  expect(await source.confirm("import", choices)).toEqual({
    state: "changed",
    why: "Full.",
  });
});

it("says when too many exports, disconnects or deletions were asked for", async () => {
  const body = { action: "export" } as const;
  expect(await confirmWithCode(session, body, "123456")).toEqual({
    problem: "Full.",
  });
});
