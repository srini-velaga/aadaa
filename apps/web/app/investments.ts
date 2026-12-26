"use server";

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
