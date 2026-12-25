import type {
  DownloadTransactions,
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
import { codeRefusal, confirmWithCode } from "../../session/new-code";
import { categories, filterQuery } from "./filters";
import { readExclusion, readPage } from "./read-page";

const REPLACED =
  "This transaction was replaced by a newer version. Reload the page to see it.";

/** Reads and saves the signed-in owner's transactions from the browser. */
export function privateSource(session: Session) {
  return {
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
      const { response } = await session.call((api, options) =>
        api.PUT("/v1/transactions/{transaction_id}/category", {
          ...options,
          params: { path: { transaction_id: transactionId } },
          body: { category },
        }),
      );
      if (response.ok) return { ok: true };
      return {
        ok: false,
        error:
          response.status === 404
            ? REPLACED
            : "The category was not saved. Try again in a moment.",
      };
    },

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
