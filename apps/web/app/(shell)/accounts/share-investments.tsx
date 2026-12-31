"use client";

import { useEffect, useId, useRef, useState } from "react";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";
import { HEADING_CLASS } from "./bank-card";
import { bankName } from "./bank-status";
import type { Bank } from "./bank-state";
import type { BankSource, Shared } from "./banks";
import {
  Agreement,
  ignoreEnded,
  PlaidStatus,
  usePlaidSteps,
} from "./plaid-steps";

const list = new Intl.ListFormat("en-US");

/** Points out, once a bank is connected, that its investments can be shared too. */
export function OfferInvestments({
  bank,
  accounts,
  locked,
  onShare,
  onClose,
}: {
  bank: Bank;
  /** The names of its investment accounts. */
  accounts: readonly string[];
  locked: boolean;
  onShare: () => void;
  onClose: () => void;
}) {
  const id = useId();
  return (
    <article
      aria-labelledby={id}
      className={`${TILE_CLASS} mt-5 min-w-0 border border-action wrap-anywhere`}
    >
      <h3 id={id} className={`${HEADING_CLASS} text-xl`}>
        Do you also want to see what your investments hold?
      </h3>
      <p className="mt-3 max-w-prose leading-7">
        So far, {bankName(bank)} shares only the value of{" "}
        {list.format(accounts)}. It can also share the funds, shares and cash
        inside. That stays the same bank link and doesn’t use another one.
      </p>
      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          aria-disabled={locked || undefined}
          onClick={() => !locked && onShare()}
          className={PRIMARY_BUTTON_CLASS}
        >
          Share investments
        </button>
        <button
          type="button"
          onClick={onClose}
          className={SECONDARY_BUTTON_CLASS}
        >
          Not now
        </button>
      </div>
    </article>
  );
}

/** Asks for the investments of a bank that is already connected, on its card. */
export function ShareInvestments({
  source,
  bank,
  onBusy,
  onShared,
  onStopped,
  onUnsure,
  onEnded,
  onClose,
}: {
  source: BankSource;
  bank: Bank;
  onBusy: (busy: boolean) => void;
  onShared: (bank: Bank) => void;
  /** It ended without a clear yes, so the page may no longer be right. */
  onStopped: () => void;
  onUnsure: () => void;
  onEnded: (bank?: Bank) => void;
  onClose: () => void;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const answerRef = useRef<HTMLParagraphElement>(null);
  const { step, setStep, start, stop } = usePlaidSteps();
  const [version, setVersion] = useState(0);
  const [message, setMessage] = useState<string | null>(null);
  /** The consent whose answer was lost. Sending it again is safe. */
  const [unsure, setUnsure] = useState<string | null>(null);

  useEffect(() => headingRef.current?.focus(), []);
  useEffect(() => {
    if (message || unsure) answerRef.current?.focus();
  }, [message, unsure]);

  async function run(work: Promise<Shared>) {
    setMessage(null);
    setUnsure(null);
    onBusy(true);
    const result = await work;
    onBusy(false);
    setStep(null);
    if (result.state === "shared") return onShared(result.bank);
    if (result.state === "ended") return onEnded(result.bank);
    if (result.state === "unsure") {
      setUnsure(result.consent);
      onUnsure();
    } else if (result.state === "stopped") setMessage(result.message);
    else {
      setMessage("The terms have changed. Read them again before you agree.");
      setVersion((n) => n + 1);
    }
    onStopped();
  }

  return (
    <div className="mt-5 border-t border-ink/10 pt-5 text-sm leading-6">
      <h4 ref={headingRef} tabIndex={-1} className={HEADING_CLASS}>
        Share investments from {bankName(bank)}?
      </h4>
      <PlaidStatus
        step={step}
        finishing="Confirming with your bank. This can take a minute or two. Stay on this page…"
      />
      {message || unsure ? (
        <p
          ref={answerRef}
          role="alert"
          tabIndex={-1}
          className={`${message ? ERROR_BOX_CLASS : NOTICE_BOX_CLASS} mt-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink`}
        >
          {message ??
            "You finished at Plaid, but we don’t know yet whether your investments are shared. Checking again is safe."}
        </p>
      ) : null}
      {step === "plaid" ? (
        <button
          type="button"
          onClick={stop}
          className={`${SECONDARY_BUTTON_CLASS} mt-4`}
        >
          Stop
        </button>
      ) : step ? null : unsure ? (
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => {
              setStep("finishing");
              run(source.finishSharing(bank.id, unsure)).catch(ignoreEnded);
            }}
            className={PRIMARY_BUTTON_CLASS}
          >
            Check again
          </button>
          <button
            type="button"
            onClick={onClose}
            className={SECONDARY_BUTTON_CLASS}
          >
            Check later
          </button>
        </div>
      ) : null}
      <Agreement
        hidden={step !== null || unsure !== null}
        key={version}
        load={source.investmentTerms}
        cancel="Not now"
        onAgree={(terms) => {
          run(source.share(bank.id, terms.version, start())).catch(ignoreEnded);
        }}
        onCancel={onClose}
      />
    </div>
  );
}
