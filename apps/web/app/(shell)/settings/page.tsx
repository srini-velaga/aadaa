import { Settings } from "lucide-react";
import { EmptyState, PageTitle } from "../../components/shell";

export const metadata = {
  title: "Settings · aadaa",
  description: "Preferences for aadaa.",
};

export default function SettingsPage() {
  return (
    <>
      <PageTitle>Settings</PageTitle>
      <EmptyState icon={Settings} title="No settings to change">
        Settings are not available yet. There is nothing to change here for now.
      </EmptyState>
    </>
  );
}
