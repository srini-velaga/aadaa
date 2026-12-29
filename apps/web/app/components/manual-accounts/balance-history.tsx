import { balanceLabel } from "../accounts/balance-label";
import { formatTransactionDate } from "../transactions/transactions.format";
import type { ManualAccountRecord } from "./manual-accounts.types";
export function BalanceHistory(
  account: Pick<ManualAccountRecord, "balanceHistory" | "accountType">,
) {
  return (
    <>
      <p className="text-sm text-muted">
        Balance history shows the latest entry for each date.
      </p>
      {account.balanceHistory.length === 0 ? (
        <p className="mt-2 text-sm text-muted">No balances recorded yet.</p>
      ) : (
        <ul className="mt-2 -mb-2.5 divide-y divide-ink/10">
          {account.balanceHistory.map((snapshot, index) => (
            <li
              key={`${snapshot.asOfDate}-${snapshot.amount}-${index}`}
              className="flex flex-wrap items-baseline justify-between gap-x-4 py-2.5 text-sm"
            >
              <div>
                <time
                  dateTime={snapshot.asOfDate}
                  className="font-medium text-ink tabular-nums"
                >
                  {formatTransactionDate(snapshot.asOfDate)}
                </time>
                {snapshot.note ? (
                  <p className="text-muted">{snapshot.note}</p>
                ) : null}
              </div>
              <span className="font-medium text-ink tabular-nums">
                {balanceLabel(account.accountType, snapshot)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
