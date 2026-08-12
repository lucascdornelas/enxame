import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    // Node, not jsdom: what is tested is the API client, and the one thing it asks about the
    // browser is whether `window` exists — which a test stubs. Running under jsdom would
    // make the server branch, the one that reads `API_URL`, the harder of the two to reach.
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
