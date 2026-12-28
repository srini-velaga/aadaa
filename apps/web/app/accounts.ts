"use server";

import { read } from "./read";

export async function loadRewards() {
  return read((api, options) => api.GET("/v1/demo/card-rewards", options));
}

export async function loadAccounts() {
  return read((api, options) => api.GET("/v1/demo/accounts", options));
}
