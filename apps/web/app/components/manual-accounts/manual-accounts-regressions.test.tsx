import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CreateManualAccountForm } from "./create-manual-account-form";
import { validateCreateAccount } from "./manual-accounts.validation";

describe("manual account regression coverage (PR #12 follow-up)", () => {
  it("rejects opening balance notes over 240 characters and accepts 240 characters", () => {
    const tooLong = validateCreateAccount({
      name: "Oakridge Reserve",
      classification: "asset",
      accountType: "savings",
      currency: "USD",
      institutionName: "",
      openingBalanceAmount: "100.00",
      openingBalanceDate: "2026-12-23",
      openingBalanceNote: "z".repeat(241),
    });
    expect(tooLong.ok).toBe(false);
    if (!tooLong.ok) {
      expect(tooLong.errors.openingBalanceNote).toBe(
        "Note must be 240 characters or fewer.",
      );
    }

    const boundary = validateCreateAccount({
      name: "Oakridge Reserve",
      classification: "asset",
      accountType: "savings",
      currency: "USD",
      institutionName: "",
      openingBalanceAmount: "100.00",
      openingBalanceDate: "2026-12-23",
      openingBalanceNote: "z".repeat(240),
    });
    expect(boundary.ok).toBe(true);
  });

  it("marks required account controls and leaves the opening amount optional", () => {
    const html = renderToStaticMarkup(
      <CreateManualAccountForm
        onCreateAccount={async () => {
          throw new Error("Unexpected save");
        }}
      />,
    );
    expect(html).toMatch(/<input[^>]*required=""[^>]*type="text"/);
    expect(html).toMatch(/<select[^>]*required=""/);
    const amount = html.match(
      /<input[^>]*placeholder="e.g. 1250.50"[^>]*>/,
    )?.[0];
    expect(amount).toBeDefined();
    expect(amount).not.toContain("required");
    // The decimal keypad on iPhone has no minus key.
    expect(html).not.toMatch(/inputmode/i);
  });
});
