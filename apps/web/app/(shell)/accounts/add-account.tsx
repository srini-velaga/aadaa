"use client";

import { ArrowLeft, Landmark, PencilLine, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useRef, useState, type Ref } from "react";
import { flushSync } from "react-dom";
import { startWith } from "../../components/csv-import/start-with";
import { CreateManualAccountForm } from "../../components/manual-accounts/create-manual-account-form";
import type {
  ManualAccountCallbacks,
  ManualAccountRecord,
  ManualAccountSaved,
} from "../../components/manual-accounts/manual-accounts.types";
import {
  ICON_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";

const IMPORT = "/transactions/import";

export type Way = "file" | "type" | "bank";

const WAYS = [
  {
    way: "bank",
    icon: Landmark,
    name: "Connect a bank",
    text: "Sign in to your bank through Plaid. Balances and transactions then update by themselves.",
  },
  {
    way: "file",
    icon: Upload,
    name: "Upload a file",
    text: "Add transactions from a CSV file that you downloaded from your bank.",
  },
  {
    way: "type",
    icon: PencilLine,
    name: "Type it in",
    text: "Enter a name and a balance, and update it yourself. Good for cash, a loan or a home.",
  },
] as const;

/** The question that comes before each way to add an account. */
export function AddChoice({
  headingRef,
  notBank,
  onPick,
  onCancel,
  onFocus,
}: {
  headingRef: Ref<HTMLHeadingElement>;
  /** Why no bank can be connected right now. */
  notBank: string | null;
  onPick: (way: Way) => void;
  /** Left out on a page that has nothing else to show. */
  onCancel?: () => void;
  /** Once someone is about to answer. */
  onFocus?: () => void;
}) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      onFocus={onFocus}
      className={`${TILE_CLASS} min-w-0`}
    >
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h2
          id={id}
          ref={headingRef}
          tabIndex={-1}
          className="w-fit rounded-lg text-xl font-bold tracking-tight focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
        >
          How do you want to add an account?
        </h2>
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className={SECONDARY_BUTTON_CLASS}
          >
            Cancel
          </button>
        )}
      </div>
      <ul className="mt-4 grid grid-cols-1 gap-2.5 md:grid-cols-3 md:gap-3.5">
        {WAYS.map(({ way, icon: Icon, name, text }) => {
          const reason = way === "bank" ? notBank : null;
          return (
            <li key={way} className="min-w-0">
              <button
                type="button"
                aria-labelledby={`${id}-${way}`}
                aria-describedby={`${id}-${way}-text`}
                aria-disabled={reason ? true : undefined}
                onClick={() => !reason && onPick(way)}
                className="flex h-full w-full cursor-pointer items-start gap-3.5 rounded-2xl bg-page p-4 text-left wrap-anywhere transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink aria-disabled:cursor-not-allowed aria-disabled:hover:bg-page md:flex-col md:p-5"
              >
                <span aria-hidden="true" className={ICON_CLASS}>
                  <Icon size={20} />
                </span>
                <span className="block min-w-0">
                  <span
                    id={`${id}-${way}`}
                    className="block text-lg leading-7 font-bold"
                  >
                    {name}
                  </span>
                  <span
                    id={`${id}-${way}-text`}
                    className="mt-0.5 block text-sm leading-6 text-muted"
                  >
                    {reason ?? text}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Returns to the question. It waits while something is being saved. */
export function BackToWays({
  locked,
  onBack,
}: {
  locked: boolean;
  onBack: () => void;
}) {
  return (
    <button
      type="button"
      aria-disabled={locked || undefined}
      onClick={() => !locked && onBack()}
      className="-mt-2 mb-1 inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full pr-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink aria-disabled:cursor-progress aria-disabled:text-ink/65"
    >
      <ArrowLeft size={16} aria-hidden />
      All ways to add
    </button>
  );
}

/**
 * The form for an account kept by hand. A file goes into such an account too, so its way
 * starts here and goes on to the import. Both share what was typed.
 */
export function AddByHand({
  way,
  accounts,
  bankAccounts,
  onCreateAccount,
  onSaved,
  onBack,
  onClose,
}: {
  /** Null while it is closed. */
  way: "file" | "type" | null;
  /** The open accounts that take a file. */
  accounts: readonly ManualAccountRecord[];
  /** Whether open accounts are from a bank that is read, or was. They take no file. */
  bankAccounts: { read: boolean; ended: boolean };
  onCreateAccount: ManualAccountCallbacks["onCreateAccount"];
  /** After a save that leaves the owner on this page. */
  onSaved: (message: string) => void;
  onBack: () => void;
  onClose: () => void;
}) {
  const id = useId();
  const router = useRouter();
  const [saving, setSaving] = useState(false);
  const [chosen, setChosen] = useState("");
  const [told, setTold] = useState("");
  const nextRef = useRef<HTMLAnchorElement>(null);
  const forFile = way === "file";
  const existing = forFile && accounts.find((row) => row.id === chosen);
  // Saved just now. The import opens by itself, so there is nothing to change here.
  const opening = existing && told;

  function saved({ message, created }: ManualAccountSaved) {
    // An earlier save has other details than those just typed, so it is told instead.
    if (!forFile || !created) return onSaved(message);
    startWith(created);
    // The import can take a while to open. An empty form would look like a failed save.
    flushSync(() => {
      setChosen(created);
      setTold(message);
    });
    nextRef.current?.focus();
    router.push(IMPORT);
  }

  return (
    <CreateManualAccountForm
      open={way !== null}
      back={opening ? null : <BackToWays locked={saving} onBack={onBack} />}
      title={forFile ? "Upload a file" : "Type in an account"}
      intro={
        existing
          ? "The file adds transactions to this account. It does not change the balance."
          : forFile
            ? [
                "A file adds transactions to an account that you keep by hand. It does not change the balance, so enter that here. You choose the file next.",
                bankAccounts.read &&
                  "An account from a connected bank gets its transactions from the bank, so don’t add it again here.",
                bankAccounts.ended &&
                  "The last balance from a bank that you disconnected still counts, so archive that account before you add it again here. Its transactions stay in your reports, so upload only newer ones.",
              ]
                .filter(Boolean)
                .join(" ")
            : undefined
      }
      submit={forFile ? "Save and choose the file" : undefined}
      onCreateAccount={async (input) => {
        setSaving(true);
        try {
          return await onCreateAccount(input);
        } finally {
          setSaving(false);
        }
      }}
      onSaved={saved}
      onClose={onClose}
      instead={
        existing ? (
          <div className="mt-5 flex flex-wrap items-center gap-2">
            {opening ? (
              <p id={`${id}-told`} className="w-full leading-7">
                {told} The page for the file opens now.
              </p>
            ) : null}
            <Link
              aria-describedby={opening ? `${id}-told` : undefined}
              ref={nextRef}
              href={IMPORT}
              onClick={() => startWith(existing.id)}
              className={PRIMARY_BUTTON_CLASS}
            >
              Choose the file
            </Link>
            {opening ? null : (
              <button
                type="button"
                onClick={onClose}
                className={SECONDARY_BUTTON_CLASS}
              >
                Cancel
              </button>
            )}
          </div>
        ) : null
      }
    >
      {forFile && accounts.length > 0 && !opening ? (
        <div className="mt-5 max-w-md">
          <label htmlFor={`${id}-into`} className={LABEL_CLASS}>
            Which account is the file from?
          </label>
          <select
            id={`${id}-into`}
            value={existing ? chosen : ""}
            disabled={saving}
            onChange={({ target }) => setChosen(target.value)}
            className={INPUT_CLASS}
          >
            <option value="">A new account</option>
            {accounts.map((account) => (
              <option key={account.id} value={account.id}>
                {account.name}
              </option>
            ))}
          </select>
        </div>
      ) : null}
    </CreateManualAccountForm>
  );
}
