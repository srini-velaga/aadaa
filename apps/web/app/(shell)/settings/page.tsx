import { Settings } from "lucide-react";
import { EmptyState, PageTitle } from "../../components/shell";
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
    </>
  );
}
