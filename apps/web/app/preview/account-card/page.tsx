import { Monitor } from "lucide-react";
import { Wordmark } from "../../components/wordmark";
import { AccountBalanceCard } from "../../components/account-balance-card";
import {
  syntheticBrokerageAccount,
  syntheticCheckingAccount,
  syntheticCreditCardAccount,
  syntheticEmptyState,
  syntheticEuroCashAccount,
  syntheticLoadingState,
  syntheticSavingsAccount,
  syntheticUnavailableGeneric,
  syntheticUnavailableWithMeta,
} from "../../components/account-balance-card.fixtures";

export const metadata = {
  title: "Account Balance Card Preview · aadaa",
  description:
    "Standalone synthetic fixture preview for the aadaa AccountBalanceCard component.",
};

export default function AccountCardPreviewPage() {
  return (
    <>
      <header className="border-b border-ink/10">
        <div className="wrap flex items-center justify-between py-5">
          <div className="flex min-w-0 items-center">
            <Wordmark />
          </div>
          <span className="flex items-center gap-2 rounded-full bg-mint px-3 py-1.5 text-sm">
            <Monitor size={15} aria-hidden="true" />
            Synthetic preview
          </span>
        </div>
      </header>

      <main className="wrap space-y-12 py-10 sm:py-12">
        <section>
          <h1 className="font-semibold text-3xl tracking-tight sm:text-5xl">
            Account balance card
          </h1>
          <p className="mt-3 max-w-2xl text-sm leading-6 text-muted sm:text-base">
            Isolated component preview using synthetic fixtures only. No API
            requests or database queries are made on this page.
          </p>
        </section>

        <section aria-labelledby="populated-heading" className="space-y-4">
          <h2
            id="populated-heading"
            className="text-xl font-semibold tracking-tight text-ink"
          >
            Populated
          </h2>
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
            <AccountBalanceCard {...syntheticCheckingAccount} surface="sage" />
            <AccountBalanceCard {...syntheticSavingsAccount} surface="paper" />
            <AccountBalanceCard
              {...syntheticCreditCardAccount}
              surface="paper"
            />
            <AccountBalanceCard {...syntheticBrokerageAccount} surface="sage" />
            <AccountBalanceCard {...syntheticEuroCashAccount} surface="paper" />
          </div>
        </section>

        <section aria-labelledby="states-heading" className="space-y-4">
          <h2
            id="states-heading"
            className="text-xl font-semibold tracking-tight text-ink"
          >
            Loading, empty and unavailable
          </h2>
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
            <AccountBalanceCard {...syntheticLoadingState} surface="sage" />
            <AccountBalanceCard {...syntheticEmptyState} surface="paper" />
            <AccountBalanceCard {...syntheticUnavailableWithMeta} />
            <AccountBalanceCard {...syntheticUnavailableGeneric} />
          </div>
        </section>
      </main>
    </>
  );
}
