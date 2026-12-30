import type { components } from "@finance/api-client";

type Merchants = components["schemas"]["Merchants"];

/**
 * An API that is older than the website doesn't know this request. It then lists nobody,
 * which is no failure to try again.
 */
export async function orNoMerchants(
  period: string,
  asked: Promise<{ data?: Merchants; response: Response }>,
): Promise<{ data?: Merchants; response: Response }> {
  const { data, response } = await asked;
  if (response.status !== 404) return { data, response };
  return {
    data: {
      as_of: new Date().toISOString(),
      currency: "USD",
      period,
      merchants: [],
    },
    response: new Response(),
  };
}
