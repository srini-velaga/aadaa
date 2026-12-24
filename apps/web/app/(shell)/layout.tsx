import { AppShell } from "../components/shell";
import { signInConfig } from "../session/config";
import { SessionLink } from "../session/session-link";

// Every page reads whether sign-in is set up on each request. A page built ahead
// of time would keep saying "Demo" in an environment with real data.
export const dynamic = "force-dynamic";

export default function ShellLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const config = signInConfig();
  return (
    <AppShell session={config && <SessionLink config={config} />}>
      {children}
    </AppShell>
  );
}
