import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { syntheticPinecrestChecking } from "../../components/manual-accounts/manual-accounts.fixtures";
import { AddByHand, AddChoice } from "./add-account";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const choice = (notBank: string | null, onCancel?: () => void) =>
  renderToStaticMarkup(
    <AddChoice
      headingRef={null}
      notBank={notBank}
      onPick={vi.fn()}
      onCancel={onCancel}
    />,
  );

const byHand = (
  way: "file" | "type" | null,
  accounts = [syntheticPinecrestChecking],
  bankAccounts = { read: false, ended: false },
) =>
  renderToStaticMarkup(
    <AddByHand
      way={way}
      accounts={accounts}
      bankAccounts={bankAccounts}
      onCreateAccount={vi.fn()}
      onSaved={vi.fn()}
      onBack={vi.fn()}
      onClose={vi.fn()}
    />,
  );

it("offers three separate ways, with the upload first", () => {
  const html = choice(null, vi.fn());
  const places = ["Upload a file", "Type it in", "Connect a bank"].map((name) =>
    html.indexOf(name),
  );
  expect(places.every((place) => place > 0)).toBe(true);
  expect(places).toEqual(places.toSorted((a, b) => a - b));
  expect(html).not.toContain('aria-disabled="true"');
  expect(html).toContain("Cancel");
});

it("says why no bank can be connected yet, and has nothing to cancel at the start", () => {
  const html = choice("Not possible until your banks have loaded.");
  expect(html.match(/aria-disabled="true"/g)).toHaveLength(1);
  expect(html).toContain("Not possible until your banks have loaded.");
  expect(html).not.toContain("Cancel");
});

it("keeps the ways apart", () => {
  const typing = byHand("type");
  const upload = byHand("file");
  expect(typing).toContain("Type in an account");
  expect(typing).not.toMatch(/Plaid|Connect a bank|file/);
  expect(upload).toContain("Which account is the file from?");
  expect(upload).toContain("Save and choose the file");
  expect(upload).not.toMatch(/Plaid|Connect a bank/);
  expect(byHand("file", [])).not.toContain("Which account is the file from?");
  expect(byHand(null)).toMatch(/^<section hidden=""/);
});

it("says that an account from a bank needs no file", () => {
  const read = { read: true, ended: false };
  const ended = { read: false, ended: true };
  expect(byHand("file", [], read)).toContain("from a connected bank gets its");
  expect(byHand("file", [], read)).not.toContain("archive");
  expect(byHand("file", [], ended)).toContain("archive that account before");
  expect(byHand("file", [], ended)).toContain("upload only newer ones");
  expect(byHand("file", [], ended)).not.toContain("gets its transactions");
  expect(byHand("file", [])).not.toContain("An account from a");
  expect(byHand("type", [], read)).not.toContain("An account from a");
});
