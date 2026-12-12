import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

// jsdom gives import.meta.url an http URL, so resolve from the project root.
const css = readFileSync(path.join(process.cwd(), "src", "app", "globals.css"), "utf8");

describe("design tokens", () => {
  it("defines the brand token and both theme blocks", () => {
    expect(css).toContain("--brand: #2878cb");
    expect(css).toMatch(/:root\s*\{/);
    expect(css).toMatch(/\.dark\s*\{/);
    expect(css).toContain("--surface-page");
  });

  it("defines the semantic status palette in both themes", () => {
    for (const token of [
      "--status-healthy: #16a36a",
      "--status-warning: #d69a3a",
      "--status-critical: #dc5050",
      "--status-neutral: #8494a8",
    ]) {
      expect(css).toContain(token);
    }
    expect(css).toContain("--status-healthy-ink");
    expect(css).toContain("--status-critical-bg");
  });

  it("uses a small radius and no pill radius on cards", () => {
    expect(css).toContain("--radius-md: 6px");
    expect(css).toContain("--radius: 6px");
  });

  it("declares the 120 / 180 / 240 ms motion tokens", () => {
    expect(css).toContain("--motion-fast: 120ms");
    expect(css).toContain("--motion-base: 180ms");
    expect(css).toContain("--motion-slow: 240ms");
  });

  it("suppresses non-essential transitions under prefers-reduced-motion", () => {
    expect(css).toContain("@media (prefers-reduced-motion: reduce)");
    expect(css).toContain("transition-duration: 0.01ms !important");
    expect(css).toContain("animation-duration: 0.01ms !important");
    expect(css).toContain("scroll-behavior: auto !important");
  });

  it("maps shadcn variables to our tokens instead of default grey", () => {
    expect(css).toContain("--color-background: var(--surface-page)");
    expect(css).toContain("--color-primary: var(--brand)");
    expect(css).toContain("--color-border: var(--line)");
  });

  it("uses our font stacks, not Arial or the scaffold Geist variables", () => {
    expect(css).toContain("--font-inter");
    expect(css).toContain('"Noto Sans Devanagari"');
    expect(css).toContain('"Nirmala UI"');
    expect(css).toContain("Mangal");
    expect(css).not.toContain("Arial, Helvetica, sans-serif");
    expect(css).not.toContain("--font-geist-sans");
  });

  it("defines tabular figures for numeric readouts", () => {
    expect(css).toContain("font-variant-numeric: tabular-nums");
  });
});
