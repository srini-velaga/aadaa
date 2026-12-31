import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { syntheticPinecrestChecking } from "../../components/manual-accounts/manual-accounts.fixtures";
import { AddChoice } from "../../components/accounts/add-choice";
import { AddByHand } from "./add-account";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const choice = (notBank: string | null) =>
  renderToStaticMarkup(<AddChoice notBank={notBank} onPick={vi.fn()} />);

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

it("offers three separate ways, with the bank first", () => {
  const html = choice(null);
  const places = ["Connect a bank", "Upload a file", "Enter by hand"].map(
    (name) => html.indexOf(name),
  );
  expect(places.every((place) => place > 0)).toBe(true);
  expect(places).toEqual(places.toSorted((a, b) => a - b));
  expect(html).not.toContain('aria-disabled="true"');
});

it("says why no bank can be connected yet", () => {
  const html = choice("Not possible until your banks have loaded.");
  expect(html.match(/aria-disabled="true"/g)).toHaveLength(1);
  expect(html).toContain("Not possible until your banks have loaded.");
});

it("keeps the ways apart", () => {
  const typing = byHand("type");
  const upload = byHand("file");
  expect(typing).toContain("Enter by hand");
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
