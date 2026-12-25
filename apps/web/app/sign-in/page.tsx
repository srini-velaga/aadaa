import type { Viewport } from "next";
import { notFound } from "next/navigation";
import { PublicFrame } from "../components/public-frame";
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
    <PublicFrame title="Sign in">
      <SignInClient config={config} />
    </PublicFrame>
  );
}
