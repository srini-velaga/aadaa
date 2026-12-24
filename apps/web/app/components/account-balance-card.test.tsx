import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AccountBalanceCard } from "./account-balance-card";
import {
  formatMonetaryAmount,
  formatTimestamp,
  getDefaultBalanceLabel,
  normalizeAccountMask,
} from "./account-balance-card-format";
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
} from "./account-balance-card.fixtures";
import AccountCardPreviewPage from "../preview/account-card/page";

describe("account balance card formatting helpers", () => {
  it("formats exact decimal strings across currencies without float precision loss", () => {
    expect(formatMonetaryAmount({ amount: "4285.50", currency: "USD" })).toBe(
      "$4,285.50",
    );
    expect(formatMonetaryAmount({ amount: "-312.40", currency: "USD" })).toBe(
      "-$312.40",
    );
    expect(formatMonetaryAmount({ amount: "0.00", currency: "USD" })).toBe(
      "$0.00",
    );
    // Beyond Number.MAX_SAFE_INTEGER (9007199254740991)
    expect(
      formatMonetaryAmount({
        amount: "9007199254740993.25",
        currency: "USD",
      }),
    ).toBe("$9,007,199,254,740,993.25");
    expect(formatMonetaryAmount({ amount: "950.00", currency: "eur" })).toBe(
      "€950.00",
    );
    expect(formatMonetaryAmount({ amount: "12500", currency: "JPY" })).toBe(
      "¥12,500",
    );
  });

  it("returns null for invalid amounts, malformed codes, or unsupported currencies instead of fabricating zero", () => {
    expect(formatMonetaryAmount({ amount: "", currency: "USD" })).toBeNull();
    expect(formatMonetaryAmount({ amount: "NaN", currency: "USD" })).toBeNull();
    expect(
      formatMonetaryAmount({ amount: "12.3.4", currency: "USD" }),
    ).toBeNull();
    expect(
      formatMonetaryAmount({ amount: "123abc", currency: "USD" }),
    ).toBeNull();
    expect(
      formatMonetaryAmount({ amount: "100.00", currency: "US" }),
    ).toBeNull();
    expect(
      formatMonetaryAmount({ amount: "100.00", currency: "USDD" }),
    ).toBeNull();
    expect(formatMonetaryAmount({ amount: "42", currency: "ZZZ" })).toBeNull();
    expect(formatMonetaryAmount({ amount: "42", currency: "XXX" })).toBeNull();
    // Supported currencies continue to format normally
    expect(formatMonetaryAmount({ amount: "42", currency: "USD" })).toBe(
      "$42.00",
    );
    expect(formatMonetaryAmount({ amount: "42", currency: "EUR" })).toBe(
      "€42.00",
    );
    expect(formatMonetaryAmount({ amount: "42", currency: "JPY" })).toBe("¥42");
  });

  it("accepts only four-digit account masks and omits malformed or full account values", () => {
    expect(normalizeAccountMask("4821")).toBe("4821");
    expect(normalizeAccountMask(" 9042 ")).toBe("9042");
    expect(normalizeAccountMask("123456789012")).toBeNull();
    expect(normalizeAccountMask("123")).toBeNull();
    expect(normalizeAccountMask("12345")).toBeNull();
    expect(normalizeAccountMask("abcd")).toBeNull();
    expect(normalizeAccountMask("   ")).toBeNull();
    expect(normalizeAccountMask(undefined)).toBeNull();
  });

  it("formats ISO timestamps deterministically and rejects invalid dates", () => {
    const utc = formatTimestamp("2026-12-23T15:30:00.000Z", "en-US", "UTC");
    expect(utc).not.toBeNull();
    expect(utc?.dateTime).toBe("2026-12-23T15:30:00.000Z");
    expect(utc?.label).toContain("Dec 23, 2026");
    expect(utc?.label).toContain("UTC");

    const ny = formatTimestamp(
      "2026-12-23T15:30:00.000Z",
      "en-US",
      "America/New_York",
    );
    expect(ny?.label).toContain("10:30 AM");
    expect(ny?.label).toContain("EST");

    expect(formatTimestamp("not-a-date")).toBeNull();
  });

  it("picks honest default balance labels by account type and sign", () => {
    expect(getDefaultBalanceLabel("checking", "100.00")).toBe(
      "Current balance",
    );
    expect(getDefaultBalanceLabel("credit_card", "642.18")).toBe(
      "Current balance owed",
    );
    expect(getDefaultBalanceLabel("credit_card", "-45.00")).toBe(
      "Credit balance",
    );
    expect(getDefaultBalanceLabel("investment", "32790.44")).toBe(
      "Total account value",
    );
    expect(getDefaultBalanceLabel("loan", "12400.00")).toBe(
      "Principal balance",
    );
  });
});

describe("AccountBalanceCard states and accessibility", () => {
  it("renders populated checking account with name, type, balance, timestamp, and landmarks", () => {
    const html = renderToStaticMarkup(
      <AccountBalanceCard {...syntheticCheckingAccount} />,
    );

    expect(html).toContain("<article");
    expect(html).toMatch(/aria-labelledby="([^"]+)"/);
    expect(html).toContain("Everyday Checking");
    expect(html).toContain("Checking");
    expect(html).toContain("aadaa Demo Bank");
    expect(html).toContain("•••• 4821");
    expect(html).toContain("$4,285.50");
    expect(html).toContain("USD");
    expect(html).toContain("Available: $4,110.25");
    expect(html).toContain('<time dateTime="2026-12-23T15:30:00.000Z">');
    expect(html).toContain("Dec 23, 2026");
    expect(html).toContain('aria-hidden="true"');
    // Responsive layout and typography safeguards
    expect(html).toContain("tabular-nums");
    expect(html).toContain("min-w-0");
    expect(html).toContain("flex-col");
    expect(html).toContain("sm:flex-row");
    expect(html).toMatch(/<p[^>]*font-semibold[^>]*>\$4,285\.50<\/p>/);
  });

  it("renders credit card liability, stale brokerage, and non-USD accounts clearly", () => {
    const creditHtml = renderToStaticMarkup(
      <AccountBalanceCard {...syntheticCreditCardAccount} surface="paper" />,
    );
    expect(creditHtml).toContain("Sapphire Rewards");
    expect(creditHtml).toContain("Credit card");
    expect(creditHtml).toContain("Current balance owed");
    expect(creditHtml).toContain("$642.18");
    expect(creditHtml).toContain("bg-white");

    const overpaymentHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCreditCardAccount}
        balance={{ amount: "-45.00", currency: "USD" }}
      />,
    );
    expect(overpaymentHtml).toContain("Credit balance");
    expect(overpaymentHtml).toContain("-$45.00");

    const brokerageHtml = renderToStaticMarkup(
      <AccountBalanceCard {...syntheticBrokerageAccount} />,
    );
    expect(brokerageHtml).toContain("Individual Brokerage");
    expect(brokerageHtml).toContain("Investment");
    expect(brokerageHtml).toContain("Total account value");
    expect(brokerageHtml).toContain("Update delayed");

    const euroHtml = renderToStaticMarkup(
      <AccountBalanceCard {...syntheticEuroCashAccount} />,
    );
    expect(euroHtml).toContain("€950.00");
    expect(euroHtml).toContain("EUR");
    expect(euroHtml).toContain("Manual");
  });

  it("falls back to unavailable text rather than zero on invalid balance, unsupported currency, or invalid timestamp", () => {
    const html = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCheckingAccount}
        balance={{ amount: "invalid", currency: "USD" }}
        lastUpdatedAt="not-a-timestamp"
      />,
    );

    expect(html).toContain("Balance unavailable");
    expect(html).toContain('role="status"');
    expect(html).toContain("Last updated time unavailable");
    expect(html).not.toContain("Invalid Date");
    expect(html).not.toMatch(/\$\d/);

    const unsupportedCurrencyHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCheckingAccount}
        balance={{ amount: "42", currency: "ZZZ" }}
      />,
    );
    expect(unsupportedCurrencyHtml).toContain("Balance unavailable");
    expect(unsupportedCurrencyHtml).not.toContain("ZZZ 42");
    expect(unsupportedCurrencyHtml).not.toMatch(/\$\d/);
  });

  it("omits available balance when its currency differs from the main balance", () => {
    const eurMismatchHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCheckingAccount}
        balance={{ amount: "4285.50", currency: "USD" }}
        availableBalance={{ amount: "4110.25", currency: "EUR" }}
      />,
    );
    expect(eurMismatchHtml).toContain("$4,285.50");
    expect(eurMismatchHtml).toContain("USD");
    expect(eurMismatchHtml).not.toContain("Available:");
    expect(eurMismatchHtml).not.toContain("€4,110.25");
    expect(eurMismatchHtml).not.toContain("4,110.25");
    expect(eurMismatchHtml).not.toContain("4110.25");
    expect(eurMismatchHtml).not.toContain("EUR");

    const zeroMismatchHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCheckingAccount}
        balance={{ amount: "4285.50", currency: "USD" }}
        availableBalance={{ amount: "0.00", currency: "CAD" }}
      />,
    );
    expect(zeroMismatchHtml).toContain("$4,285.50");
    expect(zeroMismatchHtml).toContain("USD");
    expect(zeroMismatchHtml).not.toContain("Available:");
    expect(zeroMismatchHtml).not.toContain("$0.00");
    expect(zeroMismatchHtml).not.toContain("CA$0.00");
    expect(zeroMismatchHtml).not.toMatch(/(?<!\d)0\.00(?!\d)/);
    expect(zeroMismatchHtml).not.toContain("CAD");
  });

  it("renders available balance when currencies match across case and whitespace differences", () => {
    const lowerAvailableHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCheckingAccount}
        balance={{ amount: "4285.50", currency: "USD" }}
        availableBalance={{ amount: "4110.25", currency: " usd " }}
      />,
    );
    expect(lowerAvailableHtml).toContain("$4,285.50");
    expect(lowerAvailableHtml).toContain("USD");
    expect(lowerAvailableHtml).toContain("Available: $4,110.25");

    const lowerBalanceHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCheckingAccount}
        balance={{ amount: "950.00", currency: " eur " }}
        availableBalance={{ amount: "0.00", currency: "EUR" }}
      />,
    );
    expect(lowerBalanceHtml).toContain("€950.00");
    expect(lowerBalanceHtml).toContain("EUR");
    expect(lowerBalanceHtml).toContain("Available: €0.00");
  });

  it("omits available balance when matching currencies have invalid or unsupported amounts or an invalid main balance", () => {
    const invalidAvailableHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCheckingAccount}
        balance={{ amount: "4285.50", currency: "USD" }}
        availableBalance={{ amount: "invalid", currency: "USD" }}
      />,
    );
    expect(invalidAvailableHtml).toContain("$4,285.50");
    expect(invalidAvailableHtml).toContain("USD");
    expect(invalidAvailableHtml).not.toContain("Available:");
    expect(invalidAvailableHtml).not.toContain("invalid");

    const unsupportedMatchingHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCheckingAccount}
        balance={{ amount: "42", currency: "ZZZ" }}
        availableBalance={{ amount: "10", currency: "ZZZ" }}
      />,
    );
    expect(unsupportedMatchingHtml).toContain("Balance unavailable");
    expect(unsupportedMatchingHtml).not.toContain("Available:");
    expect(unsupportedMatchingHtml).not.toContain("ZZZ 42");
    expect(unsupportedMatchingHtml).not.toContain("ZZZ 10");
    expect(unsupportedMatchingHtml).not.toMatch(/\$\d/);

    const invalidMainHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCheckingAccount}
        balance={{ amount: "invalid", currency: "USD" }}
        availableBalance={{ amount: "4110.25", currency: "USD" }}
      />,
    );
    expect(invalidMainHtml).toContain("Balance unavailable");
    expect(invalidMainHtml).not.toContain("Available:");
    expect(invalidMainHtml).not.toContain("$4,110.25");
    expect(invalidMainHtml).not.toContain("4,110.25");
    expect(invalidMainHtml).not.toContain("4110.25");
  });

  it("never renders a full synthetic account number passed as accountMask", () => {
    const fullNumber = "123456789012";

    const populatedHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticCheckingAccount}
        accountMask={fullNumber}
      />,
    );
    expect(populatedHtml).not.toContain(fullNumber);
    expect(populatedHtml).not.toContain("••••");

    const unavailableHtml = renderToStaticMarkup(
      <AccountBalanceCard
        {...syntheticUnavailableWithMeta}
        accountMask={fullNumber}
      />,
    );
    expect(unavailableHtml).not.toContain(fullNumber);
    expect(unavailableHtml).not.toContain("••••");
  });

  it("renders accessible loading state without fabricating amounts", () => {
    const html = renderToStaticMarkup(
      <AccountBalanceCard {...syntheticLoadingState} />,
    );

    expect(html).toContain('role="status"');
    expect(html).toContain('aria-busy="true"');
    expect(html).toContain('aria-live="polite"');
    expect(html).toContain('aria-label="Loading Everyday Checking balance"');
    expect(html).toContain("sr-only");
    expect(html).toContain("motion-safe:animate-pulse");
    expect(html).not.toMatch(/\$\d/);
  });

  it("renders accessible empty state with defaults and custom copy", () => {
    const defaultHtml = renderToStaticMarkup(
      <AccountBalanceCard {...syntheticEmptyState} />,
    );
    expect(defaultHtml).toContain("No account connected");
    expect(defaultHtml).toMatch(/aria-labelledby="([^"]+)"/);
    expect(defaultHtml).not.toMatch(/\$\d/);

    const customHtml = renderToStaticMarkup(
      <AccountBalanceCard
        state="empty"
        headingLevel="h2"
        title="No checking account yet"
        description="Connect a synthetic account to preview balances."
      />,
    );
    expect(customHtml).toContain("<h2");
    expect(customHtml).toContain("No checking account yet");
    expect(customHtml).toContain(
      "Connect a synthetic account to preview balances.",
    );
  });

  it("renders unavailable state with and without account metadata and never shows zero", () => {
    const withMeta = renderToStaticMarkup(
      <AccountBalanceCard {...syntheticUnavailableWithMeta} />,
    );
    expect(withMeta).toContain("Joint Reserve Checking");
    expect(withMeta).toContain("Checking");
    expect(withMeta).toContain("Unavailable");
    expect(withMeta).toContain("Balance unavailable");
    expect(withMeta).toContain('role="status"');
    expect(withMeta).toContain(
      "Connection needs attention. Previous balance is not shown.",
    );
    expect(withMeta).toContain('<time dateTime="2026-12-21T09:15:00.000Z">');
    expect(withMeta).not.toMatch(/\$\d/);

    const generic = renderToStaticMarkup(
      <AccountBalanceCard {...syntheticUnavailableGeneric} />,
    );
    expect(generic).toContain("Account balance");
    expect(generic).toContain("Balance unavailable");
    expect(generic).toContain("Last updated time unavailable");
    expect(generic).not.toMatch(/\$\d/);
  });

  it("assigns unique heading IDs when multiple cards render together", () => {
    const html = renderToStaticMarkup(
      <div>
        <AccountBalanceCard {...syntheticCheckingAccount} />
        <AccountBalanceCard {...syntheticSavingsAccount} />
      </div>,
    );

    const ids = [...html.matchAll(/aria-labelledby="([^"]+)"/g)].map(
      (match) => match[1],
    );
    expect(ids).toHaveLength(2);
    expect(new Set(ids).size).toBe(2);
  });

  it("renders the standalone synthetic preview page without errors", () => {
    const html = renderToStaticMarkup(<AccountCardPreviewPage />);
    expect(html).toContain("Account balance card");
    expect(html).toContain("Everyday Checking");
    expect(html).toContain("Emergency Savings");
    expect(html).toContain("Sapphire Rewards");
    expect(html).toContain("Individual Brokerage");
    expect(html).toContain("Travel Cash Reserve");
    expect(html).toContain("No account connected");
    expect(html).toContain("Balance unavailable");
  });

  it("remains independent of data fetching and backend clients", () => {
    const source = readFileSync(
      resolve(__dirname, "account-balance-card.tsx"),
      "utf8",
    );
    expect(source).not.toContain("@finance/api-client");
    expect(source).not.toMatch(/\bfetch\s*\(/);
    expect(source).not.toContain("useEffect");
    expect(source).not.toContain("useActionState");
  });
});
