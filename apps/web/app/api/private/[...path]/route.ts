import { signInConfig } from "../../../session/config";

const HEADERS = { "cache-control": "private, no-store" };

function refuse(status: number, detail: string) {
  return Response.json({ detail }, { status, headers: HEADERS });
}

const FILES = new Set(["v1/me/export", "v1/transactions/download"]);

/**
 * Passes signed-in requests from the browser to the API, which checks every one.
 * The token arrives in a header that only our own scripts can set, so no other
 * site can use a visitor's session. It is never stored or logged here.
 */
async function forward(
  request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  const isPrivate =
    path[0] === "v1" &&
    path[1] !== "demo" &&
    path.every((segment) => /^[\w-]+$/.test(segment));
  if (!signInConfig() || !isPrivate) return refuse(404, "Not found");

  const authorization = request.headers.get("authorization");
  if (!authorization?.startsWith("Bearer "))
    return refuse(401, "Invalid session");

  // A file with a long history takes a while. The API's host allows no more than this.
  const limit = FILES.has(path.join("/")) ? 30_000 : 10_000;
  const type = request.headers.get("content-type");
  const url =
    (process.env.API_BASE_URL ?? "http://127.0.0.1:8000") +
    `/${path.join("/")}${new URL(request.url).search}`;
  try {
    const body = await request.arrayBuffer();
    const response = await fetch(url, {
      method: request.method,
      headers: { authorization, ...(type && { "content-type": type }) },
      body: body.byteLength ? body : undefined,
      cache: "no-store",
      // A redirect could carry the token somewhere else.
      redirect: "error",
      signal: AbortSignal.timeout(limit),
    });
    const answerType = response.headers.get("content-type");
    return new Response(response.body, {
      status: response.status,
      headers: {
        ...HEADERS,
        ...(answerType && { "content-type": answerType }),
      },
    });
  } catch {
    return refuse(503, "Service unavailable");
  }
}

export {
  forward as GET,
  forward as POST,
  forward as PUT,
  forward as PATCH,
  forward as DELETE,
};
