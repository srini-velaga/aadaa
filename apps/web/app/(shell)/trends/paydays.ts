import type {
  Paydays,
  PaydayResult,
  PaydaySource,
} from "../../components/paydays/draft";
import type { Session } from "../../session/session";
import { inTurn } from "../transactions/private";

const REASONS: Record<string, string> = {
  "A deposit belongs to another payday":
    "One of these deposits already belongs to another payday.",
  "None of these deposits counts as income":
    "None of these deposits counts as income, so there is nothing to expect.",
  "These deposits went into different accounts":
    "Choose deposits into one account. Each account has its own payday.",
  "The next payday has to be after the last one":
    "Choose a day after the last deposit, within a year.",
  "There are too many paydays": "You have 50 paydays. Remove one first.",
};
const GONE =
  "One of these deposits was replaced by a newer version. Reload the page to see it.";
const UNCONFIRMED =
  "We could not confirm that this was saved. Try it again to be sure.";
const UNREACHED = "We could not work out this payday. Check your connection.";

function reason(error: unknown) {
  const detail =
    error && typeof error === "object" && "detail" in error && error.detail;
  return typeof detail === "string" ? REASONS[detail] : undefined;
}

/** Reads and saves the owner's paydays. Nothing is sent after a sign-out. */
export function paydaySource(session: Session): PaydaySource {
  const owner = session.getSnapshot().sessionId;
  const next = inTurn();
  const current = () => owner && owner === session.getSnapshot().sessionId;
  type Answer = { data?: Paydays; error?: unknown; response: Response };
  type Call = Parameters<typeof session.call<Answer>>[0];

  async function change(call: Call): Promise<PaydayResult> {
    if (!current()) return { ok: false, error: UNCONFIRMED };
    try {
      const { data, error, response } = await session.call(call);
      if (response.ok && data) return { ok: true, list: data };
      if (response.status < 500)
        return {
          ok: false,
          error:
            response.status === 404
              ? GONE
              : (reason(error) ?? "This was not saved. Try again in a moment."),
        };
    } catch {
      // The same as an answer that did not arrive.
    }
    return { ok: false, error: UNCONFIRMED };
  }

  return {
    async load() {
      if (!current()) return null;
      try {
        const { data, response } = await session.call((api, options) =>
          api.GET("/v1/paydays", options),
        );
        if (response.ok && data) return data;
        if (response.status === 404) return "none";
      } catch {
        // The same as an answer that did not arrive.
      }
      return null;
    },

    async preview(draft) {
      if (!current()) return { ok: false, error: UNREACHED };
      try {
        const { data, error, response } = await session.call((api, options) =>
          api.POST("/v1/paydays/preview", {
            ...options,
            body: {
              payday_id: draft.id,
              deposits: [...draft.deposits],
              not_deposits: [...draft.notDeposits],
              rhythm: draft.rhythm,
              next_on: draft.nextOn,
              month_days: draft.monthDays && [...draft.monthDays],
              varies: draft.varies,
              amount: draft.amount,
            },
          }),
        );
        if (response.ok && data) return { ok: true, preview: data };
        const refused = response.status === 404 || response.status === 409;
        const why = response.status === 404 ? GONE : reason(error);
        if (refused && why) return { ok: false, refused, error: why };
      } catch {
        // The same as an answer without a preview.
      }
      return { ok: false, error: UNREACHED };
    },

    save: next(({ id, payday }) =>
      change((api, options) =>
        api.PUT("/v1/paydays/{payday_id}", {
          ...options,
          params: { path: { payday_id: id } },
          body: payday,
        }),
      ),
    ),

    remove: next((id) =>
      change((api, options) =>
        api.DELETE("/v1/paydays/{payday_id}", {
          ...options,
          params: { path: { payday_id: id } },
        }),
      ),
    ),

    dismiss: next(({ deposit, dismissed }) =>
      change((api, options) =>
        api.PUT("/v1/payday-suggestions/{deposit_id}", {
          ...options,
          params: { path: { deposit_id: deposit } },
          body: { dismissed },
        }),
      ),
    ),
  };
}
