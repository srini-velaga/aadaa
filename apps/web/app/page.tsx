import type { Metadata } from "next";
import { headers } from "next/headers";
import { Home, homeIntroduction } from "./components/home/home";
import { demoAddress, signInAddress } from "./components/home/other-site";
import { SignedOutOnly } from "./components/home/signed-out-only";
import { sharePreview } from "./components/share-preview";
import { signInConfig } from "./session/config";

// The settings are read on each request, as in the shell.
export const dynamic = "force-dynamic";

/** A private address gets no preview, as in the shell. */
export function generateMetadata(): Metadata {
  if (signInConfig()) return {};
  return {
    title: "aadaa · Your money, in one clear view",
    description: homeIntroduction,
    ...sharePreview("aadaa", homeIntroduction),
  };
}

export default async function HomePage() {
  const config = signInConfig();
  if (!config) return <Home signIn={signInAddress()} demo="" />;
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    <SignedOutOnly config={config} nonce={nonce}>
      <Home signIn="/sign-in" demo={demoAddress()} />
    </SignedOutOnly>
  );
}
