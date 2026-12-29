import { expect, it, vi } from "vitest";
import { rememberSelection, returningSelection } from "./return";

it("keeps private selections in the same tab, history entry and session", () => {
  const history = {
    state: { cashFlow: true },
    replaceState(next: { cashFlow: boolean }) {
      this.state = next;
    },
  };
  vi.stubGlobal("window", { history });
  vi.stubGlobal("history", history);
  try {
    const source = {
      sessionId: "first",
      loadBreakdown: vi.fn(),
      loadVendors: vi.fn(),
    };
    const selection = {
      interval: "month",
      period: "2025-12",
      selected: "2025-11",
      category: "transport",
      compare: false,
      from: "Trends",
    } as const;
    rememberSelection(source, selection);
    expect(returningSelection(source)).toEqual(selection);
    expect(history.state).toEqual({
      cashFlow: true,
      categoryTrend: expect.any(String),
    });
    expect(
      returningSelection({ ...source, sessionId: "second" }),
    ).toBeUndefined();
    history.state = { cashFlow: false };
    expect(returningSelection(source)).toBeUndefined();
  } finally {
    vi.unstubAllGlobals();
  }
});
