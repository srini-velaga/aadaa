"use server";

import { reporter, startOn } from "./components/investments/source";
import { read } from "./read";

const ID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export async function loadHoldings(id: string) {
  // Anyone can call this with any value, and it becomes a part of the path.
  if (typeof id !== "string" || !ID.test(id)) return null;
  return read((api, options) =>
    api.GET("/v1/demo/accounts/{account_id}/holdings", {
      ...options,
      params: { path: { account_id: id } },
    }),
  );
}

export async function loadPortfolio() {
  return read((api, options) => api.GET("/v1/demo/portfolio", options));
}

/** Opens on one account when it is asked for and there. */
export async function loadInvestments(asked?: string) {
  const all = await read((api, options) =>
    api.GET("/v1/demo/accounts", options),
  );
  if (!all) return null;
  const accounts = all
    .filter(({ kind, archived_at }) => kind === "investment" && !archived_at)
    .map(({ id, name, institution_name, source, currency, balance }) => ({
      id,
      name,
      institution: reporter(institution_name, source),
      currency,
      balance: balance?.amount ?? null,
    }));
  return {
    accounts,
    start: startOn(accounts, asked, { loadHoldings, loadPortfolio }),
  };
}
