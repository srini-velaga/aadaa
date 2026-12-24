import "./globals.css";
export const metadata = {
  title: "aadaa",
  description: "aadaa personal finance tracker.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
