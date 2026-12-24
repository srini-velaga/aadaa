import type { components } from "@finance/api-client";

// Plaid allows its script only from its own address, never from a bundle.
const SCRIPT = "https://cdn.plaid.com/link/v2/stable/link-initialize.js";

interface PlaidError {
  error_type: string;
  error_code: string;
}

interface PlaidHandler {
  open: () => void;
  destroy: () => void;
}

interface Plaid {
  create: (options: {
    token: string;
    onSuccess: (
      publicToken: string | null,
      metadata: {
        institution: { institution_id: string } | null;
        accounts: components["schemas"]["ReportedAccount"][];
      },
    ) => void;
    onExit: (
      error: PlaidError | null,
      metadata: { status: string | null },
    ) => void;
  }) => PlaidHandler;
}

declare global {
  interface Window {
    Plaid?: Plaid;
  }
}

export type PlaidResult =
  | {
      state: "finished";
      publicToken: string | null;
      institutionId: string | null;
      accounts: components["schemas"]["ReportedAccount"][];
    }
  /** The person closed it. `outside` means while the bank's own page was open. */
  | { state: "closed"; outside: boolean }
  | { state: "failed"; reason: "load" | "outage" | "expired" | "refused" };

const LOAD_MS = 20_000;

let loading: Promise<Plaid> | null = null;

/** Loads Plaid's script when somebody first connects a bank, and never before. */
function load(): Promise<Plaid> {
  loading ??= new Promise<Plaid>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = SCRIPT;
    script.onload = () =>
      window.Plaid ? resolve(window.Plaid) : reject(new Error("No Plaid"));
    script.onerror = () => reject(new Error("Not loaded"));
    // Some networks swallow the request without an error.
    setTimeout(() => reject(new Error("Too slow")), LOAD_MS);
    document.head.append(script);
  }).catch((error) => {
    // So that the next try loads it again.
    loading = null;
    throw error;
  });
  return loading;
}

/** The API takes null for what the bank left out, but nothing blank. */
function text(value: string | null) {
  return value?.trim().slice(0, 255) || null;
}

function failure({ error_type, error_code }: PlaidError): PlaidResult {
  if (error_code === "INVALID_LINK_TOKEN")
    return { state: "failed", reason: "expired" };
  const outage = ["API_ERROR", "INSTITUTION_ERROR", "RATE_LIMIT_EXCEEDED"];
  return {
    state: "failed",
    reason: outage.includes(error_type) ? "outage" : "refused",
  };
}

/**
 * Opens Plaid's sign-in window over this page. Banks with their own page open it in a
 * pop-up or a new tab, and this page stays as it is. That way both tokens live only
 * in memory. A return address would need the link token in storage. See ADR 0021.
 */
export async function openPlaid(
  token: string,
  signal: AbortSignal,
): Promise<PlaidResult> {
  const closed: PlaidResult = { state: "closed", outside: false };
  if (signal.aborted) return closed;
  const stopped = new Promise<PlaidResult>((resolve) =>
    signal.addEventListener("abort", () => resolve(closed)),
  );
  let handler: PlaidHandler | undefined;
  const opened = load().then((plaid) => {
    if (signal.aborted) return closed;
    return new Promise<PlaidResult>((resolve) => {
      handler = plaid.create({
        token,
        onSuccess: (publicToken, { institution, accounts }) =>
          resolve({
            state: "finished",
            publicToken,
            institutionId: institution?.institution_id ?? null,
            accounts: accounts.map(({ name, mask }) => ({
              name: text(name),
              mask: text(mask),
            })),
          }),
        onExit: (error, { status }) =>
          resolve(
            error
              ? failure(error)
              : { state: "closed", outside: status === "requires_oauth" },
          ),
      });
      handler.open();
    });
  });
  try {
    return await Promise.race([opened, stopped]);
  } catch {
    return { state: "failed", reason: "load" };
  } finally {
    handler?.destroy();
  }
}
