const config = {
  devIndicators: false,
  transpilePackages: ["@finance/api-client"],
  // Temporary, because browsers keep a permanent redirect and the homepage takes "/" next.
  redirects: async () => [
    { source: "/", destination: "/overview", permanent: false },
  ],
};
export default config;
