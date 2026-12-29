import { Figtree } from "next/font/google";
import { headers } from "next/headers";
import { followBeforeDrawing } from "./appearance";
import "./globals.css";

const figtree = Figtree({ subsets: ["latin"], variable: "--font-figtree" });

// The policy in proxy.ts only lets scripts run that carry the nonce of this one answer,
// so no page can be built ahead of time.
export const dynamic = "force-dynamic";

export const metadata = {
  title: "aadaa",
  description: "aadaa personal finance tracker.",
};
export default async function Layout({
  children,
}: {
  children: React.ReactNode;
}) {
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    // The script below can add this browser's appearance before React sees the page.
    <html lang="en" className={figtree.variable} suppressHydrationWarning>
      <head>
        <script
          nonce={nonce}
          // The server and the browser can print the function differently.
          suppressHydrationWarning
          dangerouslySetInnerHTML={{ __html: followBeforeDrawing }}
        />
      </head>
      <body>{children}</body>
    </html>
  );
}
