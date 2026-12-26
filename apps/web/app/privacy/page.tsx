import type { Viewport } from "next";
import { PublicFrame } from "../components/public-frame";
import { Policy } from "./policy";

export const metadata = {
  title: "Privacy policy · aadaa",
  description: "What aadaa stores, why, for how long and who else handles it.",
};

// The sky and the hills reach every edge of an iPhone.
export const viewport: Viewport = { viewportFit: "cover" };

/** The same text on the demo and the private site, open to everyone. */
export default function PrivacyPage() {
  return (
    <PublicFrame title="Privacy policy" wide>
      <Policy />
    </PublicFrame>
  );
}
