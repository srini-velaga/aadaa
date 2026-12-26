// Pages get their Content-Security-Policy in proxy.ts.
const headers = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
];

// Never shown as a page. Opened as one, they would be ours but without any limits.
const otherHeaders = [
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
  env: { HIDE_PREVIEWS: process.env.VERCEL ? "yes" : "" },
  headers: () => [
    { source: "/:path*", headers },
    { source: "/api/:path*", headers: otherHeaders },
    { source: "/_next/static/:path*", headers: otherHeaders },
  ],
};
export default config;
