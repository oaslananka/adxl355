import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, describe, expect, it } from "vitest";

const packageRoot = resolve(fileURLToPath(new URL("..", import.meta.url)));
const readmePath = join(packageRoot, "README.md");
const tscShim = join(packageRoot, "node_modules", "typescript", "bin", "tsc");

function extractTsBlocks(markdown: string): string[] {
  const blocks: string[] = [];
  const pattern = /```ts\n([\s\S]*?)```/g;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(markdown)) !== null) {
    blocks.push(match[1]);
  }
  return blocks;
}

function tsconfigFor(blocks: string[]): string {
  const files = blocks.map((_, index) => `block${index}.ts`);
  return JSON.stringify({
    compilerOptions: {
      target: "ES2022",
      module: "NodeNext",
      moduleResolution: "NodeNext",
      strict: true,
      noEmit: true,
      skipLibCheck: true,
      types: ["node"],
      noUnusedLocals: true,
      noUnusedParameters: true,
    },
    files,
  });
}

describe("node/README.md TypeScript blocks", () => {
  const workDir = mkdtempSync(join(packageRoot, ".readme-ts-check-"));

  afterAll(() => {
    rmSync(workDir, { recursive: true, force: true });
  });

  it("has TypeScript blocks to check", () => {
    const blocks = extractTsBlocks(readFileSync(readmePath, "utf8"));
    expect(blocks.length).toBeGreaterThan(0);
  });

  it("typechecks every TypeScript block against the built package types", () => {
    const blocks = extractTsBlocks(readFileSync(readmePath, "utf8"));
    expect(blocks.length).toBeGreaterThan(0);
    blocks.forEach((block, index) => {
      writeFileSync(join(workDir, `block${index}.ts`), block);
    });
    const tsconfigPath = join(workDir, "tsconfig.json");
    writeFileSync(tsconfigPath, tsconfigFor(blocks));

    const result = spawnSync(process.execPath, [tscShim, "-p", tsconfigPath], {
      encoding: "utf8",
    });
    const output = [result.stdout, result.stderr].filter(Boolean).join("\n");
    expect(result.status, output).toBe(0);
  });
});
