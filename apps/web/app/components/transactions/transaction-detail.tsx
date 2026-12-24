"use client";

import { useEffect, useId, useRef, useState } from "react";
import { AlertCircle, X } from "lucide-react";
import { TransactionAmount } from "./transaction-results";
import {
  accountName,
  categoryLabel,
  describeExclusion,
  formatTransactionDate,
} from "./transactions.format";
import {
  ERROR_BOX_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "./transactions.styles";
import type {
  CategorySaveStatus,
  TransactionAccountOption,
  TransactionCategoryOption,
  TransactionRecord,
} from "./transactions.types";

export interface TransactionDetailProps {
  transaction: TransactionRecord;
  accounts: readonly TransactionAccountOption[];
  categories: readonly TransactionCategoryOption[];
  /** Progress of this transaction's latest save, which can outlive the dialog. */
  save?: CategorySaveStatus;
  onSave: (categoryOverride: string | null) => void;
  onClose: () => void;
}

function Fact({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-[#496359]">{term}</dt>
      <dd className="mt-0.5 text-sm text-[#163e34]">{children}</dd>
    </div>
  );
}

/** Native modal dialog, so the browser handles focus containment, Escape and focus return. */
export function TransactionDetail({
  transaction,
  accounts,
  categories,
  save,
  onSave,
  onClose,
}: TransactionDetailProps) {
  const id = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [choice, setChoice] = useState(
    (save && save.status !== "saved"
      ? save.categoryOverride
      : transaction.categoryOverride) ?? "",
  );
  const pressedBackdropRef = useRef(false);
  const saving = save?.status === "saving";
  const exclusion = describeExclusion(transaction, accounts);
  const choiceIsListed =
    choice === "" || categories.some((category) => category.id === choice);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={`${id}-title`}
      onClose={onClose}
      onPointerDown={(event) => {
        pressedBackdropRef.current = event.target === event.currentTarget;
      }}
      onPointerUp={(event) => {
        if (event.target !== event.currentTarget) {
          pressedBackdropRef.current = false;
        }
      }}
      onClick={(event) => {
        // A drag between the panel and the backdrop also clicks the dialog itself.
        if (
          event.target === event.currentTarget &&
          pressedBackdropRef.current
        ) {
          event.currentTarget.close();
        }
      }}
      className="fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-none overflow-y-auto overscroll-contain bg-[#fafaf7] text-[#163e34] [overflow-wrap:anywhere] backdrop:bg-[#163e34]/40 sm:max-w-md"
    >
      <div className="min-h-full p-5 sm:p-7">
        <div className="flex items-start justify-between gap-4">
          <h2
            id={`${id}-title`}
            className="min-w-0 font-serif text-2xl tracking-tight"
          >
            {transaction.merchant}
          </h2>
          <button
            type="button"
            aria-label="Close details"
            onClick={() => dialogRef.current?.close()}
            className={`${SECONDARY_BUTTON_CLASS} w-11 shrink-0 px-0`}
          >
            <X size={18} aria-hidden />
          </button>
        </div>
        <p className="mt-3 text-3xl font-medium tracking-tight tabular-nums">
          <TransactionAmount transaction={transaction} />
        </p>
        {exclusion ? (
          <div className="mt-4 rounded-2xl bg-[#e6eee4] px-4 py-3 text-sm leading-6">
            <p className="font-medium">Not counted</p>
            <p>{exclusion}</p>
          </div>
        ) : null}

        <dl className="mt-6 grid grid-cols-1 gap-4 border-y border-black/10 py-5">
          <Fact term="Date">
            <time dateTime={transaction.date}>
              {formatTransactionDate(transaction.date)}
            </time>
          </Fact>
          <Fact term="Status">
            {transaction.status === "pending" ? "Pending" : "Posted"}
          </Fact>
          <Fact term="Account">
            {accountName(transaction.accountId, accounts)}
          </Fact>
          <Fact term="Statement text">{transaction.description}</Fact>
          <Fact term="Original category">
            {categoryLabel(transaction.providerCategory, categories)}
          </Fact>
        </dl>

        <form
          className="mt-6"
          onSubmit={(event) => {
            event.preventDefault();
            if (!saving) onSave(choice || null);
          }}
        >
          <label htmlFor={`${id}-category`} className={LABEL_CLASS}>
            Your category
          </label>
          <select
            id={`${id}-category`}
            value={choice}
            disabled={saving}
            aria-describedby={`${id}-help`}
            onChange={(event) => setChoice(event.target.value)}
            className={INPUT_CLASS}
          >
            <option value="">
              Use original (
              {categoryLabel(transaction.providerCategory, categories)})
            </option>
            {choiceIsListed ? null : (
              <option value={choice}>Unknown category</option>
            )}
            {categories.map((category) => (
              <option key={category.id} value={category.id}>
                {category.label}
              </option>
            ))}
          </select>
          <p id={`${id}-help`} className="mt-2 text-sm text-[#496359]">
            Your choice is kept separately. The original category does not
            change.
          </p>
          {save?.status === "failed" ? (
            <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
              <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
              {save.error}
            </p>
          ) : null}
          <button
            type="submit"
            aria-disabled={saving}
            className={`${PRIMARY_BUTTON_CLASS} mt-4`}
          >
            {saving ? "Saving…" : "Save category"}
          </button>
          <p role="status" className="mt-3 text-sm text-[#163e34]">
            {save?.status === "saved" &&
            choice === (transaction.categoryOverride ?? "")
              ? save.message
              : ""}
          </p>
        </form>
      </div>
    </dialog>
  );
}
