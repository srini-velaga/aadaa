"use server";

import { read } from "./read";

export async function loadAccounts() {
  return read((api, options) => api.GET("/v1/demo/accounts", options));
}
