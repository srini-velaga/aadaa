import { type Bank, isUpdating } from "./banks";

/** A connection with what was true when it was read. */
export type BankView = Bank & { updating: boolean };

export function bankView(bank: Bank): BankView {
  return { ...bank, updating: isUpdating(bank, Date.now()) };
}

export function bankName(bank: Pick<Bank, "institution_name">) {
  return bank.institution_name ?? "Your bank";
}

function time(value: string) {
  return new Date(value).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export interface BankStatus {
  tone: "good" | "working" | "problem" | "over";
  label: string;
  text: string;
}

export function bankStatus(bank: BankView): BankStatus {
  const last = bank.last_success_at
    ? `Last updated ${time(bank.last_success_at)}.`
    : "It has not been updated yet.";
  switch (bank.state) {
    case "active":
      if (bank.updating)
        return bank.last_success_at
          ? { tone: "working", label: "Update in progress", text: last }
          : {
              tone: "working",
              label: "First update in progress",
              text: "Balances and transactions appear once it is done. You can leave this page.",
            };
      if (bank.last_update_failed)
        return {
          tone: "problem",
          label: "Last update failed",
          text: `${last} aadaa tries again by itself${bank.next_attempt_at ? ` around ${time(bank.next_attempt_at)}` : ""}.`,
        };
      return { tone: "good", label: "Connected", text: last };
    case "reauth_required":
      return {
        tone: "problem",
        label: "Sign-in needed",
        text: `${last} Your bank asks you to sign in again. Until then its balances stay as they are.`,
      };
    case "paused":
      return {
        tone: "problem",
        label: "Updates paused",
        text: `${last} Several updates failed, so aadaa stopped trying.`,
      };
    case "disconnecting":
      return {
        tone: "working",
        label: "Disconnecting",
        text: "aadaa no longer reads this bank. Its access is being ended, which can take up to about a week if the bank does not answer. You can leave this page.",
      };
    case "disconnected":
      if (bank.revocation === "unconfirmed")
        return {
          tone: "problem",
          label: "Disconnected",
          text: "aadaa deleted its key and can’t read this bank any more, but the end of access was never confirmed. Remove aadaa or Plaid in your bank’s own settings too.",
        };
      if (bank.revocation === "confirmed")
        return {
          tone: "over",
          label: "Disconnected",
          text: "Access to this bank has ended. Its accounts keep their history and last balance. Archive them below to leave them out of your totals.",
        };
      return {
        tone: "problem",
        label: "Access ended",
        text: `${last} Your bank ended aadaa’s access. To go on, archive its accounts below, then connect the bank as new.`,
      };
  }
}
