import type { Metadata, Viewport } from "next";
import { AppShell, demoIntroduction } from "../components/shell";
import { sharePreview } from "../components/share-preview";
import { signInConfig } from "../session/config";
import { PrivateShell } from "../session/private-shell";

// Every page reads whether sign-in is set up on each request. A page built ahead
// of time would keep saying "Demo" in an environment with real data.
export const dynamic = "force-dynamic";

// The menu reaches the bottom edge of an iPhone and keeps clear of its home indicator.
export const viewport: Viewport = { viewportFit: "cover" };

/** What a shared link to the demo shows. A private address gets no preview. */
export function generateMetadata(): Metadata {
  if (signInConfig()) return {};
  return sharePreview("aadaa demo", demoIntroduction);
}

export default function ShellLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const config = signInConfig();
  if (config) return <PrivateShell config={config}>{children}</PrivateShell>;
  return <AppShell>{children}</AppShell>;
}
