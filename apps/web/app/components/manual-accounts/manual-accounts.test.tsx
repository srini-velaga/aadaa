import fs from "node:fs";
import path from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CreateManualAccountForm } from "./create-manual-account-form";
import { ManualAccountItem } from "./manual-account-item";
import { ManualAccountsWorkspace } from "./manual-accounts-workspace";
import {
  syntheticArchivedOldSavings,
  syntheticBirchUnbalancedSavings,
  syntheticCedarZeroCash,
  syntheticHarborCreditCard,
  syntheticMapleEuroTravel,
  syntheticPinecrestChecking,
  syntheticRidgeAutoLoan,
} from "./manual-accounts.fixtures";
import {
  formatExactDecimal,
  isValidCurrencyCode,
  isValidDecimalString,
  isValidIsoDate,
  isZeroDecimalString,
  validateCreateAccount,
  validateDatedBalance,
  validateRenameAccount,
} from "./manual-accounts.validation";
import ManualAccountsPreviewPage from "../../preview/manual-accounts/page";

describe("manual account decimal, currency, and date validation", () => {
  it("validates exact decimal strings without numeric coercion", () => {
    expect(isValidDecimalString("0")).toBe(true);
    expect(isValidDecimalString("0.00")).toBe(true);
    expect(isValidDecimalString("4285.50")).toBe(true);
    expect(isValidDecimalString("-312.40")).toBe(true);
    expect(isValidDecimalString("99999999999999999.99")).toBe(true);

    expect(isValidDecimalString("")).toBe(false);
    expect(isValidDecimalString("   ")).toBe(false);
    expect(isValidDecimalString("abc")).toBe(false);
    expect(isValidDecimalString("1e5")).toBe(false);
    expect(isValidDecimalString("$100.00")).toBe(false);
    expect(isValidDecimalString("1,000.00")).toBe(false);
    expect(isValidDecimalString("12.3.4")).toBe(false);
    expect(isValidDecimalString("12.")).toBe(false);
    expect(isValidDecimalString(".50")).toBe(false);
  });

  it("distinguishes explicit zero strings from non-zero strings", () => {
    expect(isZeroDecimalString("0")).toBe(true);
    expect(isZeroDecimalString("0.00")).toBe(true);
    expect(isZeroDecimalString("-0.00")).toBe(true);
    expect(isZeroDecimalString("00.000")).toBe(true);

    expect(isZeroDecimalString("0.01")).toBe(false);
    expect(isZeroDecimalString("-0.01")).toBe(false);
    expect(isZeroDecimalString("")).toBe(false);
  });

  it("formats exact decimal strings with explicit currency codes and no float loss", () => {
    expect(formatExactDecimal("99999999999999999.99", "USD")).toBe(
      "99,999,999,999,999,999.99 USD",
    );
    expect(formatExactDecimal("0.00", "USD")).toBe("0.00 USD");
    expect(formatExactDecimal("-312.40", "USD")).toBe("-312.40 USD");
    expect(formatExactDecimal("620.00", "EUR")).toBe("620.00 EUR");
    expect(formatExactDecimal("1500", "JPY")).toBe("1,500 JPY");
  });

  it("requires explicit ISO-style 3-letter uppercase currency codes", () => {
    expect(isValidCurrencyCode("USD")).toBe(true);
    expect(isValidCurrencyCode("EUR")).toBe(true);
    expect(isValidCurrencyCode("usd")).toBe(false);
    expect(isValidCurrencyCode("US")).toBe(false);
    expect(isValidCurrencyCode("")).toBe(false);
    expect(isValidCurrencyCode("$")).toBe(false);
  });

  it("validates calendar ISO dates strictly", () => {
    expect(isValidIsoDate("2026-12-20")).toBe(true);
    expect(isValidIsoDate("2026-02-28")).toBe(true);
    expect(isValidIsoDate("2026-02-30")).toBe(false);
    expect(isValidIsoDate("2026-13-01")).toBe(false);
    expect(isValidIsoDate("12/20/2026")).toBe(false);
    expect(isValidIsoDate("")).toBe(false);
  });
});

describe("manual account form validation contracts", () => {
  it("reports required field errors when creating an account with blank fields", () => {
    const result = validateCreateAccount({
      name: "   ",
      classification: "asset",
      accountType: "checking",
      currency: "",
      institutionName: "",
      openingBalanceAmount: "",
      openingBalanceDate: "",
      openingBalanceNote: "",
    });

    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.errors.name).toBeDefined();
      expect(result.errors.currency).toBeDefined();
    }
  });

  it("distinguishes missing opening balance (null) from explicit zero string", () => {
    const missing = validateCreateAccount({
      name: "Birch Savings",
      classification: "asset",
      accountType: "savings",
      currency: "USD",
      institutionName: "",
      openingBalanceAmount: "",
      openingBalanceDate: "",
      openingBalanceNote: "",
    });

    expect(missing.ok).toBe(true);
    if (missing.ok) {
      expect(missing.value.openingBalance).toBeNull();
    }

    const zero = validateCreateAccount({
      name: "Cedar Cash",
      classification: "asset",
      accountType: "cash",
      currency: "USD",
      institutionName: "",
      openingBalanceAmount: "0.00",
      openingBalanceDate: "2026-12-18",
      openingBalanceNote: "Opened empty",
    });

    expect(zero.ok).toBe(true);
    if (zero.ok) {
      expect(zero.value.openingBalance).toEqual({
        amount: "0.00",
        currency: "USD",
        asOfDate: "2026-12-18",
        note: "Opened empty",
      });
    }
  });

  it("requires both amount and date when opening balance is partially entered", () => {
    const amountOnly = validateCreateAccount({
      name: "Pinecrest",
      classification: "asset",
      accountType: "checking",
      currency: "USD",
      institutionName: "",
      openingBalanceAmount: "250.00",
      openingBalanceDate: "",
      openingBalanceNote: "",
    });
    expect(amountOnly.ok).toBe(false);
    if (!amountOnly.ok) {
      expect(amountOnly.errors.openingBalanceDate).toBeDefined();
    }

    const dateOnly = validateCreateAccount({
      name: "Pinecrest",
      classification: "asset",
      accountType: "checking",
      currency: "USD",
      institutionName: "",
      openingBalanceAmount: "",
      openingBalanceDate: "2026-12-18",
      openingBalanceNote: "",
    });
    expect(dateOnly.ok).toBe(false);
    if (!dateOnly.ok) {
      expect(dateOnly.errors.openingBalanceAmount).toBeDefined();
    }
  });

  it("preserves debt sign verbatim without applying domain sign rules", () => {
    const signedDebt = validateCreateAccount({
      name: "Harbor Card",
      classification: "debt",
      accountType: "credit_card",
      currency: "USD",
      institutionName: "",
      openingBalanceAmount: "-312.40",
      openingBalanceDate: "2026-12-19",
      openingBalanceNote: "",
    });
    expect(signedDebt.ok).toBe(true);
    if (signedDebt.ok) {
      expect(signedDebt.value.openingBalance?.amount).toBe("-312.40");
    }

    const unsignedDebt = validateDatedBalance("USD", {
      amount: "14850.00",
      asOfDate: "2026-12-01",
      note: "Statement balance",
    });
    expect(unsignedDebt.ok).toBe(true);
    if (unsignedDebt.ok) {
      expect(unsignedDebt.value.amount).toBe("14850.00");
      expect(unsignedDebt.value.currency).toBe("USD");
    }
  });

  it("rejects incompatible account type for classification", () => {
    const mismatch = validateCreateAccount({
      name: "Mismatch",
      classification: "debt",
      accountType: "checking",
      currency: "USD",
      institutionName: "",
      openingBalanceAmount: "",
      openingBalanceDate: "",
      openingBalanceNote: "",
    });
    expect(mismatch.ok).toBe(false);
    if (!mismatch.ok) {
      expect(mismatch.errors.accountType).toBeDefined();
    }
  });

  it("validates rename requires a non-empty, changed name", () => {
    expect(validateRenameAccount("Old Name", "   ").ok).toBe(false);
    expect(validateRenameAccount("Old Name", "Old Name").ok).toBe(false);
    const ok = validateRenameAccount("Old Name", "  New Name  ");
    expect(ok.ok).toBe(true);
    if (ok.ok) {
      expect(ok.value).toBe("New Name");
    }
  });

  it("rejects balance notes over 240 characters and accepts 240 characters", () => {
    const tooLong = validateDatedBalance("USD", {
      amount: "0.00",
      asOfDate: "2026-12-23",
      note: "x".repeat(241),
    });
    expect(tooLong.ok).toBe(false);
    if (!tooLong.ok) {
      expect(tooLong.errors.note).toBe("Note must be 240 characters or fewer.");
    }

    const boundary = validateDatedBalance("USD", {
      amount: "0.00",
      asOfDate: "2026-12-23",
      note: "x".repeat(240),
    });
    expect(boundary.ok).toBe(true);
  });
});

describe("manual account UI accessibility and rendering", () => {
  it("renders the create form with explicit labels, currency field, and preserved input on error", () => {
    const html = renderToStaticMarkup(
      <CreateManualAccountForm
        initialDraft={{
          name: "Oakridge Reserve",
          classification: "debt",
          accountType: "credit_card",
          currency: "EUR",
          institutionName: "Oakridge",
          openingBalanceAmount: "125.50",
          openingBalanceDate: "2026-12-20",
          openingBalanceNote: "Initial statement",
        }}
        initialError="Simulated save failure. Your entries were kept."
        initialFieldErrors={{
          openingBalanceAmount: "Check decimal format.",
        }}
      />,
    );

    expect(html).toContain('role="alert"');
    expect(html).toContain("Simulated save failure. Your entries were kept.");
    expect(html).toContain('value="Oakridge Reserve"');
    expect(html).toContain('value="125.50"');
    expect(html).toContain('value="2026-12-20"');
    expect(html).toContain('aria-invalid="true"');
    expect(html).toContain("aria-describedby=");
    expect(html).toContain("Asset");
    expect(html).toContain("Debt");
    expect(html).toContain("Sign rules and totals");
  });

  it("distinguishes zero balance from missing balance in rendered account items", () => {
    const zeroHtml = renderToStaticMarkup(
      <ManualAccountItem account={syntheticCedarZeroCash} />,
    );
    const missingHtml = renderToStaticMarkup(
      <ManualAccountItem account={syntheticBirchUnbalancedSavings} />,
    );

    expect(zeroHtml).toContain("0.00 USD");
    expect(zeroHtml).toContain("Zero balance");
    expect(zeroHtml).not.toContain("No balance recorded");

    expect(missingHtml).toContain("No balance recorded");
    expect(missingHtml).toContain("Missing");
    expect(missingHtml).not.toContain("0.00 USD");
  });

  it("shows exact verbatim debt amounts and explicit non-USD currency codes", () => {
    const cardHtml = renderToStaticMarkup(
      <ManualAccountItem account={syntheticHarborCreditCard} />,
    );
    const loanHtml = renderToStaticMarkup(
      <ManualAccountItem account={syntheticRidgeAutoLoan} />,
    );
    const eurHtml = renderToStaticMarkup(
      <ManualAccountItem account={syntheticMapleEuroTravel} />,
    );

    expect(cardHtml).toContain("-312.40 USD");
    expect(cardHtml).toContain("Debt");
    expect(loanHtml).toContain("14,850.00 USD");
    expect(eurHtml).toContain("620.00 EUR");
  });

  it("renders rename, dated balance update, and archive confirmation panels accessibly", () => {
    const renameHtml = renderToStaticMarkup(
      <ManualAccountItem
        account={syntheticPinecrestChecking}
        initialPanel="rename"
        initialRenameDraft="Pinecrest Primary"
        initialPanelError="Simulated rename failure."
      />,
    );
    expect(renameHtml).toContain('value="Pinecrest Primary"');
    expect(renameHtml).toContain("Simulated rename failure.");
    expect(renameHtml).toContain("Save name");
    expect(renameHtml).toContain("Cancel");

    const balanceHtml = renderToStaticMarkup(
      <ManualAccountItem
        account={syntheticPinecrestChecking}
        initialPanel="balance"
        initialBalanceDraft={{
          amount: "4510.25",
          asOfDate: "2026-12-22",
          note: "Payroll deposit",
        }}
        initialPanelError="Simulated balance save failure."
      />,
    );
    expect(balanceHtml).toContain('value="4510.25"');
    expect(balanceHtml).toContain('value="2026-12-22"');
    expect(balanceHtml).toContain("Simulated balance save failure.");
    expect(balanceHtml).toContain("Earlier daily snapshots are preserved");
    expect(balanceHtml).toContain("USD");

    const archiveHtml = renderToStaticMarkup(
      <ManualAccountItem
        account={syntheticPinecrestChecking}
        initialPanel="archive"
      />,
    );
    expect(archiveHtml).toContain('role="alertdialog"');
    expect(archiveHtml).toContain("History is retained");
    expect(archiveHtml).toContain("Confirm archive");
    expect(archiveHtml).toContain("Cancel");
  });

  it("renders archived account retaining history without mutation controls", () => {
    const archivedHtml = renderToStaticMarkup(
      <ManualAccountItem
        account={syntheticArchivedOldSavings}
        initialHistoryOpen={true}
      />,
    );

    expect(archivedHtml).toContain("Archived");
    expect(archivedHtml).toContain("History retained");
    expect(archivedHtml).toContain("1,200.00 USD");
    expect(archivedHtml).toContain("1,050.00 USD");
    expect(archivedHtml).toContain('disabled=""');
    expect(archivedHtml).toContain("aria-controls=");

    const collapsedHtml = renderToStaticMarkup(
      <ManualAccountItem account={syntheticPinecrestChecking} />,
    );
    expect(collapsedHtml).not.toContain("aria-controls=");
  });

  it("renders the workspace and preview page in aadaa styling without computing net worth totals", () => {
    const workspaceHtml = renderToStaticMarkup(
      <ManualAccountsWorkspace
        accounts={[
          syntheticPinecrestChecking,
          syntheticCedarZeroCash,
          syntheticBirchUnbalancedSavings,
          syntheticHarborCreditCard,
          syntheticArchivedOldSavings,
        ]}
      />,
    );
    expect(workspaceHtml).toContain("Add manual account");
    expect(workspaceHtml).toContain(
      "Sign rules and totals belong to the domain layer",
    );
    expect(workspaceHtml).not.toMatch(/Net worth/i);

    const previewHtml = renderToStaticMarkup(<ManualAccountsPreviewPage />);
    expect(previewHtml).toContain("aadaa");
    expect(previewHtml).toContain("Synthetic preview");
    expect(previewHtml).toContain("Manual accounts");
    expect(previewHtml).toContain("Simulate slow save");
    expect(previewHtml).toContain("Simulate save failure");
    expect(previewHtml).not.toMatch(/Net worth/i);
  });

  it("keeps a persistent live status region mounted when zero active accounts remain", () => {
    const emptyActiveHtml = renderToStaticMarkup(
      <ManualAccountsWorkspace
        accounts={[syntheticArchivedOldSavings]}
        initialFilter="active"
      />,
    );
    expect(emptyActiveHtml).toContain('role="status"');
    expect(emptyActiveHtml).toContain('aria-live="polite"');
    expect(emptyActiveHtml).toContain('aria-atomic="true"');
    expect(emptyActiveHtml).toContain("No active accounts");
  });

  it("disables edits and panel switches during pending async saves", () => {
    const busyCreateHtml = renderToStaticMarkup(
      <CreateManualAccountForm
        initialDraft={{ name: "Pending Draft", currency: "USD" }}
        initialBusy={true}
      />,
    );
    expect(busyCreateHtml).toContain('<fieldset disabled=""');
    expect(busyCreateHtml).toContain("Saving account…");
    expect(busyCreateHtml).toContain('value="Pending Draft"');

    const busyRenameHtml = renderToStaticMarkup(
      <ManualAccountItem
        account={syntheticPinecrestChecking}
        initialPanel="rename"
        initialRenameDraft="In-flight Name"
        initialBusy={true}
      />,
    );
    expect(busyRenameHtml).toContain('<fieldset disabled=""');
    expect(busyRenameHtml).toContain('value="In-flight Name"');
    expect(busyRenameHtml).toContain("Saving…");
    expect(busyRenameHtml).toMatch(
      /<button[^>]*disabled=""[^>]*>.*?Rename<\/button>/s,
    );
    expect(busyRenameHtml).toMatch(
      /<button[^>]*disabled=""[^>]*>.*?Update balance<\/button>/s,
    );
    expect(busyRenameHtml).toMatch(
      /<button[^>]*disabled=""[^>]*>.*?Archive<\/button>/s,
    );

    const busyBalanceHtml = renderToStaticMarkup(
      <ManualAccountItem
        account={syntheticPinecrestChecking}
        initialPanel="balance"
        initialBalanceDraft={{ amount: "99.50", asOfDate: "2026-12-23" }}
        initialBusy={true}
      />,
    );
    expect(busyBalanceHtml).toContain('<fieldset disabled=""');
    expect(busyBalanceHtml).toContain('value="99.50"');
    expect(busyBalanceHtml).toContain("Saving…");
  });
});

describe("RKI-27 ownership boundaries", () => {
  it("keeps manual-accounts and preview free of API calls, storage, and database imports", () => {
    const dirs = [
      path.resolve(import.meta.dirname),
      path.resolve(import.meta.dirname, "../../preview/manual-accounts"),
    ];
    for (const dir of dirs) {
      if (!fs.existsSync(dir)) continue;
      for (const entry of fs.readdirSync(dir)) {
        if (!entry.endsWith(".ts") && !entry.endsWith(".tsx")) continue;
        if (entry.endsWith(".test.tsx")) continue;
        const source = fs.readFileSync(path.join(dir, entry), "utf8");
        expect(source).not.toMatch(/\bfetch\s*\(/);
        expect(source).not.toMatch(/\blocalStorage\b/);
        expect(source).not.toMatch(/\bsessionStorage\b/);
        expect(source).not.toMatch(/@finance\/api-client/);
      }
    }
  });
});
