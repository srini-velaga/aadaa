import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import Settings from "../(shell)/settings/page";
import { AuthPanel } from "../components/auth/auth-panel";
import HomePage from "../page";
import PrivacyPage from "./page";

vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ replace: () => {} }),
}));

const LINK = /<a\b[^>]*href="\/privacy"[^>]*>[^<]*privacy policy<\/a>/gi;

const html = renderToStaticMarkup(<PrivacyPage />);
const text = html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ");

it("says when it last changed and how to reach us", () => {
  expect(html).toMatch(
    /Last updated: <time dateTime="20\d\d-\d\d-\d\d">\w+ \d+, 20\d\d<\/time>/,
  );
  // Fails until the owner has chosen the address. Never publish without one.
  expect(html).toMatch(/href="mailto:[^"@\s]+@(?!example\.)[^"@\s]+\.[a-z]+"/);
});

it("names every company that handles data, with its own policy", () => {
  for (const [name, address] of [
    ["Supabase", "https://supabase.com/privacy"],
    ["Google Cloud", "https://cloud.google.com/terms/cloud-privacy-notice"],
    ["Vercel", "https://vercel.com/legal/privacy-notice"],
    ["Resend", "https://resend.com/legal/privacy-policy"],
    ["Plaid", "https://plaid.com/legal/#end-user-privacy-policy"],
  ])
    expect(html).toMatch(
      new RegExp(`<a [^>]*href="${address}"[^>]*>${name}</a>`),
    );
});

it("says how long backups, emails and bank keys stay", () => {
  expect(text).toContain("Nightly backups Up to 7 days");
  expect(text).toContain("Emails we sent you Up to 30 days");
  expect(text).toContain("up to about a week");
});

it("is linked from the homepage, sign-in and Settings", () => {
  for (const page of [
    <HomePage key="home" />,
    <AuthPanel key="sign-in" live state={{ step: "signed_out" }} />,
    <Settings key="settings" />,
  ])
    expect(renderToStaticMarkup(page).match(LINK)).toHaveLength(1);
});

it("is not offered by the preview of sign-in, which stores nothing", () => {
  const preview = <AuthPanel state={{ step: "signed_out" }} />;
  expect(renderToStaticMarkup(preview)).not.toMatch(LINK);
});
