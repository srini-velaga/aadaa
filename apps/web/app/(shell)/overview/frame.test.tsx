import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import OverviewLayout from "./layout";
import LoadingOverview from "./loading";

it("leaves the landscape to the persistent overview layout", () => {
  const html = renderToStaticMarkup(
    <OverviewLayout>
      <LoadingOverview />
    </OverviewLayout>,
  );
  expect(html.match(/class="landscape"/g)).toHaveLength(1);
  expect(html).toMatch(
    /<svg aria-hidden="true" viewBox="0 0 660 390" class="landscape"/,
  );
  expect(renderToStaticMarkup(<LoadingOverview />)).not.toContain(
    'class="landscape"',
  );
});
