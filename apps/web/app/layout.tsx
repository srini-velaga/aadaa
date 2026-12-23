import "./globals.css";
export const metadata = {
  title: "Overview · Folio",
  description: "Your personal finance overview.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
