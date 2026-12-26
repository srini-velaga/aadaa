import { balanceLabel, isDebt } from "../accounts/balance-label";
import { exactMoney } from "../overview/format";
import { amountDirection } from "../transactions/transactions.format";
import type { ManualAccountType } from "./manual-accounts.types";
import { isValidCurrencyCode } from "./manual-accounts.validation";

export function BalanceGuidance({
  kind,
  name,
  amount,
  currency,
}: {
  kind: ManualAccountType;
  name: string;
  amount: string;
  currency: string;
}) {
  if (!isDebt(kind)) return <p>A negative amount records an overdraft.</p>;
  return (
    <>
      <p>
        Enter the amount owed as a positive number. A minus sign records a
        credit in your favor and raises your net worth.
      </p>
      {amountDirection(amount.trim()) === "out" &&
        isValidCurrencyCode(currency) && (
          <label className="mt-2 flex min-h-11 cursor-pointer items-center gap-3 rounded-xl border border-warning bg-caution p-3 text-ink has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2">
            <input
              key={JSON.stringify([kind, name, amount, currency])}
              type="checkbox"
              required
              className="size-5 shrink-0"
            />
            I confirm this records a{" "}
            {balanceLabel(
              kind,
              { amount: amount.trim(), currency },
              exactMoney,
            )}{" "}
            on {name.trim() || "this account"}. This increases my net worth.
          </label>
        )}
    </>
  );
}

// The forms use custom field validation. Check the required confirmation last.
export function creditConfirmed(
  form: HTMLFormElement,
  kind: ManualAccountType,
  amount?: string,
) {
  if (!isDebt(kind) || !amount || amountDirection(amount) !== "out")
    return true;
  return (
    form
      .querySelector<HTMLInputElement>('input[type="checkbox"]')
      ?.reportValidity() ?? false
  );
}
