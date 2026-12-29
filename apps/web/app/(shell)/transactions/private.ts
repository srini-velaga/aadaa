import type {
  AnswerCardInput,
  AnswerCardResult,
  AnswerTransfer,
  AnswerTransferInput,
  AnswerTransferResult,
  DownloadTransactions,
  PreviewRuleResult,
  RuleInput,
  SaveRuleInput,
  SaveRuleResult,
  SelectionSource,
  TransactionAccountOption,
  TransactionQuery,
  UpdateCategoryInput,
  UpdateCategoryResult,
  UpdateLeftOutInput,
  UpdateLeftOutResult,
} from "../../components/transactions/transactions.types";

import type { Session } from "../../session/session";
import { codeRefusal, confirmWithCode } from "../../session/new-code";
import { filterQuery, readCategory } from "./filters";
import { readExclusion, readPage, readRow } from "./read-page";

const REPLACED =
  "This transaction was replaced by a newer version. Reload the page to see it.";

const NOT_IN_DESCRIPTION =
  "The description of this transaction does not contain that keyword.";

/** Sends one save at a time, because each response describes other rows as well. */
export function inTurn() {
  let last: Promise<unknown> = Promise.resolve();
  return <Input, Result>(save: (input: Input) => Promise<Result>) =>
    (input: Input) => {
      const result = last.then(() => save(input));
      last = result.catch(() => null);
      return result;
    };
}

/** Saves what the owner says about a possible transfer. */
export function answerTransfer(session: Session): AnswerTransfer {
  async function send({
    outflowId,
    inflowId,
    accepted,
  }: AnswerTransferInput): Promise<AnswerTransferResult> {
    const { data, response } = await session.call((api, options) =>
      api.PUT("/v1/transfers/{outflow_id}/{inflow_id}", {
        ...options,
        params: { path: { outflow_id: outflowId, inflow_id: inflowId } },
        body: { accepted },
      }),
    );
    if (response.ok && data)
      return {
        ok: true,
        state: data.state,
        transactions: data.transactions.map(readRow),
      };
    // The connection to the API can also end after it saved the answer.
    if (response.status >= 500) throw new Error("The answer is not confirmed");
    return {
      ok: false,
      error:
        response.status === 404
          ? "One of these transactions was replaced by a newer version. Reload the page to see it."
          : response.status === 409
            ? "One of these two changed, so they can no longer be one transfer. Reload the page to see it."
            : "Your answer was not saved. Try again in a moment.",
    };
  }
  return async (input) => {
    try {
      // Repeating an answer is harmless, and only a response says what else changed.
      return await send(input).catch(() => send(input));
    } catch {
      return {
        ok: false,
        unconfirmed: true,
        error:
          "We could not confirm that your answer was saved. Try it again to be sure.",
      };
    }
  };
}

/** Reads and saves the signed-in owner's transactions from the browser. */
export function privateSource(session: Session) {
  const next = inTurn();
  return {
    answerTransfer: next(answerTransfer(session)),

    async loadAccounts(): Promise<TransactionAccountOption[] | null> {
      try {
        const { data } = await session.call((api, options) =>
          api.GET("/v1/accounts", options),
        );
        return data?.map(({ id, name }) => ({ id, name })) ?? null;
      } catch {
        return null;
      }
    },

    loadPage: (query: TransactionQuery) =>
      readPage(query, (filters) =>
        session.call((api, options) =>
          api.GET("/v1/transactions", {
            ...options,
            params: { query: filters },
          }),
        ),
      ),

    updateCategory: next(async function ({
      transactionId,
      categoryOverride,
    }: UpdateCategoryInput): Promise<UpdateCategoryResult> {
      const category = readCategory(categoryOverride);
      if (category !== categoryOverride)
        return { ok: false, error: "Choose a category from the list." };
      const { data, response } = await session.call((api, options) =>
        api.PUT("/v1/transactions/{transaction_id}/category", {
          ...options,
          params: { path: { transaction_id: transactionId } },
          body: { category },
        }),
      );
      if (response.ok && data) {
        const { exclusion, transfers, ruleCategory, unlinkedCard } =
          readRow(data);
        return {
          ok: true,
          change: { exclusion, transfers, ruleCategory, unlinkedCard },
          // The API can be from before RKI-109.
          others: (data.others ?? []).map(readRow),
        };
      }
      return {
        ok: false,
        error:
          response.status === 404
            ? REPLACED
            : "The category was not saved. Try again in a moment.",
      };
    }),

    async previewSelection({
      category: id,
      ids,
    }: Parameters<SelectionSource["preview"]>[0]): ReturnType<
      SelectionSource["preview"]
    > {
      const category = readCategory(id);
      if (!category)
        return { ok: false, error: "Choose a category from the list." };
      const { data, response } = await session.call((api, options) =>
        api.POST("/v1/transactions/categories/preview", {
          ...options,
          body: { category, transaction_ids: [...ids] },
        }),
      );
      return response.ok && data
        ? { ok: true, rows: data.transactions }
        : {
            ok: false,
            error:
              "We could not check what would change. Try again in a moment.",
          };
    },

    saveSelection: next(async function ({
      category: id,
      rows,
    }: Parameters<SelectionSource["save"]>[0]): ReturnType<
      SelectionSource["save"]
    > {
      const category = readCategory(id);
      if (!category)
        return { ok: false, error: "Choose a category from the list." };
      const { data, response } = await session.call((api, options) =>
        api.PUT("/v1/transactions/categories", {
          ...options,
          body: {
            category,
            transactions: rows.map((row) => ({
              id: row.id,
              category: readCategory(row.category),
            })),
          },
        }),
      );
      if (response.ok && data)
        return { ok: true, transactions: data.transactions.map(readRow) };
      // The connection to the API can also end after it saved them.
      if (response.status >= 500) throw new Error("The save is not confirmed");
      const outdated = response.status === 409;
      return {
        ok: false,
        outdated,
        error: outdated
          ? "Some of these changed in the meantime, so nothing was saved."
          : "Nothing was saved. Try again in a moment.",
      };
    }),

    async download({
      format,
      filters,
      code,
    }: Parameters<DownloadTransactions>[0]): ReturnType<DownloadTransactions> {
      const { value: confirmation_id, problem } = await confirmWithCode(
        session,
        { action: "export" },
        code,
      );
      if (problem !== undefined) return { problem };
      try {
        // An answer that was cut off is not JSON, so it can't become a file.
        const { data, error, response } = await session.call((api, options) =>
          api.POST("/v1/transactions/download", {
            ...options,
            body: {
              ...filterQuery(filters),
              search: filters.search,
              confirmation_id,
              format,
            },
            // A little longer than our server waits, so that its answer arrives.
            signal: AbortSignal.timeout(35_000),
          }),
        );
        if (data) return { value: data };
        if (response.status === 403) return { problem: codeRefusal(error) };
      } catch {
        // The same as an answer without a file.
      }
      return {
        problem:
          "Your file could not be made. Try again with the next code that your app shows.",
      };
    },

    async previewRule({
      transactionId,
      category: id,
      keyword,
    }: RuleInput): Promise<PreviewRuleResult> {
      const category = readCategory(id);
      if (!category)
        return { ok: false, error: "Choose a category from the list." };
      const { data, response } = await session.call((api, options) =>
        api.POST("/v1/transactions/{transaction_id}/category-rule/preview", {
          ...options,
          params: { path: { transaction_id: transactionId } },
          body: { category, keyword },
        }),
      );
      if (response.ok && data)
        return {
          ok: true,
          preview: {
            keyword: data.keyword,
            ruleCategory: data.rule_category,
            matches: data.matches,
            changes: data.changes,
            transactions: data.transactions.map(({ posted_on, ...match }) => ({
              ...match,
              date: posted_on,
            })),
            parties: data.parties,
            examples: data.examples,
          },
        };
      return {
        ok: false,
        refused: response.status === 404 || response.status === 422,
        error:
          response.status === 404
            ? REPLACED
            : response.status === 422
              ? NOT_IN_DESCRIPTION
              : "We could not check what would change. Try again in a moment.",
      };
    },

    saveRule: next(async function ({
      transactionId,
      category: id,
      keyword,
      agreedChanges,
    }: SaveRuleInput): Promise<SaveRuleResult> {
      const category = readCategory(id);
      if (!category)
        return { ok: false, error: "Choose a category from the list." };
      const { data, response } = await session.call((api, options) =>
        api.PUT("/v1/transactions/{transaction_id}/category-rule", {
          ...options,
          params: { path: { transaction_id: transactionId } },
          body: { category, keyword, agreed_changes: agreedChanges },
        }),
      );
      if (response.ok && data)
        return {
          ok: true,
          transaction: readRow(data.transaction),
          others: data.transaction.others.map(readRow),
        };
      return {
        ok: false,
        error:
          response.status === 409
            ? "Your transactions changed in the meantime, so nothing was saved. Look at the new number and try again."
            : response.status === 404
              ? REPLACED
              : response.status === 422
                ? NOT_IN_DESCRIPTION
                : "Your choice was not saved. Try again in a moment.",
      };
    }),

    answerCard: next(async function ({
      transactionId,
      counted,
      payments,
    }: AnswerCardInput): Promise<AnswerCardResult> {
      const { data, response } = await session.call((api, options) =>
        api.PUT("/v1/transactions/{transaction_id}/unlinked-card", {
          ...options,
          params: { path: { transaction_id: transactionId } },
          body: { counted, agreed_payments: payments },
        }),
      );
      if (response.ok && data)
        return { ok: true, transactions: data.transactions.map(readRow) };
      const outdated = response.status === 409 || response.status === 404;
      return {
        ok: false,
        outdated,
        error: outdated
          ? "Your payments changed in the meantime, so nothing was saved. Look at the new number and try again."
          : "Your answer was not saved. Try again in a moment.",
      };
    }),

    updateLeftOut: next(async function ({
      transactionId,
      leftOut,
    }: UpdateLeftOutInput): Promise<UpdateLeftOutResult> {
      const { data, response } = await session.call((api, options) =>
        api.PUT("/v1/transactions/{transaction_id}/left-out", {
          ...options,
          params: { path: { transaction_id: transactionId } },
          body: { left_out: leftOut },
        }),
      );
      if (response.ok && data)
        return {
          ok: true,
          exclusion: readExclusion(data.exclusion),
          unlinkedCard: data.unlinked_card,
        };
      return {
        ok: false,
        error:
          response.status === 404
            ? REPLACED
            : "Your choice was not saved. Try again in a moment.",
      };
    }),
  };
}
