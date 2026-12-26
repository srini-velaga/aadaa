import { Figtree } from "next/font/google";
import "./globals.css";

const figtree = Figtree({ subsets: ["latin"], variable: "--font-figtree" });

// The policy in proxy.ts only lets scripts run that carry the nonce of this one answer,
// so no page can be built ahead of time.
export const dynamic = "force-dynamic";

export const metadata = {
  title: "aadaa",
  description: "aadaa personal finance tracker.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={figtree.variable}>
      <body>{children}</body>
    </html>
  );
}
