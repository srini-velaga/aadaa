import fs from "node:fs";
import path from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { BalanceGuidance } from "./balance-guidance";
import { CreateManualAccountForm } from "./create-manual-account-form";
import { ManualAccountItem } from "./manual-account-item";
import {
  AccountLists,
  ManualAccountsWorkspace,
} from "./manual-accounts-workspace";
import type { ManualAccountRecord } from "./manual-accounts.types";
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

  it("accepts supported uppercase currency codes", () => {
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

const unused = async () => {
  throw new Error("Unexpected save");
};
const callbacks = {
  onCreateAccount: unused,
  onRenameAccount: unused,
  onRecordBalance: unused,
  onArchiveAccount: unused,
};

describe("manual account UI accessibility and rendering", () => {
  it("distinguishes zero balance from missing balance in rendered account items", () => {
    const zeroHtml = renderToStaticMarkup(
      <ManualAccountItem {...callbacks} account={syntheticCedarZeroCash} />,
    );
    const missingHtml = renderToStaticMarkup(
      <ManualAccountItem
        {...callbacks}
        account={syntheticBirchUnbalancedSavings}
      />,
    );

    expect(zeroHtml).toContain("$0.00");
    expect(zeroHtml).not.toContain("No balance recorded");

    expect(missingHtml).toContain("No balance recorded");
    expect(missingHtml).toContain("Unavailable");
    expect(missingHtml).not.toContain("$0.00");
  });

  it("starts a new account in USD and offers other currencies", () => {
    const html = renderToStaticMarkup(
      <CreateManualAccountForm onCreateAccount={vi.fn()} />,
    );

    expect(html).toContain('<option value="USD" selected="">USD</option>');
    expect(html).toContain('<option value="EUR">EUR</option>');
    expect(html).not.toContain('<option value="">');
  });

  it("spells out debt direction and formats other currencies", () => {
    const cardHtml = renderToStaticMarkup(
      <ManualAccountItem {...callbacks} account={syntheticHarborCreditCard} />,
    );
    const loanHtml = renderToStaticMarkup(
      <ManualAccountItem {...callbacks} account={syntheticRidgeAutoLoan} />,
    );
    const eurHtml = renderToStaticMarkup(
      <ManualAccountItem {...callbacks} account={syntheticMapleEuroTravel} />,
    );

    expect(cardHtml).toContain("$312.40 credit in your favor");
    expect(loanHtml).toContain("$14,850.00 owed");
    expect(eurHtml).toContain("€620.00");
  });

  it("shows an archived account and its history control without mutation controls", () => {
    const archivedHtml = renderToStaticMarkup(
      <ManualAccountItem
        {...callbacks}
        account={syntheticArchivedOldSavings}
      />,
    );

    expect(archivedHtml).toContain("Archived on");
    expect(archivedHtml).toContain("does not count in your totals");
    expect(archivedHtml).toContain("$1,200.00");
    expect(archivedHtml).toMatch(/History<\/button>/);
    expect(archivedHtml).not.toContain("Update balance");
    expect(archivedHtml).not.toContain("aria-controls=");

    const collapsedHtml = renderToStaticMarkup(
      <ManualAccountItem {...callbacks} account={syntheticPinecrestChecking} />,
    );
    expect(collapsedHtml).not.toContain("aria-controls=");
  });

  it("renders the workspace and preview page in aadaa styling without computing net worth totals", () => {
    const workspaceHtml = renderToStaticMarkup(
      <ManualAccountsWorkspace
        {...callbacks}
        accounts={[
          syntheticPinecrestChecking,
          syntheticCedarZeroCash,
          syntheticBirchUnbalancedSavings,
          syntheticHarborCreditCard,
          syntheticArchivedOldSavings,
        ]}
      />,
    );
    expect(workspaceHtml).toContain("Add an account");
    // Four are open, and the archived one waits behind its own title.
    expect(workspaceHtml).toContain("4 accounts");
    expect(workspaceHtml).toContain("Archived accounts");
    expect(workspaceHtml).not.toContain(syntheticArchivedOldSavings.name);
    expect(workspaceHtml).not.toContain("Preview only");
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
        {...callbacks}
        accounts={[syntheticArchivedOldSavings]}
      />,
    );
    expect(emptyActiveHtml).toContain('role="status"');
    expect(emptyActiveHtml).toContain("Archived accounts");
    expect(emptyActiveHtml).not.toContain("Accounts you keep by hand");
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
it("asks for confirmation in words for a credit", () => {
  const html = renderToStaticMarkup(
    <BalanceGuidance
      kind="credit_card"
      amount="-200"
      currency="USD"
      name="Travel card"
    />,
  );
  expect(html).toContain('type="checkbox"');
  expect(html).toContain("$200.00 credit in your favor on Travel card");
});
it("repeats a typed amount with every digit", () => {
  const html = renderToStaticMarkup(
    <BalanceGuidance
      kind="credit_card"
      amount="-5.005"
      currency="USD"
      name="Travel card"
    />,
  );
  expect(html).toContain("$5.005 credit in your favor on Travel card");
});
it("matches the API limits and excludes future dates", () => {
  expect(validateRenameAccount("Old", "x".repeat(100)).ok).toBe(true);
  for (const size of [40, 41]) {
    expect(
      validateDatedBalance("USD", {
        amount: "9".repeat(size),
        asOfDate: "2025-01-01",
        note: "",
      }).ok,
    ).toBe(size === 40);
  }
  expect(isValidCurrencyCode("XYZ")).toBe(false);
  expect(
    validateDatedBalance("USD", {
      amount: "1",
      asOfDate: "9999-12-31",
      note: "",
    }).ok,
  ).toBe(false);
});

it.each(["-0", "-0.00", "200"])(
  "requires no credit confirmation for %s",
  (amount) => {
    const html = renderToStaticMarkup(
      <BalanceGuidance
        kind="credit_card"
        amount={amount}
        currency="USD"
        name="Travel card"
      />,
    );
    expect(html).not.toContain('type="checkbox"');
  },
);

it("keeps an overdraft editable without confirmation", () => {
  const html = renderToStaticMarkup(
    <BalanceGuidance
      kind="checking"
      amount="-200"
      currency="USD"
      name="Checking"
    />,
  );
  expect(html).toContain("overdraft");
  expect(html).not.toContain('type="checkbox"');
});

it("shows unknown balances and read-only history without edit controls", () => {
  const unknown = { amount: null, currency: "USD", asOfDate: "2025-01-01" };
  const html = renderToStaticMarkup(
    <ManualAccountItem
      {...callbacks}
      account={{
        ...syntheticPinecrestChecking,
        readOnly: true,
        currentBalance: unknown,
        balanceHistory: [unknown],
      }}
    />,
  );
  expect(html).toContain("Unavailable");
  expect(html).toMatch(/History<\/button>/);
  expect(html).not.toMatch(/Rename|Update balance|Archive|\$0\.00/);
});
it("does not explain a balance that an incomplete account lacks", () => {
  const html = renderToStaticMarkup(
    <ManualAccountItem
      {...callbacks}
      account={{
        ...syntheticPinecrestChecking,
        currentBalance: null,
        unsavedTransactions: 1,
      }}
    />,
  );
  expect(html).toContain("could not be saved.");
  expect(html).not.toContain("comes from the bank");
});

it.each([
  [0, null],
  [1, "Partial: 1 bank transaction could not be saved"],
  [2, "Partial: 2 bank transactions could not be saved"],
])("marks an account with %i unsaved transactions", (count, message) => {
  const html = renderToStaticMarkup(
    <ManualAccountItem
      {...callbacks}
      account={{
        ...syntheticPinecrestChecking,
        readOnly: true,
        unsavedTransactions: count,
      }}
    />,
  );
  if (message) expect(html).toContain(message);
  else expect(html).not.toContain("Partial");
});

it("tells accounts apart by their last digits, if the bank gives them", () => {
  const render = (account: Partial<ManualAccountRecord>) =>
    renderToStaticMarkup(
      <ManualAccountItem
        {...callbacks}
        account={{ ...syntheticPinecrestChecking, ...account }}
      />,
    );
  const institutionName = "Synthetic Harbor Bank";
  const both = render({ institutionName, mask: "0001" });
  expect(both).toContain(
    ">Checking · Synthetic Harbor Bank · Ends\u00a0in\u00a00001<",
  );
  expect(render({ institutionName: undefined, mask: "0001" })).toContain(
    ">Checking · Ends\u00a0in\u00a00001<",
  );
  expect(render({ institutionName })).toContain(
    ">Checking · Synthetic Harbor Bank<",
  );
});

it("leaves out on a bank's tile what the tile already says", () => {
  const html = renderToStaticMarkup(
    <ManualAccountItem
      {...callbacks}
      inBank
      account={{
        ...syntheticPinecrestChecking,
        readOnly: true,
        institutionName: "Synthetic Harbor Bank",
        mask: "0001",
      }}
    />,
  );
  expect(html).toContain(">Checking · Ends\u00a0in\u00a00001<");
  expect(html).toContain(
    `aria-label="History of ${syntheticPinecrestChecking.name}"`,
  );
  expect(html).not.toMatch(/Rename|Update balance|Archive/);
});

it("offers to archive an account only once its bank is disconnected", () => {
  const render = (archivable: boolean) =>
    renderToStaticMarkup(
      <ManualAccountItem
        {...callbacks}
        inBank
        account={{ ...syntheticPinecrestChecking, readOnly: true, archivable }}
      />,
    );
  expect(render(true)).toMatch(/Archive<\/button>/);
  expect(render(false)).not.toContain("Archive");
});

it("shows bank accounts under their own title when their bank has no tile", () => {
  const bankAccount = { ...syntheticPinecrestChecking, readOnly: true };
  const html = renderToStaticMarkup(
    <AccountLists {...callbacks} accounts={[]} fromBanks={[bankAccount]} />,
  );
  expect(html.indexOf("Accounts from your banks")).toBeLessThan(
    html.indexOf(bankAccount.name),
  );
  // None is kept by hand, so that list is left out.
  expect(html).not.toContain("Accounts you keep by hand");
});

it("lists the accounts before the form, and can keep the form closed", () => {
  const html = renderToStaticMarkup(
    <ManualAccountsWorkspace
      {...callbacks}
      accounts={[syntheticPinecrestChecking]}
    />,
  );
  expect(html.indexOf("Accounts you keep by hand")).toBeGreaterThan(0);
  expect(html.indexOf("Add an account")).toBeGreaterThan(
    html.indexOf("Accounts you keep by hand"),
  );
  expect(html).toContain("Asset or debt");
  expect(html).toContain("No balance yet");
  const closed = renderToStaticMarkup(
    <CreateManualAccountForm {...callbacks} open={false} onClose={() => {}} />,
  );
  expect(closed).toMatch(/^<section hidden=""/);
});

it("shows the local calendar day of archiving", () => {
  vi.stubEnv("TZ", "America/New_York");
  const archivedAt = "2026-05-02T01:00:00Z";
  const html = renderToStaticMarkup(
    <ManualAccountItem
      {...callbacks}
      account={{ ...syntheticArchivedOldSavings, archivedAt }}
    />,
  );
  vi.unstubAllEnvs();
  expect(html).toContain("May 1, 2026");
});
it("offers a retry when history fails, without claiming that no balance exists", () => {
  const html = renderToStaticMarkup(
    <ManualAccountItem
      {...callbacks}
      account={{
        ...syntheticPinecrestChecking,
        currentBalance: null,
        balanceHistory: [],
        historyFailed: true,
      }}
      onRetryHistory={async () => {}}
    />,
  );
  expect(html).toContain("Unavailable");
  expect(html).toContain("Try again");
  expect(html).not.toContain("No balance recorded");
});
