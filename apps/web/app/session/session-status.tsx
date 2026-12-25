import { TILE_CLASS } from "../components/transactions/transactions.styles";
import type { SessionSnapshot } from "./snapshot";

/** Shown until the session is known. */
export function SessionStatus({ error }: Pick<SessionSnapshot, "error">) {
  if (!error)
    return (
      <p role="status" className={TILE_CLASS}>
        Checking your session…
      </p>
    );
  return (
    <div role="alert" className={TILE_CLASS}>
      <p>{error.message}</p>
      <button
        type="button"
        onClick={() => window.location.reload()}
        className="mt-3 min-h-11 rounded-full border border-ink px-5 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        Reload
      </button>
    </div>
  );
}
