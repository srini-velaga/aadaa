import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createSession } from "./session";

const ISSUER = "https://synthetic.supabase.co/auth/v1";
const ORIGIN = "https://web.example.test";
const EMAIL = "alex.mercer@example.test";
const FACTOR = { id: "factor-1", factor_type: "totp", status: "verified" };

function memory() {
  const items = new Map<string, string>();
  return {
    items,
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => void items.set(key, value),
    removeItem: (key: string) => void items.delete(key),
  };
}

const part = (value: object) =>
  Buffer.from(JSON.stringify(value)).toString("base64url");

function tokens(aal: string, session = "session-1", life = 3600) {
  const exp = Math.floor(Date.now() / 1000) + life;
  return {
    access_token: `${part({ alg: "ES256" })}.${part({ aal, session_id: session, exp })}.c2lnbmF0dXJl`,
    refresh_token: `refresh-${aal}-${session}`,
    token_type: "bearer",
    expires_in: life,
    expires_at: exp,
    user: { id: "user-1", email: EMAIL, factors: [FACTOR] },
  };
}

const fail = (status: number, error_code: string) =>
  Response.json({ error_code, msg: "server detail" }, { status });

type Answer = () => Response | Promise<Response>;
let answers: Record<string, Answer>;
let calls: { path: string; request: Request; body: string }[];

beforeEach(() => {
  calls = [];
  answers = {
    "/auth/v1/otp": () => Response.json({}),
    "/auth/v1/verify": () => Response.json(tokens("aal1")),
    "/auth/v1/user": () => Response.json(tokens("aal1").user),
    "/auth/v1/factors/factor-1/challenge": () =>
      Response.json({ id: "challenge-1", type: "totp", expires_at: 1 }),
    "/auth/v1/factors/factor-1/verify": () => Response.json(tokens("aal2")),
    "/api/private/v1/auth/sign-out": () => new Response(null, { status: 204 }),
    "/api/private/v1/accounts": () => Response.json([]),
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = new Request(input, init);
      const path = new URL(request.url).pathname;
      calls.push({ path, request, body: await request.clone().text() });
      const answer = answers[path];
      if (!answer) throw new TypeError(`Unexpected request to ${path}`);
      const response = await answer();
      request.signal.throwIfAborted();
      return response;
    }),
  );
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const paths = () => calls.map((call) => call.path);

function create(storage: ReturnType<typeof memory>) {
  return createSession(
    { issuer: ISSUER, publishableKey: "sb_publishable_synthetic" },
    { storage, origin: ORIGIN },
  );
}

async function open(storage = memory()) {
  const session = create(storage);
  await vi.waitFor(() => expect(session.getSnapshot().flow).not.toBeNull());
  return { session, storage };
}

async function signedIn() {
  const opened = await open();
  await opened.session.signIn({ email: EMAIL });
  await opened.session.verifyEmail("246810");
  await opened.session.verifyMfa({ code: "135791", method: "authenticator" });
  expect(opened.session.getSnapshot().flow?.step).toBe("authenticated");
  calls = [];
  return opened;
}

it("signs in with an email code and then an authenticator code", async () => {
  const { session, storage } = await open();
  expect(session.getSnapshot().flow).toEqual({ step: "signed_out" });

  await session.signIn({ email: EMAIL });
  expect(JSON.parse(calls[0].body)).toMatchObject({
    email: EMAIL,
    create_user: false,
  });
  expect(calls[0].request.headers.get("apikey")).toBe(
    "sb_publishable_synthetic",
  );
  expect(session.getSnapshot().flow).toMatchObject({
    step: "verification_required",
    email: EMAIL,
  });

  await session.verifyEmail("246810");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "mfa_challenge", email: EMAIL, method: "authenticator" },
    sessionId: null,
  });
  await expect(
    session.call((api, options) => api.GET("/v1/accounts", options)),
  ).rejects.toThrow();
  expect(paths()).not.toContain("/api/private/v1/accounts");

  await session.verifyMfa({ code: "135791", method: "authenticator" });
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "authenticated", user: { email: EMAIL } },
    sessionId: "session-1",
    pendingAction: null,
    error: null,
  });
  expect([...storage.items.keys()]).toEqual(["aadaa-session"]);
});

it("answers the same way when an address has no account", async () => {
  answers["/auth/v1/otp"] = () => fail(422, "otp_disabled");
  const { session } = await open();
  await session.signIn({ email: "nobody@example.test" });
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required", email: "nobody@example.test" },
    error: null,
  });
});

it("keeps the step and offers a retry when the sign-in service fails", async () => {
  answers["/auth/v1/otp"] = () => fail(503, "unexpected_failure");
  const { session } = await open();
  await session.signIn({ email: EMAIL });
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out" },
    pendingAction: null,
    error: { kind: "transient", canRetry: true },
  });
  expect(session.getSnapshot().error?.message).not.toContain("server detail");

  answers["/auth/v1/otp"] = () => Response.json({});
  await session.retry();
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required", email: EMAIL },
    error: null,
  });
});

it("rejects a wrong email code without a pointless retry", async () => {
  answers["/auth/v1/verify"] = () => fail(403, "otp_expired");
  const { session, storage } = await open();
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("000000");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required" },
    error: { kind: "invalid_code", canRetry: false },
  });
  expect(storage.items.size).toBe(0);
});

it("does not spend the email code twice when only the next step failed", async () => {
  answers["/auth/v1/user"] = () => fail(503, "unexpected_failure");
  const { session } = await open();
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required" },
    error: { canRetry: true },
  });
  answers["/auth/v1/user"] = () => Response.json(tokens("aal1").user);
  await session.retry();
  expect(session.getSnapshot().flow?.step).toBe("mfa_challenge");
  expect(paths().filter((path) => path === "/auth/v1/verify")).toHaveLength(1);
});

it("keeps the session at the first level after a wrong authenticator code", async () => {
  answers["/auth/v1/factors/factor-1/verify"] = () =>
    fail(422, "mfa_verification_failed");
  const { session } = await open();
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  await session.verifyMfa({ code: "000000", method: "authenticator" });
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "mfa_challenge", challengeStatus: "invalid" },
    sessionId: null,
    pendingAction: null,
  });
});

const SECRET = "JBSWY3DPEHPK3PXP";
const URI = `otpauth://totp/aadaa:${EMAIL}?secret=${SECRET}&issuer=aadaa`;

/** Keeps factors like Supabase does, for one account. */
function keepFactors(factors: object[] = []) {
  let list = factors as { id: string; status: string }[];
  const add = (body: string) => {
    const id = `new-${list.length + 1}`;
    const { friendly_name } = JSON.parse(body);
    if (
      list.some(
        (f) => "friendly_name" in f && f.friendly_name === friendly_name,
      )
    )
      return fail(422, "mfa_factor_name_conflict");
    list = [
      ...list,
      { ...FACTOR, id, friendly_name, status: "unverified" },
    ] as typeof list;
    answers[`/auth/v1/factors/${id}/challenge`] = () =>
      Response.json({ id: "challenge", type: "totp", expires_at: 1 });
    answers[`/auth/v1/factors/${id}/verify`] = () => {
      if (JSON.parse(calls.at(-1)!.body).code !== "135791")
        return fail(422, "mfa_verification_failed");
      list = list
        .map((f) => (f.id === id ? { ...f, status: "verified" } : f))
        .filter((f) => f.status === "verified");
      return Response.json(tokens("aal2"));
    };
    answers[`/auth/v1/factors/${id}`] = () => {
      list = list.filter((f) => f.id !== id);
      return Response.json({ id });
    };
    return Response.json({
      id,
      type: "totp",
      friendly_name,
      totp: { qr_code: '<svg id="a#b"/>', secret: SECRET, uri: URI },
    });
  };
  answers["/auth/v1/user"] = () =>
    Response.json({ ...tokens("aal1").user, factors: list });
  answers["/auth/v1/factors"] = () => add(calls.at(-1)!.body);
  answers["/auth/v1/factors/factor-1"] = () => {
    list = list.filter((f) => f.id !== "factor-1");
    return Response.json({ id: "factor-1" });
  };
  answers["/auth/v1/logout"] = () => new Response(null, { status: 204 });
  return {
    ids: () => list.map((f) => f.id),
    clear: () => (list = []),
  };
}

async function settingUp() {
  const opened = await open();
  await opened.session.signIn({ email: EMAIL });
  await opened.session.verifyEmail("246810");
  return opened;
}

it("sets up an authenticator during a first sign-in", async () => {
  const factors = keepFactors();
  const { session } = await settingUp();
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "authenticator_setup", email: EMAIL, setup: null },
    sessionId: null,
    error: null,
  });
  // Nothing is created until the person asks for it.
  expect(paths()).not.toContain("/auth/v1/factors");

  await session.startSetup();
  expect(session.getSnapshot().flow).toMatchObject({
    step: "authenticator_setup",
    setup: {
      secret: SECRET,
      uri: URI,
      // An unescaped # would cut the picture off.
      qrCode: `data:image/svg+xml,${encodeURIComponent('<svg id="a#b"/>')}`,
    },
  });
  await expect(
    session.call((api, options) => api.GET("/v1/accounts", options)),
  ).rejects.toThrow();

  await session.confirmSetup("000000");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "authenticator_setup", codeStatus: "invalid" },
    sessionId: null,
  });
  await session.confirmSetup("135791");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "authenticated", user: { email: EMAIL } },
    sessionId: "session-1",
  });
  expect(factors.ids()).toEqual(["new-1"]);
});

it("never offers setup when the account already has an authenticator", async () => {
  keepFactors([FACTOR]);
  const { session } = await settingUp();
  expect(session.getSnapshot().flow?.step).toBe("mfa_challenge");
  await session.startSetup();
  await session.confirmSetup("135791");
  expect(session.getSnapshot().flow?.step).toBe("mfa_challenge");
  expect(paths()).not.toContain("/auth/v1/factors");
});

it("starts setup again after an unfinished one", async () => {
  const factors = keepFactors([
    { ...FACTOR, status: "unverified", friendly_name: "Authenticator 1" },
  ]);
  const { session } = await settingUp();
  await session.startSetup();
  expect(session.getSnapshot().error).toBeNull();
  expect(factors.ids()).toEqual(["new-1"]);
});

it("shows a new code when Supabase dropped the unfinished setup", async () => {
  const factors = keepFactors();
  const { session } = await settingUp();
  await session.startSetup();
  factors.clear();
  await session.confirmSetup("135791");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "authenticator_setup", setup: { secret: SECRET } },
    sessionId: null,
    error: { message: expect.stringContaining("new code") },
  });
});

it("asks for a code when another tab finished the setup first", async () => {
  keepFactors();
  const { session } = await settingUp();
  await session.startSetup();
  keepFactors([FACTOR]);
  await session.confirmSetup("135791");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "mfa_challenge" },
    sessionId: null,
  });
});

it("forgets the setup key on leaving, and never stores or logs it", async () => {
  const written: unknown[] = [];
  for (const level of ["debug", "info", "log", "warn", "error"] as const)
    vi.spyOn(console, level).mockImplementation((...args) => {
      written.push(...args);
    });
  keepFactors();
  const { session, storage } = await settingUp();
  await session.startSetup();
  answers["/auth/v1/factors/new-1/challenge"] = () =>
    fail(503, "unexpected_failure");
  await session.confirmSetup("135791");
  expect(session.getSnapshot().error?.canRetry).toBe(true);
  expect([...storage.items.values()].join()).not.toContain(SECRET);
  for (const { request } of calls) {
    expect(request.cache).toBe("no-store");
    expect(request.url).not.toContain(SECRET);
  }
  await session.back();
  expect(JSON.stringify(session.getSnapshot())).not.toContain(SECRET);
  expect(storage.items.size).toBe(0);
  expect(paths()).toContain("/api/private/v1/auth/sign-out");
  expect(written.map(String).join()).not.toContain(SECRET);
});

it("starts over when the session ends during setup", async () => {
  keepFactors();
  const { session, storage } = await settingUp();
  await session.startSetup();
  answers["/auth/v1/user"] = () => fail(403, "session_not_found");
  await session.confirmSetup("135791");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "session_expired" },
  });
  expect(storage.items.size).toBe(0);
});

it("adds a backup authenticator only after a current code", async () => {
  const factors = keepFactors([FACTOR]);
  const { session } = await signedIn();
  answers["/auth/v1/factors/factor-1/verify"] = () =>
    fail(422, "mfa_verification_failed");
  const refused = await session.authenticators.add("000000");
  expect(refused).toEqual({
    problem: expect.stringContaining("did not match"),
  });
  expect(await session.authenticators.check("000000")).toEqual(refused);
  expect(paths()).not.toContain("/auth/v1/factors");

  answers["/auth/v1/factors/factor-1/verify"] = () =>
    Response.json(tokens("aal2"));
  expect(await session.authenticators.check("135791")).toEqual({ value: true });
  const added = await session.authenticators.add("135791");
  expect(added).toMatchObject({ value: { id: "new-2", secret: SECRET } });
  expect(JSON.stringify(session.getSnapshot())).not.toContain(SECRET);

  expect(await session.authenticators.confirm("new-2", "000000")).toEqual({
    problem: expect.stringContaining("did not match"),
  });
  expect(await session.authenticators.confirm("new-2", "135791")).toEqual({
    value: true,
  });
  expect(await session.authenticators.list()).toMatchObject({
    value: [{ id: "factor-1" }, { id: "new-2" }],
  });
  expect(factors.ids()).toHaveLength(2);
  expect(session.getSnapshot().sessionId).toBe("session-1");
});

it("removes a lost authenticator with a code from the one that stays", async () => {
  const factors = keepFactors([FACTOR]);
  const { session } = await signedIn();
  const alone = await session.authenticators.remove("factor-1", "135791");
  expect(alone).toEqual({ problem: expect.stringContaining("another") });
  expect(factors.ids()).toEqual(["factor-1"]);

  await session.authenticators.add("135791");
  await session.authenticators.confirm("new-2", "135791");
  calls = [];
  const wrong = await session.authenticators.remove("factor-1", "000000");
  expect(wrong).toEqual({ problem: expect.stringContaining("keeping") });
  expect(paths()).not.toContain("/auth/v1/factors/factor-1/verify");
  expect(factors.ids()).toHaveLength(2);

  // The lost device is signed out first. If that fails, nothing is removed, so
  // the page still offers to try again.
  for (const [status, reason] of [
    [503, "unexpected_failure"],
    [403, "bad_jwt"],
  ] as const) {
    answers["/auth/v1/logout"] = () => fail(status, reason);
    expect(await session.authenticators.remove("factor-1", "135791")).toEqual({
      problem: expect.stringContaining("nothing was removed"),
    });
    expect(factors.ids()).toHaveLength(2);
  }
  answers["/auth/v1/logout"] = () => new Response(null, { status: 204 });
  expect(await session.authenticators.remove("factor-1", "135791")).toEqual({
    value: true,
  });
  expect(factors.ids()).toEqual(["new-2"]);
  const logout = calls.find(({ path }) => path === "/auth/v1/logout");
  expect(new URL(logout!.request.url).search).toBe("?scope=others");
  expect(session.getSnapshot().sessionId).toBe("session-1");
});

it("can finish a removal whose answer was lost", async () => {
  const factors = keepFactors([FACTOR]);
  const { session } = await signedIn();
  await session.authenticators.add("135791");
  await session.authenticators.confirm("new-2", "135791");
  const remove = answers["/auth/v1/factors/factor-1"];
  answers["/auth/v1/factors/factor-1"] = async () => {
    await remove();
    return fail(503, "unexpected_failure");
  };
  calls = [];
  expect(
    await session.authenticators.remove("factor-1", "135791"),
  ).toHaveProperty("problem");
  expect(paths()).toContain("/auth/v1/logout");
  expect(await session.authenticators.remove("factor-1", "135791")).toEqual({
    value: true,
  });
  expect(factors.ids()).toEqual(["new-2"]);
});

it("drops a cancelled backup, but never a confirmed one", async () => {
  const factors = keepFactors([FACTOR]);
  const { session } = await signedIn();
  await session.authenticators.add("135791");
  expect(await session.authenticators.list()).toMatchObject({
    value: [{ id: "factor-1" }],
  });
  const drop = answers["/auth/v1/factors/new-2"];
  answers["/auth/v1/factors/new-2"] = () => fail(503, "unexpected_failure");
  expect(await session.authenticators.cancel("new-2")).toEqual({
    problem: expect.stringContaining("still works"),
  });
  answers["/auth/v1/factors/new-2"] = drop;
  expect(await session.authenticators.cancel("new-2")).toEqual({ value: true });
  expect(factors.ids()).toEqual(["factor-1"]);
  await session.authenticators.cancel("factor-1");
  expect(factors.ids()).toEqual(["factor-1"]);
});

it("keeps a backup that is accepted while the person leaves the page", async () => {
  const factors = keepFactors([FACTOR]);
  const { session } = await signedIn();
  await session.authenticators.add("135791");
  const verify = answers["/auth/v1/factors/new-2/verify"];
  let release = () => {};
  answers["/auth/v1/factors/new-2/verify"] = async () => {
    await new Promise<void>((resolve) => (release = resolve));
    // The delay must not change which request the answer reads.
    calls.push(calls.find(({ path }) => path.endsWith("new-2/verify"))!);
    return verify();
  };
  const confirming = session.authenticators.confirm("new-2", "135791");
  await vi.waitFor(() =>
    expect(paths()).toContain("/auth/v1/factors/new-2/verify"),
  );
  const cancelling = session.authenticators.cancel("new-2");
  // Long enough for an unordered cancel to have looked at the factors.
  await new Promise((resolve) => setTimeout(resolve, 50));
  release();
  expect(await confirming).toEqual({ value: true });
  await cancelling;
  expect(factors.ids()).toEqual(["factor-1", "new-2"]);
});

it("never confirms an unfinished authenticator during a normal sign-in", async () => {
  keepFactors([{ ...FACTOR, id: "planted", status: "unverified" }, FACTOR]);
  const { session } = await settingUp();
  await session.verifyMfa({ code: "135791", method: "authenticator" });
  expect(session.getSnapshot().flow?.step).toBe("authenticated");
  expect(paths().join()).not.toContain("planted");
});

it("hides the setup key when the person leaves the page", async () => {
  keepFactors();
  const { session } = await settingUp();
  await session.startSetup();
  session.hideSetup();
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "authenticator_setup", setup: null },
  });

  // Leaving while the code is being checked must not bring it back, and an
  // accepted code still counts.
  await session.startSetup();
  const confirming = session.confirmSetup("135791");
  session.hideSetup();
  await confirming;
  expect(JSON.stringify(session.getSnapshot())).not.toContain(SECRET);
  await session.startSetup();
  expect(session.getSnapshot().flow?.step).toBe("authenticated");
});

it("clears a setup key from an old page that the browser brings back", async () => {
  const page = new EventTarget();
  vi.stubGlobal("window", page);
  keepFactors();
  const { session, storage } = await settingUp();
  await session.startSetup();
  page.dispatchEvent(new Event("pageshow"));
  expect(session.getSnapshot().flow?.step).toBe("authenticator_setup");
  storage.items.clear();
  page.dispatchEvent(new Event("pageshow"));
  expect(JSON.stringify(session.getSnapshot())).not.toContain(SECRET);
});

it("tells a limit apart from a wrong code", async () => {
  keepFactors([FACTOR]);
  const { session } = await signedIn();
  answers["/auth/v1/factors/factor-1/verify"] = () =>
    fail(429, "over_request_rate_limit");
  expect(await session.authenticators.add("135791")).toEqual({
    problem: expect.stringContaining("Too many attempts"),
  });
});

it("drops a new setup key that arrives after signing out", async () => {
  keepFactors([FACTOR]);
  const { session } = await signedIn();
  const enroll = answers["/auth/v1/factors"];
  let release = () => {};
  answers["/auth/v1/factors"] = async () => {
    const response = await enroll();
    await new Promise<void>((resolve) => (release = resolve));
    return response;
  };
  const adding = session.authenticators.add("135791");
  await vi.waitFor(() => expect(paths()).toContain("/auth/v1/factors"));
  await session.signOut();
  release();
  expect(await adding).toEqual({ problem: expect.any(String) });
});

it("changes no authenticator once the session has ended", async () => {
  keepFactors([FACTOR]);
  const { session } = await signedIn();
  await session.signOut();
  calls = [];
  for (const attempt of [
    session.authenticators.list(),
    session.authenticators.add("135791"),
    session.authenticators.confirm("factor-1", "135791"),
    session.authenticators.remove("factor-1", "135791"),
  ])
    expect(await attempt).toHaveProperty("problem");
  expect(calls).toEqual([]);
});

it("sends the API only the access token, never the refresh token", async () => {
  const { session } = await signedIn();
  const { response } = await session.call((api, options) =>
    api.GET("/v1/accounts", options),
  );
  expect(response.status).toBe(200);
  const [{ request, body }] = calls;
  expect(request.url).toBe(ORIGIN + "/api/private/v1/accounts");
  expect(request.headers.get("authorization")).toBe(
    "Bearer " + tokens("aal2").access_token,
  );
  expect(request.cache).toBe("no-store");
  expect([...request.headers].join() + request.url + body).not.toContain(
    "refresh-",
  );
});

it("restores a session after a reload and resumes an unfinished one", async () => {
  const { storage } = await signedIn();
  const reloaded = await open(storage);
  expect(reloaded.session.getSnapshot()).toMatchObject({
    flow: { step: "authenticated" },
    sessionId: "session-1",
  });

  const half = memory();
  half.setItem("aadaa-session", JSON.stringify(tokens("aal1")));
  const resumed = await open(half);
  expect(resumed.session.getSnapshot()).toMatchObject({
    flow: { step: "mfa_challenge", email: EMAIL },
    sessionId: null,
  });
});

it("says a stored session expired when it can no longer be refreshed", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  answers["/auth/v1/token"] = () => fail(400, "refresh_token_not_found");
  const storage = memory();
  storage.setItem(
    "aadaa-session",
    JSON.stringify(tokens("aal2", "session-1", -10)),
  );
  const { session } = await open(storage);
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "session_expired" },
    sessionId: null,
  });
  expect(storage.items.size).toBe(0);
});

it("starts over when the session ends during the MFA step", async () => {
  const { session, storage } = await open();
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  answers["/auth/v1/user"] = () => fail(403, "session_not_found");
  await session.verifyMfa({ code: "135791", method: "authenticator" });
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "session_expired" },
    pendingAction: null,
  });
  expect(storage.items.size).toBe(0);
});

it("never continues an older session after a new sign-in", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  answers["/auth/v1/token"] = () => fail(503, "unexpected_failure");
  const storage = memory();
  storage.setItem(
    "aadaa-session",
    JSON.stringify(tokens("aal2", "older-session", -10)),
  );
  // The library keeps trying to refresh for half a minute.
  vi.useFakeTimers();
  const session = create(storage);
  await vi.advanceTimersByTimeAsync(40_000);
  vi.useRealTimers();
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out" },
    error: { canRetry: true },
  });
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  expect(session.getSnapshot().flow?.step).toBe("mfa_challenge");
  expect(storage.items.get("aadaa-session")).not.toContain("older-session");
});

it("ends the unfinished session when leaving the MFA step", async () => {
  const { session, storage } = await open();
  await session.signIn({ email: EMAIL });
  await session.back();
  expect(paths()).not.toContain("/api/private/v1/auth/sign-out");
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  await session.back();
  expect(session.getSnapshot().flow).toMatchObject({ step: "signed_out" });
  expect(storage.items.size).toBe(0);
  expect(paths()).toContain("/api/private/v1/auth/sign-out");
});

it("clears private state before the server confirms the sign-out", async () => {
  const { session, storage } = await signedIn();
  let confirm: (response: Response) => void = () => {};
  answers["/api/private/v1/auth/sign-out"] = () =>
    new Promise((resolve) => (confirm = resolve));
  const done = session.signOut();
  expect(storage.items.size).toBe(0);
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "user_signed_out" },
    sessionId: null,
    pendingAction: "signing_out",
  });
  await vi.waitFor(() => expect(calls).toHaveLength(1));
  confirm(new Response(null, { status: 204 }));
  await done;
  expect(session.getSnapshot()).toMatchObject({
    pendingAction: null,
    error: null,
  });
});

it("says so when the server did not confirm the sign-out, and can retry", async () => {
  const { session, storage } = await signedIn();
  answers["/api/private/v1/auth/sign-out"] = () =>
    Response.json({}, { status: 503 });
  await session.signOut();
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out" },
    sessionId: null,
    error: { canRetry: true, message: expect.stringContaining("not confirm") },
  });
  expect(storage.items.size).toBe(0);

  answers["/api/private/v1/auth/sign-out"] = () =>
    new Response(null, { status: 204 });
  await session.retry();
  expect(session.getSnapshot().error).toBeNull();
  const sent = calls.map(({ request }) => request.headers.get("authorization"));
  expect(sent).toEqual(Array(2).fill("Bearer " + tokens("aal2").access_token));
});

it("renews an expired token to finish a sign-out that failed at first", async () => {
  const { session, storage } = await signedIn();
  answers["/api/private/v1/auth/sign-out"] = () =>
    Response.json({}, { status: 503 });
  await session.signOut();
  expect(session.getSnapshot().error?.canRetry).toBe(true);

  // By now the access token has expired, so the API refuses it.
  const renewed = tokens("aal2", "session-1", 7200);
  answers["/auth/v1/token"] = () => Response.json(renewed);
  answers["/api/private/v1/auth/sign-out"] = () => {
    const sent = calls.at(-1)?.request.headers.get("authorization");
    const status = sent === "Bearer " + renewed.access_token ? 204 : 401;
    return new Response(null, { status });
  };
  calls = [];
  await session.retry();
  expect(paths()).toEqual([
    "/api/private/v1/auth/sign-out",
    "/auth/v1/token",
    "/api/private/v1/auth/sign-out",
  ]);
  expect(session.getSnapshot().error).toBeNull();
  expect(storage.items.size).toBe(0);
});

it("believes a rejected sign-out only when Supabase says the session is gone", async () => {
  const { session } = await signedIn();
  answers["/api/private/v1/auth/sign-out"] = () =>
    Response.json({}, { status: 401 });
  const unconfirmed = {
    canRetry: true,
    message: expect.stringContaining("not confirm"),
  };
  answers["/auth/v1/token"] = () => fail(429, "over_request_rate_limit");
  await session.signOut();
  expect(session.getSnapshot().error).toMatchObject(unconfirmed);
  answers["/auth/v1/token"] = () => Response.json(tokens("aal2"));
  await session.retry();
  expect(session.getSnapshot().error).toMatchObject(unconfirmed);
  answers["/auth/v1/token"] = () => fail(400, "refresh_token_not_found");
  await session.retry();
  expect(session.getSnapshot()).toMatchObject({
    error: null,
    statusMessage: expect.stringContaining("already ended"),
  });
});

it("never stores an answer that arrives after signing out", async () => {
  const { session, storage } = await open();
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  let answer: (response: Response) => void = () => {};
  answers["/auth/v1/factors/factor-1/verify"] = () =>
    new Promise((resolve) => (answer = resolve));
  const verifying = session.verifyMfa({
    code: "135791",
    method: "authenticator",
  });
  await vi.waitFor(() =>
    expect(paths()).toContain("/auth/v1/factors/factor-1/verify"),
  );
  await session.signOut();
  await session.signIn({ email: "sam.rivera@example.test" });
  answer(Response.json(tokens("aal2")));
  await verifying;
  await new Promise((resolve) => setTimeout(resolve, 20));
  expect(storage.items.size).toBe(0);
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required", email: "sam.rivera@example.test" },
    error: null,
  });

  answers["/auth/v1/verify"] = () => fail(403, "otp_expired");
  await session.verifyEmail("000000");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required" },
    error: { kind: "invalid_code" },
  });
});

it("checks the email code even if a session appeared in storage", async () => {
  const { session, storage } = await open();
  await session.signIn({ email: "sam.rivera@example.test" });
  storage.setItem("aadaa-session", JSON.stringify(tokens("aal2")));
  answers["/auth/v1/verify"] = () => fail(403, "otp_expired");
  await session.verifyEmail("000000");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required" },
    sessionId: null,
  });
});

it("does not use up an accepted email code when the next step fails", async () => {
  const { session } = await open();
  await session.signIn({ email: EMAIL });
  answers["/auth/v1/user"] = () => fail(503, "unexpected_failure");
  await session.verifyEmail("246810");
  expect(session.getSnapshot().error?.canRetry).toBe(true);
  // Supabase would refuse the same code now, so Continue must not send it again.
  answers["/auth/v1/user"] = () => Response.json(tokens("aal1").user);
  answers["/auth/v1/verify"] = () => fail(403, "otp_expired");
  await session.verifyEmail("246810");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "mfa_challenge" },
    error: null,
  });
});

it("says the session ended when a reload finds it gone during MFA", async () => {
  answers["/auth/v1/user"] = () => fail(403, "session_not_found");
  const storage = memory();
  storage.setItem("aadaa-session", JSON.stringify(tokens("aal1")));
  const { session } = await open(storage);
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "session_expired" },
    error: null,
  });
});

it("clears an old page that the browser brings back", async () => {
  const page = new EventTarget();
  vi.stubGlobal("window", page);
  const { session, storage } = await signedIn();
  page.dispatchEvent(new Event("pageshow"));
  expect(session.getSnapshot().sessionId).toBe("session-1");
  storage.items.clear();
  page.dispatchEvent(new Event("pageshow"));
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out" },
    sessionId: null,
  });
});

it("ends the session when the API rejects it", async () => {
  const { session, storage } = await signedIn();
  answers["/api/private/v1/accounts"] = () =>
    Response.json({}, { status: 401 });
  await expect(
    session.call((api, options) => api.GET("/v1/accounts", options)),
  ).rejects.toThrow();
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "session_expired" },
    sessionId: null,
  });
  expect(storage.items.size).toBe(0);
  // The API also refuses people it does not know, whose session is still open.
  await vi.waitFor(() =>
    expect(paths()).toContain("/api/private/v1/auth/sign-out"),
  );
});

it("drops an answer that arrives after the session changed", async () => {
  const { session } = await signedIn();
  let answer: (response: Response) => void = () => {};
  answers["/api/private/v1/accounts"] = () =>
    new Promise((resolve) => (answer = resolve));
  const pending = session.call((api, options) =>
    api.GET("/v1/accounts", options),
  );
  const outcome = expect(pending).rejects.toThrow();
  await vi.waitFor(() => expect(calls).toHaveLength(1));
  await session.signOut();
  answer(Response.json([{ name: "Private" }]));
  await outcome;
});

it("never writes tokens or codes to the console", async () => {
  const written: unknown[] = [];
  for (const level of ["debug", "info", "log", "warn", "error"] as const)
    vi.spyOn(console, level).mockImplementation((...args) => {
      written.push(...args);
    });
  const { session } = await signedIn();
  answers["/api/private/v1/auth/sign-out"] = () =>
    Response.json({}, { status: 503 });
  await session.signOut();
  expect(written.map(String).join()).not.toMatch(
    /refresh-|eyJ|246810|135791|c2lnbmF0dXJl/,
  );
});
