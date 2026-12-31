import type { components } from "@finance/api-client";

type Answer = {
  data?: components["schemas"]["Merchants"];
  error?: unknown;
  response: Response;
};

/**
 * An API that is older than the website doesn't know this request. It then lists nobody,
 * which is no failure to try again.
 */
export async function orNoMerchants(
  period: string,
  asked: Promise<Answer>,
): Promise<Answer> {
  // Why it was refused is in the error, which the session needs.
  const answer = await asked;
  if (answer.response.status !== 404) return answer;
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
