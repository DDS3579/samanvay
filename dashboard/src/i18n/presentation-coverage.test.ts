import { describe, expect, it } from "vitest";

import en from "@/i18n/en.json";
import ne from "@/i18n/ne.json";
import { translate, type TranslationKey } from "@/i18n";

const presentationKeys = (Object.keys(en) as TranslationKey[]).filter((key) =>
  key.startsWith("presentation."),
);

describe("presentation i18n coverage", () => {
  it("has presentation strings to check", () => {
    expect(presentationKeys.length).toBeGreaterThan(30);
  });

  it("resolves every presentation key in English", () => {
    for (const key of presentationKeys) {
      const value = translate("en", key);
      expect(value, key).not.toBe(key);
      expect(value.trim().length, key).toBeGreaterThan(0);
    }
  });

  it("resolves every presentation key in Nepali", () => {
    for (const key of presentationKeys) {
      expect(key in ne, `missing ne key ${key}`).toBe(true);
      const value = translate("ne", key);
      expect(value, key).not.toBe(key);
      expect(value.trim().length, key).toBeGreaterThan(0);
    }
  });

  it("has no Nepali-only presentation keys", () => {
    const neKeys = Object.keys(ne).filter((key) => key.startsWith("presentation."));
    const enKeys = new Set(presentationKeys as string[]);
    for (const key of neKeys) {
      expect(enKeys.has(key), `extra ne key ${key}`).toBe(true);
    }
  });
});
