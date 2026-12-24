import { notFound } from "next/navigation";

// Vercel sets VERCEL during its builds, and these pages are prerendered,
// so the check runs at build time.
export default function PreviewLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  if (process.env.VERCEL) {
    notFound();
  }
  return children;
}
