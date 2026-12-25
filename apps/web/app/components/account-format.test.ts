import { describe, expect, it } from "vitest";
import { formatMonetaryAmount, formatTimestamp } from "./account-format";

describe("account formatting", () => {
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
});
