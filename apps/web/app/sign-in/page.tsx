import type { Viewport } from "next";
import { notFound } from "next/navigation";
import { SignInFrame } from "../components/auth/sign-in-frame";
import { signInConfig } from "../session/config";
import { SignInClient } from "./sign-in-client";

export const metadata = {
  title: "Sign in · aadaa",
  description: "Sign in to your private data.",
};

// The sky and the hills reach every edge of an iPhone.
export const viewport: Viewport = { viewportFit: "cover" };

export const dynamic = "force-dynamic";

export default function SignInPage() {
  const config = signInConfig();
  if (!config) notFound();
  return (
    <SignInFrame>
      <SignInClient config={config} />
    </SignInFrame>
  );
}
