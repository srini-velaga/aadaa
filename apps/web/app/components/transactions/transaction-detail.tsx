"use client";

import { useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { X } from "lucide-react";
import { AutoMark } from "../category";
import { BillControl } from "../bills/bill-control";
import type { BillSource } from "../bills/draft";
import { CategoryForm } from "./category-form";
import { LeaveOutControl } from "./leave-out-control";
import { money } from "../overview/format";
import { schedule } from "../overview/history";
import {
  paymentLink,
  type OpenPayment,
  type Payment,
} from "../overview/payments";
import {
  TransactionAmount,
  transactionSign,
  TransactionSign,
} from "./transaction-sign";
import { TransferChoice, transferKey } from "./transfer-choice";
import { UnlinkedCardChoice } from "./unlinked-card-choice";
import {
  accountName,
  categoryLabel,
  startingCategory,
  describeExclusion,
  totalName,
  describeRule,
  formatTransactionAmount,
  formatTransactionDate,
  isLeftOut,
  transactionName,
} from "./transactions.format";
import { SECONDARY_BUTTON_CLASS } from "./transactions.styles";
import type {
  AddCategory,
  CardSaveStatus,
  CategorySaveStatus,
  LeftOutSaveStatus,
  RuleChoice,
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
  onAddCategory?: AddCategory;
  /** Progress of this transaction's latest save, which can outlive the dialog. */
  save?: CategorySaveStatus;
  onSave?: (categoryOverride: string | null) => void;
  undo?: { to: string | null; run: () => void };
  ruleSave?: RuleSaveStatus;
  /** Without it, a category can only be chosen for this one transaction. */
  onPreviewRule?: RuleSource["preview"];
  onSaveRule?: (choice: RuleChoice) => void;
  leftOutSave?: LeftOutSaveStatus;
  /** Without it, the detail only says whether the transaction is counted. */
  onLeaveOut?: (leftOut: boolean) => void;
  cardSave?: CardSaveStatus;
  /** Without it, the detail does not ask about a card that isn't linked. */
  onAnswerCard?: (counted: boolean, payments: number) => void;
  /** By pair, because one transaction can have several. */
  transferSaves?: Readonly<Record<string, TransferSaveStatus>>;
  /** The series that this payment is in, if the API put it in one. */
  repeat?: Payment;
  /** Without it, the address says which payment to show, as in the demo. */
  onOpenPayment?: OpenPayment;
  /** Without it, the schedule of a payment can't be set here. */
  bills?: BillSource;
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
  onAddCategory,
  save,
  onSave,
  undo,
  ruleSave,
  onPreviewRule,
  onSaveRule,
  leftOutSave,
  onLeaveOut,
  cardSave,
  onAnswerCard,
  transferSaves,
  onAnswerTransfer,
  repeat,
  onOpenPayment,
  bills,
  onClose,
}: TransactionDetailProps) {
  const id = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  // A pair that an answer has settled stays, so that its button keeps the focus.
  const [seen, setSeen] = useState(transaction.transfers ?? []);
  const transfers = withSettled(seen, transaction.transfers ?? []);
  if (transfers.length > seen.length) setSeen(transfers);
  const pressedBackdropRef = useRef(false);
  const exclusion = describeExclusion(transaction, accounts, categories);
  const sign = transactionSign(transaction, accounts, categories, other);
  const name = transactionName(transaction, sign);
  const { unlinkedCard } = transaction;
  // Only what counts as spending can be expected again.
  const canRepeat =
    repeat ?? (!exclusion && transaction.amount.startsWith("-"));
  const asksAboutCard = onAnswerCard && (unlinkedCard || cardSave);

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
      className="fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-none overflow-y-auto overscroll-contain bg-ivory text-ink [overflow-wrap:anywhere] backdrop:bg-night/40 sm:max-w-md"
    >
      <div className="min-h-full pt-[max(1.25rem,env(safe-area-inset-top))] pr-[max(1.25rem,env(safe-area-inset-right))] pb-[max(1.25rem,env(safe-area-inset-bottom))] pl-[max(1.25rem,env(safe-area-inset-left))] sm:p-7 sm:pt-[max(1.75rem,env(safe-area-inset-top))] sm:pr-[max(1.75rem,env(safe-area-inset-right))]">
        <div className="flex items-start justify-between gap-4">
          <h2
            id={`${id}-title`}
            className="min-w-0 font-semibold text-2xl tracking-tight"
          >
            {name}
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
            {/* The question below says why. */}
            {asksAboutCard && unlinkedCard ? null : <p>{exclusion}</p>}
          </div>
        ) : null}
        {asksAboutCard ? (
          <UnlinkedCardChoice
            card={unlinkedCard}
            name={transaction.merchant ?? "this payment"}
            save={cardSave}
            onAnswer={onAnswerCard}
            className="mt-4"
          />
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
          {transaction.merchant && transaction.merchant !== name ? (
            <Fact term="Original bank description">{transaction.merchant}</Fact>
          ) : null}
          <Fact term="Original category">
            {categoryLabel(startingCategory(transaction), categories)}{" "}
            {transaction.automaticCategory ? <AutoMark /> : null}
          </Fact>
          {repeat && (
            <Fact term="Repeats">
              {/* The schedule names every other rhythm itself. */}
              {repeat.rhythm === "monthly" && "Monthly. "}
              {schedule(repeat)}
              {!repeat.stopped &&
                `, ${repeat.varies ? "about " : ""}${money(repeat.expected)}`}
              <Link
                {...paymentLink(repeat.id, onOpenPayment)}
                className="flex min-h-11 w-fit items-center underline"
              >
                Payment history
              </Link>
            </Fact>
          )}
          {transaction.ruleCategory && !unlinkedCard ? (
            <Fact term="Your rule">
              {describeRule(transaction, categories)}{" "}
              <Link href="/settings#categories" className="underline">
                Change it in Settings
              </Link>
            </Fact>
          ) : null}
          {!onSave && transaction.categoryOverride ? (
            <Fact term="Your category">
              {categoryLabel(transaction.categoryOverride, categories)}
            </Fact>
          ) : null}
        </dl>

        {bills && canRepeat ? (
          <BillControl
            transactionId={transaction.id}
            payment={repeat}
            source={bills}
          />
        ) : null}

        {onSave ? (
          <CategoryForm
            transaction={transaction}
            categories={categories}
            onAdd={onAddCategory}
            save={save}
            onSave={onSave}
            undo={undo}
            ruleSave={ruleSave}
            onPreviewRule={onPreviewRule}
            onSaveRule={onSaveRule}
          />
        ) : (
          <p className="mt-6 text-sm text-muted">
            Category edits are not available yet.
          </p>
        )}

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
