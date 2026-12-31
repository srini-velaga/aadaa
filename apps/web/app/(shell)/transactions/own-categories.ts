import type { components } from "@finance/api-client";
import { useAnswer, useRequest } from "../../components/report";
import type {
  AddCategoryResult,
  NewCategory,
} from "../../components/transactions/transactions.types";
import { limitReached } from "../../session/limit";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";
import { withOwn } from "./filters";

type OwnCategory = components["schemas"]["OwnCategoryItem"];

export const NAME_TAKEN = "There is already a category with this name.";

export function isNameTaken(error: unknown) {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  return (
    Array.isArray(detail) && detail.some(({ type }) => type === "name_taken")
  );
}

/** Reads and adds the signed-in owner's own categories. */
export function ownCategorySource(session: Session) {
  return {
    list: (): Promise<OwnCategory[] | null> =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/categories", options),
      ),

    async add({
      name,
      countsAs,
    }: NewCategory): Promise<
      { ok: true; added: OwnCategory } | { ok: false; error: string }
    > {
      try {
        const { data, error } = await session.call((api, options) =>
          api.POST("/v1/categories", {
            ...options,
            body: { name, counts_as: countsAs },
          }),
        );
        if (data) return { ok: true, added: data };
        return {
          ok: false,
          error: isNameTaken(error)
            ? NAME_TAKEN
            : (limitReached(error) ??
              "The category was not added. Try again in a moment."),
        };
      } catch {
        return {
          ok: false,
          error:
            "We could not confirm that the category was added. Look for it in the list.",
        };
      }
    },
  };
}

/** With the categories, so that no figure is on screen before their names. */
export async function withNames<T>(
  figures: Promise<T>,
  categories: Promise<unknown>,
): Promise<T> {
  await categories;
  return figures;
}

/** Every category the owner can choose, with those added on this page. */
export function useOwnCategories(
  source: ReturnType<typeof ownCategorySource>,
  initial: Promise<OwnCategory[] | null>,
) {
  const { request, retry, change, refresh } = useRequest(initial, source.list);
  const own = useAnswer(request);
  return {
    ready: own !== undefined,
    /** Without the names, own categories can't be told apart or chosen. */
    failed: own === null,
    retry,
    /** Such as after one was added in another tab. */
    refresh: () => refresh(false),
    categories: withOwn(own ?? []),
    async add(input: NewCategory): Promise<AddCategoryResult> {
      const result = await source.add(input);
      // It can exist without being here, from another tab or an answer that got lost.
      const all = await source.list();
      if (all) change(async () => all);
      else if (result.ok && own) change(async () => [...own, result.added]);
      return result.ok ? { ok: true, id: result.added.id } : result;
    },
  };
}
