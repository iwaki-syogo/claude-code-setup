import { describe, it, expect } from "vitest";
import { readFileSync, existsSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

// The skill root is the repository root (one level up from tests/).
const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);
const ROOT = resolve(__dirname, "..");

const read = (rel: string): string =>
  readFileSync(resolve(ROOT, rel), "utf8");
const exists = (rel: string): boolean => existsSync(resolve(ROOT, rel));

// Minimal YAML frontmatter parser for the subset we care about
// (strings, arrays of strings). Good enough for validating SKILL.md.
function parseFrontmatter(src: string): Record<string, unknown> {
  const match = src.match(/^---\r?\n([\s\S]*?)\r?\n---/);
  if (!match) throw new Error("No YAML frontmatter found");
  const body = match[1];
  const result: Record<string, unknown> = {};
  for (const rawLine of body.split(/\r?\n/)) {
    const line = rawLine.trimEnd();
    if (!line || line.startsWith("#")) continue;
    const m = line.match(/^([A-Za-z0-9_-]+):\s*(.*)$/);
    if (!m) continue;
    const key = m[1];
    let value: unknown = m[2];
    const strVal = m[2].trim();
    if (strVal.startsWith("[") && strVal.endsWith("]")) {
      value = strVal
        .slice(1, -1)
        .split(",")
        .map((s) => s.trim().replace(/^["']|["']$/g, ""))
        .filter((s) => s.length > 0);
    } else {
      value = strVal.replace(/^["']|["']$/g, "");
    }
    result[key] = value;
  }
  return result;
}

describe("video skill: SKILL.md frontmatter", () => {
  it("exists at skill root", () => {
    expect(exists("SKILL.md")).toBe(true);
  });

  it("has parseable YAML frontmatter with required fields", () => {
    const src = read("SKILL.md");
    const fm = parseFrontmatter(src);
    expect(fm.name).toBe("video");
    expect(typeof fm.description).toBe("string");
    expect((fm.description as string).length).toBeGreaterThan(0);
    expect(typeof fm["argument-hint"]).toBe("string");
    expect((fm["argument-hint"] as string).length).toBeGreaterThan(0);
    expect(Array.isArray(fm["allowed-tools"])).toBe(true);
    const tools = fm["allowed-tools"] as string[];
    for (const t of ["Read", "Write", "Edit", "Bash", "Glob", "Grep"]) {
      expect(tools).toContain(t);
    }
  });
});

describe("video skill: package.json", () => {
  it("exists at skill root", () => {
    expect(exists("package.json")).toBe(true);
  });

  it("is pinned to pnpm via packageManager", () => {
    const pkg = JSON.parse(read("package.json"));
    expect(typeof pkg.packageManager).toBe("string");
    expect(pkg.packageManager).toMatch(/^pnpm@/);
  });

  it("declares TypeScript, Zod, and vitest as dependencies", () => {
    const pkg = JSON.parse(read("package.json"));
    const deps = { ...(pkg.dependencies ?? {}), ...(pkg.devDependencies ?? {}) };
    expect(deps.typescript).toBeDefined();
    expect(deps.zod).toBeDefined();
    expect(deps.vitest).toBeDefined();
  });

  it("has build and test scripts and bin pointing to dist/cli.js", () => {
    const pkg = JSON.parse(read("package.json"));
    expect(pkg.scripts?.build).toBeDefined();
    expect(pkg.scripts?.test).toBeDefined();
    const bin = pkg.bin;
    const binPath =
      typeof bin === "string" ? bin : bin && Object.values(bin)[0];
    expect(binPath).toBe("dist/cli.js");
  });
});

describe("video skill: tsconfig.json", () => {
  it("exists at skill root", () => {
    expect(exists("tsconfig.json")).toBe(true);
  });

  it("uses strict, ES2022, NodeNext, outDir=dist, rootDir=src", () => {
    // Tolerate trailing commas / comments by stripping // line comments.
    const raw = read("tsconfig.json").replace(/^\s*\/\/.*$/gm, "");
    const ts = JSON.parse(raw);
    const co = ts.compilerOptions ?? {};
    expect(co.strict).toBe(true);
    expect(String(co.target).toLowerCase()).toBe("es2022");
    expect(String(co.module).toLowerCase()).toBe("nodenext");
    expect(String(co.moduleResolution).toLowerCase()).toBe("nodenext");
    expect(co.outDir).toBe("dist");
    expect(co.rootDir).toBe("src");
  });
});

describe("video skill: .gitignore", () => {
  it("exists at skill root", () => {
    expect(exists(".gitignore")).toBe(true);
  });

  it("contains all required entries", () => {
    const lines = read(".gitignore")
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter((l) => l.length > 0 && !l.startsWith("#"));
    for (const entry of [
      "node_modules/",
      ".env",
      "/tmp/claude-video",
      "*.mp4",
      "dist/",
    ]) {
      expect(lines).toContain(entry);
    }
  });
});
