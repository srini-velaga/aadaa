import { ChevronRight, Landmark, PencilLine, Upload } from "lucide-react";
import { useId } from "react";
import { ICON_CLASS } from "../transactions/transactions.styles";
import type { Way } from "./sheet-state";

const WAYS = [
  {
    way: "bank",
    icon: Landmark,
    name: "Connect a bank",
    text: "Balances and transactions update automatically.",
    first: "Use Plaid to update balances and transactions automatically.",
  },
  {
    way: "file",
    icon: Upload,
    name: "Upload a file",
    text: "Import transactions from a bank’s CSV file.",
    first: "Import transactions from a bank CSV when you choose.",
  },
  {
    way: "type",
    icon: PencilLine,
    name: "Enter by hand",
    text: "Track cash, a loan or a home yourself.",
    first: "Start with a balance and update it yourself.",
  },
] as const;

/** The question that comes before each way to add an account. */
export function AddChoice({
  notBank,
  onPick,
  welcome = false,
}: {
  /** Why no bank can be connected right now. */
  notBank: string | null;
  onPick: (way: Way) => void;
  /** For the first account, where they stand side by side when there is room. */
  welcome?: boolean;
}) {
  const id = useId();
  return (
    <ul
      aria-label="Ways to add an account"
      className={`grid grid-cols-1 ${welcome ? "gap-3 lg:grid-cols-3" : "gap-2.5"}`}
    >
      {WAYS.map(({ way, icon: Icon, name, text, first }) => {
        const reason = way === "bank" ? notBank : null;
        return (
          <li key={way} className="@container min-w-0">
            <button
              type="button"
              aria-labelledby={`${id}-${way}`}
              aria-describedby={`${id}-${way}-text`}
              aria-disabled={reason ? true : undefined}
              onClick={() => !reason && onPick(way)}
              className={`flex w-full cursor-pointer items-center gap-3.5 rounded-3xl bg-white p-4 text-left wrap-anywhere transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink aria-disabled:cursor-not-allowed aria-disabled:hover:bg-white ${welcome ? "h-full sm:p-5 lg:items-start" : ""}`}
            >
              {/* At very large text the words need the room. */}
              <span aria-hidden="true" className="@max-[13rem]:hidden">
                <span className={ICON_CLASS}>
                  <Icon size={20} />
                </span>
              </span>
              <span className="block min-w-0 grow">
                <span
                  id={`${id}-${way}`}
                  className="block text-lg leading-7 font-bold"
                >
                  {name}
                </span>
                <span
                  id={`${id}-${way}-text`}
                  className="block text-sm leading-6 text-muted"
                >
                  {reason ?? (welcome ? first : text)}
                </span>
              </span>
              {!reason && (
                <ChevronRight
                  size={18}
                  aria-hidden
                  className={`shrink-0 text-muted @max-[13rem]:hidden ${welcome ? "lg:mt-3" : ""}`}
                />
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
