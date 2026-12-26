import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import PreviewLayout from "./layout";

describe("preview layout", () => {
  afterEach(vi.unstubAllEnvs);

  it("throws a 404 not-found error in a build for Vercel", () => {
    vi.stubEnv("SHOW_PREVIEWS", "");
    let caught: unknown;
    try {
      PreviewLayout({ children: <p>Preview</p> });
    } catch (error) {
      caught = error;
    }
    expect(caught).toBeInstanceOf(Error);
    expect(caught).toMatchObject({ digest: "NEXT_HTTP_ERROR_FALLBACK;404" });
  });

  it("renders children in any other build", () => {
    vi.stubEnv("SHOW_PREVIEWS", "yes");
    const html = renderToStaticMarkup(
      <PreviewLayout>
        <p>Preview</p>
      </PreviewLayout>,
    );
    expect(html).toBe("<p>Preview</p>");
  });
});
