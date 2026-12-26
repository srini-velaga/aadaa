import type { components } from "@finance/api-client";
import type {
  CheckResult,
  ImportSource,
  Mapping,
  Problems,
} from "../../../components/csv-import/csv-import.types";
import { limitReached } from "../../../session/limit";
import { readPrivate } from "../../../session/read";
import type { Session } from "../../../session/session";

const FIELDS: Record<string, keyof Mapping> = {
  date_column: "date",
  amount_column: "amount",
  money_out_column: "out",
  money_in_column: "in",
  merchant_column: "merchant",
  date_format: "format",
  positive_amounts: "positive",
};
const REFUSED = {
  state: "refused",
  problem: "The file could not be checked. Nothing was added. Try again.",
  fields: {},
} as const;

function toBase64(content: Uint8Array) {
  let text = "";
  // In parts, because a call takes a limited number of arguments.
  for (let at = 0; at < content.length; at += 0x8000)
    text += String.fromCharCode(...content.subarray(at, at + 0x8000));
  return btoa(text);
}

/** The API's own words. They never repeat what the file contains. */
function explain({
  detail,
}: components["schemas"]["HTTPValidationError"]): CheckResult {
  const fields: Problems = {};
  const rest: string[] = [];
  for (const { loc, msg, type } of detail ?? []) {
    const field = FIELDS[loc[1]];
    // Any other type comes from the shape of the request and speaks to developers.
    if (type !== "value_error" && type !== "limit_reached") {
      if (field) fields[field] = "This column can’t be used.";
      else rest.push("This file can’t be used.");
    } else if (field) fields[field] = `${msg}.`;
    else rest.push(`${msg}.`);
  }
  return { state: "refused", problem: rest.join(" ") || null, fields };
}

/** Checks, adds and undoes the signed-in owner's uploads. */
export function importSource(session: Session): ImportSource {
  const loadImports = () =>
    readPrivate(session, (api, options) => api.GET("/v1/imports", options));

  return {
    loadImports,

    async check({ accountId, fileName, content, mapping }) {
      const { format, layout, positive } = mapping;
      if (!format || (layout === "one" && !positive)) return REFUSED;
      try {
        const { data, error, response } = await session.call((api, options) =>
          api.POST("/v1/imports/preview", {
            ...options,
            body: {
              account_id: accountId,
              // The API takes this many characters. A name does no more than label it.
              file_name: Array.from(fileName).slice(0, 255).join(""),
              content: toBase64(content),
              date_column: mapping.date,
              date_format: format,
              merchant_column: mapping.merchant,
              ...(layout === "one"
                ? {
                    amount_column: mapping.amount,
                    positive_amounts: positive || null,
                  }
                : {
                    money_out_column: mapping.out,
                    money_in_column: mapping.in,
                  }),
            },
          }),
        );
        if (data) return { state: "checked", preview: data };
        if (response.status === 422 && error) return explain(error);
        if (response.status === 404 || response.status === 409)
          return {
            ...REFUSED,
            problem:
              "This account no longer takes uploads, for example because it was archived. Nothing was added. Reload the page to see your accounts.",
          };
      } catch {
        // The same as no answer.
      }
      return { ...REFUSED, unanswered: true };
    },

    async confirm(id, choices) {
      let status: number;
      let limit: string | null;
      try {
        const { data, error, response } = await session.call((api, options) =>
          api.POST("/v1/imports/{import_id}/confirm", {
            ...options,
            params: { path: { import_id: id } },
            body: choices,
          }),
        );
        if (data) return { state: "added", added: data.added, earlier: false };
        status = response.status;
        limit = limitReached(error);
      } catch {
        return { state: "unsure" };
      }
      if (status !== 404 && status !== 409 && status !== 422)
        return { state: "unsure" };
      if (limit) return { state: "changed", why: limit };
      const imports = await loadImports();
      if (!imports) return { state: "unsure" };
      const earlier = imports.find((row) => row.id === id);
      if (earlier?.undone_at)
        return { state: "changed", why: "This import was undone meanwhile." };
      if (earlier)
        return { state: "added", added: earlier.added, earlier: true };
      if (status === 404)
        return {
          state: "changed",
          why: "The file was no longer waiting, because it was too old or another upload into this account replaced it.",
        };
      return {
        state: "changed",
        why: "Something in this account changed since the file was checked.",
      };
    },

    async undo(id) {
      try {
        const { response } = await session.call((api, options) =>
          api.DELETE("/v1/imports/{import_id}", {
            ...options,
            params: { path: { import_id: id } },
          }),
        );
        // One that is not there any more has nothing left to undo.
        return response.ok || response.status === 404;
      } catch {
        return false;
      }
    },
  };
}
