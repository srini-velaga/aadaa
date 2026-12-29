"use client";

import { useLayoutEffect, useRef } from "react";
import { PRIMARY_BUTTON_CLASS } from "../components/transactions/transactions.styles";

function Dialog({
  signOutAt,
  onStay,
}: {
  signOutAt: number;
  onStay: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  // Runs before the element is gone, so closing can give the focus back.
  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element?.open) element?.showModal();
    return () => element?.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      role="alertdialog"
      aria-labelledby="inactivity-title"
      aria-describedby="inactivity-text"
      // Pressing Escape shows that someone is here.
      onCancel={(event) => {
        event.preventDefault();
        onStay();
      }}
      className="m-auto w-[90%] max-w-md rounded-[1.75rem] bg-white p-6 text-ink backdrop:bg-night/40"
    >
      <h2 id="inactivity-title" className="text-xl font-bold tracking-tight">
        Are you still there?
      </h2>
      <p id="inactivity-text" className="mt-3 leading-7">
        aadaa was not used for a while, so you will be signed out at{" "}
        <strong className="font-semibold tabular-nums">
          {new Date(signOutAt).toLocaleTimeString([], {
            hour: "numeric",
            minute: "2-digit",
          })}
        </strong>
        . Anything you typed and did not save will be lost.
      </p>
      <button
        type="button"
        onClick={onStay}
        className={`${PRIMARY_BUTTON_CLASS} mt-5`}
      >
        Stay signed in
      </button>
    </dialog>
  );
}

/** Asks shortly before everyone is signed out. Every open tab shows it. */
export function InactivityWarning({
  signOutAt,
  onStay,
}: {
  signOutAt: number | null;
  onStay: () => void;
}) {
  if (signOutAt === null) return null;
  return <Dialog signOutAt={signOutAt} onStay={onStay} />;
}
