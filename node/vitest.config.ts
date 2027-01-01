import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["test/**/*.test.ts"],
    coverage: {
      include: ["src/**/*.ts"],
      // Repository-relative paths, so SonarQube Cloud can match them.
      reporter: ["text-summary", ["lcov", { projectRoot: ".." }]],
    },
  },
});
