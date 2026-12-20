import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

export default defineConfig({
  // The alias `tsconfig.json` declares, repeated because Vite does not read it. Without it a
  // module that imports `@/lib/api` cannot be tested at all — which is every route handler,
  // since the one thing they all do is build a URL from the base that module owns.
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    // Node, not jsdom: what is tested is the API client, and the one thing it asks about the
    // browser is whether `window` exists — which a test stubs. Running under jsdom would
    // make the server branch, the one that reads `API_URL`, the harder of the two to reach.
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
