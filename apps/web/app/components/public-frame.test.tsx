import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { PublicFrame } from "./public-frame";

it("puts its page between the sky and the hills, without the app menu", () => {
  const html = renderToStaticMarkup(
    <PublicFrame title="Sign in">
      <p>Steps</p>
    </PublicFrame>,
  );
  expect(html).toMatch(/^<div class="[^"]*(?<= )bg-mint(?=[ "])/);
  expect(html.indexOf("<p>Steps</p>")).toBeLessThan(
    html.indexOf('class="home-landscape"'),
  );
  expect(html).toMatch(/<h1[^>]*>Sign in<\/h1>/);
  expect(html).not.toContain("<nav");
});
