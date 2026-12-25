import { EMPTY_TRANSACTION_FILTERS } from "../../components/transactions/transactions.filters";
import type { TransactionFilters } from "../../components/transactions/transactions.types";
import type { Session } from "../../session/session";

let waiting: { filters: TransactionFilters; owner: string | null } | null =
  null;

const ownerOf = (session: Session) => session.getSnapshot().sessionId;

/**
 * Keeps the filters for the Transactions page that opens next. They stay in the memory
 * of this tab, because an address or a storage would keep a record of them.
 */
export function handOver(session: Session, filters: TransactionFilters) {
  waiting = { filters, owner: ownerOf(session) };
}

/** For an owner who went to another page instead, before Transactions opened. */
export function dropHandOver() {
  waiting = null;
}

/** The filters that were handed over in the same session, once. */
export function takeOver(session: Session): TransactionFilters {
  const found = waiting;
  waiting = null;
  return found && found.owner === ownerOf(session)
    ? found.filters
    : EMPTY_TRANSACTION_FILTERS;
}
