import type {
  HoldingsNotice,
  InvestmentsSource,
} from "../../components/investments/accounts";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";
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
        text: `${name} does not share its investments with aadaa yet.`,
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

/** Reads the signed-in owner's investments from the browser. */
export function privateSource(session: Session): InvestmentsSource {
  const loadHoldings = (id: string) =>
    readPrivate(session, (api, options) =>
      api.GET("/v1/accounts/{account_id}/holdings", {
        ...options,
        params: { path: { account_id: id } },
      }),
    );
  return {
    loadHoldings,
    async loadInvestments() {
      const reading = readPrivate(session, (api, options) =>
        api.GET("/v1/accounts", options),
      );
      // Nobody waits for the banks. Without them the holdings show their own dates.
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
      return accounts
        .filter(
          ({ kind, archived_at }) => kind === "investment" && !archived_at,
        )
        .map(({ id, name }) => ({
          id,
          name,
          holdings: loadHoldings(id),
          notice: noticeFor(id),
        }));
    },
  };
}
