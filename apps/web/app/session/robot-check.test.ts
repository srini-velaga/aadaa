import { afterEach, beforeEach, expect, it, vi } from "vitest";

const SITE_KEY = "1x00000000000000000000AA";

type Options = Record<string, (value?: string) => void>;
let place: { isConnected: boolean; className: string };
let script: { onload?: () => void };
let options: Options | undefined;
const remove = vi.fn();

beforeEach(() => {
  vi.resetModules();
  vi.useFakeTimers();
  script = {};
  options = undefined;
  place = Object.assign(
    { isConnected: false, className: "" },
    { remove: vi.fn(), scrollIntoView: vi.fn() },
  );
  vi.stubGlobal("document", {
    documentElement: { dataset: {} },
    head: { append: () => {} },
    createElement: (tag: string) => (tag === "div" ? place : script),
    querySelector: () => ({ append: () => (place.isConnected = true) }),
  });
  vi.stubGlobal("window", {
    turnstile: {
      render: (_: unknown, given: Options) => {
        options = given;
        return "check-1";
      },
      remove,
    },
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  remove.mockReset();
});

async function begin(loaded = true) {
  const { robotCheck } = await import("./robot-check");
  const asked = vi.fn();
  const result = robotCheck(SITE_KEY, asked).catch((error) => String(error));
  if (loaded) script.onload!();
  await vi.advanceTimersByTimeAsync(0);
  return { result, asked };
}

it("returns the token and cleans up", async () => {
  const { result, asked } = await begin();
  options!.callback("token-1");
  expect(await result).toBe("token-1");
  expect(asked).not.toHaveBeenCalled();
  expect(remove).toHaveBeenCalledWith("check-1");
});

it("gives up when nothing answers, but never while a person is asked", async () => {
  const silent = await begin();
  await vi.advanceTimersByTimeAsync(20_000);
  expect(await silent.result).toContain("Too slow");

  const { result, asked } = await begin();
  options!["before-interactive-callback"]();
  await vi.advanceTimersByTimeAsync(60_000);
  expect(asked).toHaveBeenCalledOnce();
  options!.callback("token-2");
  expect(await result).toBe("token-2");
});

it("ends when the person opens another page, also while it loads", async () => {
  for (const loaded of [false, true]) {
    const { result } = await begin(loaded);
    place.isConnected = false;
    await vi.advanceTimersByTimeAsync(500);
    expect(await result).toContain("Page left");
    if (!loaded) expect(options).toBeUndefined();
  }
});
