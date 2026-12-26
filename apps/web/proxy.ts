import { NextResponse, type NextRequest } from "next/server";
import { contentSecurityPolicy } from "./app/content-security-policy";
import { signInConfig } from "./app/session/config";

/** Gives every page its policy. Next.js reads the nonce from the request's copy. */
export function proxy(request: NextRequest) {
  const nonce = crypto.randomUUID();
  const policy = contentSecurityPolicy(
    nonce,
    signInConfig(),
    process.env.NODE_ENV === "development",
  );
  const headers = new Headers(request.headers);
  headers.set("content-security-policy", policy);
  headers.set("x-nonce", nonce);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("content-security-policy", policy);
  return response;
}

// Our code's files need no policy, and next.config.mjs has the one for /api.
export const config = { matcher: "/((?!api/|_next/static/).*)" };
