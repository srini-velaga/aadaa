import { Settings } from "lucide-react";
import { EmptyState, PageTitle } from "../../components/shell";
import { Connection } from "../../connection";
import { signInConfig } from "../../session/config";
import { PrivateSettings } from "./private-settings";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Settings · aadaa",
  description: "Preferences for aadaa.",
};

export default function SettingsPage() {
  const config = signInConfig();
  return (
    <>
      <PageTitle>Settings</PageTitle>
      {config ? (
        <PrivateSettings config={config} />
      ) : (
        <EmptyState icon={Settings} title="No settings to change">
          Settings are not available yet. There is nothing to change here for
          now.
        </EmptyState>
      )}
      <section
        aria-labelledby="connection-heading"
        className={`mt-6 rounded-3xl border border-ink/12 bg-white p-6 sm:p-8 ${config ? "max-w-2xl" : ""}`}
      >
        <h2
          id="connection-heading"
          className="text-2xl font-semibold tracking-tight"
        >
          Connection
        </h2>
        <p className="mt-3 max-w-prose leading-7 text-muted">
          Check that the data service is responding.
        </p>
        <div className="mt-4">
          <Connection />
        </div>
      </section>
    </>
  );
}
