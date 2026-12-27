"use client";

import { useEffect, useId, useRef, useState } from "react";
import { AlertCircle, X } from "lucide-react";
import { AlwaysUseControl } from "./always-use-control";
import { LeaveOutControl } from "./leave-out-control";
import {
  TransactionAmount,
  transactionSign,
  TransactionSign,
} from "./transaction-sign";
import { TransferChoice, transferKey } from "./transfer-choice";
import {
  accountName,
  categoryLabel,
  describeExclusion,
  totalName,
  formatTransactionAmount,
  formatTransactionDate,
  isLeftOut,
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
  LeftOutSaveStatus,
  RuleSaveStatus,
  RuleSource,
  TransactionAccountOption,
  TransactionCategoryOption,
  TransactionRecord,
  TransactionTransfer,
  AnswerTransferInput,
  TransferSaveStatus,
} from "./transactions.types";

export interface TransactionDetailProps {
  transaction: TransactionRecord;
  /** The other half of a move, when both share one row. */
  other?: TransactionRecord;
  /** Opens the other half in place of this one. */
  onSwitch?: (transaction: TransactionRecord) => void;
  accounts: readonly TransactionAccountOption[] | null;
  categories: readonly TransactionCategoryOption[];
  /** Progress of this transaction's latest save, which can outlive the dialog. */
  save?: CategorySaveStatus;
  onSave?: (categoryOverride: string | null) => void;
  ruleSave?: RuleSaveStatus;
  /** Without it, a category can only be chosen for this one transaction. */
  onPreviewRule?: RuleSource["preview"];
  onSaveRule?: (category: string, agreedChanges: number | null) => void;
  leftOutSave?: LeftOutSaveStatus;
  /** Without it, the detail only says whether the transaction is counted. */
  onLeaveOut?: (leftOut: boolean) => void;
  /** By pair, because one transaction can have several. */
  transferSaves?: Readonly<Record<string, TransferSaveStatus>>;
  /** Without it, the detail does not ask about transfers. */
  onAnswerTransfer?: (input: AnswerTransferInput) => void;
  onClose: () => void;
}

function Fact({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted">{term}</dt>
      <dd className="mt-0.5 text-sm text-ink">{children}</dd>
    </div>
  );
}

function withSettled(
  before: readonly TransactionTransfer[],
  now: readonly TransactionTransfer[],
): TransactionTransfer[] {
  const left = new Map(now.map((pair) => [transferKey(pair), pair]));
  const kept = before.map((pair) => {
    const key = transferKey(pair);
    const current = left.get(key);
    left.delete(key);
    return current ?? { ...pair, state: "separate" as const, accepted: null };
  });
  return [...kept, ...left.values()];
}

/** Native modal dialog, so the browser handles focus containment, Escape and focus return. */
export function TransactionDetail({
  transaction,
  other,
  onSwitch,
  accounts,
  categories,
  save,
  onSave,
  ruleSave,
  onPreviewRule,
  onSaveRule,
  leftOutSave,
  onLeaveOut,
  transferSaves,
  onAnswerTransfer,
  onClose,
}: TransactionDetailProps) {
  const id = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [choice, setChoice] = useState(
    (save && save.status !== "saved"
      ? save.categoryOverride
      : transaction.categoryOverride) ?? "",
  );
  // A pair that an answer has settled stays, so that its button keeps the focus.
  const [seen, setSeen] = useState(transaction.transfers ?? []);
  const transfers = withSettled(seen, transaction.transfers ?? []);
  if (transfers.length > seen.length) setSeen(transfers);
  const pressedBackdropRef = useRef(false);
  const saving = save?.status === "saving";
  const exclusion = describeExclusion(transaction, accounts, categories);
  const sign = transactionSign(transaction, accounts, categories, other);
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
      className="fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-none overflow-y-auto overscroll-contain bg-ivory text-ink [overflow-wrap:anywhere] backdrop:bg-ink/40 sm:max-w-md"
    >
      <div className="min-h-full pt-[max(1.25rem,env(safe-area-inset-top))] pr-[max(1.25rem,env(safe-area-inset-right))] pb-[max(1.25rem,env(safe-area-inset-bottom))] pl-[max(1.25rem,env(safe-area-inset-left))] sm:p-7 sm:pt-[max(1.75rem,env(safe-area-inset-top))] sm:pr-[max(1.75rem,env(safe-area-inset-right))]">
        <div className="flex items-start justify-between gap-4">
          <h2
            id={`${id}-title`}
            className="min-w-0 font-semibold text-2xl tracking-tight"
          >
            {transaction.merchant ?? "Unknown merchant"}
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
        {sign ? (
          <div className="mt-4 rounded-2xl bg-soft px-4 py-3 text-sm leading-6">
            <TransactionSign sign={sign} />
            <p>{exclusion}</p>
          </div>
        ) : null}

        {other && onSwitch && (
          <button
            type="button"
            className={`${SECONDARY_BUTTON_CLASS} mt-4`}
            onClick={() => onSwitch(other)}
          >
            See the other side, {accountName(other.accountId, accounts)}
          </button>
        )}
        <dl className="mt-6 grid grid-cols-1 gap-4 border-y border-ink/10 py-5">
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
          <Fact term="Original category">
            {categoryLabel(transaction.providerCategory, categories)}
          </Fact>
          {transaction.ruleCategory ? (
            <Fact term="Always used for this merchant">
              {categoryLabel(transaction.ruleCategory, categories)}
            </Fact>
          ) : null}
          {!onSave && transaction.categoryOverride ? (
            <Fact term="Your category">
              {categoryLabel(transaction.categoryOverride, categories)}
            </Fact>
          ) : null}
        </dl>

        {onSave ? (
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
                {transaction.ruleCategory
                  ? "Use the one for this merchant"
                  : "Use original"}{" "}
                (
                {categoryLabel(
                  transaction.ruleCategory ?? transaction.providerCategory,
                  categories,
                )}
                )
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
            <p id={`${id}-help`} className="mt-2 text-sm text-muted">
              Your choice is for this transaction only and is kept separately.
              The original category does not change.
            </p>
            {save?.status === "failed" ? (
              <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
                <AlertCircle
                  size={18}
                  className="mt-0.5 shrink-0"
                  aria-hidden
                />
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
            <p role="status" className="mt-3 text-sm text-ink">
              {save?.status === "saved" &&
              choice === (transaction.categoryOverride ?? "")
                ? save.message
                : ""}
            </p>
          </form>
        ) : (
          <p className="mt-6 text-sm text-muted">
            Category edits are not available yet.
          </p>
        )}

        {onPreviewRule && onSaveRule ? (
          <AlwaysUseControl
            // A new choice starts over.
            key={transaction.categoryOverride}
            transaction={transaction}
            categories={categories}
            save={ruleSave}
            onPreview={onPreviewRule}
            onSave={onSaveRule}
          />
        ) : null}

        {onAnswerTransfer && transfers.length > 0 ? (
          <section
            aria-labelledby={`${id}-transfers`}
            className="mt-6 space-y-4 border-t border-ink/10 pt-5"
          >
            <h3 id={`${id}-transfers`} className="text-sm font-medium text-ink">
              Transfer between your accounts
            </h3>
            {transfers.map(({ other, ...transfer }) => {
              const key = transferKey(transfer);
              const facts = [
                accountName(other.accountId, accounts),
                formatTransactionDate(other.date),
                other.merchant ?? "Unknown merchant",
                formatTransactionAmount(other.amount, other.currency) ??
                  "Amount unavailable",
              ].join(" · ");
              return (
                <TransferChoice
                  key={key}
                  label={`With ${facts}`}
                  state={transfer.state}
                  accepted={transfer.accepted}
                  save={transferSaves?.[key]}
                  onAnswer={(accepted) =>
                    onAnswerTransfer({
                      outflowId: transfer.outflowId,
                      inflowId: transfer.inflowId,
                      accepted,
                    })
                  }
                >
                  <p className="text-sm leading-6 font-medium">With {facts}</p>
                </TransferChoice>
              );
            })}
          </section>
        ) : null}

        {onLeaveOut ? (
          <LeaveOutControl
            total={totalName(transaction, categories)}
            leftOut={isLeftOut(transaction)}
            save={leftOutSave}
            onLeaveOut={onLeaveOut}
          />
        ) : null}
      </div>
    </dialog>
  );
}
