import "./globals.css";
export const metadata = {
  title: "Folio",
  description: "A personal finance tracker.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
