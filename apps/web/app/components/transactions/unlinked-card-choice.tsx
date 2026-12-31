"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { AlertCircle } from "lucide-react";
import {
  ERROR_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "./transactions.styles";
import type { CardSaveStatus, UnlinkedCard } from "./transactions.types";

function countPayments(count: number) {
  return `${count.toLocaleString("en-US")} ${count === 1 ? "payment" : "payments"}`;
}

function describeCard({ payments, counted, linked }: UnlinkedCard): string {
  if (!counted) return "This card isn’t linked, so its purchases are missing.";
  const verb = payments === 1 ? "counts" : "count";
  return linked
    ? `This card is linked now. ${countPayments(payments)} from before still ${verb} as spending.`
    : `${countPayments(payments)} to this card ${verb} as spending.`;
}

/** Asks about payments to a card that isn't linked, or shows the answer that stands. */
export function UnlinkedCardChoice({
  card,
  name,
  save,
  onAnswer,
  className = "",
}: {
  /** Null once an answer that was taken back leaves nothing to ask. */
  card: UnlinkedCard | null | undefined;
  /** Names the payment for a screen reader. */
  name: string;
  save?: CardSaveStatus;
  onAnswer: (counted: boolean, payments: number) => void;
  className?: string;
}) {
  const groupRef = useRef<HTMLDivElement>(null);
  const pressed = useRef(false);
  const saving = save?.status === "saving";
  const counted = card?.counted;
  // The button that was pressed goes away with the answer, and its focus with it.
  useEffect(() => {
    if (pressed.current && document.activeElement === document.body)
      groupRef.current?.focus();
    pressed.current = false;
  }, [counted]);

  function answer({ counted, payments }: UnlinkedCard) {
    if (saving) return;
    pressed.current = true;
    onAnswer(!counted, payments);
  }

  return (
    <div
      ref={groupRef}
      role="group"
      aria-label={`The card in ${name}`}
      tabIndex={-1}
      className={`flex flex-wrap items-center gap-x-4 gap-y-3 rounded-2xl p-4 text-sm leading-6 ${card && !card.counted ? "bg-caution" : "bg-soft"} focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink ${className}`}
    >
      <p role="status" className="grow basis-60">
        {card
          ? describeCard(card)
          : save?.status === "saved"
            ? "These payments no longer count."
            : null}
      </p>
      {save?.status === "failed" ? (
        <p role="alert" className={`${ERROR_BOX_CLASS} w-full`}>
          <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
          {save.error}
        </p>
      ) : null}
      {card ? (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            aria-disabled={saving}
            onClick={() => answer(card)}
            className={
              card.counted ? SECONDARY_BUTTON_CLASS : PRIMARY_BUTTON_CLASS
            }
          >
            {saving
              ? "Saving…"
              : card.counted
                ? "Take back"
                : `Count ${countPayments(card.payments)} as spending`}
          </button>
          {card.counted ? null : (
            <Link
              href="/overview#add-account"
              className={SECONDARY_BUTTON_CLASS}
            >
              Link this card
            </Link>
          )}
        </div>
      ) : null}
    </div>
  );
}
