// Kept in memory, because an address stays in the browser's history and in logs.
let account: string | null = null;

/** The account that the next import starts with. The page can still change it. */
export function startWith(accountId: string | null) {
  account = accountId;
}

export const accountToStartWith = () => account;
