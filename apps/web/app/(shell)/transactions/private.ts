import type {
  AnswerTransferInput,
  AnswerTransferResult,
  TransactionAccountOption,
  TransactionQuery,
  UpdateCategoryInput,
  UpdateCategoryResult,
  UpdateLeftOutInput,
  UpdateLeftOutResult,
} from "../../components/transactions/transactions.types";
import { monthRange } from "../../components/overview/period";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";
import { categories } from "./filters";
import { readExclusion, readPage, readRow } from "./read-page";

const REPLACED =
  "This transaction was replaced by a newer version. Reload the page to see it.";

/** Saves what the owner says about a possible transfer. */
export function answerTransfer(session: Session) {
  return async ({
    outflowId,
    inflowId,
    accepted,
  }: AnswerTransferInput): Promise<AnswerTransferResult> => {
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
    return {
      ok: false,
      error:
        response.status === 404
          ? "One of these transactions was replaced by a newer version. Reload the page to see it."
          : response.status === 409
            ? "One of these two changed, so they can no longer be one transfer. Reload the page to see it."
            : "Your answer was not saved. Try again in a moment.",
    };
  };
}

/** Reads and saves the signed-in owner's transactions from the browser. */
export function privateSource(session: Session) {
  return {
    answerTransfer: answerTransfer(session),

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

    loadCashFlow: () =>
      readPrivate(session, (api, options) => api.GET("/v1/cash-flow", options)),

    loadMonth: (period: string) =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/cash-flow", {
          ...options,
          params: { query: monthRange(period) },
        }),
      ),

    loadPage: (query: TransactionQuery) =>
      readPage(query, (filters) =>
        session.call((api, options) =>
          api.GET("/v1/transactions", {
            ...options,
            params: { query: filters },
          }),
        ),
      ),

    async updateCategory({
      transactionId,
      categoryOverride,
    }: UpdateCategoryInput): Promise<UpdateCategoryResult> {
      const category =
        categories.find(({ id }) => id === categoryOverride)?.id ?? null;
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
        const { exclusion, transfers } = readRow(data);
        return { ok: true, change: { exclusion, transfers } };
      }
      return {
        ok: false,
        error:
          response.status === 404
            ? REPLACED
            : "The category was not saved. Try again in a moment.",
      };
    },

    async updateLeftOut({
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
        return { ok: true, exclusion: readExclusion(data.exclusion) };
      return {
        ok: false,
        error:
          response.status === 404
            ? REPLACED
            : "Your choice was not saved. Try again in a moment.",
      };
    },
  };
}
