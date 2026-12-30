import {
  ERROR_BOX_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../components/transactions/transactions.styles";

/** A sign-out that was not confirmed, where the sign-in step can't say so. */
export function SignOutFailed({
  message,
  retry,
}: {
  message: string;
  retry: () => void;
}) {
  return (
    <div role="alert" className={`${ERROR_BOX_CLASS} mb-4 flex-col`}>
      <p>{message}</p>
      <button
        type="button"
        onClick={() => {
          // This button goes away.
          document.getElementById("main-content")?.focus();
          retry();
        }}
        className={SECONDARY_BUTTON_CLASS}
      >
        Retry
      </button>
    </div>
  );
}
