import { describe, expect, it } from "vitest";

import en from "@/i18n/en.json";
import ne from "@/i18n/ne.json";
import { translate } from "@/i18n";

describe("i18n dictionaries", () => {
  it("has the same keys in English and Nepali", () => {
    expect(Object.keys(ne).sort()).toEqual(Object.keys(en).sort());
  });

  it("has no empty values", () => {
    for (const [key, value] of Object.entries({ ...en, ...ne })) {
      expect(value.trim(), `empty translation for ${key}`).not.toBe("");
    }
  });

  it("covers the navigation, status and provenance vocabularies", () => {
    for (const key of [
      "nav.overview",
      "nav.farms",
      "nav.decisions",
      "nav.advice",
      "nav.control",
      "status.not_deployed",
      "status.healthy",
      "provenance.simulated",
      "provenance.unknown",
      "view.presentation",
      "emergency.disabled",
    ]) {
      expect(Object.keys(en)).toContain(key);
    }
  });

  it("translates Nepali, not just English", () => {
    expect(translate("ne", "nav.overview")).toBe("अवलोकन");
    expect(translate("en", "nav.overview")).toBe("Overview");
  });

  it("interpolates variables", () => {
    expect(translate("en", "freshness.updated", { time: "12 seconds ago" })).toBe(
      "Updated 12 seconds ago",
    );
  });
});
