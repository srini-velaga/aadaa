import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CreateManualAccountForm } from "./create-manual-account-form";
import { ManualAccountItem } from "./manual-account-item";
import { syntheticPinecrestChecking } from "./manual-accounts.fixtures";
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

  it("associates create opening balance note errors with aria-invalid and aria-describedby", () => {
    const html = renderToStaticMarkup(
      <CreateManualAccountForm
        initialDraft={{
          name: "Oakridge Reserve",
          currency: "USD",
          openingBalanceAmount: "100.00",
          openingBalanceDate: "2026-12-23",
          openingBalanceNote: "z".repeat(241),
        }}
        initialFieldErrors={{
          openingBalanceNote: "Note must be 240 characters or fewer.",
        }}
      />,
    );

    const describedByMatch = html.match(
      /aria-invalid="true"[^>]*aria-describedby="([^"]+)"/,
    );
    expect(describedByMatch).not.toBeNull();
    const errorId = describedByMatch?.[1];
    expect(html).toContain(`id="${errorId}"`);
    expect(html).toContain("Note must be 240 characters or fewer.");
  });

  it("wires open History aria-controls to the exact mounted panel id and omits it when closed", () => {
    const openHtml = renderToStaticMarkup(
      <ManualAccountItem
        account={syntheticPinecrestChecking}
        initialHistoryOpen={true}
      />,
    );
    const controlsMatch = openHtml.match(/aria-controls="([^"]+)"/);
    expect(controlsMatch).not.toBeNull();
    const panelId = controlsMatch?.[1];
    expect(openHtml).toContain(`id="${panelId}"`);

    const closedHtml = renderToStaticMarkup(
      <ManualAccountItem
        account={syntheticPinecrestChecking}
        initialHistoryOpen={false}
      />,
    );
    expect(closedHtml).not.toContain("aria-controls=");
    expect(closedHtml).not.toContain(`id="${panelId}"`);
  });

  it("marks required create, rename, and dated balance controls with required", () => {
    const createHtml = renderToStaticMarkup(<CreateManualAccountForm />);
    expect(createHtml).toMatch(/<input[^>]*required=""[^>]*type="text"/);
    expect(createHtml).toMatch(/<select[^>]*required=""/);

    const renameHtml = renderToStaticMarkup(
      <ManualAccountItem
        account={syntheticPinecrestChecking}
        initialPanel="rename"
      />,
    );
    expect(renameHtml).toMatch(/<input[^>]*required=""[^>]*type="text"/);

    const balanceHtml = renderToStaticMarkup(
      <ManualAccountItem
        account={syntheticPinecrestChecking}
        initialPanel="balance"
      />,
    );
    expect(balanceHtml).toMatch(
      /<input[^>]*required=""[^>]*inputMode="decimal"/,
    );
    expect(balanceHtml).toMatch(/<input[^>]*required=""[^>]*type="date"/);
  });
});
