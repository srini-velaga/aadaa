import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { connectAsNew, FreeLinks, linksUsed, noneLeft } from "./free-links";

const text = (used: number, limit: number) =>
  renderToStaticMarkup(<FreeLinks links={{ used, limit }} />)
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ");

it("says what a free link is before a bank is linked", () => {
  const shown = text(1, 3);
  for (const part of [
    "You can link 3 banks in total, for free.",
    "count as one if they share a sign-in",
    "Disconnecting a bank does not free up a link.",
    "Repairing a connection does not use one.",
    "always free.",
    "1 of 3 free bank links used",
  ])
    expect(shown).toContain(part);
});

it("follows the number that the API gives", () => {
  expect(text(0, 1)).toContain("You can link 1 bank in total, for free.");
  expect(linksUsed({ used: 0, limit: 1 })).toBe("0 of 1 free bank link used");
  expect(linksUsed({ used: 4, limit: 10 })).toBe(
    "4 of 10 free bank links used",
  );
});

it("has none left at the limit, and also if it was lowered", () => {
  expect(noneLeft({ used: 2, limit: 3 })).toBe(false);
  expect(noneLeft({ used: 3, limit: 3 })).toBe(true);
  expect(noneLeft({ used: 3, limit: 2 })).toBe(true);
  expect(linksUsed({ used: 3, limit: 2 })).toBe("All free bank links used");
});

it("never sends anybody to connect a bank again without a link", () => {
  expect(connectAsNew({ used: 3, limit: 3 })).toMatch(
    /no free bank link left.*Archive them before you upload a file or enter the account by hand/,
  );
  for (const links of [null, { used: 2, limit: 3 }])
    expect(connectAsNew(links)).toMatch(
      /connect the bank as new\. That uses another free bank link/,
    );
});
