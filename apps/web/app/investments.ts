"use server";

import { read } from "./read";

export async function loadHoldings(id: string) {
  return read((api, options) =>
    api.GET("/v1/demo/accounts/{account_id}/holdings", {
      ...options,
      params: { path: { account_id: id } },
    }),
  );
}

export async function loadInvestments() {
  const accounts = await read((api, options) =>
    api.GET("/v1/demo/accounts", options),
  );
  if (!accounts) return null;
  return {
    accounts: accounts
      .filter(({ kind }) => kind === "investment")
      .map(({ id, name }) => ({ id, name, holdings: loadHoldings(id) })),
  };
}
