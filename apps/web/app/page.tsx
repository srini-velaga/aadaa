import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Home, homeIntroduction } from "./components/home/home";
import { signInAddress } from "./components/home/sign-in-address";
import { sharePreview } from "./components/share-preview";
import { signInConfig } from "./session/config";

// The settings are read on each request, as in the shell.
export const dynamic = "force-dynamic";

export function generateMetadata(): Metadata {
  if (signInConfig()) return {};
  return {
    title: "aadaa · Your money, in one clear view",
    description: homeIntroduction,
    ...sharePreview("aadaa", homeIntroduction),
  };
}

export default function HomePage() {
  // The private site keeps opening on Overview until RKI-106.
  if (signInConfig()) redirect("/overview");
  return <Home signIn={signInAddress()} />;
}
