import type { components } from "@finance/api-client";
import { comparison, size } from "../cash-flow-view/model";
import { money } from "../overview/format";
import { amountDirection } from "../transactions/transactions.format";
import type { TransactionCategoryOption } from "../transactions/transactions.types";

type Schema = components["schemas"];
export type Watches = Schema["Watches"];
export type Watched = Schema["WatchedSpending"];
export type WatchChoice = Omit<Schema["NewWatch"], "request_id">;
/** The API refuses more. */
export const MAX_NAME = 40;
export const MAX_MEMBERS = 30;

export type Member =
  /** Its key is the same for every name of one merchant. */
  | { kind: "merchant"; id: string; key: string }
  | { kind: "category"; id: string };

export type SavedWatch = { ok: true } | { ok: false; error: string };

export interface WatchSource {
  /** YYYY-MM, or the latest month without it. Null means that it could not be loaded. */
  load: (month?: string) => Promise<Watches | null>;
  /** The ID is made up here, so that sending it again never adds a second one. */
  add: (id: string, choice: WatchChoice) => Promise<SavedWatch>;
  /** With the watch as it was seen. One that changed since stays as it is. */
  change: (seen: Watched, choice: WatchChoice) => Promise<SavedWatch>;
  remove: (id: string) => Promise<SavedWatch>;
}

export function has(watch: Watched, member: Member) {
  return member.kind === "category"
    ? (watch.categories as string[]).includes(member.id)
    : watch.merchant_keys.includes(member.key);
}

export function membersOf(watch: Watched): Member[] {
  return [
    ...watch.merchants.map((id, index) => ({
      kind: "merchant" as const,
      id,
      key: watch.merchant_keys[index],
    })),
    ...watch.categories.map((id) => ({ kind: "category" as const, id })),
  ];
}

/** "$1,250.5" as the API reads it. Null when it is not an amount above zero. */
export function readTarget(text: string) {
  const plain = text.trim().replace(/^\$\s*/, "");
  if (!/^(\d+|\d{1,3}(,\d{3})+)(\.\d{1,2})?$/.test(plain)) return null;
  const amount = plain.replaceAll(",", "");
  return /[1-9]/.test(amount) && amount.split(".")[0].length < 10
    ? amount
    : null;
}

/** Whole dollars where there are no cents, so that a target reads as it was typed. */
const short = (amount: string) => money(amount).replace(/\.00$/, "");
const magnitude = (amount: string) => amount.replace(/^-/, "");

function monthBefore(period: string) {
  const day = new Date(period + "-01");
  day.setUTCMonth(day.getUTCMonth() - 1);
  return day.toISOString().slice(0, 7);
}

/** What stands beside the name, such as "$320 of $400" and "$80 left". */
export function describe(watch: Watched, report: Watches) {
  const { amount, target, left, change } = watch;
  if (!watch.merchants.length && !watch.categories.length)
    return { spent: "Nothing in it", note: "Add something under Manage" };
  if (amount === null) return { spent: "No transactions", note: "" };
  if (target !== null && left !== null) {
    const over = amountDirection(left) === "out";
    return {
      spent: `${short(amount)} of ${short(target)}`,
      note: `${short(magnitude(left))} ${over ? "over" : "left"}`,
      over,
      // Refunds can bring it below zero.
      share:
        amountDirection(amount) === "in"
          ? Math.min(100, (100 * size(amount)) / size(target))
          : 0,
    };
  }
  const before =
    report.period && report.start && report.compared_until
      ? comparison({
          start: report.start,
          before: {
            period: monthBefore(report.period),
            end: report.compared_until,
          },
        })
      : null;
  if (change === null || !before)
    return { spent: short(amount), note: "Nothing earlier to compare" };
  const direction = amountDirection(change);
  return {
    spent: short(amount),
    note:
      direction === "none"
        ? `Same as ${before.name}`
        : `${short(magnitude(change))} ${direction === "in" ? "more" : "less"} than ${before.name}`,
  };
}

/** Only those that count as spending can be watched. */
export function watchable(categories: readonly TransactionCategoryOption[]) {
  return categories.filter(({ spending }) => spending);
}
