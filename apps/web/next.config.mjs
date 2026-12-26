// No other site may show this one inside itself, where it could steal a click.
const headers = [
  { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
];

const config = {
  devIndicators: false,
  // The code is public. These name the place of an error in it, see docs/alerts.md.
  productionBrowserSourceMaps: true,
  transpilePackages: ["@finance/api-client"],
  headers: () => [{ source: "/:path*", headers }],
};
export default config;
