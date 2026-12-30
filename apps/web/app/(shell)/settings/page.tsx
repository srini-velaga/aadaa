import { ShieldCheck } from "lucide-react";
import { PageTitle } from "../../components/shell";
import { signInConfig } from "../../session/config";
import { AppearanceChoice } from "./appearance-choice";
import { PrivacyPolicy } from "./privacy-policy";
import { PrivateSettings } from "./private-settings";
import { Section, SectionTile } from "./section";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Settings · aadaa",
  description: "Preferences for aadaa.",
};

export default function SettingsPage() {
  const config = signInConfig();
  return (
    <div className="mx-auto max-w-184">
      <PageTitle inMenu={false}>Settings</PageTitle>
      {config ? (
        <PrivateSettings config={config} />
      ) : (
        <>
          <SectionTile>
            <AppearanceChoice />
          </SectionTile>
          <SectionTile>
            <Section
              id="privacy"
              title="Privacy policy"
              note="How aadaa handles personal data"
              icon={<ShieldCheck size={20} />}
            >
              <PrivacyPolicy />
            </Section>
          </SectionTile>
        </>
      )}
    </div>
  );
}
