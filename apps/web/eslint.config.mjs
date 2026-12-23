import next from "eslint-config-next/core-web-vitals";
import ts from "eslint-config-next/typescript";
const config = [
  ...next,
  ...ts,
  {
    rules: {
      "no-restricted-imports": [
        "error",
        {
          patterns: [
            {
              group: [
                "pg",
                "pg/*",
                "postgres",
                "postgres/*",
                "@supabase/*",
                "@prisma/*",
                "drizzle-orm",
                "drizzle-orm/*",
                "**/database/**",
              ],
              message: "Use @finance/api-client for financial data.",
            },
          ],
        },
      ],
    },
  },
];
export default config;
