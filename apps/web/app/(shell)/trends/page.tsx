import { demoReports } from "../overview/demo";
import { loadPace } from "../../overview";
import { signInConfig } from "../../session/config";
import { PrivateTrends } from "./private-trends";
import { Trends } from "./trends";

export const metadata = { title: "Trends · aadaa" };

export default function TrendsPage() {
  const config = signInConfig();
  return config ? (
    <PrivateTrends config={config} />
  ) : (
    <Trends {...demoReports()} pace={loadPace()} />
  );
}
