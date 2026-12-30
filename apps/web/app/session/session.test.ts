import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PageLeft, robotCheck } from "./robot-check";
import { createSession } from "./session";
import { ACTIVITY_KEY, IDLE_LIMIT_MS, LOADING, SESSION_KEY } from "./snapshot";

vi.mock("./robot-check", async (original) => ({
  ...(await original<typeof import("./robot-check")>()),
  robotCheck: vi.fn(),
}));

const ISSUER = "https://synthetic.supabase.co/auth/v1";
const ORIGIN = "https://web.example.test";
const EMAIL = "alex.mercer@example.test";
const FACTOR = {
  id: "factor-1",
  factor_type: "totp",
  status: "verified",
  created_at: "2026-12-04T12:00:00Z",
};

function memory() {
  const items = new Map<string, string>();
  return {
    items,
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => void items.set(key, value),
    removeItem: (key: string) => void items.delete(key),
  };
}

/** What one tab of a browser can store: for itself, and for every tab. */
function storages(shared = memory()) {
  return { own: memory(), shared };
}

type Storages = ReturnType<typeof storages>;

const kept = ({ own, shared }: Storages) => [
  ...own.items.values(),
  ...shared.items.values(),
];

/** As a finished sign-in leaves it, last used some time ago. */
function finished(session: object, ago = 0) {
  const stored = storages();
  stored.shared.setItem(SESSION_KEY, JSON.stringify(session));
  stored.shared.setItem(ACTIVITY_KEY, String(Date.now() - ago));
  return stored;
}

/** As a sign-in that stopped after the email code leaves it in its own tab. */
function unfinished(ago = 0, session = "session-1") {
  const stored = storages();
  stored.own.setItem(SESSION_KEY, JSON.stringify(tokens("aal1", session)));
  stored.own.setItem(ACTIVITY_KEY, String(Date.now() - ago));
  return stored;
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

// A tab's timer runs until the tab closes, so each test has to stop its own.
const timers = new Set<ReturnType<typeof setInterval>>();
const startTimer = globalThis.setInterval;
globalThis.setInterval = ((...args: Parameters<typeof setInterval>) => {
  const timer = startTimer(...args);
  timers.add(timer);
  return timer;
}) as typeof setInterval;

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
  for (const timer of timers) clearInterval(timer);
  timers.clear();
  vi.restoreAllMocks();
  vi.mocked(robotCheck).mockReset();
  vi.unstubAllGlobals();
});

const paths = () => calls.map((call) => call.path);

function create(storage: Storages, turnstileSiteKey?: string) {
  return createSession(
    {
      issuer: ISSUER,
      publishableKey: "sb_publishable_synthetic",
      turnstileSiteKey,
    },
    { ...storage, origin: ORIGIN },
  );
}

async function open(storage = storages()) {
  const session = create(storage);
  await vi.waitFor(() => expect(session.getSnapshot().flow).not.toBeNull());
  return { session, storage };
}

async function signedIn() {
  const opened = await open();
  await opened.session.signIn({ email: EMAIL });
  await opened.session.verifyEmail("246810");
  await opened.session.verifyMfa("135791");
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
    flow: { step: "mfa_challenge", email: EMAIL },
    sessionId: null,
  });
  await expect(
    session.call((api, options) => api.GET("/v1/accounts", options)),
  ).rejects.toThrow();
  expect(paths()).not.toContain("/api/private/v1/accounts");

  await session.verifyMfa("135791");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "authenticated", user: { email: EMAIL } },
    sessionId: "session-1",
    pendingAction: null,
    error: null,
  });
  expect(storage.own.items.size).toBe(0);
  expect([...storage.shared.items.keys()]).toEqual([ACTIVITY_KEY, SESSION_KEY]);
});

it.each([
  ["has no account", 422, "otp_disabled"],
  ["was just sent a code", 429, "over_email_send_rate_limit"],
])("answers the same way when an address %s", async (_, status, code) => {
  answers["/auth/v1/otp"] = () => fail(status, code);
  const { session } = await open();
  await session.signIn({ email: "nobody@example.test" });
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required", email: "nobody@example.test" },
    error: null,
  });
});

it("proves with each request for a code that a person sends it", async () => {
  const SITE_KEY = "1x00000000000000000000AA";
  const check = vi.mocked(robotCheck);
  const session = create(storages(), SITE_KEY);
  await vi.waitFor(() => expect(session.getSnapshot().flow).not.toBeNull());

  check.mockRejectedValueOnce(new Error("Not loaded"));
  await session.signIn({ email: EMAIL });
  expect(calls).toEqual([]);
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out" },
    error: { canRetry: true, message: expect.stringMatching(/not a robot/) },
  });

  const asked: (string | null)[] = [];
  check.mockImplementationOnce(async (_, onAsked) => {
    onAsked();
    asked.push(session.getSnapshot().statusMessage);
    return "token-1";
  });
  await session.retry();
  expect(asked[0]).toMatch(/not a robot/);
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required" },
    statusMessage: null,
  });
  check.mockResolvedValueOnce("token-2");
  await session.resendCode();
  expect(check).toHaveBeenLastCalledWith(SITE_KEY, expect.any(Function));
  expect(
    calls.map((c) => JSON.parse(c.body).gotrue_meta_security.captcha_token),
  ).toEqual(["token-1", "token-2"]);
  await session.verifyEmail("246810");
  expect(check).toHaveBeenCalledTimes(3);
});

it("proves it before a passkey is asked for too", async () => {
  const get = device();
  const check = vi.mocked(robotCheck);
  const session = create(storages(), "1x00000000000000000000AA");
  await vi.waitFor(() => expect(session.getSnapshot().flow).not.toBeNull());

  check.mockRejectedValueOnce(new Error("Not loaded"));
  await session.usePasskey();
  expect(calls).toEqual([]);
  expect(get).not.toHaveBeenCalled();
  expect(session.getSnapshot().error?.message).toMatch(/not a robot/);

  check.mockResolvedValueOnce("token-1");
  await session.retry();
  expect(JSON.parse(calls[0].body).gotrue_meta_security).toEqual({
    captcha_token: "token-1",
  });
  expect(session.getSnapshot().flow?.step).toBe("authenticated");
});

it("reports nothing when the person opens another page during it", async () => {
  vi.mocked(robotCheck).mockRejectedValueOnce(new PageLeft());
  const session = create(storages(), "1x00000000000000000000AA");
  await vi.waitFor(() => expect(session.getSnapshot().flow).not.toBeNull());
  await session.signIn({ email: EMAIL });
  expect(calls).toEqual([]);
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out" },
    pendingAction: null,
    error: null,
  });
});

it("asks for a reload in a tab from before the robot check", async () => {
  answers["/auth/v1/otp"] = () => fail(400, "captcha_failed");
  const { session } = await open();
  await session.signIn({ email: EMAIL });
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out" },
    error: { canRetry: false, message: expect.stringMatching(/Reload/) },
  });
});

it("asks nothing about robots where that is not set up", async () => {
  const { session } = await open();
  await session.signIn({ email: EMAIL });
  expect(robotCheck).not.toHaveBeenCalled();
  device();
  await session.usePasskey();
  expect(robotCheck).not.toHaveBeenCalled();
  expect(calls.map((call) => call.body).join()).not.toContain("captcha_token");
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

it("asks for a refused email code again, and for a new one once it is too old", async () => {
  answers["/auth/v1/verify"] = () => fail(403, "otp_expired");
  const { session, storage } = await open();
  await session.signIn({ email: EMAIL });
  const status = async () => {
    await session.verifyEmail("000000");
    const { flow, error } = session.getSnapshot();
    expect(error).toBeNull();
    return flow?.step === "verification_required" && flow.codeStatus;
  };
  expect(await status()).toBe("invalid");
  const asked = Date.now();
  const now = vi.spyOn(Date, "now");
  now.mockReturnValue(asked + 9 * 60_000);
  expect(await status()).toBe("invalid");
  now.mockReturnValue(asked + 11 * 60_000);
  expect(await status()).toBe("expired");
  // The next one has its own ten minutes.
  await session.resendCode();
  expect(session.getSnapshot().flow).toMatchObject({
    codeStatus: "active",
    resendCount: 1,
  });
  expect(await status()).toBe("invalid");
  now.mockRestore();
  expect(kept(storage)).toEqual([]);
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
  await session.verifyMfa("000000");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "mfa_challenge", codeStatus: "invalid" },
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
  expect(kept(storage).join()).not.toContain(SECRET);
  for (const { request } of calls) {
    expect(request.cache).toBe("no-store");
    expect(request.url).not.toContain(SECRET);
  }
  await session.back();
  expect(JSON.stringify(session.getSnapshot())).not.toContain(SECRET);
  expect(kept(storage)).toEqual([]);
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
  expect(kept(storage)).toEqual([]);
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
  await session.verifyMfa("135791");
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
  storage.own.items.clear();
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
  const { session, storage } = await signedIn();
  const { access_token } = JSON.parse(storage.shared.getItem(SESSION_KEY)!);
  const { response } = await session.call((api, options) =>
    api.GET("/v1/accounts", options),
  );
  expect(response.status).toBe(200);
  const [{ request, body }] = calls;
  expect(request.url).toBe(ORIGIN + "/api/private/v1/accounts");
  expect(request.headers.get("authorization")).toBe("Bearer " + access_token);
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

  const half = unfinished();
  const resumed = await open(half);
  expect(resumed.session.getSnapshot()).toMatchObject({
    flow: { step: "mfa_challenge", email: EMAIL },
    sessionId: null,
  });
});

it("says a stored session expired when it can no longer be refreshed", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  answers["/auth/v1/token"] = () => fail(400, "refresh_token_not_found");
  const storage = finished(tokens("aal2", "session-1", -10));
  const { session } = await open(storage);
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "session_expired" },
    sessionId: null,
  });
  expect(kept(storage)).toEqual([]);
});

it("starts over when the session ends during the MFA step", async () => {
  const { session, storage } = await open();
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  answers["/auth/v1/user"] = () => fail(403, "session_not_found");
  await session.verifyMfa("135791");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "session_expired" },
    pendingAction: null,
  });
  expect(kept(storage)).toEqual([]);
});

it("never continues an older session after a new sign-in", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  answers["/auth/v1/token"] = () => fail(503, "unexpected_failure");
  const storage = finished(tokens("aal2", "older-session", -10));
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
  expect(kept(storage).join()).not.toContain("refresh-aal2-older-session");
});

it("ends the unfinished session when leaving the MFA step", async () => {
  const { session, storage } = await open();
  await session.signIn({ email: EMAIL });
  await session.back();
  expect(paths()).not.toContain("/api/private/v1/auth/sign-out");
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  await session.back();
  // Nobody asked to sign out, so nothing says that they did.
  expect(session.getSnapshot().flow).toEqual({ step: "signed_out" });
  expect(kept(storage)).toEqual([]);
  expect(paths()).toContain("/api/private/v1/auth/sign-out");
});

it("clears private state before the server confirms the sign-out", async () => {
  const { session, storage } = await signedIn();
  let confirm: (response: Response) => void = () => {};
  answers["/api/private/v1/auth/sign-out"] = () =>
    new Promise((resolve) => (confirm = resolve));
  const done = session.signOut();
  expect(kept(storage)).toEqual([]);
  expect(session.getSnapshot()).toEqual({
    ...LOADING,
    flow: { step: "signed_out" },
    pendingAction: "signing_out",
  });
  await vi.waitFor(() => expect(calls).toHaveLength(1));
  confirm(new Response(null, { status: 204 }));
  await done;
  expect(session.getSnapshot()).toEqual({
    ...LOADING,
    flow: { step: "signed_out", reason: "user_signed_out" },
  });
  // It is said once, on the page that they came to.
  session.forgetSignOut();
  expect(session.getSnapshot().flow).toEqual({ step: "signed_out" });
});

it("says so when the server did not confirm the sign-out, and can retry", async () => {
  const { session, storage } = await signedIn();
  const { access_token } = JSON.parse(storage.shared.getItem(SESSION_KEY)!);
  answers["/api/private/v1/auth/sign-out"] = () =>
    Response.json({}, { status: 503 });
  await session.signOut();
  expect(session.getSnapshot()).toEqual({
    ...LOADING,
    flow: { step: "signed_out" },
    error: {
      kind: "transient",
      canRetry: true,
      message: expect.stringContaining("not confirm"),
      during: "signing_out",
    },
  });
  expect(kept(storage)).toEqual([]);

  answers["/api/private/v1/auth/sign-out"] = () =>
    new Response(null, { status: 204 });
  await session.retry();
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "user_signed_out" },
    error: null,
  });
  const sent = calls.map(({ request }) => request.headers.get("authorization"));
  expect(sent).toEqual(Array(2).fill("Bearer " + access_token));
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
  expect(kept(storage)).toEqual([]);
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
    flow: { step: "signed_out", reason: "user_signed_out" },
    error: null,
  });
});

it("never stores an answer that arrives after signing out", async () => {
  const { session, storage } = await open();
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  let answer: (response: Response) => void = () => {};
  answers["/auth/v1/factors/factor-1/verify"] = () =>
    new Promise((resolve) => (answer = resolve));
  const verifying = session.verifyMfa("135791");
  await vi.waitFor(() =>
    expect(paths()).toContain("/auth/v1/factors/factor-1/verify"),
  );
  await session.signOut();
  await session.signIn({ email: "sam.rivera@example.test" });
  answer(Response.json(tokens("aal2")));
  await verifying;
  await new Promise((resolve) => setTimeout(resolve, 20));
  expect(kept(storage)).toEqual([]);
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required", email: "sam.rivera@example.test" },
    error: null,
  });

  answers["/auth/v1/verify"] = () => fail(403, "otp_expired");
  await session.verifyEmail("000000");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "verification_required", codeStatus: "invalid" },
    error: null,
  });
});

it("checks the email code even if a session appeared in storage", async () => {
  const { session, storage } = await open();
  await session.signIn({ email: "sam.rivera@example.test" });
  storage.shared.setItem(SESSION_KEY, JSON.stringify(tokens("aal2")));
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
  const storage = unfinished();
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
  storage.shared.items.clear();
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
  expect(kept(storage)).toEqual([]);
  // The API also refuses people it does not know, whose session is still open.
  await vi.waitFor(() =>
    expect(paths()).toContain("/api/private/v1/auth/sign-out"),
  );
});

it("says that someone has no access yet", async () => {
  const { session, storage } = await signedIn();
  answers["/api/private/v1/accounts"] = () =>
    Response.json({ detail: "No access yet" }, { status: 401 });
  await expect(
    session.call((api, options) => api.GET("/v1/accounts", options)),
  ).rejects.toThrow();
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "no_access" },
    sessionId: null,
  });
  expect(kept(storage)).toEqual([]);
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

/** Tabs of one browser, which hear of each other's changes to what they share. */
function browser(shared = memory()) {
  const pages: EventTarget[] = [];
  return {
    shared,
    async tab(own = memory()) {
      const page = new EventTarget();
      const tell = (key: string, oldValue: string | null) => {
        const newValue = shared.getItem(key);
        for (const other of pages)
          if (other !== page && oldValue !== newValue)
            other.dispatchEvent(
              Object.assign(new Event("storage"), { key, oldValue, newValue }),
            );
      };
      const mine: Storages["shared"] = {
        ...shared,
        setItem(key, value) {
          const before = shared.getItem(key);
          shared.setItem(key, value);
          tell(key, before);
        },
        removeItem(key) {
          const before = shared.getItem(key);
          shared.removeItem(key);
          tell(key, before);
        },
      };
      vi.stubGlobal("window", page);
      const opened = await open({ own, shared: mine });
      pages.push(page);
      return {
        ...opened,
        page,
        own,
        shown: () => opened.session.getSnapshot(),
        press: () => page.dispatchEvent(new Event("keydown")),
      };
    },
  };
}

type Tab = Awaited<ReturnType<ReturnType<typeof browser>["tab"]>>;

async function finish({ session }: Tab) {
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  await session.verifyMfa("135791");
}

const read = ({ session }: Tab) =>
  session.call((api, options) => api.GET("/v1/accounts", options));

const MINUTE = 60_000;

/** Moves the clock without running timers, as a computer that sleeps does. */
function sleep(ms: number) {
  vi.setSystemTime(Date.now() + ms);
}

it("shares a finished sign-in with every tab, and never half of one", async () => {
  const { tab } = browser();
  const first = await tab();
  await first.session.signIn({ email: EMAIL });
  await first.session.verifyEmail("246810");
  const other = await tab();
  expect(other.shown().flow).toEqual({ step: "signed_out" });
  await first.session.verifyMfa("135791");

  const opened = { sessionId: "session-1", flow: { step: "authenticated" } };
  expect(other.shown()).toMatchObject(opened);
  calls = [];
  const later = await tab();
  expect(later.shown()).toMatchObject(opened);
  expect(calls).toEqual([]);
  expect((await read(later)).response.status).toBe(200);
});

it("finishes a sign-in in a duplicated tab without ending it", async () => {
  const { tab } = browser();
  const first = await tab();
  await first.session.signIn({ email: EMAIL });
  await first.session.verifyEmail("246810");
  const { own } = unfinished();
  const copy = await tab(own);
  expect(copy.shown().flow?.step).toBe("mfa_challenge");
  await first.session.verifyMfa("135791");
  for (const { shown, own } of [first, copy]) {
    expect(shown().sessionId).toBe("session-1");
    expect(own.items.size).toBe(0);
  }
  expect(paths()).not.toContain("/api/private/v1/auth/sign-out");
});

it("signs out every tab at once, and a late answer brings nothing back", async () => {
  const { tab, shared } = browser();
  const first = await tab();
  await finish(first);
  const other = await tab();
  let answer: (response: Response) => void = () => {};
  answers["/auth/v1/factors/factor-1/verify"] = () =>
    new Promise((resolve) => (answer = resolve));
  const checking = other.session.authenticators.check("135791");
  await vi.waitFor(() =>
    expect(paths().filter((path) => path.endsWith("/verify"))).toHaveLength(3),
  );
  const late = shared.getItem(SESSION_KEY)!;
  const signingOut = first.session.signOut();
  const signedOut = {
    sessionId: null,
    flow: { step: "signed_out", reason: "signed_out_elsewhere" },
  };
  expect(other.shown()).toMatchObject(signedOut);
  await signingOut;
  answer(Response.json(tokens("aal2")));
  expect(await checking).toHaveProperty("problem");
  expect(shared.items.size).toBe(0);

  // Even if the browser had stored it, no tab would use it.
  shared.setItem(ACTIVITY_KEY, String(Date.now()));
  shared.setItem(SESSION_KEY, late);
  const said = { ...signedOut.flow, reason: "user_signed_out" };
  expect(first.shown()).toMatchObject({ sessionId: null, flow: said });
  for (const [{ page, shown }, flow] of [
    [first, said],
    [other, signedOut.flow],
  ] as const) {
    page.dispatchEvent(new Event("visibilitychange"));
    expect(shown()).toMatchObject({ sessionId: null, flow });
    expect(shared.items.size).toBe(0);
  }
});

it("follows someone else's sign-in, and drops what the first person asked for", async () => {
  const { tab, shared } = browser();
  const first = await tab();
  await finish(first);
  const other = await tab();
  let answer: (response: Response) => void = () => {};
  answers["/api/private/v1/accounts"] = () =>
    new Promise((resolve) => (answer = resolve));
  const outcome = expect(read(first)).rejects.toThrow();
  await vi.waitFor(() => expect(paths()).toContain("/api/private/v1/accounts"));
  // As when the other tab was half-way through its own sign-in.
  other.own.setItem(SESSION_KEY, JSON.stringify(tokens("aal1", "session-2")));
  other.storage.shared.setItem(
    SESSION_KEY,
    JSON.stringify(tokens("aal2", "session-2")),
  );
  expect(first.shown().sessionId).toBe("session-2");
  answer(Response.json([{ name: "Private" }]));
  await outcome;
  expect(shared.getItem(SESSION_KEY)).toContain("refresh-aal2-session-2");
});

it("renews the tokens in one tab at a time", async () => {
  const { tab, shared } = browser();
  const tabs = [await tab()];
  await finish(tabs[0]);
  tabs.push(await tab(), await tab());
  const used: string[] = [];
  answers["/auth/v1/token"] = async () => {
    used.push(JSON.parse(calls.at(-1)!.body).refresh_token);
    await new Promise((resolve) => setTimeout(resolve, 20));
    const renewed = tokens("aal2");
    return Response.json({
      ...renewed,
      refresh_token: `renewed-${used.length}`,
    });
  };
  shared.setItem(SESSION_KEY, JSON.stringify(tokens("aal2", "session-1", 10)));
  const answersOfAll = await Promise.all(tabs.map(read));
  expect(answersOfAll.map(({ response }) => response.status)).toEqual([
    200, 200, 200,
  ]);
  expect(used).toEqual(["refresh-aal2-session-1"]);
  expect(shared.getItem(SESSION_KEY)).toContain("renewed-1");
});

it("goes ahead when a paused tab never gives way", async () => {
  let release = () => {};
  void navigator.locks.request(
    `${SESSION_KEY}-tokens`,
    () => new Promise<void>((resolve) => (release = resolve)),
  );
  vi.spyOn(AbortSignal, "timeout").mockImplementation(() => {
    const stop = new AbortController();
    setTimeout(() => stop.abort(new Error("Too long")), 20);
    return stop.signal;
  });
  const { session } = await open();
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  await session.verifyMfa("135791");
  expect(session.getSnapshot().flow?.step).toBe("authenticated");
  release();
});

it("warns every tab shortly before the limit, and use of one keeps them all", async () => {
  vi.useFakeTimers({ toFake: ["Date", "setInterval"] });
  const { tab } = browser();
  const first = await tab();
  await finish(first);
  const other = await tab();
  await vi.advanceTimersByTimeAsync(27 * MINUTE);
  expect(first.shown().signOutAt).toBeNull();
  first.press();
  await vi.advanceTimersByTimeAsync(27 * MINUTE);
  expect(other.shown()).toMatchObject({
    sessionId: "session-1",
    signOutAt: null,
  });

  await vi.advanceTimersByTimeAsync(MINUTE + 1_000);
  const signOutAt = expect.any(Number);
  expect(first.shown().signOutAt).toEqual(signOutAt);
  expect(other.shown().signOutAt).toBe(first.shown().signOutAt);
  // Only the button counts now, so that a stray key does not hide the question.
  first.press();
  expect(first.shown().signOutAt).toEqual(signOutAt);
  first.session.stay();
  for (const { shown } of [first, other])
    expect(shown()).toMatchObject({ sessionId: "session-1", signOutAt: null });
  await vi.advanceTimersByTimeAsync(27 * MINUTE);
  expect(first.shown().sessionId).toBe("session-1");
});

it("signs out every tab after the limit, whatever runs in the background", async () => {
  vi.useFakeTimers({ toFake: ["Date", "setInterval"] });
  const { tab, shared } = browser();
  const first = await tab();
  await finish(first);
  const other = await tab();
  answers["/auth/v1/token"] = () => Response.json(tokens("aal2"));
  for (let minute = 1; minute < 30; minute += 1) {
    await vi.advanceTimersByTimeAsync(MINUTE);
    expect((await read(other)).response.status).toBe(200);
  }
  await vi.advanceTimersByTimeAsync(MINUTE);
  for (const { shown } of [first, other])
    expect(shown()).toMatchObject({
      flow: { step: "signed_out", reason: "inactive" },
      sessionId: null,
    });
  expect(shared.items.size).toBe(0);
  // Supabase has no limit of its own on the free plan, so end it there too.
  await vi.waitFor(() =>
    expect(paths()).toContain("/api/private/v1/auth/sign-out"),
  );
});

it.each(["keydown", "visibilitychange", "pageshow", "a request", "stay"])(
  "ends the session when a computer wakes after the limit, first noticed by %s",
  async (sign) => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval"] });
    const { tab, shared } = browser();
    const first = await tab();
    await finish(first);
    calls = [];
    sleep(IDLE_LIMIT_MS);
    if (sign === "stay") first.session.stay();
    else if (sign === "a request")
      await expect(read(first)).rejects.toThrow("Not signed in");
    else first.page.dispatchEvent(new Event(sign));
    expect(first.shown()).toMatchObject({
      flow: { step: "signed_out", reason: "inactive" },
      sessionId: null,
    });
    expect(shared.items.size).toBe(0);
    expect(paths()).not.toContain("/api/private/v1/accounts");
  },
);

it.each([
  ["used too long ago", IDLE_LIMIT_MS],
  ["used in the future", -2 * MINUTE],
])("never opens a stored session that was %s", async (_, ago) => {
  const storage = finished(tokens("aal2"), ago);
  const { session } = await open(storage);
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "inactive" },
    sessionId: null,
  });
  expect(kept(storage)).toEqual([]);
  await vi.waitFor(() =>
    expect(paths()).toEqual(["/api/private/v1/auth/sign-out"]),
  );
});

it("never opens a stored session without the time it was used", async () => {
  const storage = finished(tokens("aal2"));
  storage.shared.removeItem(ACTIVITY_KEY);
  const { session } = await open(storage);
  expect(session.getSnapshot().sessionId).toBeNull();
  expect(kept(storage)).toEqual([]);
});

it("ends a finished session that an earlier version kept in one tab", async () => {
  const storage = storages();
  storage.own.setItem(SESSION_KEY, JSON.stringify(tokens("aal2")));
  const { session } = await open(storage);
  expect(session.getSnapshot().sessionId).toBeNull();
  expect(kept(storage)).toEqual([]);
  await vi.waitFor(() =>
    expect(paths()).toContain("/api/private/v1/auth/sign-out"),
  );
});

it("never sends what one person's page asked with the next person's session", async () => {
  const { tab, shared } = browser();
  const first = await tab();
  await finish(first);
  // Stored by another tab, before this one has heard of it.
  shared.setItem(SESSION_KEY, JSON.stringify(tokens("aal2", "session-2")));
  await expect(read(first)).rejects.toThrow();
  expect(paths()).not.toContain("/api/private/v1/accounts");
  expect(first.shown().sessionId).toBe("session-2");
});

it("tries again to end a session when the computer woke without a network", async () => {
  vi.useFakeTimers({ toFake: ["Date", "setInterval", "setTimeout"] });
  const { tab } = browser();
  const first = await tab();
  await finish(first);
  const end = "/api/private/v1/auth/sign-out";
  const ends = () => paths().filter((path) => path === end).length;
  const online = answers[end];
  answers[end] = () => {
    throw new TypeError("Failed to fetch");
  };
  sleep(IDLE_LIMIT_MS);
  await vi.advanceTimersByTimeAsync(1_000);
  expect(first.shown().flow).toMatchObject({ reason: "inactive" });
  expect(ends()).toBe(1);
  answers[end] = online;
  await vi.advanceTimersByTimeAsync(MINUTE);
  expect(ends()).toBe(2);
  await vi.advanceTimersByTimeAsync(20 * MINUTE);
  expect(ends()).toBe(2);
});

it("clears an unfinished sign-in and its setup key after the limit too", async () => {
  vi.useFakeTimers({ toFake: ["Date", "setInterval"] });
  keepFactors();
  const first = await browser().tab();
  await first.session.signIn({ email: EMAIL });
  await first.session.verifyEmail("246810");
  await first.session.startSetup();
  await vi.advanceTimersByTimeAsync(20 * MINUTE);
  first.press();
  await vi.advanceTimersByTimeAsync(20 * MINUTE);
  expect(JSON.stringify(first.shown())).toContain(SECRET);
  await vi.advanceTimersByTimeAsync(10 * MINUTE + 1_000);
  expect(first.shown()).toMatchObject({
    flow: { step: "signed_out", reason: "inactive" },
  });
  expect(JSON.stringify(first.shown())).not.toContain(SECRET);
  expect(kept(first.storage)).toEqual([]);
  await vi.waitFor(() =>
    expect(paths()).toContain("/api/private/v1/auth/sign-out"),
  );
});

it("keeps the newest tokens when an older answer arrives after them", async () => {
  const { tab, shared } = browser();
  const first = await tab();
  await finish(first);
  const issued = (iat: number) => {
    const token = tokens("aal2");
    const claims = { aal: "aal2", session_id: "session-1", iat };
    return {
      ...token,
      access_token: `${part({ alg: "ES256" })}.${part(claims)}.c2lnbmF0dXJl`,
      refresh_token: `issued-${iat}`,
    };
  };
  answers["/auth/v1/factors/factor-1/verify"] = () => {
    // Another tab went ahead while this one was paused.
    shared.setItem(SESSION_KEY, JSON.stringify(issued(200)));
    return Response.json(issued(100));
  };
  await first.session.authenticators.check("135791");
  expect(shared.getItem(SESSION_KEY)).toContain("issued-200");
});

it.each([
  ["left too long ago", IDLE_LIMIT_MS],
  ["left in the future", -2 * MINUTE],
])("never resumes an unfinished sign-in that was %s", async (_, ago) => {
  keepFactors();
  const storage = unfinished(ago);
  const { session } = await open(storage);
  expect(session.getSnapshot().flow).toEqual({
    step: "signed_out",
    reason: "inactive",
  });
  expect(kept(storage)).toEqual([]);
  await vi.waitFor(() =>
    expect(paths()).toEqual(["/api/private/v1/auth/sign-out"]),
  );
});

it("says in every tab that the API refused the session, and stays signed out", async () => {
  vi.useFakeTimers({ toFake: ["Date", "setInterval"] });
  const { tab, shared } = browser();
  const tabs = [await tab()];
  await finish(tabs[0]);
  tabs.push(await tab(), await tab());
  calls = [];
  answers["/api/private/v1/accounts"] = () =>
    Response.json({}, { status: 401 });
  await expect(read(tabs[1])).rejects.toThrow("Session ended");
  await vi.advanceTimersByTimeAsync(5_000);
  for (const { shown } of tabs)
    expect(shown()).toMatchObject({
      flow: { step: "signed_out", reason: "session_expired" },
      sessionId: null,
    });
  expect(shared.items.size).toBe(0);
  expect(paths().sort()).toEqual([
    "/api/private/v1/accounts",
    "/api/private/v1/auth/sign-out",
  ]);
});

it("gives other tabs a reason that an older version can show too", async () => {
  const { tab } = browser();
  const first = await tab();
  await finish(first);
  const other = await tab();
  answers["/api/private/v1/accounts"] = () =>
    Response.json({ detail: "No access yet" }, { status: 401 });
  await expect(read(first)).rejects.toThrow("Session ended");
  expect(first.shown().flow).toMatchObject({ reason: "no_access" });
  expect(other.shown().flow).toMatchObject({ reason: "session_expired" });
});

it.each(["waits for its turn", "has been sent"])(
  "never goes on with someone else's session while a renewal %s",
  async (moment) => {
    const { tab, shared } = browser();
    const first = await tab();
    await finish(first);
    shared.setItem(
      SESSION_KEY,
      JSON.stringify(tokens("aal2", "session-1", 10)),
    );
    let go = () => {};
    const held = new Promise<void>((resolve) => (go = resolve));
    if (moment === "waits for its turn")
      void navigator.locks.request(`${SESSION_KEY}-tokens`, () => held);
    answers["/auth/v1/token"] = async () => {
      await held;
      return Response.json(tokens("aal2"));
    };
    calls = [];
    const checking = first.session.authenticators.check("135791");
    if (moment === "has been sent")
      await vi.waitFor(() => expect(paths()).toContain("/auth/v1/token"));
    shared.setItem(SESSION_KEY, JSON.stringify(tokens("aal2", "session-2")));
    first.page.dispatchEvent(new Event("visibilitychange"));
    expect(first.shown().sessionId).toBe("session-2");
    go();
    expect(await checking).toHaveProperty("problem");
    const next = `Bearer ${tokens("aal2", "session-2").access_token}`;
    const sent = calls.map(
      ({ request }) => request.headers.get("authorization")?.split(".")[1],
    );
    expect(sent).not.toContain(next.split(".")[1]);
    expect(paths().join()).not.toContain("/factors/");
  },
);

it("ignores an older first-level answer, and ends a session that lost its level", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const { tab, shared } = browser();
  const first = await tab();
  await finish(first);
  const other = await tab();
  const at = (aal: string, iat: number, life = 3600) => ({
    ...tokens(aal, "session-1", life),
    access_token: `${part({ alg: "ES256" })}.${part({ aal, session_id: "session-1", iat })}.c2lnbmF0dXJl`,
  });
  shared.setItem(SESSION_KEY, JSON.stringify(at("aal2", 200, 10)));
  answers["/auth/v1/token"] = () => Response.json(at("aal1", 100));
  await read(first).catch(() => {});
  expect(shared.getItem(SESSION_KEY)).toContain("refresh-aal2-session-1");

  answers["/auth/v1/token"] = () => Response.json(at("aal1", 300));
  await expect(read(other)).rejects.toThrow();
  for (const { shown, storage } of [first, other]) {
    expect(shown().flow).toEqual({
      step: "signed_out",
      reason: "session_expired",
    });
    expect(kept(storage)).toEqual([]);
  }
  await vi.waitFor(() =>
    expect(paths()).toContain("/api/private/v1/auth/sign-out"),
  );
});

it("still ends an unconfirmed session when the next person signs in", async () => {
  const { tab, shared } = browser();
  const first = await tab();
  await finish(first);
  const { access_token } = JSON.parse(shared.getItem(SESSION_KEY)!);
  const end = "/api/private/v1/auth/sign-out";
  const online = answers[end];
  answers[end] = () => Response.json({}, { status: 503 });
  await first.session.signOut();
  expect(first.shown().error?.canRetry).toBe(true);
  answers[end] = online;
  calls = [];
  shared.setItem(ACTIVITY_KEY, String(Date.now()));
  shared.setItem(SESSION_KEY, JSON.stringify(tokens("aal2", "session-2")));
  first.page.dispatchEvent(new Event("visibilitychange"));
  expect(first.shown().sessionId).toBe("session-2");
  await vi.waitFor(() => expect(paths()).toEqual([end]));
  expect(calls[0].request.headers.get("authorization")).toBe(
    `Bearer ${access_token}`,
  );
});

it("does not say that someone signed out when a tab missed the reason", async () => {
  const { tab, shared } = browser();
  const first = await tab();
  await finish(first);
  shared.items.clear();
  first.page.dispatchEvent(new Event("pageshow"));
  expect(first.shown().flow).toEqual({
    step: "signed_out",
    reason: "session_expired",
  });
});

it("does not finish a sign-in whose answer comes after the limit", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  const { session, storage } = await open();
  await session.signIn({ email: EMAIL });
  await session.verifyEmail("246810");
  answers["/auth/v1/factors/factor-1/verify"] = () => {
    vi.setSystemTime(Date.now() + 31 * MINUTE);
    return Response.json(tokens("aal2"));
  };
  await session.verifyMfa("135791");
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out", reason: "inactive" },
    sessionId: null,
  });
  expect(kept(storage)).toEqual([]);
  await vi.waitFor(() =>
    expect(paths()).toContain("/api/private/v1/auth/sign-out"),
  );
});

it("ends an unfinished sign-in that could not be opened when another starts", async () => {
  answers["/auth/v1/user"] = () => fail(503, "unexpected_failure");
  const { session } = await open(unfinished());
  calls = [];
  await session.signIn({ email: EMAIL });
  await vi.waitFor(() =>
    expect(paths()).toContain("/api/private/v1/auth/sign-out"),
  );
});

it("ends the session at Supabase when it refuses to renew it", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const { tab, shared } = browser();
  const first = await tab();
  await finish(first);
  shared.setItem(SESSION_KEY, JSON.stringify(tokens("aal2", "session-1", -10)));
  answers["/auth/v1/token"] = () => fail(429, "over_request_rate_limit");
  await read(first).catch(() => {});
  expect(first.shown().flow?.step).toBe("signed_out");
  expect(shared.items.size).toBe(0);
  await vi.waitFor(() =>
    expect(paths()).toContain("/api/private/v1/auth/sign-out"),
  );
});

it("sends the next email code after a late answer to an earlier one", async () => {
  const { session } = await open();
  await session.signIn({ email: EMAIL });
  let go = () => {};
  const held = new Promise<void>((resolve) => (go = resolve));
  answers["/auth/v1/verify"] = () => {
    const body = new ReadableStream({
      async start(stream) {
        await held;
        stream.enqueue(
          new TextEncoder().encode(JSON.stringify(tokens("aal1"))),
        );
        stream.close();
      },
    });
    return new Response(body);
  };
  const late = session.verifyEmail("246810");
  await vi.waitFor(() => expect(paths()).toContain("/auth/v1/verify"));
  await sleep(20);
  await session.back();
  await session.signIn({ email: EMAIL });
  go();
  await late;
  answers["/auth/v1/verify"] = () => Response.json(tokens("aal1", "session-2"));
  await session.verifyEmail("135790");
  expect(session.getSnapshot().flow?.step).toBe("mfa_challenge");
});

it("lets a duplicated tab that slept half-way leave the finished sign-in alone", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  const { tab, shared } = browser();
  const copy = await tab(unfinished().own);
  answers["/auth/v1/factors/factor-1/verify"] = () => {
    vi.setSystemTime(Date.now() + 31 * MINUTE);
    // Another tab finished it, and its message is still on the way.
    shared.items.set(ACTIVITY_KEY, String(Date.now() - 10 * MINUTE));
    shared.items.set(SESSION_KEY, JSON.stringify(tokens("aal2")));
    return Response.json(tokens("aal2"));
  };
  const used = () => Date.now() - Number(shared.getItem(ACTIVITY_KEY));
  await copy.session.verifyMfa("135791");
  expect(copy.shown().sessionId).toBe("session-1");
  expect(used()).toBe(10 * MINUTE);
  expect(paths()).not.toContain("/api/private/v1/auth/sign-out");
});

it("ends a session once when a duplicated tab still has half of it", async () => {
  const { tab, shared } = browser();
  const copy = await tab(unfinished().own);
  shared.items.set(ACTIVITY_KEY, String(Date.now()));
  shared.items.set(SESSION_KEY, JSON.stringify(tokens("aal2")));
  calls = [];
  await copy.session.signOut();
  expect(paths()).toEqual(["/api/private/v1/auth/sign-out"]);
});

it("stops trying to end a session that a duplicated tab has finished", async () => {
  vi.useFakeTimers();
  const end = "/api/private/v1/auth/sign-out";
  answers["/auth/v1/user"] = () => fail(503, "unexpected_failure");
  answers[end] = () => Response.json({}, { status: 503 });
  const storage = unfinished();
  const { session } = await open(storage);
  calls = [];
  await session.signIn({ email: EMAIL });
  await vi.advanceTimersByTimeAsync(100);
  expect(paths().filter((path) => path === end)).toHaveLength(1);
  storage.shared.setItem(ACTIVITY_KEY, String(Date.now()));
  storage.shared.setItem(SESSION_KEY, JSON.stringify(tokens("aal2")));
  await vi.advanceTimersByTimeAsync(20_000);
  expect(paths().filter((path) => path === end)).toHaveLength(1);
});

const bytes = (text: string) => new TextEncoder().encode(text).buffer;
const url = (text: string) => Buffer.from(text).toString("base64url");
const SAVED = "/api/private/v1/auth/passkey";

/** A device with one passkey, and what Supabase and our API answer about it. */
function device(found: () => unknown = () => ANSWER) {
  const get = vi.fn(async (options: CredentialRequestOptions) => {
    void options;
    return found();
  });
  vi.stubGlobal("navigator", { credentials: { get } });
  answers["/auth/v1/passkeys/authentication/options"] = () =>
    Response.json({
      challenge_id: "challenge-1",
      options: { challenge: url("a challenge"), rpId: "web.example" },
      expires_at: 1,
    });
  answers["/auth/v1/passkeys/authentication/verify"] = () =>
    Response.json(passkeyTokens());
  answers[SAVED] = () => new Response(null, { status: 204 });
  return get;
}

const ANSWER = {
  id: url("credential"),
  response: {
    clientDataJSON: bytes("client data"),
    authenticatorData: bytes("device data"),
    signature: bytes("signature"),
    userHandle: bytes("user-1"),
  },
};

function passkeyTokens(session = "session-9") {
  const plain = tokens("aal1", session);
  const amr = [{ method: "passkey", timestamp: 1 }];
  const claims = part({
    aal: "aal1",
    session_id: session,
    exp: plain.expires_at,
    amr,
  });
  return { ...plain, access_token: `${part({ alg: "ES256" })}.${claims}.c2ln` };
}

it("signs in with a passkey once our API has checked it too", async () => {
  const get = device();
  const { session, storage } = await open();
  let storedBefore = 0;
  answers[SAVED] = () => {
    storedBefore = kept(storage).length;
    return new Response(null, { status: 204 });
  };
  await session.usePasskey();
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "authenticated", user: { email: EMAIL } },
    sessionId: "session-9",
    pendingAction: null,
    error: null,
  });
  // Nothing was stored before that, and nothing else afterwards.
  expect(storedBefore).toBe(0);
  expect([...storage.shared.items.keys()]).toEqual([ACTIVITY_KEY, SESSION_KEY]);
  expect(session.usedCodes()).toBe(false);
  expect(get.mock.calls[0][0].publicKey).toMatchObject({
    userVerification: "required",
    rpId: "web.example",
  });
  const sent = calls.find(({ path }) => path === SAVED);
  expect(JSON.parse(sent!.body)).toEqual({
    credential_id: url("credential"),
    authenticator_data: url("device data"),
    client_data: url("client data"),
    signature: url("signature"),
  });
  await session.call((api, options) => api.GET("/v1/accounts", options));
  // Another tab opens it as well.
  const other = await open(storages(storage.shared));
  expect(other.session.getSnapshot().sessionId).toBe("session-9");
});

it.each([
  [401, "This passkey can't open aadaa."],
  [503, "Sign-in is not available right now."],
])(
  "keeps and leaves nothing open when our API answers %i",
  async (status, message) => {
    device();
    answers[SAVED] = () => new Response(null, { status });
    const { session, storage } = await open();
    await session.usePasskey();
    expect(session.getSnapshot()).toMatchObject({
      flow: { step: "signed_out" },
      sessionId: null,
      pendingAction: null,
      error: { message: expect.stringContaining(message) },
    });
    expect(kept(storage)).toEqual([]);
    await vi.waitFor(() =>
      expect(paths()).toContain("/api/private/v1/auth/sign-out"),
    );
  },
);

it("goes on as before when the person closes the device's window", async () => {
  device(() => {
    throw new DOMException("Closed", "NotAllowedError");
  });
  const { session, storage } = await open();
  await session.usePasskey();
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out" },
    pendingAction: null,
    error: { kind: "canceled", during: "using_passkey" },
  });
  expect(paths()).toEqual(["/auth/v1/passkeys/authentication/options"]);
  expect(kept(storage)).toEqual([]);
  await session.signIn({ email: EMAIL });
  expect(session.getSnapshot().flow?.step).toBe("verification_required");
});

it("takes the device's window away when the person cancels on the page", async () => {
  let answer: (credential: unknown) => void = () => {};
  const get = device(
    () => new Promise((resolve) => (answer = resolve)) as never,
  );
  const { session, storage } = await open();
  const using = session.usePasskey();
  await vi.waitFor(() => expect(get).toHaveBeenCalled());
  const { signal } = get.mock.calls[0][0];
  expect(signal?.aborted).toBe(false);
  session.cancelPasskey();
  expect(signal?.aborted).toBe(true);
  const canceled = {
    flow: { step: "signed_out" },
    sessionId: null,
    pendingAction: null,
    error: { kind: "canceled", during: "using_passkey" },
  };
  expect(session.getSnapshot()).toMatchObject(canceled);
  // A device that answers all the same opens nothing.
  answer(ANSWER);
  await using;
  expect(session.getSnapshot()).toMatchObject(canceled);
  expect(paths()).toEqual(["/auth/v1/passkeys/authentication/options"]);
  expect(kept(storage)).toEqual([]);
  // Nothing to cancel any more, so an error that came later stays.
  await session.signIn({ email: EMAIL });
  session.cancelPasskey();
  expect(session.getSnapshot().error).toBeNull();
});

it("ends a passkey's session that arrives after the person canceled", async () => {
  device();
  let answer: (response: Response) => void = () => {};
  answers[SAVED] = () => new Promise((resolve) => (answer = resolve));
  const { session, storage } = await open();
  const using = session.usePasskey();
  await vi.waitFor(() => expect(paths()).toContain(SAVED));
  session.cancelPasskey();
  answer(new Response(null, { status: 204 }));
  await using;
  expect(session.getSnapshot()).toMatchObject({
    flow: { step: "signed_out" },
    sessionId: null,
    error: { kind: "canceled" },
  });
  expect(kept(storage)).toEqual([]);
  await vi.waitFor(() =>
    expect(paths()).toContain("/api/private/v1/auth/sign-out"),
  );
});

it("goes on ending a session when a passkey is tried after a failed sign-out", async () => {
  const { session } = await signedIn();
  const SIGN_OUT = "/api/private/v1/auth/sign-out";
  answers[SIGN_OUT] = () => Response.json({}, { status: 503 });
  await session.signOut();
  device(() => {
    throw new DOMException("Closed", "NotAllowedError");
  });
  answers[SIGN_OUT] = () => new Response(null, { status: 204 });
  await session.usePasskey();
  const ends = () => paths().filter((path) => path === SIGN_OUT).length;
  await vi.waitFor(() => expect(ends()).toBe(2));
  expect(session.getSnapshot().error).toMatchObject({ kind: "canceled" });
});

it("knows when the only authenticator is newer than the sign-in", async () => {
  const began = Date.parse(FACTOR.created_at) / 1000;
  for (const [timestamp, isNew] of [
    [began - 60, true],
    [began + 60, false],
  ] as const) {
    const full = tokens("aal2");
    const amr = [
      { method: "totp", timestamp: began + 90 },
      { method: "otp", timestamp },
    ];
    const claims = { aal: "aal2", session_id: "s", exp: full.expires_at, amr };
    const access_token = `${part({ alg: "ES256" })}.${part(claims)}.c2ln`;
    const { session } = await open(finished({ ...full, access_token }));
    expect(session.hasJustSetUp()).toBe(isNew);
    expect(session.usedCodes()).toBe(true);
  }
});

it("explains a passkey that Supabase does not know", async () => {
  device();
  answers["/auth/v1/passkeys/authentication/verify"] = () =>
    fail(400, "webauthn_verification_failed");
  const { session } = await open();
  await session.usePasskey();
  expect(session.getSnapshot().error?.message).toContain(
    "This passkey can't open aadaa.",
  );
  expect(paths()).not.toContain(SAVED);
});
