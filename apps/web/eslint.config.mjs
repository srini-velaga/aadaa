import next from "eslint-config-next/core-web-vitals";
import ts from "eslint-config-next/typescript";

const message = "Use @finance/api-client for financial data.";
const dataPackages = [
  "pg",
  "pg/*",
  "postgres",
  "postgres/*",
  "@supabase/*",
  "@prisma/*",
  "drizzle-orm",
  "drizzle-orm/*",
  "**/database/**",
];
const restrict = (group) => ({
  "no-restricted-imports": ["error", { patterns: [{ group, message }] }],
});

const config = [
  ...next,
  ...ts,
  { rules: restrict(dataPackages) },
  {
    // The one place that signs people in. This package has no database access.
    files: ["app/session/session.ts"],
    rules: restrict([...dataPackages, "!@supabase/auth-js"]),
  },
];
export default config;
