import { notFound } from "next/navigation";
import { PageTitle } from "../../../components/shell";
import { signInConfig } from "../../../session/config";
import { PrivateImport } from "./private-import";

export const metadata = {
  title: "Import transactions · aadaa",
  description: "Add transactions from a CSV file.",
};

export const dynamic = "force-dynamic";

export default function ImportPage() {
  const config = signInConfig();
  // The demo is shared by everyone who opens it, so nothing can be uploaded there.
  if (!config) notFound();
  return (
    <>
      <PageTitle inMenu={false}>Import transactions</PageTitle>
      <PrivateImport config={config} />
    </>
  );
}
