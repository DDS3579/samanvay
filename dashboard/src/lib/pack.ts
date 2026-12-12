/**
 * Scenario-pack profile for the dashboard.
 *
 * The backend exposes only `active_pack` ("irrigation"); it does not serve pack
 * contents. This module mirrors the labels of packs/irrigation.yaml so the UI
 * can use pack vocabulary without inventing data. Labels are translation keys:
 * the English and Nepali dictionaries hold the words.
 *
 * Shared components receive these values; they contain no water-specific words.
 */

import type { TranslationKey } from "@/i18n";

export interface SchematicPosition {
  x: number;
  y: number;
}

export interface PackActuator {
  id: string;
  consumerId: string;
}

export interface PackProfile {
  id: string;
  resourceLabelKey: TranslationKey;
  consumerLabelKey: TranslationKey;
  actuatorLabelKey: TranslationKey;
  unitKey: TranslationKey;
  actionKey: TranslationKey;
  /** Metric -> translation key for the human label. */
  metricKeys: Record<string, TranslationKey>;
  /** Translated labels for configured consumers. */
  consumerLabelKeys: Record<string, TranslationKey>;
  /** Configured actuator-to-consumer relationships from the pack. */
  actuators: PackActuator[];
  /** Optional fixed positions (percent of the schematic box). */
  positions?: Record<string, SchematicPosition>;
}

const IRRIGATION: PackProfile = {
  id: "irrigation",
  resourceLabelKey: "pack.irrigation.resource",
  consumerLabelKey: "pack.irrigation.consumer",
  actuatorLabelKey: "pack.irrigation.actuator",
  unitKey: "pack.irrigation.unit",
  actionKey: "pack.irrigation.action",
  metricKeys: {
    soil_raw: "metric.soil_raw",
    soil_temp_c: "metric.soil_temp_c",
    air_temp_c: "metric.air_temp_c",
    humidity_pct: "metric.humidity_pct",
    dist_cm: "metric.dist_cm",
    lux: "metric.lux",
    rain_raw: "metric.rain_raw",
  },
  consumerLabelKeys: {
    farm_a: "pack.irrigation.farm_a",
    farm_b: "pack.irrigation.farm_b",
    farm_c: "pack.irrigation.farm_c",
    farm_d: "pack.irrigation.farm_d",
  },
  actuators: [
    { id: "pump_a", consumerId: "farm_a" },
    { id: "pump_b", consumerId: "farm_b" },
  ],
};

/** Generic fallback when the active pack has no profile in this build. */
const GENERIC: PackProfile = {
  id: "generic",
  resourceLabelKey: "pack.generic.resource",
  consumerLabelKey: "pack.generic.consumer",
  actuatorLabelKey: "pack.generic.actuator",
  unitKey: "pack.generic.unit",
  actionKey: "pack.generic.action",
  metricKeys: {},
  consumerLabelKeys: {},
  actuators: [],
};

const PROFILES: Record<string, PackProfile> = {
  irrigation: IRRIGATION,
};

export function packFor(activePack: string | null | undefined): PackProfile {
  if (!activePack) {
    return IRRIGATION;
  }
  return PROFILES[activePack] ?? GENERIC;
}

export function consumerLabelKey(pack: PackProfile, nodeId: string): TranslationKey | null {
  return pack.consumerLabelKeys[nodeId] ?? null;
}

export function metricLabelKey(pack: PackProfile, metric: string): TranslationKey | null {
  return pack.metricKeys[metric] ?? null;
}

/**
 * Deterministic positions: the resource on the left, consumers evenly spread on
 * the right. Stable across renders because it depends only on the ID order.
 */
export function schematicPositions(
  resourceId: string,
  consumerIds: readonly string[],
  pack: PackProfile,
): Record<string, SchematicPosition> {
  if (pack.positions) {
    return pack.positions;
  }

  const positions: Record<string, SchematicPosition> = {
    [resourceId]: { x: 20, y: 50 },
  };

  const count = consumerIds.length;
  if (count === 0) {
    return positions;
  }

  const spacing = count === 1 ? 0 : Math.min(24, 72 / (count - 1));
  const firstY = 50 - (spacing * (count - 1)) / 2;

  consumerIds.forEach((id, index) => {
    positions[id] = { x: 74, y: firstY + index * spacing };
  });

  return positions;
}
