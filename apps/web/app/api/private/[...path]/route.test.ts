import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { GET, POST, PUT } from "./route";

const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>();

beforeEach(() => {
  vi.stubGlobal("fetch", fetch);
  fetch.mockReset();
  vi.stubEnv("API_BASE_URL", "http://api.example.test");
  vi.stubEnv("SUPABASE_ISSUER", "https://synthetic.supabase.co/auth/v1");
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic");
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const bearer = { authorization: "Bearer synthetic.access.token" };

function send(
  handler: typeof GET,
  path: string[],
  init: RequestInit = { headers: bearer },
  query = "",
) {
  const request = new Request(
    `http://web.example.test/api/private/${path.join("/")}${query}`,
    init,
  );
  return handler(request, { params: Promise.resolve({ path }) });
}

it("does not exist on the demo", async () => {
  vi.stubEnv("SUPABASE_ISSUER", undefined);
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", undefined);
  const response = await send(GET, ["v1", "accounts"]);
  expect(response.status).toBe(404);
  expect(fetch).not.toHaveBeenCalled();
});

it("forwards only the token, the body and its type", async () => {
  fetch.mockResolvedValue(
    Response.json(
      { id: "a" },
      { headers: { "set-cookie": "a=b", "cache-control": "public" } },
    ),
  );
  const response = await send(
    PUT,
    ["v1", "transactions", "a", "category"],
    {
      method: "PUT",
      body: '{"category":"dining"}',
      headers: {
        ...bearer,
        "content-type": "application/json",
        cookie: "other=1",
        "x-forwarded-for": "203.0.113.1",
      },
    },
    "?limit=1",
  );
  const [url, init] = fetch.mock.calls[0];
  expect(String(url)).toBe(
    "http://api.example.test/v1/transactions/a/category?limit=1",
  );
  expect(Object.fromEntries(new Headers(init.headers))).toEqual({
    authorization: bearer.authorization,
    "content-type": "application/json",
  });
  expect(init).toMatchObject({
    method: "PUT",
    cache: "no-store",
    redirect: "error",
  });
  expect(Buffer.from(init.body as ArrayBuffer).toString()).toBe(
    '{"category":"dining"}',
  );
  expect(await response.json()).toEqual({ id: "a" });
  expect(response.headers.get("cache-control")).toBe("private, no-store");
  expect(response.headers.get("set-cookie")).toBeNull();
});

it("keeps status codes, including an empty answer", async () => {
  fetch.mockResolvedValue(new Response(null, { status: 204 }));
  expect((await send(GET, ["v1", "accounts"])).status).toBe(204);
  fetch.mockResolvedValue(Response.json({}, { status: 403 }));
  expect((await send(GET, ["v1", "accounts"])).status).toBe(403);
});

it.each([
  [["v1", "accounts"], {}],
  [["v1", "accounts"], { authorization: "Basic abc" }],
])("asks for a token before calling the API", async (path, headers) => {
  const response = await send(GET, path, { headers });
  expect(response.status).toBe(401);
  expect(response.headers.get("cache-control")).toBe("private, no-store");
  expect(fetch).not.toHaveBeenCalled();
});

it.each([
  [["health"]],
  [["v1", "demo", "accounts"]],
  [["v1", "..", "health"]],
  [["v1", ".", "demo", "accounts"]],
  [["v1", "demo/accounts"]],
  [["v1", ""]],
])("refuses paths outside the private API %j", async (path) => {
  expect((await send(GET, path)).status).toBe(404);
  expect(fetch).not.toHaveBeenCalled();
});

it("hides why the API could not be reached", async () => {
  fetch.mockRejectedValue(new Error("connect api.internal"));
  const response = await send(GET, ["v1", "accounts"]);
  expect(response.status).toBe(503);
  expect(await response.text()).not.toContain("internal");
  expect(response.headers.get("cache-control")).toBe("private, no-store");
});

it("waits longer for an export, which can hold a long history", async () => {
  const limit = vi.spyOn(AbortSignal, "timeout");
  fetch.mockImplementation(async () => new Response("zip"));
  await send(POST, ["v1", "me", "export"]);
  await send(POST, ["v1", "transactions", "download"]);
  await send(GET, ["v1", "accounts"]);
  expect(limit.mock.calls).toEqual([[30_000], [30_000], [10_000]]);
});

it("does not end a file that was cut off as if it were complete", async () => {
  const pieces = [new Uint8Array([80, 75])];
  const cut = new ReadableStream({
    pull(controller) {
      const piece = pieces.pop();
      if (piece) controller.enqueue(piece);
      else controller.error(new Error("terminated"));
    },
  });
  fetch.mockResolvedValue(new Response(cut));
  const response = await send(POST, ["v1", "me", "export"]);
  await expect(response.arrayBuffer()).rejects.toThrow("terminated");
});
