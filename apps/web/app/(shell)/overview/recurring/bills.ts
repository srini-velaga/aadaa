import type {
  BillResult,
  BillSource,
  SaveBillInput,
} from "../../../components/bills/draft";
import type { Recurring } from "../../../components/overview/payments";
import type { Session } from "../../../session/session";
import { inTurn } from "../../transactions/private";

const REASONS: Record<string, string> = {
  "A payment belongs to another schedule":
    "One of these payments already belongs to another recurring payment.",
  "None of these payments counts as spending":
    "None of these payments counts as spending, so there is nothing to expect.",
  "The next one has to be after the last one":
    "Choose a day after the last payment, within a year or so.",
  "There are too many schedules": "You have 100 schedules. Remove one first.",
};
const GONE =
  "One of these payments was replaced by a newer version. Reload the page to see it.";
const UNCONFIRMED =
  "We could not confirm that this was saved. Try it again to be sure.";

function reason(error: unknown) {
  const detail =
    error && typeof error === "object" && "detail" in error && error.detail;
  return typeof detail === "string" ? REASONS[detail] : undefined;
}

/** Reads and saves the owner's schedules. Nothing is sent after a sign-out. */
export function billSource(session: Session): BillSource {
  const owner = session.getSnapshot().sessionId;
  const next = inTurn();
  type Answer = { data?: Recurring; error?: unknown; response: Response };
  type Call = Parameters<typeof session.call<Answer>>[0];

  async function change(call: Call): Promise<BillResult> {
    if (!owner || owner !== session.getSnapshot().sessionId)
      return { ok: false, error: UNCONFIRMED };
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
    async preview(draft) {
      try {
        const { data, error, response } = await session.call((api, options) =>
          api.POST("/v1/bill-schedules/preview", {
            ...options,
            body: {
              schedule_id: draft.id,
              payments: [...draft.payments],
              not_payments: [...draft.notPayments],
              rhythm: draft.rhythm,
              next_on: draft.nextOn,
              varies: draft.varies,
              amount: draft.amount,
              month_day: draft.monthDay,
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
      return {
        ok: false,
        error: "We could not work out this schedule. Check your connection.",
      };
    },

    save: next(({ id, schedule }: SaveBillInput) =>
      change((api, options) =>
        api.PUT("/v1/bill-schedules/{schedule_id}", {
          ...options,
          params: { path: { schedule_id: id } },
          body: schedule,
        }),
      ),
    ),

    remove: next((id: string) =>
      change((api, options) =>
        api.DELETE("/v1/bill-schedules/{schedule_id}", {
          ...options,
          params: { path: { schedule_id: id } },
        }),
      ),
    ),
  };
}
