import { loadHistory } from "./history";
import type { components } from "@finance/api-client";
import { isDebt } from "../../components/accounts/balance-label";
import type {
  ManualAccountRecord,
  ManualAccountActionResult,
  ManualAccountCallbacks,
} from "../../components/manual-accounts/manual-accounts.types";
import { isValidCurrencyCode } from "../../components/manual-accounts/manual-accounts.validation";
import { limitReached } from "../../session/limit";
import type { Session } from "../../session/session";
import { inTurn } from "../transactions/private";

type Account = components["schemas"]["Account"];
type Update = (
  change: (accounts: ManualAccountRecord[]) => ManualAccountRecord[],
) => void;

const fields = new Map([
  ["name", ["name", "Enter an account name of up to 100 characters."]],
  ["kind", ["accountType", "Select an account type."]],
  ["currency", ["currency", "Check the account currency."]],
  [
    "institution_name",
    ["institutionName", "Use up to 80 characters for the institution."],
  ],
  ["amount", ["amount", "Enter a decimal amount of up to 40 characters."]],
  ["as_of", ["asOfDate", "Choose today or an earlier date."]],
  ["note", ["note", "Use up to 240 characters for the note."]],
  [
    "opening_balance.amount",
    ["openingBalanceAmount", "Enter a decimal amount of up to 40 characters."],
  ],
  [
    "opening_balance.as_of",
    ["openingBalanceDate", "Choose today or an earlier date."],
  ],
  [
    "opening_balance.note",
    ["openingBalanceNote", "Use up to 240 characters for the note."],
  ],
]);

const unknownSave = {
  ok: false,
  error: "We could not confirm the save. Try again with the same details.",
} as const;

function rejected({
  response,
  error,
}: {
  response: Response;
  error?: components["schemas"]["HTTPValidationError"];
}): ManualAccountActionResult {
  if (response.status === 422) {
    const limit = limitReached(error);
    if (limit) return { ok: false, error: `${limit} Nothing was saved.` };
    const fieldErrors: Record<string, string> = {};
    for (const { loc } of error?.detail ?? []) {
      const field = fields.get(loc.slice(1).join("."));
      if (field) fieldErrors[field[0]] = field[1];
    }
    return {
      ok: false,
      error:
        fieldErrors.currency ??
        "Check the details and try again. Nothing was saved.",
      fieldErrors,
    };
  }
  if (response.status === 409)
    return {
      ok: false,
      error:
        "The account or an earlier save conflicts with this change. Reload and check the account and its history before trying again.",
    };
  if (response.status === 404)
    return {
      ok: false,
      error: "Account not found. Reload to see your accounts.",
    };
  return unknownSave;
}

function details(account: Account) {
  return {
    id: account.id,
    name: account.name,
    originalName: account.original_name ?? undefined,
    nickname: account.nickname,
    accountType: account.kind,
    classification: isDebt(account.kind)
      ? ("debt" as const)
      : ("asset" as const),
    currency: account.currency,
    archivedAt: account.archived_at,
    institutionName: account.institution_name ?? undefined,
    mask: account.mask ?? undefined,
    readOnly: account.source !== "manual",
    unsavedTransactions: account.unsaved_transactions,
    // An API from before RKI-130 does not send it.
    continuedBy: account.continued_by ?? undefined,
  };
}

function params(account_id: string) {
  return { path: { account_id } };
}

export function privateSource(session: Session, update: Update) {
  const ownerSession = session.getSnapshot().sessionId;
  const pending = new Map<
    string,
    { id: string; details: string; earlier?: boolean }
  >();
  // Counts the start and end of each balance save, so that a history read which
  // overlapped one is not shown as current.
  const saves = new Map<string, number>();
  const countSave = (id: string) => saves.set(id, (saves.get(id) ?? 0) + 1);
  // What the last change on this page returned, so that an older read does not undo it.
  const moved = new Map<string, Partial<ManualAccountRecord>>();
  function checkSession() {
    if (!ownerSession || ownerSession !== session.getSnapshot().sessionId)
      throw new DOMException("Session changed", "AbortError");
  }

  async function history(id: string) {
    checkSession();
    const rows = await loadHistory(session, id);
    checkSession();
    const balanceHistory = rows ?? [];
    return {
      balanceHistory,
      currentBalance: balanceHistory[0] ?? null,
      historyFailed: !rows,
    };
  }

  async function list() {
    checkSession();
    const result = await session.call((api, options) =>
      api.GET("/v1/accounts", options),
    );
    checkSession();
    return result.data;
  }

  async function add(
    account: Account,
    earlier = false,
  ): Promise<ManualAccountActionResult> {
    const balances = await history(account.id);
    const record = { ...details(account), ...balances };
    update((rows) => [record, ...rows.filter((row) => row.id !== account.id)]);
    const message = earlier
      ? `Your earlier save created ${account.name}. The changed details were not submitted. Rename the account or update its balance below. If these details were for a different account, enter them again.`
      : `Saved ${account.name}.`;
    return {
      ok: true,
      created: earlier ? undefined : account.id,
      message:
        message +
        (balances.historyFailed ? " Reload its history with Try again." : ""),
    };
  }

  function updateAccount(id: string, changes: Partial<ManualAccountRecord>) {
    checkSession();
    update((rows) =>
      rows.map((row) => (row.id === id ? { ...row, ...changes } : row)),
    );
  }

  async function save(action: () => Promise<ManualAccountActionResult>) {
    checkSession();
    try {
      const result = await action();
      checkSession();
      return result;
    } catch {
      checkSession();
      return unknownSave;
    }
  }

  // Each of these answers with the whole account, so a late answer must not undo the next.
  const change = inTurn()(save);

  const actions: ManualAccountCallbacks = {
    onCreateAccount: (input) =>
      save(async () => {
        const {
          name,
          accountType: kind,
          currency,
          institutionName,
          openingBalance,
        } = input;
        if (!isValidCurrencyCode(currency))
          return { ok: false, error: "Select a supported currency." };
        const body = {
          name,
          kind,
          currency,
          institution_name: institutionName,
          opening_balance: openingBalance && {
            amount: openingBalance.amount,
            as_of: openingBalance.asOfDate,
            note: openingBalance.note,
          },
        };
        const previous = pending.get("create");
        const serialized = JSON.stringify(body);
        if (previous && previous.details !== serialized) {
          const accounts = await list();
          if (!accounts) return unknownSave;
          const earlier = accounts.find((row) => row.id === previous.id);
          if (earlier) {
            pending.delete("create");
            return add(earlier, true);
          }
        }
        // Even after a negative read the first request could still be committing.
        const request_id = previous?.id ?? crypto.randomUUID();
        pending.set("create", { id: request_id, details: serialized });
        const result = await session.call((api, options) =>
          api.POST("/v1/accounts", {
            ...options,
            body: { ...body, request_id },
          }),
        );
        if (result.data) pending.delete("create");
        else if (result.response.status === 422) {
          // A rejection only rules out this attempt, not an earlier lost reply.
          if (previous) pending.set("create", previous);
          else pending.delete("create");
        }
        if (!result.data) return rejected(result);
        return add(result.data);
      }),
    onRecordBalance: ({ accountId, currency, amount, asOfDate, note }) =>
      save(async () => {
        if (!isValidCurrencyCode(currency))
          return { ok: false, error: "Check the account currency." };
        const body = { currency, amount, as_of: asOfDate, note };
        const previous = pending.get(accountId);
        const serialized = JSON.stringify(body);
        const request_id =
          previous?.details === serialized ? previous.id : crypto.randomUUID();
        const earlier =
          previous && (previous.earlier || previous.details !== serialized);
        pending.set(accountId, {
          id: request_id,
          details: serialized,
          earlier,
        });
        countSave(accountId);
        const result = await session
          .call((api, options) =>
            api.POST("/v1/accounts/{account_id}/balances", {
              ...options,
              params: params(accountId),
              body: { ...body, request_id },
            }),
          )
          .finally(() => countSave(accountId));
        if (result.data) pending.delete(accountId);
        else if (result.response.status === 422) {
          // A rejection only rules out this attempt, not an earlier lost reply.
          if (previous && earlier) pending.set(accountId, previous);
          else pending.delete(accountId);
        }
        if (!result.data) return rejected(result);
        const balances = await history(accountId);
        updateAccount(accountId, balances);
        return {
          ok: true,
          message:
            "Balance saved." +
            (earlier
              ? " Your earlier entry may also have been saved. Check your balance history."
              : "") +
            (balances.historyFailed ? " Reload history with Try again." : ""),
        };
      }),
    onNickname: (accountId, nickname) =>
      change(async () => {
        const result = await session.call((api, options) =>
          api.PUT("/v1/accounts/{account_id}/nickname", {
            ...options,
            params: params(accountId),
            body: { nickname: nickname.trim() },
          }),
        );
        if (!result.data) return rejected(result);
        const saved = details(result.data);
        moved.set(accountId, saved);
        updateAccount(accountId, saved);
        return {
          ok: true,
          message: nickname.trim() ? "Nickname saved." : "Nickname removed.",
        };
      }),
    onRenameAccount: ({ accountId, name }) =>
      change(async () => {
        const result = await session.call((api, options) =>
          api.PATCH("/v1/accounts/{account_id}", {
            ...options,
            params: params(accountId),
            body: { name },
          }),
        );
        if (!result.data) return rejected(result);
        const saved = details(result.data);
        moved.set(accountId, saved);
        updateAccount(accountId, saved);
        return {
          ok: true,
          message: `Renamed to ${saved.originalName ?? saved.name}.`,
        };
      }),
    onArchiveAccount: ({ accountId }) =>
      change(async () => {
        const result = await session.call((api, options) =>
          api.POST("/v1/accounts/{account_id}/archive", {
            ...options,
            params: params(accountId),
          }),
        );
        if (!result.data) return rejected(result);
        const saved = details(result.data);
        moved.set(accountId, saved);
        updateAccount(accountId, saved);
        return {
          ok: true,
          message: `${saved.name} archived.`,
        };
      }),
    onRestoreAccount: ({ accountId }) =>
      change(async () => {
        const result = await session.call((api, options) =>
          api.POST("/v1/accounts/{account_id}/restore", {
            ...options,
            params: params(accountId),
          }),
        );
        if (!result.data) return rejected(result);
        const saved = details(result.data);
        moved.set(accountId, saved);
        updateAccount(accountId, saved);
        return {
          ok: true,
          message: `${saved.name} is back. Its last balance counts again.`,
        };
      }),
  };
  return {
    ...actions,
    async loadAccounts() {
      const before = new Map(moved);
      const accounts = await list();
      if (!accounts) return null;
      const rows = await Promise.all(
        accounts
          .toSorted((a, b) => a.name.localeCompare(b.name))
          .map(async (account) => {
            const balances = await history(account.id);
            // The list has the balance too, so it doesn't take a history to know it.
            if (balances.historyFailed && account.balance) {
              const { amount, currency, as_of: asOfDate } = account.balance;
              balances.currentBalance = {
                amount,
                currency,
                asOfDate,
                note: undefined,
              };
            }
            return { ...details(account), ...balances };
          }),
      );
      return rows.map((row) => {
        const since = moved.get(row.id);
        return since && since !== before.get(row.id)
          ? { ...row, ...since }
          : row;
      });
    },
    async onRetryHistory(id: string) {
      const before = saves.get(id);
      const balances = await history(id).catch(() => null);
      // Another failure keeps what is on screen.
      if (balances?.historyFailed === false && saves.get(id) === before)
        update((rows) =>
          rows.map((row) =>
            row.id === id && row.historyFailed ? { ...row, ...balances } : row,
          ),
        );
    },
  };
}
