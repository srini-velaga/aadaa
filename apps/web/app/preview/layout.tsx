import { notFound } from "next/navigation";

// next.config.mjs decides it at build time, so no setting of a server can show them.
export default function PreviewLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  if (!process.env.SHOW_PREVIEWS) {
    notFound();
  }
  return children;
}
