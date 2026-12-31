import {
  type HoldingsNotice,
  type InvestmentsSource,
  reporter,
  startOn,
} from "../../components/investments/source";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";
import { readHoldings, readPortfolio } from "./holdings";
import { bankName } from "../accounts/bank-status";
import { type Bank, isOver } from "../accounts/bank-state";

/** What to expect of a bank's holdings, beside those that were already read. */
export function holdingsNotice(bank: Bank): HoldingsNotice | null {
  const name = bankName(bank);
  if (isOver(bank)) return null;
  if (bank.state !== "active")
    return {
      text: `${name} needs your attention before new holdings can arrive.`,
      atBanks: true,
    };
  switch (bank.holdings) {
    case "waiting":
      return {
        text: `New holdings from ${name} are on the way. They appear here after its next update. ${bank.last_update_failed ? "The last one failed, and aadaa tries again by itself." : "Come back in a few minutes."}`,
        atBanks: false,
      };
    case "not_shared":
      return {
        text: `So far, ${name} shares only the account’s value with aadaa. To see what is in it, choose Share investments for that bank on Accounts.`,
        atBanks: true,
      };
    case "unsupported":
      return {
        text: `The last update found no investments that ${name} shares.`,
        atBanks: true,
      };
    case "failed":
      return {
        text: `Not all investments from ${name} could be updated. aadaa tries again by itself.`,
        atBanks: false,
      };
    case "updated":
      return null;
  }
}

/** What is missing from the page as a whole. */
function missing(
  banks: readonly Bank[] | null,
  investments: ReadonlySet<string>,
): HoldingsNotice | null {
  if (!banks)
    return {
      text: "Your banks could not be checked. Newer holdings may be on the way, and an account may be left out.",
      atBanks: true,
    };
  const copies = banks
    .flatMap((bank) => bank.possible_copies)
    .filter(
      ({ kind, may_be }) =>
        kind === "investment" || may_be.some((id) => investments.has(id)),
    ).length;
  if (!copies) return null;
  return {
    text:
      copies === 1
        ? "1 account is left out because it may be a copy of one you already have. Say on Accounts whether it is."
        : `${copies} accounts are left out because they may be copies of ones you already have. Say on Accounts whether they are.`,
    atBanks: true,
  };
}

/** Reads the signed-in owner's investments from the browser. */
export function privateSource(
  session: Session,
  /** The account to open. */
  asked?: string,
): InvestmentsSource {
  const loadHoldings = (id: string) => readHoldings(session, id);
  const loadPortfolio = () => readPortfolio(session);
  return {
    loadHoldings,
    loadPortfolio,
    async loadInvestments() {
      const reading = readPrivate(session, (api, options) =>
        api.GET("/v1/accounts", options),
      );
      // The holdings don't wait for the banks, and still show if those can't be read.
      const banks = readPrivate(session, (api, options) =>
        api.GET("/v1/connections", options),
      );
      const accounts = await reading;
      if (!accounts) return null;
      const noticeFor = async (id: string) => {
        const bank = (await banks)?.find((row) =>
          row.accounts.some(({ account_id }) => account_id === id),
        );
        return bank ? holdingsNotice(bank) : null;
      };
      const investments = accounts.filter(
        ({ kind, archived_at }) => kind === "investment" && !archived_at,
      );
      return {
        accounts: investments.map(
          ({ id, name, institution_name, source, currency, balance }) => ({
            id,
            name,
            institution: reporter(institution_name, source),
            currency,
            balance: balance?.amount ?? null,
            notice: noticeFor(id),
          }),
        ),
        start: startOn(investments, asked, { loadHoldings, loadPortfolio }),
        notice: banks.then((rows) =>
          missing(rows, new Set(investments.map(({ id }) => id))),
        ),
      };
    },
  };
}
