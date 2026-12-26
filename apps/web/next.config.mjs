// Pages get their Content-Security-Policy in proxy.ts.
const headers = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
];

// An answer of the API is never shown as a page.
const apiHeaders = [
  {
    key: "Content-Security-Policy",
    value: "default-src 'none'; frame-ancestors 'none'",
  },
];

const config = {
  devIndicators: false,
  // The code is public. These name the place of an error in it, see docs/alerts.md.
  productionBrowserSourceMaps: true,
  transpilePackages: ["@finance/api-client"],
  // Vercel sets VERCEL during its builds. This keeps what it was then.
  env: { SHOW_PREVIEWS: process.env.VERCEL ? "" : "yes" },
  headers: () => [
    { source: "/:path*", headers },
    { source: "/api/:path*", headers: apiHeaders },
  ],
};
export default config;
