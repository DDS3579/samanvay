/**
 * Data provenance.
 *
 * The MQTT contract v1.0 has no real-vs-simulated field, so provenance can only
 * come from the deployment configuration for now. This module is the only place
 * that reads that configuration, so no component invents a provenance label.
 *
 * Configure with a frontend build-time variable:
 *   NEXT_PUBLIC_DEPLOYMENT_HARDWARE=sim | real | mixed   (unset -> unknown)
 *
 * - sim   -> "Simulated — per configuration"
 * - any other value -> "Unknown", because the origin of a single value cannot
 *   be known without the future contract field. Never guess.
 */

export type Provenance = "real" | "simulated" | "estimated" | "raw" | "unknown";

export type DeploymentHardware = "real" | "sim" | "mixed" | "unknown";

export const HARDWARE_ENV_KEY = "NEXT_PUBLIC_DEPLOYMENT_HARDWARE";

export function deploymentHardware(): DeploymentHardware {
  const raw = (process.env.NEXT_PUBLIC_DEPLOYMENT_HARDWARE ?? "").trim().toLowerCase();

  if (raw === "sim" || raw === "simulated" || raw === "simulator") {
    return "sim";
  }
  if (raw === "real" || raw === "hardware" || raw === "physical") {
    return "real";
  }
  if (raw === "mixed") {
    return "mixed";
  }
  return "unknown";
}

/** Provenance of live telemetry, from configuration only. */
export function telemetryProvenance(
  hardware: DeploymentHardware = deploymentHardware(),
): Provenance {
  if (hardware === "sim") {
    return "simulated";
  }
  return "unknown";
}

/**
 * Provenance reported by the analytics API, which reads the backend HARDWARE
 * setting. A mixed deployment stays Unknown for an individual series, because
 * a single stored row does not say which source produced it.
 */
export function seriesProvenance(value: string | null | undefined): Provenance {
  const raw = (value ?? "").trim().toLowerCase();
  if (raw === "sim" || raw === "simulated") {
    return "simulated";
  }
  if (raw === "real" || raw === "hardware") {
    return "real";
  }
  return "unknown";
}

export function isSimulatedPerConfiguration(
  hardware: DeploymentHardware = deploymentHardware(),
): boolean {
  return hardware === "sim";
}
