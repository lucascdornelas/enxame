import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The runtime image runs `node .next/standalone/server.js`, which carries only the modules
  // the traced build actually imports. The alternative, `next start`, needs the whole
  // `node_modules` in the final layer — every dev dependency, the compiler, the test runner
  // — in an image whose job is to serve four pages.
  output: "standalone",

  // Deliberately not enabling `cacheComponents`: it removes the `dynamic` route segment
  // config, which is what the pages use to say "read the API on every request". Turning it
  // on is a change to how every page fetches, not a flag.
};

export default nextConfig;
