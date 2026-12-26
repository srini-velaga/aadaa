import { afterEach, describe, expect, it, vi } from "vitest";

const pages = import.meta.glob<{ default: () => unknown }>("./*/page.tsx");
const [loadConfig] = Object.values(
  import.meta.glob<{ default: { env: Record<string, string> } }>(
    "../../next.config.mjs",
  ),
);

/** What a build with this value of VERCEL puts in the code. */
async function buildWith(vercel: string | undefined) {
  vi.stubEnv("VERCEL", vercel);
  vi.resetModules();
  const { default: config } = await loadConfig();
  vi.stubEnv("VERCEL", undefined);
  vi.stubEnv("HIDE_PREVIEWS", config.env.HIDE_PREVIEWS);
}

afterEach(vi.unstubAllEnvs);

describe.each(Object.entries(pages))("preview %s", (_, load) => {
  it("is not found in a build on Vercel", async () => {
    await buildWith("1");
    const { default: Page } = await load();
    expect(Page).toThrow(
      expect.objectContaining({ digest: "NEXT_HTTP_ERROR_FALLBACK;404" }),
    );
  });

  it("shows in any other build", async () => {
    await buildWith(undefined);
    const { default: Page } = await load();
    expect(Page()).toBeTruthy();
  });
});

it("finds the preview pages", () => {
  expect(Object.keys(pages).length).toBeGreaterThan(4);
});
