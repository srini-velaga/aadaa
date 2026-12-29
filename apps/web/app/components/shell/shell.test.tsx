import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ShellLayout from "../../(shell)/layout";
import Settings from "../../(shell)/settings/page";
import Transactions from "../../(shell)/transactions/(list)/page";

const route = vi.hoisted(() => ({ pathname: "/overview" }));
vi.mock("next/navigation", () => ({ usePathname: () => route.pathname }));

const ROUTES = [
  ["/overview", "Overview"],
  ["/trends", "Trends"],
  ["/transactions", "Transactions"],
];

function renderShell(pathname: string) {
  route.pathname = pathname;
  return renderToStaticMarkup(
    <ShellLayout>
      <p>Page content</p>
    </ShellLayout>,
  );
}

function links(html: string) {
  return [...html.matchAll(/<a\b([^>]*)>(.*?)<\/a>/g)].map(
    ([, attributes, content]) => ({
      href: /href="([^"]*)"/.exec(attributes)?.[1],
      current: /aria-current="([^"]*)"/.exec(attributes)?.[1],
      label: content.replace(/<[^>]*>/g, ""),
    }),
  );
}

beforeEach(() => {
  route.pathname = "/overview";
});

describe("app shell", () => {
  it("puts a skip link to main first, then the homepage, the three routes and the page", () => {
    const html = renderShell("/overview");
    const [skip, home, ...rest] = links(html);
    expect(skip).toMatchObject({
      href: "#main-content",
      label: "Skip to main content",
    });
    expect(home.href).toBe("/");
    expect(html).toMatch(
      /<a [^>]*href="\/"[^>]*><svg role="img" aria-label="aadaa"/,
    );
    expect(rest.map(({ href, label }) => [href, label])).toEqual([
      ...ROUTES,
      [expect.stringContaining("github.com"), "How it was built"],
    ]);
    expect(html.match(/<nav\b/g)).toHaveLength(1);
    expect(html).toContain('<nav aria-label="Main"');
    expect(html).toMatch(
      /<main id="main-content" tabindex="-1".*<p>Page content<\/p>/,
    );
  });

  it.each(ROUTES)("marks only %s as the current page", (href) => {
    const current = links(renderShell(href)).filter((link) => link.current);
    expect(current).toMatchObject([{ href, current: "page" }]);
  });

  it("marks the parent section on a nested route without claiming the page", () => {
    const current = links(renderShell("/transactions/import")).filter(
      (link) => link.current,
    );
    expect(current).toMatchObject([{ href: "/transactions", current: "true" }]);
  });

  it.each(["/accounts", "/investments", "/settings"])(
    "marks nothing on %s, which left the menu",
    (pathname) => {
      expect(links(renderShell(pathname)).filter((l) => l.current)).toEqual([]);
      expect(renderShell(pathname)).toContain('aria-label="Profile"');
    },
  );

  it("marks nothing for a route that only shares a prefix", () => {
    expect(
      links(renderShell("/trends-archive")).filter((link) => link.current),
    ).toEqual([]);
  });
});

describe("pages without data", () => {
  it.each([["Transactions", Transactions]])(
    "%s says so without inventing numbers",
    (title, Page) => {
      const html = renderToStaticMarkup(<Page />);
      const text = html
        .replace(/<script\b[^>]*>[\s\S]*?<\/script>/g, " ")
        .replace(/<[^>]*>/g, " ");
      expect(html.match(/<h1\b/g)).toHaveLength(1);
      expect(html).toMatch(new RegExp(`<h1[^>]*>${title}</h1>`));
      expect(text).toMatch(/Loading transactions/);
      expect(text).not.toMatch(/[\d$€£%]/);
    },
  );
});

describe("settings page", () => {
  it("offers only the appearance, privacy and the connection check in the demo", () => {
    const html = renderToStaticMarkup(<Settings />);
    expect(
      [...html.matchAll(/<h2[^>]*>([^<]*)<\/h2>/g)].map((m) => m[1]),
    ).toEqual(["Appearance", "Privacy", "Connection"]);
  });

  it("renders the Connection heading and a Check API button", () => {
    const html = renderToStaticMarkup(<Settings />);
    expect(html).toMatch(/<h2[^>]*>Connection<\/h2>/);
    expect(html).toMatch(
      /<button\b[^>]*>(?:(?!<\/button>)[\s\S])*Check API<\/button>/,
    );
  });
});
