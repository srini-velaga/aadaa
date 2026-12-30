import { expect, it, vi } from "vitest";
import {
  arrivingAccount,
  arrivingAlert,
  clearAccount,
  clearAlert,
  rememberSelection,
  returningSelection,
  sendToForecast,
  sendToTrends,
} from "./return";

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

it("opens the alert that was pressed, also before the address changes", () => {
  const source = {
    sessionId: "first",
    loadBreakdown: vi.fn(),
    loadVendors: vi.fn(),
  };
  const target = { period: "2025-12", category: "transport", compare: true };
  const location = { pathname: "/overview", hash: "" };
  vi.stubGlobal("window", { location });
  vi.stubGlobal("location", location);
  try {
    expect(arrivingAlert(source)).toBeUndefined();
    sendToTrends(source, target);
    expect(arrivingAlert(source)).toEqual(target);
    location.pathname = "/trends";
    expect(arrivingAlert(source)).toBeUndefined();
    location.hash = "#cash-flow";
    expect(arrivingAlert(source)).toEqual(target);
    expect(arrivingAlert({ ...source, sessionId: "second" })).toBeUndefined();
    clearAlert();
    expect(arrivingAlert(source)).toBeUndefined();
  } finally {
    vi.unstubAllGlobals();
  }
});

it("opens the account that was pressed, for its own session only", () => {
  const source = {
    sessionId: "first",
    loadBreakdown: vi.fn(),
    loadVendors: vi.fn(),
  };
  const location = { pathname: "/overview", hash: "" };
  vi.stubGlobal("window", { location });
  vi.stubGlobal("location", location);
  try {
    expect(arrivingAccount(source)).toBeUndefined();
    sendToForecast(source, "checking");
    expect(arrivingAccount(source)).toBe("checking");
    location.pathname = "/trends";
    expect(arrivingAccount(source)).toBeUndefined();
    location.hash = "#next-30-days";
    expect(arrivingAccount(source)).toBe("checking");
    expect(arrivingAccount({ ...source, sessionId: "second" })).toBeUndefined();
    clearAccount();
    expect(arrivingAccount(source)).toBeUndefined();
  } finally {
    vi.unstubAllGlobals();
  }
});
